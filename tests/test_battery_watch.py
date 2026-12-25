"""Tests for the watch over a battery that runs at a fixed power."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

import custom_components.smarthomeshop.battery_watch as module
from custom_components.smarthomeshop.const import DOMAIN

SWITCH = "switch.battery"


class Battery:
    """A battery that charges while the house uses the main fuse as well."""

    def __init__(self, monkeypatch) -> None:
        self.clock = 1000.0
        self.room_w = 5000.0
        self.asked: list[str] = []
        self.outdated = False
        self.fail = False
        self.timers = 0
        control = SimpleNamespace(state="on", attributes={})
        self.control = control
        self.hass = SimpleNamespace(
            data={
                DOMAIN: {
                    "battery_fixed_command": {
                        "entity_id": SWITCH,
                        "shows": "on",
                        # A command of an own automation may be hours old.
                        "at": (datetime.now(UTC) - timedelta(hours=2)).isoformat(),
                    }
                }
            },
            states=SimpleNamespace(get={SWITCH: control}.get),
        )
        monkeypatch.setattr(module.time, "monotonic", lambda: self.clock)
        monkeypatch.setattr(module, "async_track_time_interval", self._timer)
        self.watch = module.fixed_power_watch(self.hass)

    def _timer(self, *_args):
        self.timers += 1

        def stop() -> None:
            self.timers -= 1

        return stop

    def start(self, power_w: float) -> None:
        sign = 1 if power_w > 0 else -1

        async def again() -> None:
            self.asked.append("again")
            if self.fail:
                raise RuntimeError("no answer")

        async def finish() -> None:
            self.asked.append("finish")
            self.watch.stop()

        self.watch.start(
            power_w,
            allowed_w=lambda: sign * max(0.0, min(abs(power_w), self.room_w)),
            again=again,
            outdated=lambda _age: self.outdated,
            finish=finish,
        )

    def run(self, seconds: int) -> list[str]:
        async def ticks() -> None:
            for _ in range(seconds // 5):
                self.clock += 5
                await self.watch._async_tick()

        self.asked.clear()
        asyncio.run(ticks())
        return list(self.asked)


@pytest.fixture
def battery(monkeypatch) -> Battery:
    return Battery(monkeypatch)


@pytest.mark.parametrize("power_w", [3000.0, -3000.0])
def test_a_full_main_fuse_is_noticed_between_two_decisions(battery, power_w) -> None:
    battery.start(power_w)
    assert battery.run(120) == []
    # Somebody turns on the oven.
    battery.room_w = 1200
    assert battery.run(5) == ["again"]


def test_a_new_power_gets_time_to_show_on_the_meter(battery) -> None:
    battery.start(3000)
    battery.room_w = 1200
    assert battery.run(40) == []
    assert battery.run(5) == ["again"]
    # The same decision once more is not a new power.
    battery.room_w = 5000
    battery.run(60)
    battery.start(3000)
    battery.room_w = 1200
    assert battery.run(5) == ["again"]


def test_a_few_watts_too_much_is_no_reason_for_a_command(battery) -> None:
    battery.start(3000)
    battery.room_w = 2860
    assert battery.run(300) == []


def test_a_battery_that_refuses_is_asked_again(battery) -> None:
    battery.fail = True
    battery.start(3000)
    battery.room_w = 0
    assert battery.run(145) == ["again"] * 3


def test_a_command_ends_with_its_plan(battery) -> None:
    battery.start(3000)
    battery.run(60)
    battery.outdated = True
    assert battery.run(30) == ["finish"]
    assert battery.timers == 0


def test_a_battery_that_was_set_by_somebody_else_is_left_alone(battery) -> None:
    battery.start(3000)
    battery.control.state = "off"
    battery.room_w = 0
    assert battery.run(120) == []
    assert battery.timers == 0


def test_there_is_one_timer_and_it_stops(battery) -> None:
    battery.start(3000)
    battery.start(2000)
    assert battery.timers == 1
    battery.watch.stop()
    assert battery.timers == 0
    battery.room_w = 0
    assert battery.run(120) == []


def test_a_slow_command_is_not_given_twice(battery) -> None:
    battery.start(3000)
    battery.run(60)
    battery.room_w = 1200
    given = []

    async def scenario() -> None:
        answered = asyncio.Event()

        async def slow() -> None:
            given.append("again")
            # The battery takes longer to answer than the time between checks.
            battery.clock += 60
            await answered.wait()

        battery.watch._command.again = slow
        checks = [asyncio.create_task(battery.watch._async_tick()) for _ in range(2)]
        await asyncio.sleep(0)
        answered.set()
        await asyncio.gather(*checks)

    asyncio.run(scenario())
    assert given == ["again"]


def test_a_command_that_changes_nothing_is_not_repeated_every_check(battery) -> None:
    battery.start(3000)
    battery.run(60)
    # Here the new decision does not lead to a new command.
    battery.room_w = 1200
    assert battery.run(40) == ["again"]


def test_a_battery_that_never_tells_its_setting_is_watched_too(battery) -> None:
    battery.control.state = "unknown"
    battery.start(3000)
    battery.run(120)
    battery.room_w = 1200
    assert battery.run(5) == ["again"]


def test_a_battery_that_is_gone_for_a_moment_stays_watched(battery) -> None:
    battery.start(3000)
    battery.run(60)
    battery.control.state = "unavailable"
    battery.room_w = 1200
    # Nothing can be sent to it now.
    assert battery.run(60) == []
    assert battery.timers == 1
    battery.control.state = "on"
    assert battery.run(5) == ["again"]


def test_a_battery_that_is_slow_to_tell_its_setting_is_watched(battery) -> None:
    battery.start(3000)
    battery.control.state = "off"
    battery.control.last_changed = datetime.now(UTC) - timedelta(hours=3)
    battery.run(60)
    battery.room_w = 1200
    assert battery.run(5) == ["again"]
    # This one was changed after the command, so by somebody else.
    battery.control.last_changed = datetime.now(UTC)
    battery.run(60)
    assert battery.timers == 0


def test_a_watched_command_is_never_too_old(battery) -> None:
    assert module.fixed_command(battery.hass) == {}
    battery.start(3000)
    battery.run(60)
    # Otherwise the battery would count as a part of the house.
    assert module.fixed_command(battery.hass)["shows"] == "on"
