"""Stability tests for the controller that lets a battery follow the house."""

from __future__ import annotations

from collections import deque

import pytest

from custom_components.smarthomeshop.battery_follow_control import (
    REVERSE_SECONDS,
    FollowController,
    FollowLimits,
)

WIDE = FollowLimits(5000, 5000, 1)


def simulate(
    load,
    *,
    seconds: int,
    meter: int,
    delay: int,
    ramp: int,
    limits: FollowLimits = WIDE,
    gain: float = 1.0,
    sensor: float | None = None,
):
    """Run a house, a P1 meter and a slow battery against the controller."""
    controller = FollowController(verified=True)
    on_its_way: deque[tuple[int, float]] = deque()
    battery = wanted = 0.0
    reading, reading_at = 0.0, -1
    grid, commands = [], []
    for second in range(seconds):
        while on_its_way and on_its_way[0][0] <= second:
            wanted = on_its_way.popleft()[1]
        battery += (wanted * gain - battery) / ramp
        now_w = load(second) + battery
        grid.append(now_w)
        if second % meter == 0:
            reading, reading_at = now_w, second
        if second % 2 == 0:
            value = controller.step(
                second,
                reading,
                reading_at,
                limits,
                battery_w=None if sensor is None else battery * sensor,
            )
            if value is not None:
                commands.append((second, value))
                on_its_way.append((second + delay, value))
    return grid, commands, controller


@pytest.mark.parametrize(
    ("meter", "delay", "ramp"),
    [(1, 1, 2), (1, 4, 3), (1, 10, 8), (10, 1, 2), (10, 10, 8), (10, 20, 10)],
)
@pytest.mark.parametrize("gain", [1.0, 1.15])
def test_a_big_load_is_covered_without_swinging(meter, delay, ramp, gain) -> None:
    grid, commands, _controller = simulate(
        lambda _second: 2000,
        seconds=600,
        meter=meter,
        delay=delay,
        ramp=ramp,
        gain=gain,
    )

    # The house runs on the battery within three minutes, also when battery and
    # meter are very slow, and it stays that way.
    assert max(abs(value) for value in grid[200:]) <= 60
    assert len(commands) <= 12
    # A slow battery may overshoot a little, but it never starts to swing.
    assert min(grid) > -600


def test_a_quiet_house_sends_no_commands() -> None:
    _grid, commands, _controller = simulate(
        lambda second: 30 if second % 7 else -25,
        seconds=600,
        meter=1,
        delay=1,
        ramp=2,
    )
    assert commands == []


def test_a_change_of_direction_rests_first() -> None:
    _grid, commands, _controller = simulate(
        lambda second: 1000 if second < 120 else -1000,
        seconds=300,
        meter=1,
        delay=1,
        ramp=2,
    )
    signs = [(second, (value > 0) - (value < 0)) for second, value in commands]
    stopped = next(second for second, sign in signs if second >= 120 and sign == 0)
    charging = next(second for second, sign in signs if sign > 0)
    assert charging - stopped >= REVERSE_SECONDS


def test_the_same_reading_is_never_corrected_twice() -> None:
    controller = FollowController()
    assert controller.step(0, 1000, 0, WIDE) == pytest.approx(-800)
    assert controller.step(2, 1000, 0, WIDE) is None


def test_limits_are_respected_and_a_lower_limit_works_at_once() -> None:
    controller = FollowController()
    assert controller.step(0, 9000, 0, FollowLimits(800, 800)) == -800
    # The reserve is reached: stop now, without waiting for a new reading.
    assert controller.step(1, 9000, 0, FollowLimits(800, 0)) == 0


def test_power_is_rounded_to_what_the_battery_accepts() -> None:
    controller = FollowController()
    value = controller.step(0, 1234, 0, FollowLimits(5000, 5000, 100))
    assert value == -1000


def test_a_car_stays_on_the_grid_while_the_house_is_covered() -> None:
    controller = FollowController()
    battery = 0.0
    for second in range(0, 200, 2):
        value = controller.step(
            second, 500 + 7000 + battery, second, WIDE, car_w=7000
        )
        if value is not None:
            battery = value
    assert battery == pytest.approx(-500, abs=60)


