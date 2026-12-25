from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys
import unittest


MODULE_PATH = (
    Path(__file__).parents[1]
    / "custom_components"
    / "smarthomeshop"
    / "battery_planner.py"
)
SPEC = importlib.util.spec_from_file_location("smarthomeshop_battery_planner", MODULE_PATH)
assert SPEC and SPEC.loader
PLANNER = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PLANNER
SPEC.loader.exec_module(PLANNER)


class BatteryPlannerTest(unittest.TestCase):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def setUp(self) -> None:
        self.config = {
            "enabled": True,
            "capacity_kwh": 10,
            "reserve_soc": 10,
            "target_soc": 90,
            "planning_hours": 6,
            "charge_power": 3000,
            "max_discharge_power": 3000,
            "charge_efficiency": 0.95,
            "discharge_efficiency": 0.95,
            "cycle_cost": 0.01,
            "minimum_confidence": 0.55,
            "follow_house": True,
        }

    def forecast(
        self,
        prices: list[float],
        *,
        confidence: float = 1.0,
        kind: str = "confirmed",
    ) -> list[dict[str, object]]:
        return [
            {
                "start": (self.now + timedelta(hours=index)).isoformat(),
                "end": (self.now + timedelta(hours=index + 1)).isoformat(),
                "consumer": price,
                "consumer_low": price,
                "consumer_high": price,
                "feed_in": 0.05,
                "feed_in_low": 0.05,
                "kind": kind,
                "confidence": confidence,
            }
            for index, price in enumerate(prices)
        ]

    def test_a_full_battery_that_is_all_reserve_is_planned_too(self) -> None:
        plan = PLANNER.build_battery_plan(
            self.forecast([0.10] * 6),
            {**self.config, "reserve_soc": 100, "target_soc": 100},
            100,
            now=self.now,
        )
        self.assertEqual(plan["status"], "ready")
        self.assertEqual({item["power_w"] for item in plan["timeline"]}, {0})

    def test_a_control_that_can_only_charge_waits_for_a_good_price(self) -> None:
        config = {
            **self.config,
            "execution_mode": "automatic",
            "control_kind": "select",
            "charge_option": "Charge",
        }
        plan = PLANNER.build_battery_plan(
            self.forecast([0.60, 0.60, 0.05, 0.60, 0.60, 0.60]),
            config,
            50,
            now=self.now,
        )
        self.assertEqual(plan["recommendation"], "hold")

    def test_panels_without_a_forecast_are_never_ignored(self) -> None:
        # Storing is worth it later, so the battery is saved for it now.
        rows = self.forecast([0.20, 0.20, 0.90, 0.90, 0.90, 0.90])
        options = {
            "now": self.now,
            "load_forecast": [1.0] * 6,
            "actions": ("self_use", "store_solar", "hold"),
        }
        config = {**self.config, "capacity_kwh": 2}
        self.assertEqual(
            PLANNER.build_battery_plan(rows, config, 60, **options)["recommendation"],
            "hold",
        )
        self.assertEqual(
            PLANNER.build_battery_plan(
                rows, config, 60, solar_unknown=True, **options
            )["recommendation"],
            "store_solar",
        )

    def test_panels_store_nothing_in_the_dark(self) -> None:
        rows = self.forecast([0.20, 0.20, 0.90, 0.90, 0.90, 0.90])
        plan = PLANNER.build_battery_plan(
            rows,
            {**self.config, "capacity_kwh": 2},
            60,
            now=self.now,
            load_forecast=[1.0] * 6,
            actions=("self_use", "store_solar", "hold"),
            solar_unknown=True,
            daylight=[False, True, True, True, True, True],
        )
        actions = [item["action"] for item in plan["timeline"]]
        self.assertEqual(actions[:2], ["hold", "store_solar"])

    def test_only_the_hours_nobody_knows_may_bring_sun(self) -> None:
        def second(solar, daylight=None) -> str:
            plan = PLANNER.build_battery_plan(
                self.forecast([0.20, 0.20, 0.90, 0.90, 0.90, 0.90]),
                {**self.config, "capacity_kwh": 2},
                60,
                now=self.now,
                load_forecast=[1.0] * 6,
                solar_forecast=solar,
                actions=("self_use", "store_solar", "hold"),
                daylight=daylight,
            )
            return plan["timeline"][1]["action"]

        # A sensor that says there is no sun is believed.
        self.assertEqual(second([0.0] * 6), "hold")
        self.assertEqual(second([0.0, None, 0.0, 0.0, 0.0, 0.0]), "store_solar")
        self.assertEqual(second([0.0, None, 0.0, 0.0, 0.0, 0.0], [False] * 6), "hold")

    def test_nothing_is_sold_at_a_price_that_is_not_known(self) -> None:
        rows = self.forecast([0.90, 0.10, 0.10, 0.10])
        for row in rows:
            row.pop("feed_in", None)
        plan = PLANNER.build_battery_plan(rows, self.config, 90, now=self.now)
        self.assertNotIn("discharge", {item["action"] for item in plan["timeline"]})
        self.assertEqual({item["feed_in_price"] for item in plan["timeline"]}, {0.0})

    def test_charges_before_expensive_hours(self) -> None:
        plan = PLANNER.build_battery_plan(
            self.forecast([0.10, 0.10, 0.60, 0.60, 0.60, 0.60]),
            self.config,
            20,
            now=self.now,
        )

        self.assertEqual(plan["status"], "ready")
        self.assertEqual(plan["recommendation"], "charge")
        self.assertGreater(plan["target_power_w"], 0)
        self.assertGreater(plan["expected_savings"], 0)

    def test_follows_the_house_when_now_is_not_cheaper(self) -> None:
        plan = PLANNER.build_battery_plan(
            self.forecast([0.20, 0.20, 0.20, 0.20, 0.20, 0.20]),
            self.config,
            50,
            now=self.now,
        )

        self.assertEqual(plan["recommendation"], "self_use")
        self.assertEqual(plan["target_power_w"], 0)

    def test_low_confidence_stops_trading(self) -> None:
        forecast = self.forecast(
            [0.05, 0.05, 0.60, 0.60, 0.60, 0.60],
            confidence=0.4,
            kind="predicted",
        )
        plan = PLANNER.build_battery_plan(forecast, self.config, 20, now=self.now)

        self.assertEqual(plan["recommendation"], "self_use")
        self.assertEqual(plan["target_power_w"], 0)
        self.assertIn("too uncertain", plan["reason"])

        plan = PLANNER.build_battery_plan(
            forecast,
            {
                **self.config,
                "execution_mode": "automatic",
                "control_kind": "number",
                "follow_house": False,
            },
            20,
            now=self.now,
        )
        self.assertEqual(plan["recommendation"], "hold")

    def test_the_battery_is_saved_for_expensive_hours(self) -> None:
        # Two kWh above the reserve and a house of 1 kW: they belong to the two
        # hours of 0.60, not to the cheap hours before them.
        config = {**self.config, "charge_power": 100, "target_soc": 30}
        plan = PLANNER.build_battery_plan(
            self.forecast([0.25, 0.25, 0.60, 0.60, 0.25, 0.25]),
            config,
            31,
            load_forecast=[1.0] * 6,
            now=self.now,
        )

        actions = [item["action"] for item in plan["timeline"]]
        self.assertNotIn(actions[0], ("self_use", "discharge"))
        self.assertEqual(actions[2:4], ["self_use", "self_use"])

    def test_a_fixed_contract_simply_follows_the_house(self) -> None:
        sun = [0.0, 1.5, 3.0, 1.5, 0.0, 0.0]
        plan = PLANNER.build_battery_plan(
            self.forecast([0.27] * 6),
            self.config,
            40,
            solar_forecast=sun,
            load_forecast=[0.5] * 6,
            now=self.now,
        )

        self.assertEqual({item["action"] for item in plan["timeline"]}, {"self_use"})
        self.assertGreater(plan["expected_savings"], 0)

    def test_the_planned_charge_follows_the_energy_exactly(self) -> None:
        # 200 W out of 10 kWh is about 2 percent per hour. Rounding every hour
        # to a coarse step would lose or invent energy along the way.
        config = {**self.config, "planning_hours": 24, "cycle_cost": 0}
        plan = PLANNER.build_battery_plan(
            self.forecast([0.30] * 24),
            config,
            80,
            load_forecast=[0.2] * 24,
            now=self.now,
        )

        level = 80.0
        for item in plan["timeline"]:
            level += item["power_w"] / 1000 / 0.95 / 10 * 100
            self.assertAlmostEqual(item["target_soc"], level, delta=0.06)
        self.assertAlmostEqual(level, 80 - 24 * 0.2 / 0.95 * 10, delta=0.1)

    def test_nothing_is_discharged_below_the_reserve(self) -> None:
        plan = PLANNER.build_battery_plan(
            self.forecast([0.60, 0.50, 0.40, 0.60, 0.50, 0.40]),
            {**self.config, "reserve_soc": 30},
            20,
            load_forecast=[1.0] * 6,
            now=self.now,
        )

        level = 20.0
        for item in plan["timeline"]:
            if item["power_w"] < 0:
                self.assertGreaterEqual(item["target_soc"], 30)
            else:
                self.assertGreaterEqual(item["target_soc"], level)
            level = item["target_soc"]

    def test_only_offers_what_the_control_can_carry_out(self) -> None:
        def offered(**config) -> tuple[str, ...]:
            return PLANNER.available_battery_actions(
                {"execution_mode": "automatic", **config}
            )

        self.assertEqual(offered(control_kind="switch"), ("self_use", "charge"))
        # Existing setups keep the commands they had until following is on.
        self.assertEqual(
            offered(control_kind="number"), ("hold", "charge", "discharge")
        )
        self.assertEqual(
            offered(control_kind="number", follow_house=True), PLANNER.BATTERY_ACTIONS
        )
        self.assertEqual(
            offered(
                control_kind="select",
                charge_option="Charge",
                idle_option="Idle",
                discharge_option="Discharge",
            ),
            ("hold", "charge", "discharge"),
        )
        self.assertEqual(
            offered(
                control_kind="select",
                self_use_option="Self",
                charge_option="Charge",
                discharge_option="Discharge",
                allow_grid_discharge=False,
            ),
            ("self_use", "charge"),
        )
        # Charged energy would have no way out again.
        self.assertEqual(
            offered(control_kind="select", charge_option="Charge", idle_option="Idle"),
            ("hold",),
        )

    def test_advice_knows_the_new_actions_only_after_they_are_turned_on(self) -> None:
        for mode in ("advice", "shadow"):
            self.assertEqual(
                PLANNER.available_battery_actions({"execution_mode": mode}),
                ("hold", "charge", "discharge"),
            )
            self.assertEqual(
                PLANNER.available_battery_actions(
                    {"execution_mode": mode, "follow_house": True}
                ),
                PLANNER.BATTERY_ACTIONS,
            )

    def test_without_selling_a_power_number_only_supplies_the_house(self) -> None:
        rows = self.forecast([0.90, 0.10, 0.10, 0.10, 0.10, 0.10])
        for row in rows:
            row["feed_in"] = row["feed_in_low"] = row["consumer"]
        config = {
            **self.config,
            "execution_mode": "automatic",
            "control_kind": "number",
            "follow_house": False,
        }
        powers = [
            PLANNER.build_battery_plan(
                rows,
                {**config, "allow_grid_discharge": sell},
                90,
                load_forecast=[0.6] * 6,
                now=self.now,
            )["target_power_w"]
            for sell in (True, False)
        ]
        self.assertEqual(powers, [-3000, -600])

    def test_prices_that_start_later_give_no_plan_for_now(self) -> None:
        for hours in (2, 20):
            plan = PLANNER.build_battery_plan(
                self.forecast([0.20] * 6),
                self.config,
                50,
                now=self.now - timedelta(hours=hours),
            )
            self.assertEqual(plan["status"], "not_ready")

    def test_without_a_plan_the_reason_tells_what_to_do(self) -> None:
        def reason(soc=50, **config) -> str:
            plan = PLANNER.build_battery_plan(
                self.forecast([0.20] * 6), {**self.config, **config}, soc, now=self.now
            )
            self.assertEqual(plan["status"], "not_ready")
            return plan["reason"]

        self.assertIn("how much fits in your battery", reason(capacity_kwh=0))
        self.assertIn("level of your battery is not known", reason(soc=None))
        self.assertIn(
            "how fast your battery charges",
            reason(charge_power=0, max_discharge_power=0),
        )

    def test_the_plan_tells_what_selling_pays(self) -> None:
        rows = self.forecast([0.90, 0.10])
        rows[0]["feed_in"] = 0.75
        plan = PLANNER.build_battery_plan(rows, self.config, 80, now=self.now)
        self.assertEqual(plan["timeline"][0]["consumer_price"], 0.90)
        self.assertEqual(plan["timeline"][0]["feed_in_price"], 0.75)

    def test_selling_can_be_turned_off(self) -> None:
        rows = self.forecast([0.90, 0.10, 0.10, 0.10, 0.10, 0.10])
        for row in rows:
            row["feed_in"] = row["feed_in_low"] = row["consumer"]
        selling = PLANNER.build_battery_plan(rows, self.config, 90, now=self.now)
        self.assertEqual(selling["recommendation"], "discharge")
        keeping = PLANNER.build_battery_plan(
            rows, {**self.config, "allow_grid_discharge": False}, 90, now=self.now
        )
        self.assertNotIn(
            "discharge", {item["action"] for item in keeping["timeline"]}
        )

    def test_a_tiny_gain_does_not_change_what_the_battery_does(self) -> None:
        # Saving the battery for the next hour is worth almost nothing here.
        rows = self.forecast([0.2000, 0.2005, 0.20, 0.20, 0.20, 0.20])
        advice = {
            running: PLANNER.build_battery_plan(
                rows,
                self.config,
                15,
                load_forecast=[0.6] * 6,
                now=self.now,
                running_action=running,
            )["recommendation"]
            for running in (None, "self_use")
        }
        self.assertEqual(advice, {None: "hold", "self_use": "self_use"})

    def test_a_battery_that_stood_still_follows_the_house_again(self) -> None:
        # At one price all day, using the energy now or later costs the same.
        rows = self.forecast([0.27] * 6)
        for running in ("hold", "store_solar"):
            for load in (0.0, 0.35):
                plan = PLANNER.build_battery_plan(
                    rows,
                    {**self.config, "cycle_cost": 0.03},
                    50,
                    load_forecast=[load] * 6,
                    now=self.now,
                    running_action=running,
                )
                self.assertEqual(plan["recommendation"], "self_use", (running, load))

    def test_at_its_limit_the_battery_neither_charges_nor_sells(self) -> None:
        cheap = self.forecast([0.05, 0.05, 0.05, 0.40, 0.40, 0.40])
        peak = self.forecast([0.90, 0.90, 0.20, 0.20, 0.20, 0.20])
        for row in peak:
            row["feed_in"] = row["feed_in_low"] = row["consumer"]
        advice = {**self.config, "follow_house": False}
        for rows, soc, running in ((cheap, 90, "charge"), (peak, 10, "discharge")):
            for config, rest in ((advice, "hold"), (self.config, "self_use")):
                plan = PLANNER.build_battery_plan(
                    rows,
                    config,
                    soc,
                    load_forecast=[0.4] * 6,
                    now=self.now,
                    running_action=running,
                )
                self.assertNotEqual(plan["recommendation"], running)
                self.assertGreaterEqual(plan["target_soc"], 10)
                if running == "discharge":
                    self.assertEqual(plan["recommendation"], rest)

    def test_a_switch_neither_passes_its_target_nor_keeps_switching(self) -> None:
        rows = self.forecast([0.05, 0.40, 0.40, 0.40, 0.40, 0.40])
        config = {
            **self.config,
            "capacity_kwh": 5,
            "charge_power": 2500,
            "max_discharge_power": 2500,
            "execution_mode": "automatic",
            "control_kind": "switch",
        }

        def advice(soc: float, running: str | None) -> str:
            return PLANNER.build_battery_plan(
                rows,
                config,
                soc,
                load_forecast=[0.4] * 6,
                now=self.now,
                running_action=running,
            )["recommendation"]

        # Five minutes at full power is four percent of this battery.
        self.assertEqual(advice(90, "charge"), "self_use")
        self.assertEqual(advice(87, "charge"), "self_use")
        self.assertEqual(advice(85, "charge"), "charge")
        self.assertEqual(advice(85, "self_use"), "self_use")
        self.assertEqual(advice(81, "self_use"), "charge")

    def test_a_switch_claims_its_full_power(self) -> None:
        rows = self.forecast([0.05, 0.40, 0.40, 0.40, 0.40, 0.40])
        config = {
            **self.config,
            "capacity_kwh": 5,
            "charge_power": 2500,
            "max_discharge_power": 2500,
            "execution_mode": "automatic",
        }

        def first(**control) -> tuple[dict, dict]:
            plan = PLANNER.build_battery_plan(
                rows, {**config, **control}, 80, load_forecast=[0.4] * 6, now=self.now
            )
            self.assertEqual(plan["recommendation"], "charge")
            return plan, plan["timeline"][0]

        for control in (
            {"control_kind": "switch"},
            {"control_kind": "number", "full_power_only": True},
        ):
            # The average of the hour is low, but the fuse has to carry it all.
            plan, item = first(**control)
            self.assertLess(item["power_w"], 700)
            self.assertEqual(plan["target_power_w"], 2500)
            self.assertEqual(PLANNER.committed_power_w(item), 2500)
        # A power number is asked for the average, so it takes no more.
        plan, item = first(control_kind="number")
        self.assertLess(item["power_w"], 700)
        self.assertEqual(plan["target_power_w"], item["power_w"])
        self.assertEqual(PLANNER.committed_power_w(item), item["power_w"])

    def test_a_percentage_never_supplies_more_than_the_house_uses(self) -> None:
        rows = self.forecast([0.90, 0.10, 0.10, 0.10, 0.10, 0.10])
        for row in rows:
            row["feed_in"] = row["feed_in_low"] = row["consumer"]
        config = {
            **self.config,
            "execution_mode": "automatic",
            "control_kind": "number",
            "follow_house": False,
            "full_power_only": True,
        }

        def advice(sell: bool, load_kw: float) -> str:
            return PLANNER.build_battery_plan(
                rows,
                {**config, "allow_grid_discharge": sell},
                90,
                load_forecast=[load_kw] * 6,
                now=self.now,
            )["recommendation"]

        self.assertEqual(advice(True, 0.6), "discharge")
        # It has no power for only this house, so it would sell the rest.
        self.assertEqual(advice(False, 0.6), "hold")
        self.assertEqual(advice(False, 3.5), "discharge")

    def test_a_percentage_only_stores_what_it_can_give_back(self) -> None:
        config = {
            **self.config,
            "execution_mode": "automatic",
            "control_kind": "number",
            "follow_house": False,
            "full_power_only": True,
            "planning_hours": 24,
        }

        def plan(**changed) -> dict:
            return PLANNER.build_battery_plan(
                self.forecast([0.10] + [0.30] * 23),
                {**config, **changed},
                20,
                load_forecast=[0.35] * 24,
                now=self.now,
            )

        # Selling is a way out, and so is a house that needs all of it.
        self.assertEqual(plan()["recommendation"], "charge")
        small = plan(allow_grid_discharge=False, max_discharge_power=300)
        self.assertEqual(small["recommendation"], "charge")
        stuck = plan(allow_grid_discharge=False)
        self.assertEqual({item["action"] for item in stuck["timeline"]}, {"hold"})
        self.assertEqual(stuck["expected_savings"], 0)

    def test_a_mode_select_does_not_sell_below_the_reserve(self) -> None:
        rows = self.forecast([0.90, 0.20, 0.20, 0.20, 0.20, 0.20])
        rows[0]["feed_in"] = rows[0]["feed_in_low"] = 0.90
        config = {
            **self.config,
            "capacity_kwh": 5,
            "max_discharge_power": 2500,
            "execution_mode": "automatic",
            "control_kind": "select",
            "self_use_option": "Self-use",
            "charge_option": "Charge",
            "discharge_option": "Discharge",
        }

        def advice(soc: float, running: str | None = None) -> str:
            return PLANNER.build_battery_plan(
                rows, config, soc, now=self.now, running_action=running
            )["recommendation"]

        self.assertEqual(advice(25), "discharge")
        self.assertEqual(advice(16), "self_use")
        self.assertEqual(advice(16, "discharge"), "discharge")
        self.assertEqual(advice(12, "discharge"), "self_use")

    def test_a_following_period_reserves_no_power(self) -> None:
        self.assertEqual(
            PLANNER.committed_power_w({"action": "self_use", "power_w": -900}), 0
        )
        self.assertEqual(
            PLANNER.committed_power_w({"action": "charge", "power_w": 900}), 900
        )

    def test_disabled_planner_has_stable_payload(self) -> None:
        plan = PLANNER.build_battery_plan([], {"enabled": False}, None, now=self.now)

        self.assertEqual(plan["status"], "disabled")
        self.assertEqual(plan["recommendation"], "disabled")
        self.assertEqual(plan["timeline"], [])

    def test_forecast_units_are_normalized_to_kw(self) -> None:
        self.assertEqual(PLANNER.normalize_hourly_kw(3500, "W"), 3.5)
        self.assertEqual(PLANNER.normalize_hourly_kw(3.5, "kW"), 3.5)
        self.assertEqual(PLANNER.normalize_hourly_kw(2.4, "kWh"), 2.4)
        self.assertEqual(PLANNER.normalize_hourly_kw(2400, "Wh"), 2.4)
        self.assertEqual(PLANNER.normalize_hourly_kw(3500, None), 3.5)
        self.assertIsNone(PLANNER.normalize_hourly_kw(10, "°C"))

    def test_current_price_hour_only_uses_remaining_time(self) -> None:
        now = self.now + timedelta(minutes=30)
        plan = PLANNER.build_battery_plan(
            self.forecast([0.10, 0.60, 0.60, 0.60, 0.60, 0.60]),
            self.config,
            20,
            now=now,
        )

        self.assertEqual(plan["status"], "ready")
        self.assertEqual(plan["timeline"][0]["start"], now.isoformat())

    def test_capacity_to_kwh_converts_supported_energy_units(self) -> None:
        cases = (
            (10000, "Wh", 10.0),
            (10, "kWh", 10.0),
            (0.01, "MWh", 10.0),
            ("12.5", "kWh", 12.5),
        )

        for value, unit, expected in cases:
            with self.subTest(value=value, unit=unit):
                self.assertEqual(PLANNER.capacity_to_kwh(value, unit), expected)

    def test_capacity_to_kwh_rejects_invalid_values(self) -> None:
        cases = (
            (0, "kWh"),
            (-1, "kWh"),
            ("unknown", "kWh"),
            (10, None),
            (10, "J"),
        )

        for value, unit in cases:
            with self.subTest(value=value, unit=unit):
                self.assertIsNone(PLANNER.capacity_to_kwh(value, unit))


if __name__ == "__main__":
    unittest.main()
