"""Home Assistant coordinator for the SmartHomeShop battery planner."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from math import sqrt
from typing import Any

from astral import Observer
from astral.sun import elevation
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .battery_follow import without_unusable_following
from .battery_planner import (
    CHARGE,
    FOLLOWING_ACTIONS,
    HOLD,
    SELF_USE,
    available_battery_actions,
    build_battery_plan,
    capacity_to_kwh,
    empty_plan,
    full_power_w,
    normalize_hourly_kw,
    runs_at_full_power,
)
from .const import DOMAIN, LOGGER
from .energy_guard import (
    current_battery_power_w,
    evaluate_battery_guard,
    fixed_command,
    grid_measurement,
    meter_hides_fuse,
    solar_power_w,
    vehicle_phases,
    vehicle_power_w,
    waiting_power_w,
    with_real_charge_power,
)
from .energy_intelligence import (
    capacity_tariff_limit,
    describe_learning,
    learn_battery,
    load_series_from_profile,
    number,
    timestamp,
    trim_samples,
)
from .load_history import async_household_history, household_entities
from .price_coordinator import PriceCoordinator
from .smart_load_planner import planned_power_series

_SAMPLE_INTERVAL = timedelta(minutes=15)
_JOURNAL_REPEAT = timedelta(minutes=30)
# Where forecast sensors keep their values per hour.
_HOURLY_ATTRIBUTES = ("forecast", "hourly", "detailedHourly")
_HISTORY_INTERVAL = timedelta(hours=24)
_HISTORY_RETRY = timedelta(hours=1)
# One busy round in the kitchen does not mean that a battery never fits.
_NO_ROOM_AFTER = timedelta(minutes=4)
# What an average home uses around the clock (about 3,000 kWh a year). Only
# used until something better is known: planning with no use at all would let
# the battery sell energy the house needs an hour later.
_TYPICAL_LOAD_KW = 0.35


def _utc_hour(stamp: Any) -> str | None:
    """Return the UTC hour of a timestamp, the unit the planner works in."""
    try:
        parsed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H")


def _local_day(hour: str) -> date | None:
    """Return the day at home of a UTC hour."""
    if not hour:
        return None
    return dt_util.as_local(
        datetime.strptime(hour, "%Y-%m-%dT%H").replace(tzinfo=timezone.utc)
    ).date()


class BatteryPlanCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Recalculate the battery recommendation from live HA and API state."""

    def __init__(self, hass: HomeAssistant, prices: PriceCoordinator) -> None:
        super().__init__(
            hass,
            LOGGER,
            name=f"{DOMAIN}_battery_plan",
            update_interval=timedelta(minutes=5),
        )
        self.prices = prices
        self._last_journal_fingerprint: str | None = None
        self._last_journal_at: datetime | None = None
        self._history: list[dict[str, Any]] = []
        self._history_due: datetime | None = None
        self._history_issue: str | None = None
        self._history_from: list[Any] | None = None

    def _config(self) -> dict[str, Any]:
        store = self.hass.data.get(DOMAIN, {}).get("store")
        if not store:
            return {}

        config = dict(store.get_battery())
        sources = store.get_energy_sources()
        capacity = self._capacity_kwh(sources.get("battery_capacity_entity"))
        if capacity is None:
            capacity = capacity_to_kwh(
                sources.get("battery_capacity_kwh"), "kWh"
            )
        if capacity is not None:
            config["capacity_kwh"] = capacity
        config.setdefault(
            "execution_mode",
            "automatic" if config.get("automatic_control") else "advice",
        )
        return config

    def _capacity_kwh(self, entity_id: str | None) -> float | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable", "none"):
            return None
        return capacity_to_kwh(
            state.state, state.attributes.get("unit_of_measurement")
        )

    def _state_number(self, entity_id: str | None) -> float | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable", "none"):
            return None
        try:
            return float(state.state)
        except (TypeError, ValueError):
            return None

    def _active_flexible_power_w(
        self, *, yielding: bool = False
    ) -> tuple[float, float]:
        """Return fresh EV and Smart Load power: all of it, and on one phase.

        With ``yielding`` it only counts what makes way for the battery: Smart
        Energy never stops what somebody started by hand.
        """
        store = self.hass.data.get(DOMAIN, {}).get("store")
        smart_ev = store.get_smart_ev() if store else {}
        smart_loads = getattr(store, "get_smart_loads", dict)() if store else {}
        car_owners = smart_ev.get("control_owners") or {}
        load_owners = smart_loads.get("control_owners") or {}
        total = 0.0
        phase = 0.0
        seen: set[str] = set()
        now = dt_util.utcnow()
        for vehicle in smart_ev.get("vehicles", []):
            if yielding and not (
                vehicle.get("grid_guard", True)
                and (
                    str(vehicle.get("id") or "") in car_owners
                    or str(vehicle.get("control_entity") or "") in car_owners
                )
            ):
                continue
            source = str(
                vehicle.get("power_entity") or vehicle.get("control_entity") or ""
            )
            if source and source not in seen:
                seen.add(source)
                power = vehicle_power_w(self.hass, vehicle, car_owners)
                total += power
                phase += power / vehicle_phases(vehicle)
        for item in smart_loads.get("loads", []):
            owner = load_owners.get(str(item.get("id") or "")) or {}
            if yielding and not owner.get("interruptible"):
                continue
            entity_id = str(item.get("power_entity") or "")
            if not entity_id or entity_id in seen:
                continue
            seen.add(entity_id)
            state = self.hass.states.get(entity_id)
            if state is None or str(state.state).lower() in {
                "unknown",
                "unavailable",
                "none",
            }:
                continue
            reported = max(
                state.last_updated,
                getattr(state, "last_reported", state.last_updated),
            )
            if (now - reported).total_seconds() > 90:
                continue
            try:
                value = float(state.state)
            except (TypeError, ValueError):
                continue
            unit = str(state.attributes.get("unit_of_measurement") or "W").lower()
            if unit == "kw":
                value *= 1000
            elif unit not in {"w", ""}:
                continue
            total += max(0.0, value)
            phase += max(0.0, value)
        return total, phase

    def _hourly_values(self, entity_id: str | None) -> dict[str, float] | None:
        """Read the values per UTC hour in kW, or None when there are none."""
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None:
            return None
        raw = next(
            (
                state.attributes[name]
                for name in _HOURLY_ATTRIBUTES
                if isinstance(state.attributes.get(name), list)
            ),
            None,
        )
        if raw is None:
            return None
        default_unit = state.attributes.get("unit_of_measurement")
        by_hour: dict[str, float] = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            stamp = (
                item.get("datetime")
                or item.get("period_start")
                or item.get("start")
                or item.get("time")
            )
            value = item.get(
                "power",
                item.get(
                    "watts",
                    item.get("pv_estimate", item.get("value", item.get("energy"))),
                ),
            )
            unit = item.get("unit") or item.get("unit_of_measurement") or default_unit
            number = normalize_hourly_kw(value, unit)
            if number is not None and (hour := _utc_hour(stamp)):
                by_hour[hour] = number
        return by_hour

    def _forecast_series(
        self, entity_id: str | None, starts: list[str], missing_kw: list[float]
    ) -> list[float] | None:
        """Return the expected use of the house in kW from a chosen sensor."""
        by_hour = self._hourly_values(entity_id)
        if by_hour is not None:
            return [
                by_hour.get(_utc_hour(start) or "", missing)
                for start, missing in zip(starts, missing_kw, strict=True)
            ]
        state = self.hass.states.get(entity_id) if entity_id else None
        unit = state.attributes.get("unit_of_measurement") if state else None
        # One power can be the use of a house all day. One amount of energy says
        # nothing about an hour.
        if str(unit or "").strip().lower() not in ("w", "kw", "mw"):
            return None
        value = self._state_number(entity_id)
        converted = normalize_hourly_kw(value, unit) if value is not None else None
        return [converted] * len(starts) if converted is not None else None

    def _solar_series(
        self, config: dict[str, Any], starts: list[str]
    ) -> tuple[list[float | None] | None, str, str | None]:
        """Return the expected solar power in kW, its source and what is wrong.

        An hour that nobody knows is None.
        """
        account = self._account_solar_series(starts)
        entity_id = config.get("pv_forecast_sensor")
        by_hour = self._hourly_values(entity_id)
        if by_hour is None:
            state = self.hass.states.get(entity_id) if entity_id else None
            away = state is None or state.state in ("unavailable", "unknown")
            return (
                account,
                "account" if account is not None else "none",
                None if away else "no_hours",
            )
        # Many sensors leave out the night, and some know only one day.
        days = {_local_day(hour) for hour in by_hour}
        tomorrow = (dt_util.now() + timedelta(days=1)).date()
        issue = "no_tomorrow" if account is None and tomorrow not in days else None
        hours = [_utc_hour(start) or "" for start in starts]
        if not days.intersection(_local_day(hour) for hour in hours):
            return account, "account" if account is not None else "none", issue
        return (
            [
                by_hour.get(hour, 0.0)
                if _local_day(hour) in days
                else account[index]
                if account is not None
                else None
                for index, hour in enumerate(hours)
            ],
            "sensor",
            issue,
        )

    def _daylight(self, starts: list[str]) -> list[bool] | None:
        """Whether the sun is up in the middle of every hour."""
        try:
            place = self.hass.config
            observer = Observer(place.latitude, place.longitude, place.elevation)
            return [
                elevation(
                    observer,
                    datetime.fromisoformat(start.replace("Z", "+00:00"))
                    + timedelta(minutes=30),
                )
                > 0
                for start in starts
            ]
        except Exception:  # noqa: BLE001 - without a location nothing is known.
            return None

    def _account_solar_series(self, starts: list[str]) -> list[float] | None:
        """Use the account forecast when no Home Assistant forecast is selected."""
        forecast = self.hass.data.get(DOMAIN, {}).get("solar_forecast")
        return forecast.series(starts) if forecast is not None else None

    async def _learning_state(
        self, config: dict[str, Any], soc: float | None
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Sample local energy flows at most once per quarter hour."""
        store = self.hass.data.get(DOMAIN, {}).get("store")
        if store is None:
            return [], {}
        stored = store.get_energy_learning()
        samples = list(stored.get("samples", []))
        model = dict(stored.get("model", {}))
        if not (
            config.get("learning_enabled")
            or config.get("capacity_tariff_enabled")
        ):
            return samples, model

        now = dt_util.utcnow()
        last = timestamp(samples[-1].get("ts")) if samples else None
        if last is not None and now - last < _SAMPLE_INTERVAL - timedelta(seconds=30):
            if not config.get("learning_enabled") or not self._other_sources(config):
                return samples, model
            # Home Assistant just started, or the user chose another sensor and
            # wants to see that it helps.
            model = await self._async_learn(samples, config, now)
            await store.async_set_energy_learning({"samples": samples, "model": model})
            return samples, model

        grid = grid_measurement(self.hass, config)
        grid_w = grid.get("power_w") if grid.get("fresh") else None
        battery_w = current_battery_power_w(self.hass)
        solar_w = solar_power_w(self.hass)
        if grid_w is None and battery_w is None and solar_w is None:
            return samples, model
        sample = {
            "ts": now.isoformat(),
            # Stale P1 values must never become tariff peaks or teach the
            # household load model. They remain visible in live guard
            # diagnostics, but are deliberately excluded from learning.
            "grid_w": grid_w,
            "battery_w": battery_w,
            "solar_w": solar_w,
            # The learning model already subtracts this field. It now covers
            # all flexible demand while retaining the stored schema key.
            "ev_w": self._active_flexible_power_w()[0],
            "soc": soc,
        }
        if asked_w := number(fixed_command(self.hass).get("power_w")):
            # Only a battery that was told to give all it has shows its limit.
            sample["asked_w"] = asked_w
        samples = trim_samples(samples, sample, now=now)
        model = (
            await self._async_learn(samples, config, now)
            if config.get("learning_enabled")
            else {}
        )
        await store.async_set_energy_learning({"samples": samples, "model": model})
        return samples, model

    async def _async_learn(
        self, samples: list[dict[str, Any]], config: dict[str, Any], now: datetime
    ) -> dict[str, Any]:
        """Learn from the own samples and from what Home Assistant recorded."""
        return learn_battery(
            samples,
            config,
            local_timezone=dt_util.DEFAULT_TIME_ZONE,
            history=await self._household_history(config, now),
        )

    def _other_sources(self, config: dict[str, Any]) -> bool:
        """Whether the history of the sensors chosen now was not read yet."""
        return self._history_from != household_entities(self.hass, config)

    async def _household_history(
        self, config: dict[str, Any], now: datetime
    ) -> list[dict[str, Any]]:
        """Return what Home Assistant recorded earlier, refreshed once a day."""
        if self._other_sources(config):
            self._history = []
            self._history_due = None
        if self._history_due is None or now >= self._history_due:
            entities = household_entities(self.hass, config)
            history, self._history_issue = await async_household_history(
                self.hass, config
            )
            # Only now: reading may be cut short while Home Assistant starts.
            self._history_from = entities
            # Keep the last good answer when the recorder is briefly away, but
            # not when that answer turned out to be of no use.
            if history or self._history_issue:
                self._history = history
            self._history_due = now + (
                _HISTORY_INTERVAL if history else _HISTORY_RETRY
            )
        return self._history

    def _house_load(
        self, config: dict[str, Any], model: dict[str, Any], starts: list[str]
    ) -> tuple[list[float], str]:
        """Return the expected house load in kW and where it comes from."""
        assumed = max(0.0, number(config.get("assumed_load_power"), 0.0) or 0.0) / 1000
        learned = (
            load_series_from_profile(
                (model.get("use") or {}).get("load_profile", {}),
                starts,
                local_timezone=dt_util.DEFAULT_TIME_ZONE,
            )
            if config.get("learning_use_for_planning")
            else None
        )
        if learned is not None:
            known, source = learned, "learned"
        else:
            known = [assumed or _TYPICAL_LOAD_KW] * len(starts)
            source = "configured" if assumed else "typical"
        selected = self._forecast_series(
            config.get("load_forecast_sensor"), starts, known
        )
        return (known, source) if selected is None else (selected, "forecast")

    def _apply_learning(
        self, config: dict[str, Any], model: dict[str, Any]
    ) -> dict[str, Any]:
        """Use only validated learned values and never exceed configured limits."""
        effective = dict(config)
        if not config.get("learning_enabled") or not config.get(
            "learning_use_for_planning"
        ):
            return effective
        usable = model.get("use") or {}
        configured_capacity = number(config.get("capacity_kwh"))
        learned_capacity = number(usable.get("capacity_kwh"))
        if configured_capacity and learned_capacity:
            effective["capacity_kwh"] = min(configured_capacity, learned_capacity)
        roundtrip = number(usable.get("roundtrip_efficiency"))
        if roundtrip:
            one_way = max(0.5, min(1.0, sqrt(roundtrip)))
            effective["charge_efficiency"] = min(
                number(config.get("charge_efficiency"), 1.0) or 1.0, one_way
            )
            effective["discharge_efficiency"] = min(
                number(config.get("discharge_efficiency"), 1.0) or 1.0, one_way
            )
        learned_charge = number(usable.get("charge_power_w"))
        if learned_charge:
            effective["charge_power"] = min(
                number(config.get("charge_power"), learned_charge) or learned_charge,
                learned_charge,
            )
        learned_discharge = number(usable.get("discharge_power_w"))
        if learned_discharge:
            effective["max_discharge_power"] = min(
                number(config.get("max_discharge_power"), learned_discharge)
                or learned_discharge,
                learned_discharge,
            )
        return effective

    async def _journal_decision(self, plan: dict[str, Any]) -> None:
        """Record meaningful planner changes without filling the local store."""
        store = self.hass.data.get(DOMAIN, {}).get("store")
        if store is None:
            return
        guard = plan.get("guard") or {}
        capacity = plan.get("capacity_tariff") or {}
        payload = {
            "kind": "decision",
            "mode": plan.get("execution_mode"),
            "status": plan.get("status"),
            "action": plan.get("recommendation"),
            "requested_power_w": plan.get(
                "requested_power_w", plan.get("target_power_w")
            ),
            "target_power_w": plan.get("target_power_w"),
            "guard_status": guard.get("status"),
            "grid_power_w": guard.get("grid_power_w"),
            "capacity_limit_w": capacity.get("limit_w"),
            "reason": plan.get("reason"),
        }
        target = number(payload.get("target_power_w"), 0.0) or 0.0
        capacity_limit = number(payload.get("capacity_limit_w"), 0.0) or 0.0
        fingerprint = json.dumps(
            {
                "mode": payload["mode"],
                "status": payload["status"],
                "action": payload["action"],
                "target_100w": round(target / 100),
                "guard_status": payload["guard_status"],
                "capacity_100w": round(capacity_limit / 100),
            },
            sort_keys=True,
        )
        now = dt_util.utcnow()
        if (
            fingerprint == self._last_journal_fingerprint
            and self._last_journal_at is not None
            and now - self._last_journal_at < _JOURNAL_REPEAT
        ):
            return
        await store.async_append_energy_journal(payload)
        self._last_journal_fingerprint = fingerprint
        self._last_journal_at = now

    def _free_unused_room(
        self,
        plan: dict[str, Any],
        config: dict[str, Any],
        requested_w: float,
        capacity_limit_w: float | None,
    ) -> None:
        """Keep no room for a battery that does not fit on its own either.

        The car and the appliances would wait for nothing. This lasts until the
        end of the period: with a changing house load they would otherwise
        start and stop in turns.
        """
        period = plan["timeline"][0]
        before = self.data or {}
        since = timestamp(before.get("no_room_since"))
        if before.get("room_freed_until") != period["end"]:
            total_w, phase_w = self._active_flexible_power_w(yielding=True)
            staying_w, staying_phase_w = waiting_power_w(self.hass, staying=True)
            alone = evaluate_battery_guard(
                self.hass,
                config,
                requested_w,
                capacity_limit_w=capacity_limit_w,
                without_w=total_w - staying_w,
                without_phase_w=phase_w - staying_phase_w,
            )
            unknown = not alone.get("data_fresh") or (
                alone.get("fuse_entity_id") and not alone.get("fuse_data_fresh")
            )
            allowed = number(alone.get("allowed_power_w"), 0.0) or 0.0
            if unknown or allowed >= requested_w - 1:
                return
        now = dt_util.utcnow()
        since = since or now
        plan["no_room_since"] = since.isoformat()
        if now - since < _NO_ROOM_AFTER:
            return
        plan["room_freed_until"] = period["end"]
        # The next plan decides about the next period, but may be a bit later.
        for item in plan["timeline"][:2]:
            if item.get("action") == CHARGE:
                item["running_power_w"] = 0

    async def _async_update_data(self) -> dict[str, Any]:
        config = with_real_charge_power(
            self.hass, without_unusable_following(self.hass, self._config())
        )
        if not config.get("enabled"):
            return empty_plan("disabled", "The plan for your battery is turned off")
        forecast = self.prices.battery_forecast()
        if not forecast and not self.prices.supports_price_optimisation():
            return empty_plan(
                "not_ready",
                "Your energy contract has no electricity price yet",
            )
        starts = [str(item.get("start") or "") for item in forecast]
        soc = self._state_number(config.get("soc_sensor"))
        samples, model = await self._learning_state(config, soc)
        effective = self._apply_learning(config, model)
        capacity = capacity_tariff_limit(
            samples,
            config,
            now=dt_util.utcnow(),
            local_timezone=dt_util.DEFAULT_TIME_ZONE,
        )
        capacity_limit = number(capacity.get("limit_w"))
        configured_import = number(effective.get("grid_import_limit"))
        if capacity_limit and configured_import:
            effective["grid_import_limit"] = min(capacity_limit, configured_import)
        elif capacity_limit:
            effective["grid_import_limit"] = capacity_limit
        if config.get("grid_guard_enabled", True) or capacity.get("enabled"):
            # The guard keeps a margin, so do not plan what it would refuse.
            margin = max(0.0, number(config.get("grid_safety_margin"), 250.0) or 0.0)
            for key in ("grid_import_limit", "grid_export_limit"):
                limit = number(effective.get(key), 0.0) or 0.0
                if limit > 0:
                    effective[key] = max(1.0, limit - margin)
        solar, solar_source, solar_issue = self._solar_series(config, starts)
        store = self.hass.data.get(DOMAIN, {}).get("store")
        has_panels = self._history_issue == "solar_without_sensor" or bool(
            store and store.get_energy_sources().get("solar_power")
        )
        load, load_source = self._house_load(config, model, starts)
        smart_loads = self.hass.data.get(DOMAIN, {}).get("smart_loads")
        load_plans = (
            (smart_loads.data or {}).get("plans", {}) if smart_loads else {}
        )
        reserved = planned_power_series(forecast, load_plans)
        load = [value + reserved[index] / 1000 for index, value in enumerate(load)]
        previous = self.data or {}
        # The guard never allows this, so it makes no sense to count on it.
        no_charging = bool(
            config.get("grid_guard_enabled", True) or capacity.get("enabled")
        ) and meter_hides_fuse(self.hass, config)
        plan = build_battery_plan(
            forecast,
            effective,
            soc,
            solar_forecast=solar,
            load_forecast=load,
            now=dt_util.utcnow(),
            actions=(
                set(available_battery_actions(config)) - {CHARGE}
                if no_charging
                else None
            ),
            running_action=(
                previous.get("original_recommendation")
                if previous.get("status") == "ready"
                else None
            ),
            solar_unknown=solar is None and has_panels,
            daylight=self._daylight(starts) if solar is None or None in solar else None,
        )
        # A following battery has an expected power, not a requested one. It is
        # limited while it runs, so there is nothing to check in advance.
        expected = number(plan.get("target_power_w"), 0.0) or 0.0
        following = plan.get("recommendation") in FOLLOWING_ACTIONS
        full_power_only = not following and runs_at_full_power(config)
        if full_power_only:
            # The main fuse has to carry what was set, not what was learned.
            expected = full_power_w(config, plan.get("recommendation"))
        requested = 0.0 if following else expected
        guard_config = dict(config)
        if capacity.get("enabled"):
            guard_config["grid_guard_enabled"] = True
        waiting_w, waiting_phase_w = (
            waiting_power_w(self.hass) if requested > 0 else (0.0, 0.0)
        )
        guard = evaluate_battery_guard(
            self.hass,
            guard_config,
            requested,
            capacity_limit_w=capacity_limit,
            without_w=-waiting_w,
            without_phase_w=-waiting_phase_w,
        )
        allowed = number(guard.get("allowed_power_w"), requested) or 0.0
        if full_power_only:
            # It runs at its full power or not at all, so never at more either.
            allowed = 0.0 if abs(requested) - abs(allowed) >= 1 else requested
        original_action = plan.get("recommendation")
        plan.update(
            calculated_at=dt_util.utcnow().isoformat(),
            execution_mode=config.get("execution_mode", "advice"),
            seen_charge_power=config.get("seen_charge_power"),
            requested_power_w=round(expected if following else requested),
            original_recommendation=original_action,
            target_power_w=round(expected if following else allowed),
            load_source=load_source,
            solar_source=solar_source,
            solar_sensor_issue=solar_issue,
            history_issue=self._history_issue,
            guard=guard,
            guard_status=guard.get("status"),
            fuse_unknown=no_charging,
            capacity_tariff=capacity,
            capacity_limit_w=capacity.get("limit_w"),
            learning=model,
            learning_summary=describe_learning(model),
            learned_roundtrip_efficiency=(model.get("use") or {}).get(
                "roundtrip_efficiency"
            ),
        )
        if plan.get("status") == "ready" and abs(requested) - abs(allowed) >= 1:
            actions = plan.get("available_actions") or ()
            plan["recommendation"] = (
                "charge"
                if allowed > 0
                else "discharge"
                if allowed < 0
                # A battery without an idle mode goes on following the house.
                else SELF_USE
                if SELF_USE in actions and HOLD not in actions
                else HOLD
            )
            plan["reason"] = (
                f"{plan.get('reason', '')} Safety guard: "
                f"{guard.get('reason', '')}"
            ).strip()
            if full_power_only and requested > 0 and plan.get("timeline"):
                self._free_unused_room(
                    plan, guard_config, requested, capacity_limit
                )
        await self._journal_decision(plan)
        return plan
