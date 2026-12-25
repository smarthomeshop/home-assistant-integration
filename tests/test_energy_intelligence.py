"""Tests for local Smart Energy safety, tariff and learning helpers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from custom_components.smarthomeshop.energy_intelligence import (
    battery_segments,
    capacity_tariff_limit,
    complete_load_profile,
    guard_battery_power,
    learn_battery,
    learned_load_profile,
    load_series_from_profile,
    trim_samples,
)


def _sample(moment: datetime, **values):
    return {"ts": moment.isoformat(), **values}


def test_grid_guard_limits_charge_without_reversing_direction():
    result = guard_battery_power(
        3000,
        grid_power_w=4200,
        current_battery_power_w=1000,
        import_limit_w=5000,
        safety_margin_w=250,
    )
    assert result["status"] == "limited"
    assert result["allowed_power_w"] == 1550
    assert result["projected_grid_power_w"] == 4750


def test_grid_guard_limits_export_and_never_turns_discharge_into_charge():
    result = guard_battery_power(
        -4000,
        grid_power_w=-1000,
        current_battery_power_w=-1000,
        export_limit_w=2500,
        safety_margin_w=200,
    )
    assert result["status"] == "limited"
    assert result["allowed_power_w"] == -2300
    assert result["allowed_power_w"] <= 0


def test_grid_guard_does_not_call_more_power_a_limit():
    # The house takes more than you want, so more from the battery is welcome.
    selling = guard_battery_power(
        -2500, grid_power_w=6500, import_limit_w=4000, safety_margin_w=250
    )
    assert (selling["status"], selling["allowed_power_w"]) == ("safe", -2750)
    # And with this much sun it may take more than was asked.
    charging = guard_battery_power(
        2500, grid_power_w=-6500, export_limit_w=4000, safety_margin_w=250
    )
    assert (charging["status"], charging["allowed_power_w"]) == ("safe", 2750)


def test_stale_grid_only_blocks_actions_with_a_relevant_live_limit():
    blocked = guard_battery_power(
        2000, grid_power_w=None, import_limit_w=5000, data_fresh=False
    )
    unbounded = guard_battery_power(2000, grid_power_w=None, data_fresh=False)
    assert blocked["status"] == "blocked"
    assert blocked["allowed_power_w"] == 0
    assert unbounded["status"] == "unavailable"
    assert unbounded["allowed_power_w"] == 2000


def test_capacity_tariff_uses_distinct_daily_peaks_and_target_tier():
    now = datetime(2026, 11, 20, 12, tzinfo=timezone.utc)
    samples = []
    for day, powers in ((1, [2100, 3200]), (2, [1900, 4100]), (20, [1000, 2500])):
        for hour, power in enumerate(powers, start=8):
            for quarter in range(4):
                samples.append(_sample(
                    datetime(2026, 11, day, hour, quarter * 15, tzinfo=timezone.utc),
                    grid_w=power,
                ))
    result = capacity_tariff_limit(
        samples,
        {
            "capacity_tariff_enabled": True,
            "capacity_tariff_top_n": 3,
            "capacity_tariff_steps": [2, 5, 10],
            "capacity_tariff_target_kw": 5,
        },
        now=now,
    )
    assert result["status"] == "ready"
    assert result["tier_kw"] == 5
    assert result["top_kw"] == [4.1, 3.2, 2.5]
    assert result["limit_w"] == 7700


def test_capacity_tariff_never_targets_a_tier_already_exceeded():
    now = datetime(2026, 11, 20, 12, tzinfo=timezone.utc)
    samples = []
    for day, power in ((1, 11000), (2, 10000), (3, 9000)):
        for quarter in range(4):
            samples.append(
                _sample(
                    datetime(
                        2026, 11, day, 8, quarter * 15, tzinfo=timezone.utc
                    ),
                    grid_w=power,
                )
            )
    result = capacity_tariff_limit(
        samples,
        {
            "capacity_tariff_enabled": True,
            "capacity_tariff_top_n": 3,
            "capacity_tariff_steps": [2, 5, 10, 15],
            "capacity_tariff_target_kw": 5,
        },
        now=now,
    )
    assert result["current_average_kw"] == 10
    assert result["tier_kw"] == 10
    assert result["limit_w"] == 9000


def test_battery_learning_requires_repeated_complete_runs_and_stays_bounded():
    start = datetime(2026, 10, 1, tzinfo=timezone.utc)
    samples = []
    moment = start
    for run in range(3):
        base = 20 + run
        for step in range(4):
            samples.append(_sample(moment, soc=base + step * 3, battery_w=1000, grid_w=1200, solar_w=200))
            moment += timedelta(minutes=15)
        samples.append(_sample(moment, soc=base + 9, battery_w=0, grid_w=200, solar_w=0))
        moment += timedelta(minutes=15)
        for step in range(4):
            samples.append(_sample(moment, soc=base + 9 - step * 3, battery_w=-800, grid_w=-400, solar_w=400))
            moment += timedelta(minutes=15)
        samples.append(_sample(moment, soc=base, battery_w=0, grid_w=200, solar_w=0))
        moment += timedelta(minutes=15)

    assert len(battery_segments(samples)) == 6
    model = learn_battery(
        samples,
        {"capacity_kwh": 10, "charge_power": 3000, "max_discharge_power": 3000},
    )
    assert model["use"]["roundtrip_efficiency"] == 0.8
    assert 7 < model["use"]["capacity_kwh"] < 8
    # Nobody asked for full power here, so this says nothing about the limits.
    assert not {"charge_power_w", "discharge_power_w"} & set(model["use"])

    asked = [
        {**item, "asked_w": 3000 if item["battery_w"] > 0 else -3000}
        for item in samples
    ]
    model = learn_battery(
        asked,
        {"capacity_kwh": 10, "charge_power": 3000, "max_discharge_power": 3000},
    )
    # Learned observed power can only reduce, never raise, configured limits.
    assert model["use"]["charge_power_w"] == 1000
    assert model["learned"]["discharge_power_w"] == 800
    # A low observed value is reported but not treated as a proven hardware
    # maximum until it is representative enough compared with configuration.
    assert "discharge_power_w" not in model["use"]


def test_only_a_battery_at_full_power_shows_its_limits():
    start = datetime(2026, 10, 1, tzinfo=timezone.utc)
    config = {"charge_power": 2500, "max_discharge_power": 2500}

    def limits(asked_w, battery_w):
        samples = [
            {
                **_sample(start + timedelta(minutes=15 * step), battery_w=battery_w),
                "asked_w": asked_w,
            }
            for step in range(20)
        ]
        return learn_battery(samples, config)["use"]

    # Following a house of 900 W, or charging the last bit, needs no more.
    assert limits(None, -900) == {}
    assert limits(1000, 950) == {}
    # Told to give everything, and this is what came.
    assert limits(2500, 2100) == {"charge_power_w": 2100}
    assert limits(-2500, -2000) == {"discharge_power_w": 2000}
    # The last command was the other way around.
    assert limits(2500, -900) == {}


def test_a_battery_that_was_cold_gets_another_chance():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    config = {"charge_power": 2500, "max_discharge_power": 2500}
    cold = [
        {
            **_sample(start + timedelta(minutes=15 * step), battery_w=1000),
            "asked_w": 2500,
        }
        for step in range(20)
    ]

    def limits(days):
        later = _sample(start + timedelta(days=days), battery_w=0)
        return learn_battery([*cold, later], config)["use"]

    assert limits(5) == {"charge_power_w": 1000}
    # From then on it was only asked for 1000 W, so nothing else can show it.
    assert limits(8) == {}


def test_what_unmeasured_panels_supply_is_no_house_without_use():
    start = datetime(2026, 10, 1, tzinfo=timezone.utc)
    samples = [
        _sample(
            start + timedelta(hours=hour),
            grid_w=-1100 if 10 <= hour % 24 < 15 else 400,
            battery_w=0,
        )
        for hour in range(24 * 4)
    ]
    profile = learn_battery(samples, {}, local_timezone=timezone.utc)["use"][
        "load_profile"
    ]
    assert {profile[f"{day}:{hour}"] for day in range(7) for hour in range(24)} == {0.4}


def test_load_profile_and_forecast_mapping_need_three_matching_days():
    samples = []
    for week in range(3):
        moment = datetime(2026, 10, 5, 18, tzinfo=timezone.utc) + timedelta(days=7 * week)
        samples.append(_sample(moment, grid_w=1200, solar_w=500, battery_w=200))
    amsterdam = ZoneInfo("Europe/Amsterdam")
    profile = learned_load_profile(samples, local_timezone=amsterdam)
    assert profile == {"0:20": 1.5}
    series = load_series_from_profile(
        profile,
        [datetime(2026, 10, 26, 19, tzinfo=timezone.utc).isoformat()],
        local_timezone=amsterdam,
    )
    assert series == [1.5]


def test_load_profile_excludes_ev_charging_from_normal_house_load():
    samples = []
    for week in range(3):
        moment = datetime(2026, 10, 5, 18, tzinfo=timezone.utc) + timedelta(
            days=7 * week
        )
        samples.append(
            _sample(
                moment,
                grid_w=4700,
                solar_w=500,
                battery_w=200,
                ev_w=3500,
            )
        )

    profile = learned_load_profile(samples, local_timezone=timezone.utc)

    assert profile == {"0:18": 1.5}


def test_trim_samples_discards_old_rows_and_keeps_a_bounded_order():
    now = datetime(2026, 11, 8, tzinfo=timezone.utc)
    rows = [
        _sample(now - timedelta(days=30), grid_w=1),
        _sample(now - timedelta(minutes=5), grid_w=2),
    ]
    result = trim_samples(rows, _sample(now, grid_w=3), now=now, maximum=2)
    assert [row["grid_w"] for row in result] == [2, 3]


def _day(start: datetime, load_w) -> list[dict]:
    return [
        _sample(start + timedelta(hours=hour), grid_w=load_w(hour), battery_w=0)
        for hour in range(24)
    ]


def test_one_measured_day_already_gives_a_load_for_the_whole_week():
    monday = datetime(2026, 10, 5, tzinfo=timezone.utc)
    evening = _day(monday, lambda hour: 1000 if hour == 19 else 200)

    assert complete_load_profile(evening[:20], local_timezone=timezone.utc) == {}
    profile = complete_load_profile(evening, local_timezone=timezone.utc)

    assert len(profile) == 7 * 24
    # The pattern of the day is recognised, also on days without measurements,
    # but one day is not believed completely.
    assert profile["0:19"] > profile["3:19"] > profile["3:4"] >= 0.2
    assert profile["0:19"] < 1.0


def test_a_battery_without_measurement_teaches_nothing_about_the_house():
    monday = datetime(2026, 10, 5, tzinfo=timezone.utc)
    # The battery supplies the house, so the meter shows next to nothing.
    hidden = [{**row, "battery_w": None} for row in _day(monday, lambda _hour: 10)]
    assert complete_load_profile(hidden, local_timezone=timezone.utc) == {}
    measured = _day(monday + timedelta(days=1), lambda _hour: 400)
    profile = complete_load_profile(hidden + measured, local_timezone=timezone.utc)
    assert profile["0:12"] == 0.4


def test_enough_days_replace_the_general_pattern():
    monday = datetime(2026, 10, 5, tzinfo=timezone.utc)
    samples = []
    for week in range(3):
        samples += _day(monday + timedelta(days=7 * week), lambda hour: 100 * hour)

    profile = complete_load_profile(samples, local_timezone=timezone.utc)

    assert profile["0:12"] == 1.2
    assert profile["0:23"] == 2.3


def test_history_replaces_own_samples_of_the_same_hour():
    monday = datetime(2026, 10, 5, tzinfo=timezone.utc)
    history = _day(monday, lambda _hour: 400)
    # Taken before the solar sensor was chosen: the sun hides most of the use.
    samples = [
        _sample(monday + timedelta(minutes=15 * step), grid_w=100, battery_w=0)
        for step in range(96)
    ]
    later = _day(monday + timedelta(days=1), lambda _hour: 800)

    def noon(own):
        return learn_battery(
            own, {}, local_timezone=timezone.utc, history=history
        )["use"]["load_profile"]["0:12"]

    assert noon([]) == noon(samples) == 0.4
    # What Home Assistant has not recorded yet still counts.
    assert noon([*samples, *later]) > 0.4


def test_history_teaches_the_house_but_not_the_battery():
    monday = datetime(2026, 10, 5, tzinfo=timezone.utc)
    history = [
        {**row, "battery_w": 3000, "grid_w": row["grid_w"] + 3000}
        for row in _day(monday, lambda _hour: 400)
    ]
    model = learn_battery(
        [], {"charge_power": 3000}, local_timezone=timezone.utc, history=history
    )

    assert model["use"]["load_profile"]["0:12"] == 0.4
    assert "charge_power_w" not in model["learned"]


def test_an_hour_without_a_profile_is_never_planned_as_an_empty_house():
    series = load_series_from_profile(
        {"0:8": 0.6, "1:8": 0.4, "0:9": 0.2},
        [
            datetime(2026, 10, 5, 8, tzinfo=timezone.utc).isoformat(),
            datetime(2026, 10, 7, 8, tzinfo=timezone.utc).isoformat(),
        ],
        local_timezone=timezone.utc,
    )
    assert series == [0.6, 0.5]
