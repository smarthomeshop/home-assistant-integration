"""Tests for the live following of the house by the home battery."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import random
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import custom_components.smarthomeshop.battery_follow as module
import custom_components.smarthomeshop.energy_guard as guard
from custom_components.smarthomeshop.const import DOMAIN

REAL_CLOCK = time.monotonic
NUMBER = "number.battery_power"
SELECT = "select.battery_mode"


class Home:
    """A house whose battery reacts at once to every command."""

    def __init__(self, monkeypatch, **config) -> None:
        self.clock = 1000.0
        self.load_w = 0.0
        self.car_w: float | None = None
        self.soc: float | None = 50.0
        self.meter_age = 0.0
        self.unit = "W"
        self.power = 0.0
        self.option = "Self-use"
        self.fail = False
        self.available = True
        self.calls: list[tuple[str, object]] = []
        self.battery = {
            "enabled": True,
            "execution_mode": "automatic",
            "control_kind": "number",
            "control_entity": NUMBER,
            "follow_house": True,
            "charge_power": 2500,
            "max_discharge_power": 2500,
            "reserve_soc": 15,
            "soc_sensor": "sensor.soc",
            **config,
        }
        self.store = SimpleNamespace(
            get_battery=lambda: dict(self.battery),
            get_energy_sources=lambda: {},
            get_smart_ev=lambda: {
                "vehicles": (
                    []
                    if self.car_w is None
                    else [{"id": "car", "power_entity": "sensor.car"}]
                )
            },
            async_append_energy_journal=AsyncMock(),
        )
        self.hass = SimpleNamespace(
            data={DOMAIN: {"store": self.store}},
            states=SimpleNamespace(get=self.state),
            services=SimpleNamespace(async_call=self.call),
        )
        monkeypatch.setattr(module.time, "monotonic", lambda: self.clock)
        monkeypatch.setattr(
            module, "async_track_time_interval", lambda *_args, **_kwargs: lambda: None
        )
        monkeypatch.setattr(module, "live_grid_reading", self.meter)
        monkeypatch.setattr(
            module,
            "resolve_grid_power_entity",
            lambda _hass, config: config.get("grid_power_sensor") or "sensor.net",
        )
        self.fuse_w: float | None = None
        self.fuse_entity: str | None = None
        self.fuse_age = 0.0
        self.no_phases = False
        # Watts left before the battery does anything, refreshed every 30 s.
        self.fuse_left_w: float | None = None
        self.sensor_w: float | None = None
        # Minus one for a battery that charges when it should supply.
        self.sign = 1
        monkeypatch.setattr(
            module,
            "fuse_headroom_measurement",
            lambda _hass, config: {
                "entity_id": self.fuse_entity,
                "fresh": self.fuse_w is not None
                and self.fuse_age <= config.get("grid_data_max_age", 90),
                "power_w": self.fuse_w,
                "age_seconds": self.fuse_age,
                "no_phases": self.no_phases,
            },
        )
        monkeypatch.setattr(
            module,
            "battery_power_measurement",
            lambda *_args: {
                "fresh": self.sensor_w is not None,
                "power_w": self.sensor_w,
            },
        )
        self.follower = module.BatteryFollower(self.hass)
        # The check of plus and minus has its own tests.
        self.follower._verified_entity = NUMBER

    def meter(self, _hass, _config):
        moment = datetime.now(UTC) + timedelta(seconds=self.clock - self.meter_age)
        # Keep the reading moving with the test clock, but never in the future.
        self._base = getattr(self, "_base", moment)
        battery = self.power * self.sign
        return self.load_w + (self.car_w or 0.0) + battery, _Moment(
            self.clock - self.meter_age, self.meter_age
        )

    def state(self, entity_id):
        now = datetime.now(UTC)
        value, attributes = {
            NUMBER: (
                self.power / (1000 if self.unit == "kW" else 1),
                {
                    "min": -5 if self.unit == "kW" else -5000,
                    "max": 5 if self.unit == "kW" else 5000,
                    "step": 0.1 if self.unit == "kW" else 1,
                    "unit_of_measurement": self.unit,
                },
            ),
            SELECT: (self.option, {}),
            "sensor.soc": (self.soc, {}),
            "sensor.car": (self.car_w, {"unit_of_measurement": "W"}),
        }.get(entity_id, (None, {}))
        if value is None:
            return None
        if entity_id in (NUMBER, SELECT) and not self.available:
            value = "unavailable"
        return SimpleNamespace(
            state=str(value), attributes=attributes, last_updated=now, last_reported=now
        )

    async def call(self, domain, service, data, blocking=False):
        if self.fail:
            raise RuntimeError("no connection")
        value = data.get("value", data.get("option"))
        self.calls.append((service, value))
        if domain == "number":
            self.power = value * (1000 if self.unit == "kW" else 1)
        else:
            self.option = value

    async def run(self, seconds: float) -> None:
        for _ in range(int(seconds / 2)):
            self.clock += 2
            if self.fuse_left_w is not None:
                self.fuse_age = self.clock % 30
                if self.fuse_age < 2:
                    self.fuse_w = self.fuse_left_w - self.power * self.sign
            await self.follower._async_tick()

    async def follow(self, action: str = "self_use") -> bool:
        # The settings as they are now: a later change is read from the store.
        return await self.follower.async_follow_power(
            action, NUMBER, dict(self.battery)
        )

    async def check(self) -> None:
        """Long enough to find out whether plus and minus are right."""
        for _ in range(6):
            # The planner decides again every five minutes.
            await self.follow()
            await self.run(300)


class _Moment:
    """A meter timestamp that follows the test clock."""

    def __init__(self, stamp: float, age: float) -> None:
        self._stamp = stamp
        self._age = age

    def timestamp(self) -> float:
        return self._stamp

    def __rsub__(self, _now) -> timedelta:
        return timedelta(seconds=self._age)


@pytest.fixture
def home(monkeypatch) -> Home:
    random.seed(20)
    return Home(monkeypatch)


def test_the_battery_covers_the_house_and_stores_the_sun(home) -> None:
    async def scenario() -> None:
        home.load_w = 900
        assert await home.follow() is True
        await home.run(60)
        assert home.power == pytest.approx(-900, abs=60)
        home.load_w = -1500
        await home.run(120)
        assert home.power == pytest.approx(1500, abs=60)
        # Repeating the decision is not a new decision.
        assert await home.follow() is False

    asyncio.run(scenario())


def test_storing_solar_never_discharges(home) -> None:
    async def scenario() -> None:
        home.load_w = 900
        await home.follow("store_solar")
        await home.run(120)
        assert home.power == 0
        assert home.calls == []

    asyncio.run(scenario())


def test_a_battery_in_kilowatts_gets_kilowatts(home) -> None:
    async def scenario() -> None:
        home.unit = "kW"
        home.load_w = 1500
        await home.follow()
        await home.run(120)
        assert home.power == pytest.approx(-1500, abs=100)
        assert all(abs(value) <= 5 for _service, value in home.calls)

    asyncio.run(scenario())


def test_the_reserve_stops_discharging(home) -> None:
    async def scenario() -> None:
        home.load_w = 1000
        await home.follow()
        await home.run(60)
        assert home.power < -900
        home.soc = 15
        await home.run(4)
        assert home.power == 0
        await home.run(4)
        # The card tells why, instead of only that nothing happens.
        assert home.follower.snapshot()["status"] == "paused_for_reserve"
        # Without a known charge the reserve cannot be protected either.
        home.soc = None
        await home.run(120)
        assert home.power == 0
        assert home.follower.snapshot()["status"] == "charge_unknown"
        # With sun left over there is nothing to explain.
        home.load_w = -800
        await home.run(120)
        assert home.power > 700
        assert home.follower.snapshot()["status"] == "following"

    asyncio.run(scenario())


def test_a_stale_meter_brings_the_battery_to_rest(home) -> None:
    async def scenario() -> None:
        home.load_w = 1000
        await home.follow()
        await home.run(60)
        # The settings allow 90 seconds, but following needs the meter now.
        home.meter_age = 44
        await home.run(4)
        assert home.power == pytest.approx(-1000, abs=60)
        home.meter_age = 46
        await home.run(4)
        assert home.power == 0
        assert home.follower.snapshot()["status"] == "meter_unavailable"
        home.meter_age = 0
        await home.run(60)
        assert home.power == pytest.approx(-1000, abs=60)

    asyncio.run(scenario())


def test_a_charging_battery_is_stopped_when_the_meter_is_already_stale(home) -> None:
    async def scenario() -> None:
        home.power = 2500
        home.meter_age = 200
        await home.follow()
        assert home.power == 0

    asyncio.run(scenario())


def test_following_ends_when_the_plan_is_no_longer_repeated(home) -> None:
    async def scenario() -> None:
        home.load_w = 1000
        await home.follow()
        await home.run(module.LEASE_SECONDS - 10)
        assert home.follower.active
        await home.run(20)
        assert not home.follower.active
        assert home.power == 0

    asyncio.run(scenario())


def test_following_ends_when_the_settings_change(home) -> None:
    async def scenario() -> None:
        home.load_w = 1000
        await home.follow()
        await home.run(60)
        home.battery["execution_mode"] = "advice"
        await home.run(4)
        assert not home.follower.active
        assert home.power == 0

    asyncio.run(scenario())


def test_the_battery_never_charges_the_car(home) -> None:
    async def scenario() -> None:
        home.load_w = 600
        home.car_w = 7400
        await home.follow()
        await home.run(120)
        assert home.power == pytest.approx(-600, abs=60)
        assert home.follower.snapshot()["paused_for_car"]

    asyncio.run(scenario())


def test_an_unwatched_main_fuse_stops_storing_solar(home) -> None:
    async def scenario() -> None:
        home.load_w = -2500
        home.fuse_entity = "sensor.fuse"
        home.fuse_w = 5000
        await home.follow()
        await home.run(30)
        assert home.power > 1500
        home.fuse_w = None
        await home.run(4)
        assert home.power == 0
        assert home.follower.snapshot()["status"] == "fuse_unavailable"
        # Supplying the house takes load off the fuse, so that goes on.
        home.load_w = 1000
        await home.run(60)
        assert home.power == pytest.approx(-1000, abs=60)

    asyncio.run(scenario())


def test_a_battery_with_plus_and_minus_swapped_is_stopped(home) -> None:
    async def scenario() -> None:
        home.follower._verified_entity = None
        home.sign = -1
        home.load_w = 900
        await home.follow()
        waited = 0
        while home.follower.snapshot()["status"] != "checking":
            await home.run(10)
            waited += 10
        # It first looks for three minutes whether the house is calm.
        assert 180 <= waited <= 400
        await home.check()
        assert home.follower.snapshot()["status"] == "reversed"
        assert home.power == 0
        # Until the check it stays modest, because it charges from the grid now.
        assert max(abs(value) for _service, value in home.calls) <= 1000
        assert home.follower.is_reversed(NUMBER)
        # The card does not show a power that the battery does not have.
        assert home.follower.snapshot()["power_w"] == 0
        before = len(home.calls)
        await home.follow()
        # Another decision of the planner does not start it again either.
        home.follower.release()
        await home.follow()
        await home.run(100)
        assert len(home.calls) == before
        # A battery that forgets its setting after a while is stopped again.
        home.power = -700
        await home.run(module.REPEAT_SECONDS)
        assert home.power == 0
        assert {value for _service, value in home.calls[before:]} == {0}
        # Changed settings are tried right away.
        home.sign = 1
        home.battery["charge_power"] = 2400
        await home.follow()
        await home.run(60)
        assert home.power < -800
        # Nobody knows yet whether it is solved.
        assert home.follower.is_reversed(NUMBER)
        await home.check()
        assert home.power == pytest.approx(-900, abs=60)
        assert not home.follower.is_reversed(NUMBER)

    asyncio.run(scenario())
    entries = [
        call.args[0] for call in home.store.async_append_energy_journal.await_args_list
    ]
    assert [entry["status"] for entry in entries] == ["failed"]
    assert "opposite" in entries[0]["reason"]


@pytest.mark.parametrize("solved", [True, False])
def test_a_setting_that_is_changed_back_does_not_bring_the_rest_back(
    home, solved
) -> None:
    async def scenario() -> None:
        home.follower._verified_entity = None
        home.sign = -1
        home.load_w = 900
        await home.follow()
        await home.check()
        assert home.follower.snapshot()["status"] == "reversed"
        home.sign = 1
        home.battery["reserve_soc"] = 20
        await (home.check() if solved else home.run(60))
        assert home.follower.is_reversed(NUMBER) is not solved
        home.battery["reserve_soc"] = 15
        home.load_w = 600
        await home.run(60)
        assert home.follower.snapshot()["status"] != "reversed"
        assert home.power == pytest.approx(-600, abs=60)

    asyncio.run(scenario())


def test_turning_following_off_and_on_is_a_new_try(home) -> None:
    async def scenario() -> None:
        home.follower._verified_entity = None
        home.sign = -1
        home.load_w = 900
        await home.follow()
        await home.check()
        assert home.follower.snapshot()["status"] == "reversed"
        home.battery["follow_house"] = False
        await home.run(10)
        assert not home.follower.active
        home.sign = 1
        home.battery["follow_house"] = True
        await home.follow()
        await home.run(60)
        assert home.power == pytest.approx(-900, abs=60)

    asyncio.run(scenario())


def test_a_swapped_battery_that_drops_out_is_stopped_when_it_is_back(home) -> None:
    async def scenario() -> None:
        home.follower._verified_entity = None
        home.sign = -1
        home.load_w = 900
        await home.follow()
        await home.check()
        assert home.follower.snapshot()["status"] == "reversed"
        home.available = False
        before = len(home.calls)
        await home.run(60)
        # Home Assistant skips a command for a battery that is not there.
        assert len(home.calls) == before
        assert home.follower.snapshot()["status"] == "reversed"
        # It comes back with the power it remembered.
        home.power = -1000
        home.available = True
        await home.run(4)
        assert home.power == 0
        assert home.follower.snapshot()["status"] == "reversed"

    asyncio.run(scenario())


def test_a_swapped_battery_is_remembered_when_following_is_off(home) -> None:
    async def scenario() -> None:
        home.follower._verified_entity = None
        home.sign = -1
        home.load_w = 900
        await home.follow()
        await home.check()
        assert home.follower.is_reversed(NUMBER)
        # Neither time nor another setting makes plus and minus right.
        home.battery["follow_house"] = False
        await home.run(4 * 3600)
        assert not home.follower.active
        assert home.follower.is_reversed(NUMBER)
        assert home.follower.snapshot() == {"active": False, "status": "reversed"}
        assert not home.follower.is_reversed("number.other_battery")
        home.battery["execution_mode"] = "advice"
        assert home.follower.snapshot() == {"active": False}

    asyncio.run(scenario())


def test_stopping_a_swapped_battery_is_repeated_until_it_works(home) -> None:
    async def scenario() -> None:
        home.follower._verified_entity = None
        home.sign = -1
        home.load_w = 900
        await home.follow()
        send = home.follower._async_send

        async def refuses_to_stop(session, value):
            # The connection drops at the moment that it is found out.
            home.fail = home.fail or home.follower._controller.reversed
            return await send(session, value)

        home.follower._async_send = refuses_to_stop
        await home.check()
        assert home.follower.is_reversed(NUMBER)
        assert home.follower.snapshot()["status"] == "failed"
        home.follower._async_send = send
        home.power = -700
        home.fail = False
        await home.run(60)
        assert home.power == 0
        assert home.follower.snapshot()["status"] == "reversed"
        before = len(home.calls)
        await home.run(200)
        assert len(home.calls) == before

    asyncio.run(scenario())


def test_a_swapped_battery_is_tried_again_less_and_less(home) -> None:
    async def scenario() -> None:
        home.follower._verified_entity = None
        home.sign = -1
        home.load_w = 900
        wrong = 0
        for _ in range(24 * 60 // 5):
            await home.follow()
            for _step in range(5):
                await home.run(60)
                wrong += home.power != 0
        # After one, two, four and eight hours, instead of every hour. A try
        # takes ten to twenty minutes, so 24 of them would be 240 or more.
        assert 40 <= wrong <= 110

    asyncio.run(scenario())


def test_an_unchecked_battery_stays_within_the_main_fuse_both_ways(home) -> None:
    async def scenario() -> None:
        home.follower._verified_entity = None
        home.sign = -1
        home.load_w = 3000
        home.fuse_entity = "sensor.fuse"
        home.fuse_left_w = home.fuse_w = 600
        await home.follow()
        await home.check()
        assert home.calls
        assert max(abs(value) for _service, value in home.calls) <= 350

    asyncio.run(scenario())


def test_an_unchecked_battery_keeps_to_the_fuse_after_a_cloud(home) -> None:
    async def scenario() -> None:
        home.follower._verified_entity = None
        home.sign = -1
        home.fuse_entity = "sensor.fuse"
        # Sun: asked to store 1000 W, this battery supplies it instead.
        home.load_w = -3000
        home.fuse_left_w = home.fuse_w = 5000
        await home.follow()
        await home.run(60)
        assert home.power == 1000
        # The headroom already contains this 1000 W. Turning around means taking
        # it from the grid, so that side has 2000 W less room.
        assert home.follower._fuse_limits == {"charge": 6750, "opposite": 4750}
        # A cloud and the oven. Asked to supply, it takes power from the grid.
        home.load_w = 3000
        home.fuse_left_w = 600
        for _ in range(60):
            await home.run(2)
            assert home.power >= -350

    asyncio.run(scenario())


def test_an_unchecked_battery_does_nothing_without_the_main_fuse(home) -> None:
    async def scenario() -> None:
        home.follower._verified_entity = None
        home.load_w = 1000
        home.fuse_entity = "sensor.fuse"
        home.fuse_w = 5000
        await home.follow()
        await home.run(30)
        assert home.power < -800
        home.fuse_w = None
        await home.run(60)
        assert home.power == 0
        assert home.follower.snapshot()["status"] == "fuse_unavailable"

    asyncio.run(scenario())


def test_the_card_tells_that_the_battery_is_not_checked_yet(home) -> None:
    async def scenario() -> None:
        home.follower._verified_entity = None
        home.load_w = 900
        await home.follow()
        await home.run(60)
        assert home.follower.snapshot()["status"] == "unverified"
        assert home.follower.unchecked
        await home.check()
        assert home.follower.snapshot()["status"] == "following"
        assert not home.follower.unchecked

    asyncio.run(scenario())


def test_powers_from_before_a_silent_meter_do_not_count(home) -> None:
    async def scenario() -> None:
        home.load_w = -2500
        home.fuse_entity = "sensor.fuse"
        home.fuse_w = 5000
        await home.follow()
        await home.run(300)
        assert home.power > 2400
        # Only the net sensor is silent, the phase currents go on.
        home.meter_age = 100
        await home.run(60)
        assert home.power == 0
        home.meter_age = 0
        home.fuse_w = 1250
        home.fuse_age = 10
        for _ in range(10):
            await home.run(2)
            assert 0 < home.power <= 1000

    asyncio.run(scenario())


def test_a_power_that_was_refused_does_not_count_for_the_main_fuse(home) -> None:
    async def scenario() -> None:
        home.load_w = -1000
        home.fuse_entity = "sensor.fuse"
        home.fuse_w = 5000
        home.fuse_age = 10
        await home.follow()
        await home.run(120)
        assert home.power == pytest.approx(1000, abs=60)
        home.fail = True
        home.load_w = -2500
        await home.run(20)
        # The battery fell back to nothing and the fuse has little room left.
        home.fail = False
        home.power = 0
        home.fuse_w = 750
        for _ in range(30):
            await home.run(2)
            assert home.power <= 500

    asyncio.run(scenario())


def test_plus_and_minus_are_not_checked_again_after_that(home) -> None:
    async def scenario() -> None:
        home.follower._verified_entity = None
        home.load_w = 900
        await home.follow()
        await home.check()
        assert home.power == pytest.approx(-900, abs=60)
        home.follower.release()
        await home.follow()
        for _ in range(100):
            await home.run(4)
            assert home.power < -800

    asyncio.run(scenario())


def test_the_main_fuse_limits_storing_solar(home) -> None:
    async def scenario() -> None:
        home.load_w = -2500
        home.fuse_entity = "sensor.fuse"
        home.fuse_w = 1000
        await home.follow()
        await home.run(10)
        assert 0 < home.power <= 750

    asyncio.run(scenario())


@pytest.mark.parametrize("max_age", [15, 90])
def test_a_tight_main_fuse_does_not_make_the_battery_flap(home, max_age) -> None:
    async def scenario() -> None:
        home.battery["grid_data_max_age"] = max_age
        home.load_w = -2500
        home.fuse_entity = "sensor.fuse"
        home.fuse_left_w = home.fuse_w = 1250
        await home.follow()
        await home.run(120)
        before = len(home.calls)
        for _ in range(290):
            await home.run(2)
            assert home.power == pytest.approx(1000, abs=60)
            assert home.follower.snapshot()["status"] == "following"
        await home.follow()
        # A little less room is one step back, not a slide to zero.
        home.fuse_left_w = 850
        await home.run(120)
        assert home.power == pytest.approx(600, abs=60)
        assert len(home.calls) - before <= 5

    asyncio.run(scenario())


def test_an_older_headroom_counts_from_the_power_of_that_moment(home) -> None:
    async def scenario() -> None:
        home.load_w = -500
        home.fuse_entity = "sensor.fuse"
        home.fuse_w = 5000
        await home.follow()
        await home.run(120)
        assert home.power == pytest.approx(500, abs=60)
        # From now on the headroom does not refresh any more.
        home.fuse_w = 750
        home.load_w = -4000
        for home.fuse_age in range(2, 88, 2):
            await home.run(2)
            assert home.power <= 1000

    asyncio.run(scenario())


def test_a_meter_without_phase_currents_still_stores_the_sun(home) -> None:
    async def scenario() -> None:
        home.load_w = -1500
        home.fuse_entity = "sensor.fuse"
        # Right after a start a good meter still waits for its other phases.
        await home.follow()
        await home.run(60)
        assert home.power == 0
        assert home.follower.snapshot()["status"] == "fuse_unavailable"
        home.no_phases = True
        await home.run(120)
        assert home.power == pytest.approx(1500, abs=60)
        assert home.follower.snapshot()["status"] == "fuse_unknown"

    asyncio.run(scenario())


def test_the_check_knows_about_the_sun(home, monkeypatch) -> None:
    seen = []
    monkeypatch.setattr(module, "solar_power_w", lambda _hass: 1234.0)
    step = module.FollowController.step
    monkeypatch.setattr(
        module.FollowController,
        "step",
        lambda *args, **kwargs: seen.append(kwargs["solar_w"])
        or step(*args, **kwargs),
    )

    async def scenario() -> None:
        await home.follow()
        await home.run(4)

    asyncio.run(scenario())
    assert set(seen) == {1234.0}


def test_a_quiet_battery_gets_its_setting_repeated(home) -> None:
    async def scenario() -> None:
        home.load_w = 1000
        await home.follow()
        await home.run(60)
        before = len(home.calls)
        await home.run(module.REPEAT_SECONDS + 4)
        assert len(home.calls) == before + 1
        assert home.power == pytest.approx(-1000, abs=60)

    asyncio.run(scenario())


def test_a_failed_command_is_reported_and_tried_again_later(home) -> None:
    async def scenario() -> None:
        home.load_w = 1000
        home.fail = True
        await home.follow()
        assert home.follower.snapshot()["status"] == "failed"
        home.fail = False
        await home.run(20)
        assert home.calls == []
        await home.run(60)
        assert home.power == pytest.approx(-1000, abs=60)

    asyncio.run(scenario())
    entry = home.store.async_append_energy_journal.await_args_list[0].args[0]
    assert entry["status"] == "failed"


def test_stopping_home_assistant_brings_the_battery_to_rest(home) -> None:
    async def scenario() -> None:
        home.load_w = 1000
        await home.follow()
        await home.run(60)
        await home.follower.async_stop()
        assert home.power == 0
        assert home.follower.snapshot() == {"active": False}

    asyncio.run(scenario())


def test_a_battery_that_follows_itself_pauses_while_the_car_charges(
    monkeypatch,
) -> None:
    home = Home(
        monkeypatch,
        control_kind="select",
        control_entity=SELECT,
        self_use_option="Self-use",
        idle_option="Standby",
    )

    async def scenario() -> None:
        await home.follower.async_follow_option(
            SELECT, home.battery, self_use_option="Self-use", idle_option="Standby"
        )
        await home.run(20)
        assert home.calls == []
        home.car_w = 7400
        await home.run(4)
        assert home.option == "Standby"
        # A short dip in the charging power does not wake the battery.
        home.car_w = 0
        await home.run(20)
        assert home.option == "Standby"
        await home.run(module.CAR_DONE_SECONDS)
        assert home.option == "Self-use"
        # It keeps following when nobody repeats the decision or HA stops.
        await home.follower.async_stop()
        assert home.option == "Self-use"

    asyncio.run(scenario())


def _mode_select(monkeypatch, **config) -> Home:
    return Home(
        monkeypatch,
        control_kind="select",
        control_entity=SELECT,
        self_use_option="Self-use",
        **{"idle_option": "Standby", **config},
    )


def test_a_battery_paused_for_the_car_is_never_left_standing_still(
    monkeypatch,
) -> None:
    home = _mode_select(monkeypatch)

    async def scenario() -> None:
        await home.follower.async_follow_option(
            SELECT, home.battery, self_use_option="Self-use", idle_option="Standby"
        )
        home.car_w = 7400
        await home.run(4)
        assert home.option == "Standby"
        await home.follower.async_stop()
        assert home.option == "Self-use"

    asyncio.run(scenario())


def test_without_a_real_idle_mode_there_is_no_pause_for_the_car(monkeypatch) -> None:
    home = _mode_select(monkeypatch, idle_option="Self-use")

    async def scenario() -> None:
        for _ in range(2):
            # The second time only renews the running decision.
            await home.follower.async_follow_option(
                SELECT, home.battery, self_use_option="Self-use", idle_option="Self-use"
            )
        home.car_w = 7400
        await home.run(10)
        assert home.calls == []
        assert not home.follower.paused

    asyncio.run(scenario())


async def _follow_option(home) -> None:
    await home.follower.async_follow_option(
        SELECT, home.battery, self_use_option="Self-use", idle_option="Standby"
    )


def test_a_battery_that_follows_itself_keeps_the_reserve(monkeypatch) -> None:
    home = _mode_select(monkeypatch)

    async def scenario() -> None:
        home.load_w = 800
        home.sensor_w = -800
        await _follow_option(home)
        await home.run(20)
        assert home.option == "Self-use"
        home.soc = 15
        await home.run(4)
        assert home.option == "Standby"
        assert home.follower.snapshot()["status"] == "paused_for_reserve"
        assert not home.follower.snapshot()["paused_for_car"]
        # A percent around the reserve does not wake it, and neither does a
        # sensor that is gone for a moment.
        home.sensor_w = 0
        for home.soc in (15.8, None, 15):
            await home.run(200)
            await _follow_option(home)
            assert home.option == "Standby"
        # Solar that is left over does.
        home.load_w = -600
        await home.run(4)
        assert home.option == "Self-use"
        # While it charges it may stay below its reserve.
        home.sensor_w = 600
        await home.run(600)
        await _follow_option(home)
        assert home.option == "Self-use"
        # The sun is gone again.
        home.sensor_w = -400
        await home.run(4)
        assert home.option == "Standby"
        # Charged from the grid in the meantime.
        home.soc = 17
        await home.run(4)
        assert home.option == "Self-use"
        assert len(home.calls) == 4

    asyncio.run(scenario())


def test_the_reserve_is_kept_after_a_pause_for_the_car(monkeypatch) -> None:
    home = _mode_select(monkeypatch)

    async def scenario() -> None:
        home.load_w = 800
        home.sensor_w = 0
        await _follow_option(home)
        home.car_w = 7400
        home.soc = 15
        await home.run(20)
        assert home.follower.snapshot()["paused_for_car"]
        home.car_w = 0
        await home.run(module.CAR_DONE_SECONDS + 10)
        assert home.follower.snapshot()["status"] == "paused_for_reserve"
        # It never went back to self-use in between.
        assert [option for _service, option in home.calls] == ["Standby"]

    asyncio.run(scenario())


def test_removing_the_idle_option_ends_the_pause(monkeypatch) -> None:
    home = _mode_select(monkeypatch)

    async def scenario() -> None:
        home.sensor_w = -800
        await _follow_option(home)
        home.soc = 15
        await home.run(4)
        assert home.option == "Standby"
        del home.battery["idle_option"]
        await home.run(4)
        assert home.option == "Self-use"
        assert not home.follower.paused

    asyncio.run(scenario())


def test_the_reserve_is_kept_without_a_battery_sensor_too(monkeypatch) -> None:
    home = _mode_select(monkeypatch)

    async def scenario() -> None:
        home.soc = 15
        home.load_w = 500
        await _follow_option(home)
        assert home.follower.paused
        home.option = "Standby"
        home.load_w = -600
        await home.run(module.RESERVE_STEP_SECONDS + 4)
        assert home.option == "Self-use"
        # Nothing shows what it does now, so it gets a few minutes to charge.
        await home.run(module.RESERVE_BLIND_SECONDS - 10)
        assert home.option == "Self-use"
        await home.run(20)
        assert home.option == "Standby"

    asyncio.run(scenario())


def test_changed_settings_count_right_away(home) -> None:
    async def scenario() -> None:
        home.load_w = 1000
        await home.follow()
        await home.run(60)
        assert home.power < -900
        home.battery["reserve_soc"] = 60
        await home.run(4)
        assert home.power == 0
        home.battery["reserve_soc"] = 15
        await home.run(60)
        assert home.power < -900
        home.battery["follow_house"] = False
        await home.run(4)
        assert home.power == 0
        assert not home.follower.active

    asyncio.run(scenario())


def test_settings_from_before_the_execution_mode_keep_following(home) -> None:
    async def scenario() -> None:
        del home.battery["execution_mode"]
        home.battery["automatic_control"] = True
        home.load_w = 1000
        await home.follow()
        await home.run(60)
        assert home.follower.active
        assert home.power < -900

    asyncio.run(scenario())


def test_a_car_is_protected_on_its_last_known_power(monkeypatch) -> None:
    old = datetime.now(UTC) - timedelta(minutes=10)
    states = {
        "sensor.car": SimpleNamespace(
            state="7.4",
            attributes={"unit_of_measurement": "kW"},
            last_updated=old,
            last_reported=old,
        )
    }
    vehicles = [{"id": "car", "power_entity": "sensor.car"}]
    store = SimpleNamespace(
        get_smart_ev=lambda: {"vehicles": vehicles, "control_owners": {}}
    )
    hass = SimpleNamespace(
        data={DOMAIN: {"store": store}}, states=SimpleNamespace(get=states.get)
    )
    assert guard.protected_car_power_w(hass) == pytest.approx(7400)
    vehicles[0]["allow_home_battery_support"] = True
    assert guard.protected_car_power_w(hass) == 0


def test_another_meter_means_a_new_check_of_plus_and_minus(home) -> None:
    async def scenario() -> None:
        home.load_w = 2000
        await home.follow()
        await home.run(60)
        assert home.power < -1500
        assert home.follower.is_verified(NUMBER)
        # The new sensor may count the other way round.
        home.battery["grid_power_sensor"] = "sensor.other"
        await home.run(10)
        assert not home.follower.is_verified(NUMBER)
        assert home.follower.unchecked
        assert abs(home.power) <= module.UNVERIFIED_W

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("unit", "usable"), [("W", True), ("kW", True), ("%", False), ("A", False)]
)
def test_only_a_real_power_can_follow_the_house(home, unit, usable) -> None:
    async def scenario() -> None:
        home.load_w = 1000
        await home.follow()
        await home.run(20)
        assert home.follower.active
        home.unit = unit
        config = module.without_unusable_following(home.hass, dict(home.battery))
        assert bool(config["follow_house"]) is usable
        # A number that turns out to be something else is let go right away.
        await home.run(2)
        assert home.follower.active is usable
        if not usable:
            assert home.power == 0

    asyncio.run(scenario())


def test_a_battery_that_never_answers_does_not_keep_the_lock(home, monkeypatch) -> None:
    monkeypatch.setattr(module, "COMMAND_SECONDS", 0.01)
    # The clock of the test stands still, and then nothing ever takes too long.
    monkeypatch.setattr(module.time, "monotonic", REAL_CLOCK)

    async def silence(*_args, **_kwargs) -> None:
        await asyncio.sleep(3600)

    async def scenario() -> None:
        home.hass.services.async_call = silence
        home.load_w = 1000
        await asyncio.wait_for(home.follow(), 5)
        assert not guard.energy_dispatch_lock(home.hass).locked()
        assert home.follower.snapshot()["status"] == "failed"
        entry = home.store.async_append_energy_journal.await_args.args[0]
        assert entry["reason"] == "The battery did not answer in time"

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("config", "power", "option", "expected"),
    [
        ({}, 2500.0, "", [("set_value", 0.0)]),
        ({}, 0.0, "", []),
        ({"execution_mode": "advice"}, 2500.0, "", []),
        (
            {"control_kind": "switch", "control_entity": "switch.charge"},
            0.0,
            "",
            [("turn_off", None)],
        ),
        (
            {"control_kind": "select", "self_use_option": "Self-use"},
            0.0,
            "Charge",
            [("select_option", "Self-use")],
        ),
        ({"control_kind": "select"}, 0.0, "Sell", [("select_option", "Standby")]),
        # Saving energy for later: nobody would wake it up any more.
        (
            {"control_kind": "select", "self_use_option": "Self-use"},
            0.0,
            "Standby",
            [("select_option", "Self-use")],
        ),
        ({"control_kind": "select"}, 0.0, "Standby", []),
        # It already does what it should do without us.
        (
            {"control_kind": "select", "self_use_option": "Self-use"},
            0.0,
            "Self-use",
            [],
        ),
    ],
)
def test_a_fixed_command_does_not_outlive_the_control(
    monkeypatch, config, power, option, expected
) -> None:
    if config.get("control_kind") == "select":
        config = {
            "control_entity": SELECT,
            "charge_option": "Charge",
            "discharge_option": "Sell",
            "idle_option": "Standby",
            **config,
        }
    home = Home(monkeypatch, **config)
    home.power, home.option = power, option
    if config.get("control_kind") == "switch":
        home.hass.states.get = {
            "switch.charge": SimpleNamespace(state="on", attributes={})
        }.get
    asyncio.run(home.follower.async_shutdown())
    assert home.calls == expected


def test_following_goes_on_after_a_fixed_command_that_failed(home) -> None:
    async def scenario() -> None:
        home.load_w = 1000
        await home.follow()
        await home.run(60)
        assert home.power == pytest.approx(-1000, abs=60)
        # The guard counts on this when the battery has no sensor of its own.
        assert home.follower.power_w == pytest.approx(home.power, abs=1)

        session = home.follower.hand_over()
        assert not home.follower.active
        assert home.follower.power_w is None
        home.load_w = 200
        home.follower.take_back(session)
        await home.run(60)
        assert home.power == pytest.approx(-200, abs=60)

        # Not forever: the planner has to repeat its decision.
        await home.run(module.LEASE_SECONDS)
        assert not home.follower.active
        assert home.power == 0

    asyncio.run(scenario())


def test_a_mode_select_needs_no_help_after_a_failed_command(monkeypatch) -> None:
    home = _mode_select(monkeypatch)

    async def scenario() -> None:
        await _follow_option(home)
        assert home.follower.power_w is None
        home.follower.take_back(home.follower.hand_over())
        assert not home.follower.active

    asyncio.run(scenario())


def test_a_shutdown_also_ends_following(home) -> None:
    async def scenario() -> None:
        home.load_w = 1000
        await home.follow()
        await home.run(60)
        await home.follower.async_shutdown()
        assert home.power == 0
        assert not home.follower.active

    asyncio.run(scenario())


def test_a_pause_waits_for_a_battery_that_is_gone(monkeypatch) -> None:
    home = _mode_select(monkeypatch)

    async def scenario() -> None:
        await _follow_option(home)
        home.available = False
        home.car_w = 7400
        await home.run(10)
        assert home.calls == []
        assert home.follower.snapshot()["status"] == "battery_unavailable"
        home.available = True
        await home.run(4)
        assert home.option == "Standby"
        assert home.follower.snapshot()["status"] == "paused_for_car"

    asyncio.run(scenario())


def test_an_old_failure_is_not_shown_when_nothing_is_wanted_any_more(
    monkeypatch,
) -> None:
    home = _mode_select(monkeypatch)

    async def scenario() -> None:
        await _follow_option(home)
        home.fail = True
        home.car_w = 7400
        await home.run(4)
        assert home.follower.snapshot()["status"] == "failed"
        home.car_w = 0
        await home.run(module.RETRY_SECONDS + 4)
        assert home.follower.snapshot()["status"] == "following"

    asyncio.run(scenario())


async def _find_out_it_is_swapped(home) -> None:
    home.follower._verified_entity = None
    home.sign = -1
    home.load_w = 900
    await home.follow()
    await home.check()
    assert home.follower.snapshot()["status"] == "reversed"


def test_saving_the_same_settings_checks_a_swapped_battery_again(home) -> None:
    async def scenario() -> None:
        await _find_out_it_is_swapped(home)
        # The user turned plus and minus around in the app of the battery.
        home.sign = 1
        await home.run(60)
        assert home.power == 0
        home.follower.settings_saved(dict(home.battery))
        assert home.follower.snapshot()["status"] == "unverified"
        await home.run(60)
        assert home.power == pytest.approx(-900, abs=60)
        # Until the check is done, no fixed power is allowed.
        assert home.follower.is_reversed(NUMBER)
        await home.check()
        assert not home.follower.is_reversed(NUMBER)

    asyncio.run(scenario())


def test_a_new_try_starts_with_the_shortest_rest(home) -> None:
    async def scenario() -> None:
        await _find_out_it_is_swapped(home)
        home.follower.settings_saved(dict(home.battery))
        await home.check()
        assert home.follower.snapshot()["status"] == "reversed"
        assert home.follower._reversed_rest == module.REVERSED_REST_SECONDS

    asyncio.run(scenario())


def test_turning_around_plus_and_minus_solves_a_swapped_battery(home) -> None:
    async def scenario() -> None:
        await _find_out_it_is_swapped(home)
        home.battery["control_invert"] = True
        home.follower.settings_saved(dict(home.battery))
        # Nothing is known any more about the new direction.
        assert not home.follower.is_reversed(NUMBER)
        assert not home.follower.is_verified(NUMBER)
        await home.check()
        assert home.follower.is_verified(NUMBER)
        assert home.follower.snapshot()["power_w"] == pytest.approx(-900, abs=60)
        # This battery supplies with a positive number.
        assert home.power == pytest.approx(900, abs=60)
        home.load_w = -700
        await home.run(180)
        assert home.power == pytest.approx(-700, abs=60)
        await home.follower.async_stop()
        assert str(home.calls[-1][1]) == "0.0"
        # Resting is a plain zero, not a negative one.
        await home.follower._async_write_power(NUMBER, 0, home.battery)
        assert str(home.calls[-1][1]) == "0.0"

    asyncio.run(scenario())


def test_a_turned_around_number_keeps_its_own_limits(home, monkeypatch) -> None:
    normal = home.state

    def state(entity_id):
        found = normal(entity_id)
        if entity_id == NUMBER:
            # Positive supplies at 1000 W at most, negative charges at 2000 W.
            found.attributes.update(min=-2000, max=1000, step=250)
        return found

    home.hass.states.get = state
    home.battery["control_invert"] = True
    home.sign = -1

    async def scenario() -> None:
        home.load_w = 700
        await home.follow()
        await home.run(60)
        # In the steps of the number, whichever way it counts.
        assert home.follower._controller.setpoint_w % 250 == 0
        home.load_w = 2400
        await home.run(60)
        assert home.power == 1000
        home.load_w = -2400
        await home.run(300)
        assert home.power == -2000

    asyncio.run(scenario())


def test_a_swapped_battery_waits_for_its_next_check(home) -> None:
    async def scenario() -> None:
        await _find_out_it_is_swapped(home)
        home.follower.release()
        assert home.follower.snapshot()["status"] == "reversed"
        home.follower.settings_saved(dict(home.battery))
        assert home.follower.snapshot() == {"active": False, "status": "recheck"}
        # Without following there is no check, so there is nothing to wait for.
        home.battery["follow_house"] = False
        assert home.follower.snapshot()["status"] == "reversed"

    asyncio.run(scenario())


def test_a_swapped_battery_that_no_longer_follows_can_be_tried_again(home) -> None:
    async def scenario() -> None:
        await _find_out_it_is_swapped(home)
        home.follower.release()
        assert home.follower.is_reversed(NUMBER)
        home.battery["follow_house"] = False
        home.follower.settings_saved(dict(home.battery))
        assert not home.follower.is_reversed(NUMBER)
        # Its own sensor may show the same thing while it charges.
        home.follower.found_reversed(NUMBER, dict(home.battery))
        assert home.follower.is_reversed(NUMBER)
        assert not home.follower.is_verified(NUMBER)
        assert home.follower.snapshot()["status"] == "reversed"

    asyncio.run(scenario())


def _with_sensor(home, *, opposite: bool) -> None:
    """Give the battery a power sensor that the user chose."""
    home.store.get_energy_sources = lambda: {"battery_power": "sensor.battery"}
    run = home.run

    async def run_with_sensor(seconds: float) -> None:
        for _ in range(int(seconds / 2)):
            real = home.power * home.sign
            home.sensor_w = -real if opposite else real
            await run(2)

    home.run = run_with_sensor


def test_a_battery_sensor_that_says_the_opposite_is_noticed(home) -> None:
    async def scenario() -> None:
        _with_sensor(home, opposite=True)
        home.load_w = 900
        await home.follow()
        await home.run(40)
        assert guard.battery_sensor_finding(home.hass) is None
        await home.run(60)
        # The meter has to show once more that the battery itself is right, so
        # nobody is blamed yet.
        assert guard.battery_sensor_finding(home.hass) == "unsure"
        assert not home.follower.is_verified(NUMBER)
        await home.check()
        assert home.follower.is_verified(NUMBER)
        await home.run(300)
        assert home.follower.is_verified(NUMBER)
        assert guard.battery_sensor_finding(home.hass) == "sensor"
        assert home.power == pytest.approx(-900, abs=60)

    asyncio.run(scenario())


def test_a_battery_that_was_approved_by_accident_is_found_by_its_sensor(home) -> None:
    async def scenario() -> None:
        _with_sensor(home, opposite=False)
        home.sign = -1
        home.load_w = 900
        await home.follow()
        assert home.follower.is_verified(NUMBER)
        await home.check()
        assert home.follower.snapshot()["status"] == "reversed"
        assert home.power == 0
        # The sensor was right, so the page has nothing to say about it.
        assert guard.battery_sensor_finding(home.hass) is None

    asyncio.run(scenario())
