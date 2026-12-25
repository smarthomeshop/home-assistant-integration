"""Tests for the check whether a positive power really charges the battery."""

from __future__ import annotations

from collections import deque
import random

import pytest

from custom_components.smarthomeshop import battery_follow_check as module
from custom_components.smarthomeshop.battery_follow_control import (
    FollowController,
    FollowLimits,
)

HOUR = 3600
# Until plus and minus are checked the battery does no more than this.
LIMITS = FollowLimits(1000, 1000, 1)


@pytest.fixture(autouse=True)
def _same_chance_every_time() -> None:
    random.seed(20)


def run(
    load,
    *,
    seconds: int = 4 * HOUR,
    sign: float = 1,
    meter: int = 1,
    delay: int = 4,
    ramp: int = 3,
    solar=None,
    sensor=None,
    sensor_seconds: int = 5,
):
    """Let a battery that is not checked yet follow a house until it is sure."""
    controller = FollowController()
    on_its_way: deque[tuple[int, float]] = deque()
    battery = wanted = 0.0
    reading, reading_at, sun = 0.0, -1, None
    rests: list[int] = []
    for second in range(seconds):
        while on_its_way and on_its_way[0][0] <= second:
            wanted = on_its_way.popleft()[1]
        battery += (wanted * sign - battery) / ramp
        if solar is not None and second % sensor_seconds == 0:
            sun = (sensor or solar)(second)
        if second % meter == 0:
            reading = load(second) - (solar(second) if solar else 0) + battery
            reading_at = second
        if second % 2:
            continue
        rested = controller.checking
        value = controller.step(second, reading, reading_at, LIMITS, solar_w=sun)
        if value is not None:
            on_its_way.append((second + delay, value))
        if controller.checking and not rested:
            rests.append(second)
        if controller.verified or controller.reversed:
            break
    return controller, second, rests


def _wrong(controller: FollowController, sign: float) -> bool:
    return controller.reversed if sign > 0 else controller.verified


def _hob(second: int) -> float:
    """An induction hob on a low setting: on and off within half a minute."""
    return 300 + (1200 if second % 25 < 12 else 0)


@pytest.mark.parametrize(
    ("meter", "delay", "ramp"),
    [(1, 1, 2), (1, 5, 3), (10, 3, 3), (10, 12, 8), (10, 20, 10)],
)
@pytest.mark.parametrize("load_w", [900, 250, -700])
def test_a_quiet_house_gives_an_answer_within_half_an_hour(
    meter, delay, ramp, load_w
) -> None:
    for sign in (1, -1):
        controller, seconds, rests = run(
            lambda _second: load_w, sign=sign, meter=meter, delay=delay, ramp=ramp
        )
        assert controller.verified == (sign > 0)
        assert controller.reversed == (sign < 0)
        assert seconds < HOUR / 2
        # First it looks for three minutes whether the house is calm.
        assert rests[0] >= 210
        # Stopping a battery needs more proof than approving it.
        assert len(rests) == (3 if sign > 0 else 4)


def test_a_hob_does_not_get_in_the_way() -> None:
    for start in range(0, 25, 4):
        for sign in (1, -1):
            controller, seconds, _rests = run(
                lambda second, start=start: _hob(second + start), sign=sign
            )
            assert not _wrong(controller, sign)
            assert controller.verified or controller.reversed
            assert seconds < HOUR