def test_solar_goes_to_the_car_before_the_battery() -> None:
    controller = FollowController()
    # 3 kW sun, 0.5 kW house and a car of 7 kW: nothing is left to store.
    assert controller.step(0, 500 + 7000 - 3000, 0, WIDE, car_w=7000) is None


def test_a_battery_that_does_not_answer_does_not_wind_up() -> None:
    controller = FollowController()
    commands = [
        controller.step(second, 600, second, WIDE, battery_w=0.0)
        for second in range(0, 1200, 2)
    ]
    # The house asks for 600 W. The command may not creep up to the maximum
    # because the battery is empty and stays silent.
    assert min(value for value in commands if value is not None) > -2500
    assert abs(controller.setpoint_w) <= 700


def _hob(second: int) -> float:
    """A house of 250 W with an induction hob that switches all the time."""
    return 250 + (1800 if second % 25 < 12 else 0)


def _reversals(commands) -> int:
    signs = [(value > 0) - (value < 0) for _second, value in commands if value]
    return sum(first != second for first, second in zip(signs, signs[1:]))


@pytest.mark.parametrize(("meter", "delay", "ramp"), [(1, 1, 2), (1, 5, 3), (10, 3, 3)])
def test_a_restless_house_gets_its_steady_part(meter, delay, ramp) -> None:
    grid, commands, _controller = simulate(
        _hob, seconds=3600, meter=meter, delay=delay, ramp=ramp
    )
    # Following every pulse would take more than 300 commands in this hour.
    assert len(commands) <= 240
    # The battery supplies what is always on. The pulses stay on the grid,
    # because it would be too late for them and send its energy there.
    settled = grid[1200:]
    assert -sum(value for value in settled if value < 0) / len(settled) < 60
    assert sum(value for value in settled if value > 0) / len(settled) < 1000


def test_a_house_with_leftovers_that_come_and_go_stores_the_steady_part() -> None:
    grid, _commands, _controller = simulate(
        lambda second: -400 - (1800 if second % 25 < 12 else 0),
        seconds=3600,
        meter=1,
        delay=3,
        ramp=3,
    )
    # Charging on the average would buy from the grid in every pause.
    settled = grid[1200:]
    assert sum(value for value in settled if value > 0) / len(settled) < 60


def test_a_house_that_calms_down_is_followed_directly_again() -> None:
    grid, _commands, _controller = simulate(
        lambda second: _hob(second) if second < 1200 else 900 if second < 2100 else 1700,
        seconds=2400,
        meter=1,
        delay=1,
        ramp=2,
    )
    # Following only the steady part would still be far off at this moment.
    assert max(abs(value) for value in grid[2115:]) <= 60


def test_a_battery_does_not_flap_around_zero() -> None:
    _grid, commands, _controller = simulate(
        lambda second: 120 if (second // 45) % 2 else -120,
        seconds=3600,
        meter=1,
        delay=1,
        ramp=2,
    )
    assert _reversals(commands) == 0


def test_passing_clouds_change_the_direction_less_and_less() -> None:
    _grid, commands, _controller = simulate(
        lambda second: 700 if (second // 90) % 2 else -1500,
        seconds=3600,
        meter=1,
        delay=1,
        ramp=2,
    )
    # Every cloud would mean almost 40 changes in this hour.
    assert _reversals(commands) <= 12


def test_a_battery_sensor_with_the_wrong_sign_does_not_steer() -> None:
    def total(sensor: float | None) -> float:
        grid, _commands, _controller = simulate(
            lambda second: 1000 + (second % 300) * 5,
            seconds=1800,
            meter=1,
            delay=1,
            ramp=2,
            sensor=sensor,
        )
        return sum(abs(value) for value in grid)

    assert total(-1.0) == pytest.approx(total(None), rel=0.05)


def test_a_chance_answer_does_not_make_the_battery_look_faster() -> None:
    controller = FollowController(verified=True)
    controller._answer_seconds = 12.0
    controller.step(0, 1000, 0, WIDE)
    # The load drops along with the battery within two seconds.
    controller.step(2, -900, 2, WIDE)
    assert controller._answer_seconds == 12.0
