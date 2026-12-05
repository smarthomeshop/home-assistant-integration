"""Tests for what a room learns from being aired."""

import math

import pytest

from custom_components.smarthomeshop import air_learning as learning


def _after(start: float, outdoor: float, minutes: float, time_constant: float) -> float:
    return outdoor + (start - outdoor) * math.exp(-minutes / time_constant)


def test_a_new_room_starts_from_the_floor_plan_estimate():
    model = learning.default_model()
    assert model["exchange_factor"] == 1.0
    assert model["thermal_factor"] == learning.DEFAULT_THERMAL_FACTOR
    assert not learning.is_learned(model)


def test_stored_models_are_repaired_on_load():
    model = learning.normalise_model(
        {
            "exchange_factor": 99,
            "thermal_factor": "warm",
            "co2_rise_per_hour": float("nan"),
            "humidity_rise_per_hour": -9,
            "exchange_samples": -4,
            "thermal_samples": True,
        }
    )
    assert model["exchange_factor"] == 5.0
    assert model["thermal_factor"] == learning.DEFAULT_THERMAL_FACTOR
    assert model["co2_rise_per_hour"] is None
    assert model["humidity_rise_per_hour"] == -2.0
    assert model["exchange_samples"] == 0
    assert model["thermal_samples"] == 0
    assert learning.normalise_model("broken") == learning.default_model()


def test_co2_shows_how_fast_the_room_really_exchanges_air():
    # The plan said 4 minutes; the room needed 6.
    model, seen = learning.learn_from_airing(
        learning.default_model(),
        minutes=8,
        modelled_time_constant=4,
        start={"co2": 1400, "absolute_humidity": 10, "temperature": 21},
        end={
            "co2": _after(1400, 420, 8, 6),
            "absolute_humidity": _after(10, 5, 8, 9),
            "temperature": _after(21, 3, 8, 60),
        },
        outdoor={"absolute_humidity": 5, "temperature": 3},
    )
    assert seen["tracer"] == "co2"
    assert seen["time_constant"] == pytest.approx(6, abs=0.05)
    assert model["exchange_factor"] == pytest.approx(1.5, abs=0.01)
    assert model["exchange_samples"] == 1
    # The thermometer dropped ten times slower than the air was replaced.
    assert seen["thermal_time_constant"] == pytest.approx(60, abs=0.2)
    assert model["thermal_factor"] == pytest.approx(10, abs=0.05)
    assert model["thermal_samples"] == 1


def test_humidity_is_used_when_there_is_no_co2():
    model, seen = learning.learn_from_airing(
        learning.default_model(),
        minutes=10,
        modelled_time_constant=5,
        start={"co2": None, "absolute_humidity": 11, "temperature": 20},
        end={"co2": None, "absolute_humidity": _after(11, 5, 10, 10), "temperature": 19.5},
        outdoor={"absolute_humidity": 5, "temperature": 18},
    )
    assert seen["tracer"] == "humidity"
    assert model["exchange_factor"] == pytest.approx(2.0, abs=0.01)
    # Outside was nearly as warm as inside: nothing to learn about cooling.
    assert model["thermal_samples"] == 0


def test_moisture_is_compared_at_the_room_temperature():
    # Warm outdoor air of 8 g/m3 holds 8.4 g/m3 once it has cooled to the
    # room's 20 degrees: the room's moisture drops towards that.
    outdoor_in_room = 8 * (273.15 + 35) / (273.15 + 20)
    model, seen = learning.learn_from_airing(
        learning.default_model(),
        minutes=10,
        modelled_time_constant=10,
        start={"co2": None, "absolute_humidity": 12, "temperature": 20},
        end={"co2": None, "absolute_humidity": _after(12, outdoor_in_room, 10, 10), "temperature": 20},
        outdoor={"absolute_humidity": 8, "temperature": 35},
    )
    assert seen["tracer"] == "humidity"
    assert seen["time_constant"] == pytest.approx(10, abs=0.1)
    assert model["exchange_factor"] == pytest.approx(1.0, abs=0.01)


def test_later_airings_shift_the_factor_step_by_step():
    model = learning.default_model()
    for _ in range(6):
        model, _seen = learning.learn_from_airing(
            model,
            minutes=6,
            modelled_time_constant=4,
            start={"co2": 1500},
            end={"co2": _after(1500, 420, 6, 8)},
            outdoor={},
        )
    assert model["exchange_samples"] == 6
    assert model["exchange_factor"] == pytest.approx(2.0, abs=0.01)
    assert learning.is_learned(model)

    # One odd airing moves the factor a quarter of the way, not all the way.
    model, _seen = learning.learn_from_airing(
        model,
        minutes=6,
        modelled_time_constant=4,
        start={"co2": 1500},
        end={"co2": _after(1500, 420, 6, 4)},
        outdoor={},
    )
    assert model["exchange_factor"] == pytest.approx(1.75, abs=0.01)


def test_airings_that_say_too_little_are_ignored():
    start = {"co2": 1400, "absolute_humidity": 10, "temperature": 21}
    outdoor = {"absolute_humidity": 5, "temperature": 3}
    for minutes, end in (
        (1, {"co2": 1200}),  # too short
        (90, {"co2": 500}),  # left open for the afternoon
        (8, {"co2": 1398}),  # nothing happened
        (8, {"co2": None}),  # no measurement
    ):
        model, seen = learning.learn_from_airing(
            learning.default_model(),
            minutes=minutes,
            modelled_time_constant=4,
            start=start,
            end={"absolute_humidity": None, "temperature": None, **end},
            outdoor=outdoor,
        )
        assert model == learning.default_model()
        assert "time_constant" not in seen

    # CO2 already near outdoor level: its drop is noise.
    model, _seen = learning.learn_from_airing(
        learning.default_model(),
        minutes=8,
        modelled_time_constant=4,
        start={"co2": 520},
        end={"co2": 470},
        outdoor={},
    )
    assert model["exchange_samples"] == 0


def test_an_extreme_measurement_is_kept_within_bounds():
    model, _seen = learning.learn_from_airing(
        learning.default_model(),
        minutes=30,
        modelled_time_constant=1,
        start={"co2": 2000},
        end={"co2": 1900},
        outdoor={},
    )
    assert model["exchange_factor"] == 5.0


def test_build_up_is_learned_between_airings():
    model = learning.learn_build_up(
        learning.default_model(),
        hours=1,
        occupied_share=1.0,
        co2_start=600,
        co2_end=900,
        humidity_start=8.0,
        humidity_end=8.4,
    )
    assert model["co2_rise_per_hour"] == 300
    assert model["humidity_rise_per_hour"] == pytest.approx(0.4)

    model = learning.learn_build_up(
        model,
        hours=2,
        occupied_share=0.9,
        co2_start=700,
        co2_end=1100,
        humidity_start=8.4,
        humidity_end=8.4,
    )
    assert model["co2_rise_per_hour"] == pytest.approx(250)
    assert model["humidity_rise_per_hour"] == pytest.approx(0.2)


def test_co2_build_up_only_counts_while_the_room_is_in_use():
    model = learning.learn_build_up(
        learning.default_model(),
        hours=1,
        occupied_share=0.3,
        co2_start=900,
        co2_end=700,
        humidity_start=8.0,
        humidity_end=8.1,
    )
    assert model["co2_rise_per_hour"] is None
    assert model["humidity_rise_samples"] == 1


def test_short_stretches_teach_nothing():
    model = learning.learn_build_up(
        learning.default_model(),
        hours=0.2,
        occupied_share=1.0,
        co2_start=600,
        co2_end=900,
    )
    assert model == learning.default_model()