@pytest.mark.parametrize("period", [30, 45, 60, 75, 90, 120, 150, 180, 240, 300])
@pytest.mark.parametrize("sign", [1, -1])
def test_an_oven_never_turns_the_answer_around(period, sign) -> None:
    for start in range(0, period, max(7, period // 6)):
        for part in (0.3, 0.5, 0.7):
            controller, _seconds, _rests = run(
                lambda second, start=start, part=part: 400
                + (2200 if (second + start) % period < part * period else 0),
                seconds=3 * HOUR,
                sign=sign,
            )
            assert not _wrong(controller, sign)


def test_a_house_that_keeps_switching_is_left_alone() -> None:
    # A rest would not stand out here, so the battery just goes on.
    _controller, _seconds, rests = run(
        lambda second: 400 + (2200 if second % 100 < 50 else 0), seconds=HOUR
    )
    assert not rests


def test_appliances_never_turn_the_answer_around() -> None:
    decided = 0
    for seed in range(40):
        chance = random.Random(seed)
        load = [300.0] * (3 * HOUR)
        second = 0
        while second < len(load):
            second += int(chance.expovariate(1 / 400))
            length, power = chance.randint(40, 500), chance.uniform(300, 2500)
            for at in range(second, min(len(load), second + length)):
                load[at] += power
        for sign in (1, -1):
            controller, _seconds, _rests = run(
                load.__getitem__, seconds=len(load), sign=sign
            )
            assert not _wrong(controller, sign)
            decided += controller.verified or controller.reversed
    assert decided > 40


@pytest.mark.parametrize("sensor_seconds", [5, 15, None])
def test_clouds_never_turn_the_answer_around(sensor_seconds) -> None:
    decided = 0
    for seed in range(10):
        chance = random.Random(seed)
        levels = [chance.choice([1.0, 1.0, 0.7, 0.4, 0.15]) for _ in range(400)]

        def solar(second: int, levels=levels) -> float:
            return 2200 * levels[second // 40]

        for sign in (1, -1):
            if sensor_seconds is None:
                controller, _seconds, _rests = run(
                    lambda second: 400 - solar(second), sign=sign
                )
            else:
                controller, _seconds, _rests = run(
                    lambda _second: 400,
                    sign=sign,
                    solar=solar,
                    sensor_seconds=sensor_seconds,
                )
            assert not _wrong(controller, sign)
            decided += controller.verified or controller.reversed
    # Without the sensor every cloud looks like the house itself.
    assert decided >= 18 if sensor_seconds else decided <= 3


def test_a_solar_sensor_that_drops_out_is_not_a_cloud() -> None:
    controller, _seconds, _rests = run(
        lambda _second: 600,
        # Gone in the middle of every other minute, while the sun just shines.
        solar=lambda second: 1500,
        sensor=lambda second: None if second % 120 > 60 else 1500,
        seconds=HOUR // 2,
    )
    assert controller.verified


def test_a_kettle_during_a_rest_is_not_an_answer() -> None:
    check = module.SignCheck()
    power = 0.0
    changes = []
    for second in range(0, 1200, 2):
        # A swapped battery that is asked to supply 800 W charges with it. In
        # the first rest something of 1600 W goes on and stays on.
        house = 900 + (1600 if changes else 0)
        resting = check.step(second, house - power, power)
        if resting and not changes:
            changes.append(second)
        power = 0.0 if resting else -800.0
        if len(changes) == 1 and not resting:
            changes.append(second)
            # That looked like a good battery, but it does not count.
            assert not check.verified
            assert check._changes <= 1
    assert not check.verified


def test_a_time_without_the_battery_says_nothing() -> None:
    check = module.SignCheck()
    power, second = -800.0, 0
    while not check._changes:
        resting = check.step(second, 900 + power, power)
        power = 0.0 if resting else -800.0
        second += 2
    assert check._changes == 1
    # An hour later the oven is on. Compared with that hour ago, starting the
    # battery seems to do the opposite.
    second += HOUR
    for later in range(second, second + 100, 2):
        check.step(later, 2500 + power, power)
    assert check._changes == 0
    # Nothing was unclear either, so the next check does not have to wait.
    assert check._retries == 0


@pytest.mark.parametrize("answer", [0.0, 0.3])
def test_a_battery_that_does_not_answer_is_not_called_reversed(answer) -> None:
    controller, _seconds, rests = run(
        lambda _second: 900, seconds=8 * HOUR, sign=answer
    )
    if not answer:
        assert not controller.verified
    assert not controller.reversed
    # A rest every five minutes would be almost a hundred of them.
    assert len(rests) <= 20


def test_rests_and_runs_never_have_the_same_rhythm() -> None:
    _controller, _seconds, rests = run(lambda _second: 900)
    gaps = [after - before for before, after in zip(rests, rests[1:], strict=False)]
    assert len(set(gaps)) == len(gaps) > 1


def test_a_small_power_is_not_checked() -> None:
    # The house itself changes this much all the time.
    controller, _seconds, rests = run(lambda _second: 110, seconds=HOUR)
    assert controller.setpoint_w < 0
    assert not rests


def test_a_rest_does_not_make_the_battery_look_slow() -> None:
    controller, _seconds, rests = run(lambda _second: 900, delay=2, ramp=2)
    assert rests
    # That time is used to wait for the answer to every command.
    assert controller._answer_seconds < 15
