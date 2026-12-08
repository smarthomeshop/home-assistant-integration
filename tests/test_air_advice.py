"""Tests for the air advice of one room."""

from dataclasses import replace
import math
import random

import pytest

from custom_components.smarthomeshop import air_advice as advice_module
from custom_components.smarthomeshop.air_advice import (
    CO2_WOBBLE_PPM,
    GROWING_MINUTES,
    NEARLY_ALL_REPLACED,
    RECENT_MINUTES,
    RECENT_STEP_MINUTES,
    RECENT_END_SHARE,
    RECENT_STEPS,
    AirSettings,
    Conditions,
    RoomModel,
    airing_progress,
    evaluate,
    minutes_until_needed,
    need_score,
    routine_close,
)
from custom_components.smarthomeshop.air_physics import (
    absolute_humidity,
    co2_after_presence,
    humidity_after_full_exchange,
    measured_time_constant,
)

# A bedroom of 41.6 m3 with one window of 1.0 by 1.2 metres.
BEDROOM = RoomModel(volume_m3=41.6, opening_area_m2=1.2, opening_height_m=1.2)


def test_need_runs_from_comfortable_through_action_to_urgent():
    assert need_score(700, 800, 1200, 1600) == 0
    assert need_score(800, 800, 1200, 1600) == 0
    assert need_score(1000, 800, 1200, 1600) == 30
    assert need_score(1200, 800, 1200, 1600) == 60
    assert need_score(1400, 800, 1200, 1600) == 80
    assert need_score(2500, 800, 1200, 1600) == 100


def test_fresh_room_needs_nothing():
    advice = evaluate(
        Conditions(
            temperature=20.5, humidity=48, co2=620,
            outdoor_temperature=8, outdoor_humidity=75,
        ),
        BEDROOM,
    )
    assert advice.state == "ok"
    assert advice.recommended is False
    assert advice.need == 0
    # A routine airing still has a sensible length.
    assert 3 <= advice.minutes <= 12


def test_stale_air_asks_for_an_airing():
    advice = evaluate(
        Conditions(
            temperature=20, humidity=50, co2=1450,
            outdoor_temperature=5, outdoor_humidity=85,
        ),
        BEDROOM,
    )
    assert advice.state == "air"
    assert advice.recommended is True
    assert advice.reason == "co2"
    assert advice.need == need_score(1450, 800, 1200, 1600)
    assert advice.effect == "dries"
    assert 4 <= advice.minutes <= 8


def test_humid_room_dries_with_cold_outdoor_air():
    advice = evaluate(
        Conditions(
            temperature=21, humidity=72,
            outdoor_temperature=4, outdoor_humidity=90,
        ),
        BEDROOM,
    )
    assert advice.state == "air"
    assert advice.reason in ("humidity", "mould")
    assert advice.effect == "dries"
    assert advice.absolute_humidity == pytest.approx(13.2, abs=0.2)
    assert advice.outdoor_absolute_humidity == pytest.approx(5.7, abs=0.2)
    # After the advised airing and warming up again: drier, but not as dry as
    # a room whose air was replaced completely.
    full = humidity_after_full_exchange(21, advice.outdoor_absolute_humidity)
    assert full < advice.humidity_after < 60
    assert advice.targets["absolute_humidity"] < advice.absolute_humidity
    assert advice.blocked == []


def test_airing_does_not_help_when_it_is_more_humid_outside():
    advice = evaluate(
        Conditions(
            temperature=21, humidity=72,
            outdoor_temperature=24, outdoor_humidity=85,
        ),
        BEDROOM,
    )
    assert advice.effect == "moistens"
    assert advice.state == "wait"
    assert advice.recommended is False
    assert advice.reason == "humidity"
    assert "humidity" in advice.blocked
    # The need itself is still there, it is only not solved by a window.
    assert advice.need >= 60


def test_hot_air_that_holds_less_water_per_cubic_metre_does_not_dry_a_cool_room():
    advice = evaluate(
        Conditions(
            temperature=20, humidity=80,
            outdoor_temperature=40, outdoor_humidity=26,
        ),
        BEDROOM,
    )
    # Outside a cubic metre holds less water (13.25 against 13.8 g/m3) ...
    assert advice.outdoor_absolute_humidity == pytest.approx(13.25, abs=0.05)
    assert advice.absolute_humidity == pytest.approx(13.8, abs=0.1)
    # ... but cooled down to the room it is about 82 percent: no drying.
    assert advice.outdoor_absolute_in_room == pytest.approx(14.1, abs=0.1)
    assert advice.effect == "neutral"
    assert "humidity" in advice.blocked
    assert advice.recommended is False
    # What is shown is the outdoor air as it is.
    assert advice.as_dict()["outdoor_absolute_humidity"] == pytest.approx(
        advice.outdoor_absolute_humidity, abs=0.06
    )
    assert "outdoor_absolute_in_room" not in advice.as_dict()


def test_nearly_equal_humidity_counts_as_no_help_either():
    advice = evaluate(
        Conditions(
            temperature=21, humidity=70,
            outdoor_temperature=21, outdoor_humidity=69,
        ),
        BEDROOM,
    )
    assert advice.effect == "neutral"
    assert advice.state == "wait"
    assert advice_module.airing_effect(10.0, 9.4) == "dries"
    assert advice_module.airing_effect(10.0, 10.6) == "moistens"


def test_stale_air_still_gets_a_short_airing_when_it_is_humid_outside():
    advice = evaluate(
        Conditions(
            temperature=21, humidity=72, co2=1500,
            outdoor_temperature=24, outdoor_humidity=85,
        ),
        BEDROOM,
    )
    assert advice.state == "air_briefly"
    assert advice.recommended is True
    assert advice.reason == "co2"
    assert "humidity" in advice.blocked


def test_mould_risk_follows_the_cold_wall_not_the_room():
    conditions = Conditions(
        temperature=20, humidity=58,
        outdoor_temperature=-2, outdoor_humidity=80,
    )
    advice = evaluate(conditions, BEDROOM)
    # 58 percent is fine for the room, but not against a wall of 13 degrees.
    assert advice.scores["humidity"] == 0
    assert advice.surface_temperature == pytest.approx(13.4, abs=0.1)
    assert advice.surface_humidity >= 80
    assert advice.mould_level == "high"
    assert advice.state == "air"
    assert advice.reason == "mould"

    insulated = evaluate(conditions, BEDROOM, AirSettings(temperature_factor=0.9))
    assert insulated.mould_level == "low"
    assert insulated.state == "ok"


def test_walls_are_judged_by_the_average_weather():
    advice = evaluate(
        Conditions(
            temperature=20, humidity=58,
            outdoor_temperature=-2, outdoor_mean_temperature=9,
            outdoor_humidity=80,
        ),
        BEDROOM,
    )
    assert advice.surface_temperature == pytest.approx(16.7, abs=0.1)
    assert advice.mould_level == "raised"


def test_airing_is_short_in_frost_and_longer_in_mild_weather():
    def minutes(outdoor: float) -> int:
        return evaluate(
            Conditions(
                temperature=20, humidity=50, co2=1500,
                outdoor_temperature=outdoor, outdoor_humidity=70, wind_speed=1,
            ),
            BEDROOM,
        ).minutes

    frost, cool, mild = minutes(-5), minutes(8), minutes(17)
    assert frost < cool < mild
    assert frost <= 6
    assert mild >= 12


def test_heating_season_limits_how_far_the_room_cools():
    conditions = Conditions(
        temperature=21, humidity=75, co2=1700,
        outdoor_temperature=3, outdoor_humidity=80,
    )
    free = evaluate(conditions, BEDROOM)
    heating = evaluate(
        Conditions(**{**conditions.__dict__, "heating": True}), BEDROOM
    )
    assert free.limited_by is None
    assert heating.limited_by == "temperature"
    assert 3 <= heating.minutes < free.minutes

    # A room that holds its warmth better may stay open for the full time.
    solid = evaluate(
        Conditions(**{**conditions.__dict__, "heating": True}),
        RoomModel(41.6, 1.2, 1.2, thermal_factor=30),
    )
    assert solid.limited_by is None
    assert solid.minutes == free.minutes

    # In hard frost the limit wins over the usual minimum and is never rounded past.
    frost = evaluate(
        Conditions(
            temperature=21, humidity=75, co2=1700, heating=True,
            outdoor_temperature=-12, outdoor_humidity=80,
        ),
        BEDROOM,
    )
    assert frost.limited_by == "temperature"
    assert 1 <= frost.minutes < 3


def test_the_warmth_limit_takes_20_degrees_without_a_room_temperature():
    base = {
        "humidity": None, "co2": 1700, "heating": True,
        "outdoor_temperature": 3, "outdoor_humidity": 80,
    }
    unmeasured = evaluate(Conditions(temperature=None, **base), BEDROOM)
    measured = evaluate(Conditions(temperature=20, **base), BEDROOM)
    assert unmeasured.limited_by == "temperature"
    assert unmeasured.minutes == measured.minutes
    assert unmeasured.limit_minutes == measured.limit_minutes
    assert unmeasured.limit_reason == "temperature"


@pytest.mark.parametrize(
    ("needed", "ceiling", "minutes", "limited_by"),
    [
        # The usual minimum of 3 would go past a ceiling of 2.53.
        (2.44, 2.53, 2, "temperature"),
        # Rounding 4.3 up would go past a ceiling of 4.5.
        (4.3, 4.5, 4, "temperature"),
        # A ceiling of 5.2 leaves room to round 4.3 up.
        (4.3, 5.2, 5, None),
        # Rounded up to exactly the ceiling: that time is the limit.
        (4.3, 5.0, 5, "temperature"),
        # 29.5 minutes rounded up to the maximum of 30 is the maximum.
        (29.5, 100.0, 30, "maximum"),
    ],
)
def test_rounding_never_goes_past_the_heating_limit(
    monkeypatch, needed, ceiling, minutes, limited_by
):
    monkeypatch.setattr(advice_module, "minutes_to_replace", lambda *args: needed)
    monkeypatch.setattr(advice_module, "minutes_until_drop", lambda *args: ceiling)
    advice = evaluate(
        Conditions(
            temperature=20, humidity=50, co2=1700, heating=True,
            outdoor_temperature=0, outdoor_humidity=80,
        ),
        BEDROOM,
    )
    assert advice.minutes == minutes
    assert advice.limited_by == limited_by
    assert advice.minutes <= advice.limit_minutes
    if limited_by:
        # The airing stops at that time, not at twice it.
        start = Conditions(temperature=20, humidity=50, co2=1700, heating=True, outdoor_temperature=0)
        now = replace(start, temperature=19.9, co2=1200)
        progress = airing_progress(
            minutes, minutes, start, now, time_constant=4, targets={"co2": 650},
            limited_by=advice.limited_by,
        )
        assert progress["close_reason"] == "limit"


def test_a_room_that_waits_still_knows_its_limit(monkeypatch):
    monkeypatch.setattr(advice_module, "minutes_until_drop", lambda *args: 6.4)
    advice = evaluate(
        Conditions(
            temperature=21, humidity=72, heating=True,
            outdoor_temperature=24, outdoor_humidity=85,
        ),
        BEDROOM,
    )
    assert advice.state == "wait"
    assert advice.minutes is None
    assert (advice.limit_minutes, advice.limit_reason) == (6, "temperature")


def test_dry_room_is_only_aired_for_the_stale_air():
    advice = evaluate(
        Conditions(
            temperature=21, humidity=30, co2=1250,
            outdoor_temperature=0, outdoor_humidity=80,
        ),
        BEDROOM,
    )
    assert advice.recommended is True
    assert advice.minutes <= 6

    dry_without_co2 = evaluate(
        Conditions(
            temperature=21, humidity=30, presence_minutes=30,
            outdoor_temperature=0, outdoor_humidity=80,
        ),
        BEDROOM,
    )
    assert dry_without_co2.state == "ok"
    assert dry_without_co2.limited_by == "dry_air"
    assert dry_without_co2.minutes == 3


def test_long_airings_are_capped():
    advice = evaluate(
        Conditions(
            temperature=22, humidity=50, co2=1600,
            outdoor_temperature=21.5, outdoor_humidity=50, wind_speed=0.2,
        ),
        BEDROOM,
    )
    assert advice.minutes == 30
    assert advice.limited_by == "maximum"


def test_presence_stands_in_for_co2():
    fresh = evaluate(Conditions(temperature=20, humidity=50, presence_minutes=20))
    used = evaluate(Conditions(temperature=20, humidity=50, presence_minutes=200))
    assert fresh.scores["co2"] == 0
    assert used.scores["co2"] >= 60
    assert used.state == "air"
    assert used.reason == "co2"


def test_free_cooling_in_summer():
    cooler_outside = evaluate(
        Conditions(
            temperature=27, humidity=50, co2=600,
            outdoor_temperature=19, outdoor_humidity=70,
        ),
        BEDROOM,
    )
    assert cooler_outside.state == "air"
    assert cooler_outside.reason == "cooling"
    # Cooling works as long as it is cooler outside: no fixed time.
    assert cooler_outside.minutes is None

    hotter_outside = evaluate(
        Conditions(
            temperature=27, humidity=50, co2=600,
            outdoor_temperature=31, outdoor_humidity=40,
        ),
        BEDROOM,
    )
    assert hotter_outside.state == "keep_closed"
    assert hotter_outside.recommended is False
    assert "cooling" in hotter_outside.blocked

    # Cooling never counts while the heating is on.
    heating = evaluate(
        Conditions(
            temperature=27, humidity=50, co2=600, heating=True,
            outdoor_temperature=5, outdoor_humidity=70,
        ),
        BEDROOM,
    )
    assert "cooling" not in heating.scores


def test_cooling_with_some_co2_has_no_fixed_time_and_no_target():
    # A warm room with somewhat stale air: cooling leads, so the window stays
    # open as long as it is cooler outside. A CO2 target would end the airing
    # early and ask for it again right after.
    advice = evaluate(
        Conditions(
            temperature=27, humidity=50, co2=950,
            outdoor_temperature=19, outdoor_humidity=70,
        ),
        BEDROOM,
    )
    assert advice.state == "air"
    assert advice.minutes is None
    assert advice.targets == {}


def test_stale_air_on_a_hot_day_is_aired_briefly():
    advice = evaluate(
        Conditions(
            temperature=27, humidity=45, co2=1500,
            outdoor_temperature=32, outdoor_humidity=35,
        ),
        BEDROOM,
    )
    assert advice.state == "air_briefly"
    assert advice.reason == "co2"


def test_unknown_outdoor_humidity_is_assumed_carefully():
    cold = evaluate(
        Conditions(temperature=21, humidity=70, outdoor_temperature=2), BEDROOM
    )
    assert cold.outdoor_humidity_assumed is True
    assert cold.effect == "dries"

    # Summer rain could be more humid than the room: no promise that it helps.
    warm = evaluate(
        Conditions(temperature=21, humidity=70, outdoor_temperature=20), BEDROOM
    )
    assert warm.effect != "dries"
    assert warm.state == "wait"

    # Mild rain: air that would dry the room at 80% does not at 100%, and the
    # humidity outside is not known, so drying is not promised.
    rain = evaluate(
        Conditions(temperature=21, humidity=70, outdoor_temperature=15), BEDROOM
    )
    assert rain.outdoor_humidity_assumed is True
    assert rain.effect == "neutral"
    assert rain.state == "wait"


def test_without_outdoor_data_the_room_is_still_judged():
    advice = evaluate(Conditions(temperature=21, humidity=75, co2=1300), BEDROOM)
    assert advice.effect is None
    assert advice.surface_humidity is None
    assert advice.state == "air"
    assert advice.minutes is not None


def test_no_measurements_means_no_advice():
    advice = evaluate(Conditions())
    assert advice.state == "unknown"
    assert advice.recommended is False
    assert advice.as_dict()["minutes"] is None


def test_a_slower_room_is_aired_longer():
    conditions = Conditions(
        temperature=20, humidity=50, co2=1500,
        outdoor_temperature=8, outdoor_humidity=70,
    )
    plain = evaluate(conditions, BEDROOM)
    learned_slow = evaluate(conditions, RoomModel(41.6, 1.2, 1.2, exchange_factor=2.0))
    through_door = evaluate(conditions, RoomModel(41.6, 1.2, 1.2, slowdown=1.5))
    assert learned_slow.minutes > through_door.minutes > plain.minutes
    assert learned_slow.time_constant == pytest.approx(plain.time_constant * 2, abs=0.1)


def test_an_airing_is_enough_once_the_co2_is_gone():
    start = Conditions(temperature=20, humidity=55, co2=1500, outdoor_temperature=6)
    halfway = Conditions(temperature=19.5, humidity=50, co2=1000, outdoor_temperature=6)
    done = Conditions(temperature=19, humidity=45, co2=680, outdoor_temperature=6)

    progress = airing_progress(2, 8, start, halfway, time_constant=4)
    assert progress["state"] == "airing"
    assert progress["remaining_minutes"] == 6
    assert progress["replaced"] == pytest.approx(0.46, abs=0.01)
    assert progress["replaced_from"] == "co2"

    progress = airing_progress(5, 8, start, done, time_constant=4)
    assert progress["state"] == "aired_enough"
    assert progress["replaced"] == pytest.approx(0.76, abs=0.01)
    # Done three minutes before the planned time: none of its minutes are
    # left.
    assert progress["remaining_minutes"] == 0
    # The same without a planned time, as for a window somebody opened
    # unasked.
    assert airing_progress(5, None, start, halfway, time_constant=4)["remaining_minutes"] is None
    unplanned = airing_progress(5, None, start, done, time_constant=4)
    assert (unplanned["state"], unplanned["remaining_minutes"]) == ("aired_enough", 0)
    # A window that is to close before its time has none left either: on a
    # warm day the outdoor air got warmer than the room.
    summer = Conditions(temperature=25, humidity=55, co2=1500, outdoor_temperature=22)
    warmer = Conditions(temperature=25, humidity=55, co2=1300, outdoor_temperature=27)
    going = airing_progress(2, None, summer, replace(warmer, outdoor_temperature=22), time_constant=4)
    assert (going["state"], going["remaining_minutes"]) == ("airing", None)
    hot = airing_progress(2, None, summer, warmer, time_constant=4)
    assert (hot["state"], hot["close_reason"], hot["remaining_minutes"]) == ("close_window", "heat", 0)


def test_an_airing_nothing_can_judge_is_open_ended():
    # A window opened in a room without readings and without advice to air.
    blank = Conditions(outdoor_temperature=6)
    progress = airing_progress(30, None, blank, blank)
    assert progress["state"] == "airing"
    assert progress["open_ended"] is True
    # With a planned time or a reading it is not.
    assert airing_progress(4, 8, blank, blank)["open_ended"] is False
    start = Conditions(temperature=20, humidity=55, co2=1500, outdoor_temperature=6)
    assert airing_progress(2, None, start, start, time_constant=4)["open_ended"] is False
    # Cooling on a summer evening, and the temperature sensor goes quiet:
    # nothing tells any more when the room is cool enough.
    warm = Conditions(temperature=27, humidity=50, outdoor_temperature=18)
    quiet = Conditions(humidity=50, outdoor_temperature=18)
    assert airing_progress(10, None, warm, warm, cooling=True)["open_ended"] is False
    assert airing_progress(10, None, warm, warm, cooling=True)["cool_unknown"] is False
    lost = airing_progress(10, None, warm, quiet, cooling=True)
    assert lost["open_ended"] is True
    # It does not stay open without an end: the advice is done as far as it
    # can tell, and asks to check the window, without calling it cool.
    assert lost["state"] == "aired_enough"
    assert lost["cool_unknown"] is True
    assert lost["unmeasured"] is True
    # With a planned time, that time still decides.
    timed = airing_progress(10, 20, warm, quiet, cooling=True)
    assert timed["state"] == "airing"
    assert timed["cool_unknown"] is False
    assert airing_progress(20, 20, warm, quiet, cooling=True)["state"] == "aired_enough"
    # Stuffy as well when the window opened: the CO2 decides once the
    # temperature is gone, and the card says so.
    stuffy = Conditions(temperature=27, humidity=50, co2=1400, outdoor_temperature=18)
    still = Conditions(humidity=50, co2=1200, outdoor_temperature=18)
    progress = airing_progress(10, None, stuffy, still, cooling=True, time_constant=8)
    assert progress["state"] == "airing"
    assert progress["cool_unknown"] is True
    fresh = Conditions(humidity=50, co2=600, outdoor_temperature=18)
    progress = airing_progress(30, None, stuffy, fresh, cooling=True, time_constant=8)
    assert progress["state"] == "aired_enough"
    assert progress["cool_unknown"] is True
    # While the temperature is reported, the CO2 does not end it.
    warm_fresh = Conditions(temperature=26, humidity=50, co2=600, outdoor_temperature=18)
    assert airing_progress(30, None, stuffy, warm_fresh, cooling=True, time_constant=8)["state"] == "airing"


def test_an_airing_is_enough_when_its_time_is_up():
    start = Conditions(temperature=20, humidity=70, outdoor_temperature=6)
    now = Conditions(temperature=19.5, humidity=60, outdoor_temperature=6)
    assert airing_progress(4, 8, start, now, time_constant=4)["state"] == "airing"
    progress = airing_progress(8, 8, start, now, time_constant=4)
    assert progress["state"] == "aired_enough"
    assert progress["remaining_minutes"] == 0
    assert progress["replaced"] == pytest.approx(0.86, abs=0.01)
    # Without CO2 the share of fresh air is worked out from the time.
    assert progress["replaced_from"] == "time"


def test_the_window_should_close_when_the_room_cools_too_far():
    start = Conditions(temperature=21, humidity=60, outdoor_temperature=0, heating=True)
    cooled = Conditions(temperature=18.8, humidity=45, outdoor_temperature=0, heating=True)
    progress = airing_progress(4, 8, start, cooled, time_constant=4)
    assert progress["state"] == "close_window"
    assert progress["cooled"] == 2.2

    # Or when it has simply been open far too long while heating.
    still_warm = Conditions(temperature=20.5, humidity=45, outdoor_temperature=0, heating=True)
    assert airing_progress(15, 8, start, still_warm)["state"] == "aired_enough"
    assert airing_progress(16, 8, start, still_warm)["state"] == "close_window"

    # Outside the heating season an open window is nobody's problem.
    summer = Conditions(temperature=20.5, humidity=45, outdoor_temperature=15)
    assert airing_progress(120, 8, start, summer)["state"] == "aired_enough"


def test_the_window_should_close_when_heat_comes_in():
    start = Conditions(temperature=25, humidity=50, outdoor_temperature=22)
    now = Conditions(temperature=25.5, humidity=50, outdoor_temperature=29)
    assert airing_progress(90, None, start, now)["state"] == "close_window"


def test_forecast_from_learned_build_up():
    conditions = Conditions(
        temperature=20, humidity=50, co2=900,
        outdoor_temperature=5, outdoor_humidity=80,
    )
    # 300 ppm an hour while somebody is in: an hour to go until 1200.
    assert minutes_until_needed(
        conditions, co2_rise_per_hour=300, occupied=True
    ) == pytest.approx(60)
    # Nobody in: CO2 does not rise, so it gives no forecast.
    assert minutes_until_needed(conditions, co2_rise_per_hour=300) is None
    assert minutes_until_needed(conditions) is None
    # Already over the limit.
    assert minutes_until_needed(
        Conditions(temperature=20, humidity=50, co2=1250), occupied=True
    ) == 0


def test_forecast_of_an_estimated_co2_follows_the_closed_room():
    conditions = Conditions(temperature=20, humidity=None, co2=420)
    # 100 m3: one person and the leaks level off at 800 ppm, never at 1200.
    assert minutes_until_needed(conditions, occupied=True, co2_closed_room=(100, 0.5)) is None
    # 30 m3 levels off near 1687 ppm: 1200 is reached, later than a straight
    # line from the first rise would say.
    minutes = minutes_until_needed(conditions, occupied=True, co2_closed_room=(30, 0.5))
    assert minutes == pytest.approx(114.7, abs=0.5)
    assert co2_after_presence(420, 1, 30, minutes, 0.5) == pytest.approx(1200, abs=0.5)
    assert minutes > (1200 - 420) / (0.019e6 / 30) * 60
    # Nobody in: nothing rises.
    assert minutes_until_needed(conditions, co2_closed_room=(30, 0.5)) is None


def test_forecast_from_moisture_build_up():
    conditions = Conditions(
        temperature=20, humidity=50,
        outdoor_temperature=12, outdoor_humidity=60,
    )
    minutes = minutes_until_needed(conditions, humidity_rise_per_hour=0.5)
    assert minutes is not None and 200 < minutes < 400
    # Too slow to matter within two days.
    assert minutes_until_needed(conditions, humidity_rise_per_hour=0.02) is None
    # More humid outside: airing would not be the answer, so nothing is forecast.
    humid = Conditions(
        temperature=20, humidity=50, outdoor_temperature=24, outdoor_humidity=90
    )
    assert minutes_until_needed(humid, humidity_rise_per_hour=0.5) is None


def test_the_measurements_decide_when_an_airing_is_enough():
    start = Conditions(temperature=20, humidity=55, co2=1500, outdoor_temperature=6)
    stuffy = Conditions(temperature=19.6, humidity=52, co2=1350, outdoor_temperature=6)
    # The planned time is up, but the CO2 sensor shows stale air: keep going.
    progress = airing_progress(8, 8, start, stuffy, time_constant=4, targets={"co2": 650})
    assert progress["state"] == "airing"
    assert progress["extended"] is True
    assert progress["remaining_minutes"] >= 1

    # Fresh air by CO2, but the room asked to dry and is still damp: not enough.
    fresh_but_damp = Conditions(temperature=19.5, humidity=68, co2=660, outdoor_temperature=6)
    targets = {"co2": 650, "absolute_humidity": 8.0}
    progress = airing_progress(6, 8, start, fresh_but_damp, time_constant=4, targets=targets, outdoor_absolute=5.0)
    assert progress["state"] == "airing"
    assert progress["extended"] is False
    dry = Conditions(temperature=19.5, humidity=48, co2=660, outdoor_temperature=6)
    assert airing_progress(6, 8, start, dry, time_constant=4, targets=targets)["state"] == "aired_enough"


def test_a_missing_reading_does_not_pass_for_fresh_air():
    start = Conditions(temperature=20, humidity=55, co2=1500, outdoor_temperature=6)
    halfway = Conditions(temperature=19.6, humidity=52, co2=1100, outdoor_temperature=6)
    measured = airing_progress(4, 8, start, halfway, time_constant=4, targets={"co2": 650})
    assert measured["unmeasured"] is False
    # The CO2 sensor drops out: the airing is not enough before its time.
    lost = Conditions(temperature=19.6, humidity=52, co2=None, outdoor_temperature=6)
    progress = airing_progress(4, 8, start, lost, time_constant=4, targets={"co2": 650})
    assert progress["state"] == "airing"
    assert progress["unmeasured"] is True
    # Its time is up: done by the clock, and still said to be unmeasured.
    progress = airing_progress(8, 8, start, lost, time_constant=4, targets={"co2": 650})
    assert progress["state"] == "aired_enough"
    assert progress["unmeasured"] is True


def test_a_planned_time_cut_short_for_the_warmth_ends_the_airing():
    start = Conditions(temperature=21, humidity=60, co2=1500, outdoor_temperature=0, heating=True)
    now = Conditions(temperature=20.2, humidity=55, co2=1200, outdoor_temperature=0, heating=True)
    progress = airing_progress(
        4, 4, start, now, time_constant=4, targets={"co2": 650}, limited_by="temperature"
    )
    assert progress["state"] == "close_window"
    assert progress["close_reason"] == "limit"
    # Without that limit the same airing simply goes on.
    progress = airing_progress(4, 4, start, now, time_constant=4, targets={"co2": 650})
    assert progress["state"] == "airing"
    assert progress["extended"] is True


def test_the_advice_names_what_the_airing_should_reach():
    advice = evaluate(
        Conditions(temperature=21, humidity=72, co2=1500, outdoor_temperature=4, outdoor_humidity=90),
        BEDROOM,
    )
    assert advice.targets["co2"] == 650
    assert advice.targets["absolute_humidity"] < advice.absolute_humidity
    # Outdoor air that cannot dry the room sets no humidity goal to wait for.
    muggy = evaluate(
        Conditions(temperature=22, humidity=75, co2=1500, outdoor_temperature=21, outdoor_humidity=95),
        BEDROOM,
    )
    assert "absolute_humidity" not in muggy.targets


def test_cooling_without_an_outdoor_temperature_is_not_ruled_out():
    # Nothing says it is warmer outside, so the advice does not claim it.
    advice = evaluate(Conditions(temperature=28, humidity=50, co2=600), BEDROOM)
    assert advice.state == "air"
    assert advice.reason == "cooling"
    assert "cooling" not in advice.blocked
    assert advice.minutes is None
    # A hint for later, not a request: no reminder can say when it is cooler.
    assert advice.recommended is False


def test_a_cooling_airing_ends_on_the_temperature_not_on_co2():
    settings = AirSettings()
    start = Conditions(temperature=27, co2=950, outdoor_temperature=19)
    fresh_but_warm = Conditions(temperature=26, co2=650, outdoor_temperature=19)
    progress = airing_progress(
        12, None, start, fresh_but_warm, settings, 5.0, cooling=True
    )
    assert progress["state"] == "airing"
    cool = Conditions(temperature=23.9, co2=650, outdoor_temperature=19)
    progress = airing_progress(20, None, start, cool, settings, 5.0, cooling=True)
    assert progress["state"] == "aired_enough"
    # Without its thermometer it is never called cool: the advice is done as
    # far as it can tell, and asks to check the window.
    progress = airing_progress(
        20, None, start, Conditions(co2=500, outdoor_temperature=19), settings, 5.0, cooling=True
    )
    assert progress["state"] == "aired_enough"
    assert progress["unmeasured"] is True
    assert progress["cool_unknown"] is True


def test_a_cooling_airing_closes_once_it_is_no_longer_cooler_outside():
    settings = AirSettings()
    start = Conditions(temperature=28, co2=600, outdoor_temperature=20)

    def judge(indoor, outdoor, closing=None):
        return airing_progress(
            30,
            None,
            start,
            Conditions(temperature=indoor, co2=500, outdoor_temperature=outdoor),
            settings,
            5.0,
            cooling=True,
            closing=closing,
            outdoor_seen=True,
        )

    # Still cooler outside, if only a little: the window goes on cooling.
    assert judge(27.0, 26.8)["state"] == "airing"
    # As warm outside as inside: no heat comes in, but the open window cools
    # this room no more.
    equal = judge(27.0, 27.0)
    assert (equal["state"], equal["close_reason"]) == ("close_window", "not_cooler")
    assert equal["cool_unknown"] is False
    # Up to half a degree warmer outside still counts as just as warm: an
    # outdoor reading and a room's do not agree to the tenth of a degree.
    for outdoor in (27.1, 27.5):
        assert judge(27.0, outdoor)["close_reason"] == "not_cooler"
        assert judge(27.0, outdoor, closing="not_cooler")["close_reason"] == "not_cooler"
    # Clearly warmer outside closes it for the heat, as any airing.
    for outdoor in (27.6, 28.5):
        assert judge(27.0, outdoor)["close_reason"] == "heat"
        assert judge(27.0, outdoor, closing="not_cooler")["close_reason"] == "heat"
    # Once said, either holds until the outdoor air is clearly cooler again,
    # and the heat does not turn into the milder reason on the way.
    assert judge(27.0, 27.3, closing="heat")["close_reason"] == "heat"
    for reason in ("not_cooler", "heat"):
        assert judge(27.0, 27.0, closing=reason)["close_reason"] == reason
        assert judge(27.0, 26.8, closing=reason)["close_reason"] == reason
        assert judge(27.0, 26.5, closing=reason)["close_reason"] == reason
        assert judge(27.0, 26.4, closing=reason)["state"] == "airing"
    # Only what it closed for is held.
    assert judge(27.0, 26.8, closing="long")["state"] == "airing"
    # A room that is cool enough is done, not closed for the heat.
    cool = judge(24.0, 24.0)
    assert (cool["state"], cool["close_reason"]) == ("aired_enough", None)
    # An airing for fresh air is not closed by outdoor air that is as warm.
    def fresh(elapsed, outdoor, closing=None):
        return airing_progress(
            elapsed,
            10,
            start,
            Conditions(temperature=27.0, co2=900, outdoor_temperature=outdoor),
            settings,
            5.0,
            targets={"co2": 650},
            closing=closing,
        )

    assert fresh(3, 27.0, closing="heat")["state"] == "airing"
    assert fresh(12, 27.0)["close_reason"] is None
    # Past its planned minutes the heat closes it, and that holds as well.
    # It has no milder reason to give first, so any warmer air outside counts.
    assert fresh(12, 27.2)["close_reason"] == "heat"
    assert fresh(13, 26.8, closing="heat")["close_reason"] == "heat"
    assert fresh(13, 26.4, closing="heat")["close_reason"] is None


def test_a_close_for_the_heat_stands_while_the_outdoor_temperature_is_unknown():
    settings = AirSettings()
    start = Conditions(temperature=28, co2=600, outdoor_temperature=20)

    def judge(indoor, closing, cooling=True, planned=None, elapsed=30):
        return airing_progress(
            elapsed,
            planned,
            start,
            Conditions(temperature=indoor, co2=500),
            settings,
            5.0,
            cooling=cooling,
            closing=closing,
            outdoor_seen=True,
        )

    # Told to close, and then the outdoor temperature goes: nothing says it
    # got cooler outside, so it does not become the weaker "check the window".
    for reason in ("heat", "not_cooler"):
        held = judge(27.0, reason)
        assert (held["state"], held["close_reason"]) == ("close_window", reason)
        assert (held["cool_unknown"], held["outdoor_unknown"]) == (False, False)
        # Also when the room's own temperature is gone as well.
        assert judge(None, reason)["close_reason"] == reason
        # A room that is cool is done as measured.
        cool = judge(23.9, reason)
        assert (cool["state"], cool["close_reason"]) == ("aired_enough", None)
    # Not told to close before: the window is to check, as before.
    lost = judge(27.0, None)
    assert (lost["state"], lost["cool_unknown"]) == ("aired_enough", True)
    # Another reason to close is not kept by this.
    assert judge(27.0, "long")["close_reason"] is None
    # An airing for fresh air that the heat closed keeps that too.
    fresh = judge(27.0, "heat", cooling=False, planned=10, elapsed=12)
    assert (fresh["state"], fresh["close_reason"]) == ("close_window", "heat")
    assert judge(23.0, "heat", cooling=False, planned=10, elapsed=12)["close_reason"] is None


def test_a_cooling_airing_that_loses_the_outdoor_temperature_asks_to_check_the_window():
    settings = AirSettings()
    start = Conditions(temperature=28, co2=600, outdoor_temperature=20)
    blind = Conditions(temperature=27, co2=500)

    def judge(now, begin=start, seen=True, **more):
        return airing_progress(
            30, None, begin, now, settings, 5.0, cooling=True, outdoor_seen=seen, **more
        )

    # The airing counted on the outdoor temperature, and it is gone: nothing
    # tells whether it is still cooler outside, and the room is not cool.
    lost = judge(blind)
    assert lost["state"] == "aired_enough"
    assert lost["cool_unknown"] is True
    assert lost["outdoor_unknown"] is True
    assert lost["unmeasured"] is False
    # It never had one: the airing goes on as it started, and says so.
    never = judge(blind, begin=Conditions(temperature=28, co2=600), seen=False)
    assert never["state"] == "airing"
    assert never["cool_unknown"] is False
    assert never["outdoor_unknown"] is True
    # Back, and cooler: the airing goes on.
    back = judge(Conditions(temperature=27, co2=500, outdoor_temperature=21))
    assert (back["state"], back["cool_unknown"], back["outdoor_unknown"]) == (
        "airing",
        False,
        False,
    )
    # Back, and warmer: closed for the heat, not left to check.
    warm = judge(Conditions(temperature=27, co2=500, outdoor_temperature=28.0))
    assert (warm["state"], warm["close_reason"]) == ("close_window", "heat")
    assert (warm["cool_unknown"], warm["outdoor_unknown"]) == (False, False)
    # A room that is cool is done as measured, whatever the outdoor air.
    cool = judge(Conditions(temperature=23.9, co2=500))
    assert (cool["state"], cool["cool_unknown"], cool["outdoor_unknown"]) == (
        "aired_enough",
        False,
        False,
    )
    # Only an airing to cool down counts on it.
    fresh = airing_progress(
        5, 10, start, Conditions(temperature=27, co2=900), settings, 5.0, targets={"co2": 650}
    )
    assert (fresh["state"], fresh["outdoor_unknown"]) == ("airing", False)


def test_the_next_airing_with_unknown_outdoor_humidity_is_careful():
    # Mild and possibly rainy: drying is not counted on, so no "now" for humidity.
    conditions = Conditions(temperature=21, humidity=75, outdoor_temperature=16)
    assert evaluate(conditions, BEDROOM).state == "wait"
    assert minutes_until_needed(conditions) is None


def test_the_mould_risk_uses_the_humidity_of_the_day():
    peak = Conditions(
        temperature=20, humidity=85, outdoor_temperature=0, outdoor_humidity=90,
        day_absolute_humidity=7.0,
    )
    advice = evaluate(peak, BEDROOM)
    assert advice.surface_humidity > advice.surface_humidity_day
    assert advice.mould_level == "low"
    # The peak itself still asks for air.
    assert advice.scores["humidity"] >= 60


def test_cooling_with_more_humid_air_outside_is_not_called_brief():
    # Cooling has no time, so "only briefly" would have nothing to say.
    advice = evaluate(
        Conditions(
            temperature=27, humidity=45, co2=600,
            outdoor_temperature=19, outdoor_humidity=95,
        ),
        BEDROOM,
    )
    assert advice.reason == "cooling"
    assert advice.minutes is None
    assert advice.state == "air"


def test_an_estimated_co2_target_is_not_a_sensor_that_went_quiet():
    # No CO2 sensor at all: the target was estimated from presence.
    start = Conditions(temperature=20, humidity=55, outdoor_temperature=6)
    now = Conditions(temperature=19.8, humidity=54, co2=900, co2_estimated=True, outdoor_temperature=6)
    progress = airing_progress(4, 8, start, now, time_constant=4, targets={"co2": 650})
    assert progress["unmeasured"] is False
    assert progress["state"] == "airing"
    assert progress["timed"] is False
    progress = airing_progress(8, 8, start, now, time_constant=4, targets={"co2": 650})
    assert progress["state"] == "aired_enough"
    assert progress["unmeasured"] is False
    # Only the clock said it was enough: the end is a guess.
    assert progress["timed"] is True


def test_who_is_in_the_room_counts_in_the_share_and_the_minutes_of_an_airing():
    # One person in 40 m3 behind a window that replaces the air in an hour.
    # Half an hour takes 1500 ppm to 1262, and has replaced 39% of the air.
    start = Conditions(temperature=20, humidity=55, co2=1500, outdoor_temperature=17)
    now = Conditions(temperature=20, humidity=54, co2=co2_after_presence(1500, 1, 40, 30, 1.0), outdoor_temperature=17)
    target = {"co2": 650}
    someone = {"people": 1.0, "present": 1.0, "volume": 40.0}
    assert 1 - math.exp(-30 / 60) == pytest.approx(0.39, abs=0.005)
    used = airing_progress(30, 30, start, now, time_constant=60, targets=target, **someone)
    assert (used["replaced"], used["replaced_from"]) == (0.39, "co2")
    # The CO2 itself went 22% of its way down: the share of an empty room
    # with these readings, and of a room where nobody knows who is in.
    for who in ({}, {"people": None, "present": None, "volume": 40.0}, {"people": 0.0, "present": 0.0, "volume": 40.0}):
        plain = airing_progress(30, 30, start, now, time_constant=60, targets=target, **who)
        assert (plain["replaced"], plain["replaced_from"]) == (0.22, "co2"), who
    # In the room for half of that time, with the readings of half a person.
    half = replace(now, co2=co2_after_presence(1500, 0.5, 40, 30, 1.0))
    shared = airing_progress(30, 30, start, half, time_constant=60, targets=target, people=0.0, present=0.5, volume=40.0)
    assert (shared["replaced"], shared["replaced_from"]) == (0.39, "co2")
    # Somebody was in and nothing says how big the room is: the drop is not
    # the air that was replaced, and the time is what there is.
    unsized = airing_progress(30, 30, start, now, time_constant=40, targets=target, people=1.0, present=1.0)
    assert (unsized["replaced"], unsized["replaced_from"]) == (round(1 - math.exp(-30 / 40), 2), "time")

    # Past its time and not fresh. One person and this window settle at
    # 420 + 475 = 895 ppm, above the 700 at which the airing is done: no
    # number of minutes gets there, and the airing says so.
    assert (used["state"], used["extended"]) == ("airing", True)
    assert (used["unreachable"], used["remaining_minutes"]) == (True, None)
    # Before its time is up the planned minutes are what it says.
    early = airing_progress(20, 30, start, now, time_constant=60, targets=target, **someone)
    assert (early["extended"], early["unreachable"], early["remaining_minutes"]) == (False, False, 10)
    # The same readings with nobody in are those of a slower window, one of
    # two hours: the minutes are what that window takes to where the airing
    # is done, and nothing says it cannot.
    slower = -30 / math.log((now.co2 - 420) / 1080)
    assert slower == pytest.approx(120.5, abs=0.1)
    assert (plain["unreachable"], plain["remaining_minutes"]) == (False, math.ceil(slower * math.log((now.co2 - 420) / 280)))
    assert plain["remaining_minutes"] == 133
    # A window three times as fast settles at 578 ppm with that person in:
    # it gets there, a little later than the same reading in an empty room.
    quick = replace(now, co2=co2_after_presence(1500, 1, 40, 30, 3.0))
    assert quick.co2 == pytest.approx(784, abs=1)
    balance = 420 + 475 * 20 / 60
    fast = airing_progress(30, 30, start, quick, time_constant=20, targets=target, **someone)
    assert (fast["extended"], fast["unreachable"]) == (True, False)
    assert fast["remaining_minutes"] == math.ceil(20 * math.log((quick.co2 - balance) / (700 - balance))) == 11
    # The same reading where nobody is known to be in: a window of 28
    # minutes, to the same 700 ppm.
    empty = airing_progress(30, 30, start, quick, time_constant=20, targets=target)
    assert empty["remaining_minutes"] == math.ceil(-30 / math.log(364.3 / 1080) * math.log(364.3 / 280)) == 8
    # What the readings showed of the window counts before the plan: the
    # plan took this window for three times as slow, which would not get
    # there at all. Opened wider than drawn, it does.
    wider = airing_progress(30, 30, start, quick, time_constant=60, targets=target, **someone)
    assert (wider["unreachable"], wider["remaining_minutes"]) == (False, 11)
    # Without a reading of the start the plan is what there is.
    late = airing_progress(30, 30, replace(start, co2=None), quick, time_constant=60, targets=target, **someone)
    assert (late["unreachable"], late["remaining_minutes"]) == (True, None)
    # No lower than as the window opened, past the planned time. A rise is
    # not read as an exchange, and the plan (a window of 20 minutes, which
    # would be there in 41) is contradicted by these readings: no minutes.
    for co2 in (1500, 1560):
        risen = airing_progress(30, 30, start, replace(now, co2=co2), time_constant=20, targets=target, **someone)
        assert (risen["extended"], risen["unreachable"], risen["remaining_minutes"]) == (True, True, None), co2
        # Before its time is up nothing is said of it yet.
        risen = airing_progress(5, 30, start, replace(now, co2=co2), time_constant=20, targets=target, **someone)
        assert (risen["extended"], risen["unreachable"], risen["remaining_minutes"]) == (False, False, 25), co2
    # With nobody in, a rise shows nothing of the window and nothing says
    # who adds to the air: the plan is what there is.
    alone = airing_progress(30, 30, start, replace(now, co2=1560), time_constant=20, targets=target)
    assert (alone["unreachable"], alone["remaining_minutes"]) == (False, math.ceil(20 * math.log(1140 / 280)))
    # Fresh by its CO2 and still damp, in a room whose sensor missed the
    # start: the airing goes on for the moisture, and nothing is said about
    # a window that is too slow for a CO2 that is already there.
    damp = airing_progress(30, 30, replace(start, co2=None), replace(now, co2=690), time_constant=60,
                           targets={"co2": 650, "absolute_humidity": 7.0}, outdoor_absolute=5.0, **someone)
    assert (damp["state"], damp["extended"], damp["unreachable"]) == ("airing", True, False)
    assert damp["remaining_minutes"] is not None
    # Fresh is fresh, whoever is in.
    done = airing_progress(30, 30, start, replace(now, co2=690), time_constant=60, targets=target, **someone)
    assert (done["state"], done["unreachable"]) == ("aired_enough", False)
    # In the heating season the limit closes the window, and that is what is said.
    limited = airing_progress(30, 30, replace(start, heating=True), replace(now, heating=True), time_constant=60,
                              targets=target, limited_by="maximum", **someone)
    assert (limited["state"], limited["close_reason"], limited["unreachable"]) == ("close_window", "limit", False)

    # An estimate, for a room without a CO2 sensor: it keeps the window open
    # down to 1130 ppm. With the person in, that takes more than twice as
    # long as the empty room's 11 minutes.
    guessed = Conditions(temperature=20, humidity=54, co2=1262, co2_estimated=True, outdoor_temperature=17)
    unseen = replace(start, co2=None)
    progress = airing_progress(30, 30, unseen, guessed, time_constant=60, targets=target, people=1.0, present=1.0, volume=40.0)
    assert (progress["state"], progress["extended"], progress["unreachable"]) == ("airing", True, False)
    assert progress["remaining_minutes"] == math.ceil(60 * math.log((1262 - 895) / (1130 - 895))) == 27
    gone = airing_progress(30, 30, unseen, guessed, time_constant=60, targets=target, people=0.0, present=1.0, volume=40.0)
    assert gone["remaining_minutes"] == 11
    # Behind a window that takes 100 minutes that person keeps the room at
    # 1212 ppm: it stays where it asks, and the airing says so.
    stuck = airing_progress(30, 30, unseen, guessed, time_constant=100, targets=target, people=1.0, present=1.0, volume=40.0)
    assert (stuck["state"], stuck["extended"]) == ("airing", True)
    assert (stuck["unreachable"], stuck["remaining_minutes"]) == (True, None)
    # The same for a sensor that measured the start and went quiet since.
    quiet = airing_progress(30, 30, start, guessed, time_constant=100, targets=target, people=1.0, present=1.0, volume=40.0)
    assert (quiet["unmeasured"], quiet["unreachable"], quiet["remaining_minutes"]) == (True, True, None)
    quiet = airing_progress(30, 30, start, guessed, time_constant=60, targets=target, people=1.0, present=1.0, volume=40.0)
    assert (quiet["unmeasured"], quiet["unreachable"], quiet["remaining_minutes"]) == (True, False, 27)
    # In a room half the size that person adds twice as much to the air:
    # the window of an hour does not get that room under where it asks.
    small = airing_progress(30, 30, unseen, guessed, time_constant=60, targets=target, people=1.0, present=1.0, volume=20.0)
    assert (small["unreachable"], small["remaining_minutes"]) == (True, None)
    # Without a time constant nothing is known of either.
    blind = airing_progress(30, 30, unseen, guessed, targets=target, people=1.0, present=1.0, volume=40.0)
    assert (blind["extended"], blind["unreachable"], blind["remaining_minutes"]) == (True, False, None)

    # The minutes themselves. 475 ppm an hour behind a window of an hour
    # settles at 895 ppm.
    minutes = advice_module._minutes_with_source
    assert minutes(1262, 1130, 475, 60) == (pytest.approx(60 * math.log(367 / 235)), False)
    assert minutes(1262, 1130, 0, 60) == (pytest.approx(60 * math.log(842 / 710)), False)
    # A level at the balance is never got under, like one below it.
    assert minutes(900, 720, 300, 60) == (None, True)
    assert minutes(900, 700, 300, 60) == (None, True)
    assert minutes(900, 721, 300, 60)[1] is False
    # At the level or under it there is nothing left to wait for, also
    # under the balance, where the CO2 would rise towards it.
    assert minutes(721, 721, 300, 60) == (0.0, False)
    assert minutes(700, 721, 300, 60) == (0.0, False)
    # No time constant, or none to speak of: nothing is known.
    assert minutes(1262, 1130, 475, None) == (None, False)
    assert minutes(1262, 1130, 475, 0.0) == (None, False)


def test_the_minutes_past_the_planned_time_follow_the_readings_to_where_the_airing_is_done():
    # An empty room behind a window that takes an hour for its air, which
    # the plan took for one of 20 minutes. From 1500 ppm it is at 700, where
    # the airing is done, after 81 minutes.
    start = Conditions(temperature=20, humidity=55, co2=1500, outdoor_temperature=17)
    target = {"co2": 650}

    def reading(minute, constant=60.0):
        return Conditions(
            temperature=20, humidity=54, co2=420 + 1080 * math.exp(-minute / constant), outdoor_temperature=17
        )

    done_at = 60 * math.log(1080 / 280)
    assert done_at == pytest.approx(81.0, abs=0.01)
    # The card counts the minutes this window takes, so they run out with
    # the clock: 51 at the end of the half hour, and 1 at the last step.
    said = {}
    for minute in (30, 45, 60, 75, 80):
        progress = airing_progress(minute, 30, start, reading(minute), time_constant=20, targets=target)
        assert (progress["state"], progress["extended"], progress["unreachable"]) == ("airing", True, False)
        assert progress["closes_first"] is False and progress["fresh_by"] is None
        said[minute] = progress["remaining_minutes"]
    assert said == {30: 51, 45: 36, 60: 21, 75: 6, 80: 1}
    assert all(left == math.ceil(done_at - minute - 1e-6) for minute, left in said.items())
    assert airing_progress(81, 30, start, reading(81), time_constant=20, targets=target)["state"] == "aired_enough"
    # The plan alone would have said 17 minutes at the end of the half hour,
    # and still 7 with 21 to go. It is what there is when the sensor missed
    # the start, or when the reading has hardly moved.
    unseen = replace(start, co2=None)
    assert airing_progress(30, 30, unseen, reading(30), time_constant=20, targets=target)["remaining_minutes"] == 17
    assert airing_progress(60, 30, unseen, reading(60), time_constant=20, targets=target)["remaining_minutes"] == 7
    still = reading(30, 2000.0)
    assert (still.co2 - 420) / 1080 > 0.98
    assert airing_progress(30, 30, start, still, time_constant=20, targets=target)["remaining_minutes"] == math.ceil(
        20 * math.log((still.co2 - 420) / 280)
    )
    # A room that is aired to get drier counts to where its airing is done
    # as well: half a gram over its target, not the target itself.
    damp = Conditions(temperature=20, humidity=54, co2=600, outdoor_temperature=17)
    moisture = absolute_humidity(20, 54)
    drying = airing_progress(
        30, 30, replace(start, co2=600), damp, time_constant=20,
        targets={"absolute_humidity": 7.0}, outdoor_absolute=5.0,
    )
    assert (drying["state"], drying["extended"]) == ("airing", True)
    assert drying["remaining_minutes"] == math.ceil(20 * math.log((moisture - 5.0) / (7.5 - 5.0))) == 11
    assert math.ceil(20 * math.log((moisture - 5.0) / (7.0 - 5.0))) == 16


def test_minutes_that_keep_ending_later_say_that_too_little_fresh_air_comes_in():
    # Two people in 40 m3 behind a window that replaces the air in 20
    # minutes. They and the window settle at 737 ppm, above the 700 at which
    # the airing is done. A presence sensor says that somebody is in, not
    # how many: the minutes count one person.
    start = Conditions(temperature=20, humidity=55, co2=1500, outdoor_temperature=17)
    target = {"co2": 650}
    someone = {"people": 1.0, "present": 1.0, "volume": 40.0}
    assert 420 + 2 * 475 * 20 / 60 == pytest.approx(737, abs=1)

    def two(minute):
        return Conditions(
            temperature=20, humidity=54, co2=co2_after_presence(1500, 2, 40, minute, 3.0), outdoor_temperature=17
        )

    def counted(minute, shift=0.0, **kept):
        now = replace(two(minute), co2=two(minute).co2 + shift)
        return airing_progress(minute, 30, start, now, time_constant=20, targets=target, **kept, **someone)

    def said(progress):
        return (progress["unreachable"], progress["remaining_minutes"], progress["fresh_late"])

    # Counted from scratch at every step, the minutes hardly go down for
    # half an hour: 36 at the end of the planned time, 32 a quarter of an
    # hour on and still 31 at minute 60.
    free = {minute: counted(minute) for minute in (30, 45, 50, 51, 60, 90)}
    assert {minute: progress["remaining_minutes"] for minute, progress in free.items()} == {
        30: 36, 45: 32, 50: 32, 51: 32, 60: 31, 90: 12,
    }
    assert not any(progress["unreachable"] or progress["open_wider"] for progress in free.values())
    # Each step says the minute of the airing it counts to at the latest,
    # for the room to keep the earliest of. That is the end of a reading 15
    # ppm higher: a sensor that reads a little low for once does not leave
    # an end the airing cannot keep. For a reading that much lower the step
    # so says the end of the reading itself, where its 36 minutes run out.
    assert CO2_WOBBLE_PPM == 15
    first = free[30]["fresh_by"]
    assert first == pytest.approx(70.4, abs=0.05)
    own = counted(30, -CO2_WOBBLE_PPM)["fresh_by"]
    assert own == pytest.approx(65.7, abs=0.05)
    assert free[30]["remaining_minutes"] == math.ceil(own - 30)
    assert [round(free[minute]["fresh_by"], 1) for minute in (45, 50, 51, 60, 90)] == [
        83.0, 88.4, 89.5, 93.7, 105.3,
    ]
    # Nothing is kept before the time is up.
    early = counted(20)
    assert (early["fresh_by"], early["remaining_minutes"]) == (None, 10)
    # From minute 95 a reading 15 ppm higher has no end with one person in:
    # for all the sensor says, this window does not get the CO2 down to
    # where an airing is done. No minutes then, and no end to keep.
    for minute in (95, 99):
        slow = counted(minute)
        assert said(slow) == (True, None, True), minute
        assert (slow["fresh_by"], slow["open_wider"]) == (None, True), minute
    # Minutes that are nearly over, five or fewer, are left to run out
    # instead: a card that counted down to here does not take its last
    # minutes back. At minute 107 the airing is done (the next test).
    assert GROWING_MINUTES == 5
    for minute, left in ((100, 5), (106, 1)):
        last = counted(minute)
        assert said(last) == (False, left, False), minute
        assert (last["fresh_by"], last["open_wider"]) == (None, False), minute
    assert counted(107)["state"] == "aired_enough"

    def lower_end(minute):
        """The minute a reading 15 ppm lower is counted to be done by."""
        return counted(minute, -2 * CO2_WOBBLE_PPM)["fresh_by"]

    # With the earliest of them kept, the end has moved away once it is more
    # than five minutes past it for a reading 15 ppm lower as well. At
    # minute 50 that reading ends at 74.8 and the card goes on counting. At
    # minute 51 it ends at 75.6: more is added to the air than one person
    # does, or the window lets less through than it did.
    assert [round(lower_end(minute), 1) for minute in (50, 51)] == [74.8, 75.6]
    near = counted(50, fresh_by=first)
    assert said(near) == (False, 32, False)
    for minute in (51, 60, 90, 95):
        far = counted(minute, fresh_by=first)
        assert (far["state"], far["extended"]) == ("airing", True), minute
        assert said(far) == (True, None, True), minute
        assert far["open_wider"] is True, minute
        # What it counted to is still said, where it counted to anything,
        # so the earliest stays the earliest.
        assert far["fresh_by"] == (free[minute]["fresh_by"] if minute in free else None), minute
    # A card that has no minutes does not get them back from an end like
    # these, wherever the earliest one was: they are those of a window
    # measured since the start, which is the count that went wrong. It
    # takes readings of the last minutes that show a window that gets
    # there (the next test), and without any there is nothing to say.
    end = near["fresh_by"]
    assert end == pytest.approx(88.4, abs=0.05)
    for earliest in (None, first, end + GROWING_MINUTES, end + 60):
        held = counted(50, fresh_by=earliest, fresh_late=True)
        assert said(held) == (True, None, True), earliest
        assert (held["fresh_by"], held["fresh_since"], held["open_wider"]) == (None, None, True), earliest
    # Not for minutes that are nearly over either: this card did not count
    # down to them.
    for minute in (100, 106):
        assert said(counted(minute, fresh_by=first, fresh_late=True)) == (True, None, True), minute
    # An end that had not moved away keeps its five minutes.
    assert not counted(50, fresh_by=lower_end(50) - 4.99)["fresh_late"]
    assert counted(50, fresh_by=lower_end(50) - 5.01)["fresh_late"]

    def close_to(co2, **kept):
        now = replace(two(50), co2=co2)
        return airing_progress(50, 30, start, now, time_constant=20, targets=target, **kept, **someone)

    # However far the end has moved, minutes that are nearly over are left
    # to run out here too. At 710 ppm the airing is three minutes from
    # done. At 735 it is nine, and for a reading 15 ppm lower five: the
    # sensor cannot tell those apart. At 736 that reading has more.
    assert said(close_to(710.0, fresh_by=30.0)) == (False, 3, False)
    assert said(close_to(735.0, fresh_by=30.0)) == (False, 9, False)
    assert said(close_to(736.0, fresh_by=30.0)) == (True, None, True)
    assert said(close_to(736.0)) == (False, 10, False)
    assert said(close_to(710.0, fresh_by=30.0, fresh_late=True)) == (True, None, True)
    # One person behind that window is counted right: the minutes run out
    # with the clock, and the end they are counted to at the latest stays
    # a little past the 40.5 at which the airing is done.
    def one(minute):
        return Conditions(
            temperature=20, humidity=54, co2=co2_after_presence(1500, 1, 40, minute, 3.0), outdoor_temperature=17
        )

    kept = None
    for minute, left in ((30, 11), (33, 8), (36, 5), (40, 1)):
        progress = airing_progress(minute, 30, start, one(minute), time_constant=20, targets=target, fresh_by=kept, **someone)
        assert (progress["unreachable"], progress["remaining_minutes"]) == (False, left), minute
        assert 40.5 < progress["fresh_by"] < 43.1, minute
        kept = progress["fresh_by"] if kept is None else min(kept, progress["fresh_by"])
    assert kept == pytest.approx(42.8, abs=0.05)
    # Nobody known in the room: no count of a person to doubt, whatever was
    # kept, and nothing to keep.
    for who in ({}, {"people": 0.0, "present": 1.0, "volume": 40.0}):
        empty = airing_progress(
            60, 30, start, two(60), time_constant=20, targets=target, fresh_by=first, fresh_late=True, **who
        )
        assert (empty["unreachable"], empty["fresh_by"], empty["fresh_late"]) == (False, None, False), who
        assert (empty["open_wider"], empty["remaining_minutes"] is not None) == (False, True), who
    # The heating closes the window before any of that matters: the minutes
    # are those until then.
    def heated(minute):
        return airing_progress(
            minute, 30, replace(start, heating=True), replace(two(minute), heating=True),
            time_constant=20, targets=target, fresh_by=first, **someone,
        )

    assert (heated(51)["unreachable"], heated(51)["closes_first"], heated(51)["remaining_minutes"]) == (False, True, 9)
    # That the end moved away is still said, for when the heating goes off,
    # and so is that opening the window wider is what helps meanwhile.
    assert (heated(51)["fresh_late"], heated(51)["open_wider"]) == (True, True)
    assert (heated(50)["closes_first"], heated(50)["remaining_minutes"]) == (True, 10)
    assert (heated(50)["fresh_late"], heated(50)["open_wider"]) == (False, False)
    # Not once the window is to close: nothing is left to open wider.
    assert (heated(60)["state"], heated(60)["close_reason"], heated(60)["open_wider"]) == ("close_window", "long", False)
    # Somebody walked in a moment ago, and in the half hour the window was
    # open the reading has hardly moved. A reading 15 ppm higher is that of
    # the start: for all the sensor says, nothing came in. The plan would
    # count 41 minutes, which these readings contradict: no minutes,
    # whatever was kept, and no end to keep.
    walked_in = {"people": 1.0, "present": 0.0, "volume": 40.0}
    still = replace(two(30), co2=1490.0)
    for earliest in (None, 68.0, 60.0):
        progress = airing_progress(
            30, 30, start, still, time_constant=20, targets=target, fresh_by=earliest, **walked_in
        )
        assert said(progress) == (True, None, True), earliest
        assert progress["fresh_by"] is None, earliest
    # A reading that did move, by a ppm more than a sensor may be off, has
    # the minutes of the plan: 41, the half hour of the airing later than
    # the end that was kept or not.
    moved = replace(two(30), co2=1484.0)
    for earliest, late in ((68.0, False), (60.0, True)):
        progress = airing_progress(
            30, 30, start, moved, time_constant=20, targets=target, fresh_by=earliest, **walked_in
        )
        assert (progress["unreachable"], progress["fresh_late"]) == (late, late), earliest
        assert progress["remaining_minutes"] == (None if late else 41), earliest
    # A minute into an airing of one minute a reading 15 ppm lower has an
    # end an hour and a half later than that of the reading itself. It
    # counts for as little as it did: the end of the reading itself is what
    # is held against the earliest one.
    brief = replace(two(30), co2=1480.0)
    for earliest, late in ((8.0, False), (5.0, True)):
        progress = airing_progress(
            1, 1, start, brief, time_constant=7, targets=target, fresh_by=earliest, **walked_in
        )
        assert (progress["unreachable"], progress["fresh_late"]) == (late, late), earliest
        assert progress["remaining_minutes"] == (None if late else 11), earliest


def test_minutes_come_back_when_the_last_minutes_show_a_window_that_gets_there(monkeypatch):
    # One person in 40 m3 behind a window on tilt that takes an hour for
    # the air of the room. They and the window settle at 895 ppm, and past
    # the planned half hour the card has no minutes. At minute 45 the
    # window is opened wide: from there it takes ten minutes for the air,
    # which leaves 499 ppm.
    start = Conditions(temperature=20, humidity=55, co2=1500, outdoor_temperature=17)
    target = {"co2": 650}
    someone = {"people": 1.0, "present": 1.0, "volume": 40.0}
    assert (420 + 475 * 60 / 60, 420 + 475 * 10 / 60) == (895, pytest.approx(499, abs=1))
    assert (RECENT_MINUTES, RECENT_STEP_MINUTES, RECENT_STEPS) == (5, 1, 3)

    def room(minute, wide=6.0):
        tilted = co2_after_presence(1500, 1, 40, min(minute, 45), 1.0)
        return co2_after_presence(tilted, 1, 40, minute - 45, wide) if minute > 45 else tilted

    def kept(minute, first=0, wide=6.0):
        """The readings the room has by `minute`: one a minute, that of now too."""
        return [(float(step), room(step, wide)) for step in range(first, minute + 1)]

    def at(minute, co2=None, wide=6.0, **more):
        now = Conditions(
            temperature=20, humidity=54, co2=room(minute, wide) if co2 is None else co2, outdoor_temperature=17
        )
        return airing_progress(minute, 30, start, now, time_constant=20, targets=target, **more, **someone)

    def said(progress):
        return (progress["unreachable"], progress["remaining_minutes"], progress["fresh_late"])

    def late(minute, **more):
        """The step of a card that had no minutes, with the readings the room kept."""
        more.setdefault("readings", kept(minute, wide=more.get("wide", 6.0)))
        return at(minute, fresh_late=True, **more)

    def shown(minute, wide=6.0, off=0.0):
        """The window the five minutes before `minute` show, readings `off` to the bad side."""
        return measured_time_constant(room(minute - 5, wide) - off, room(minute, wide) + off, 420, 5, 475)

    # On tilt nothing comes back, with or without what the room kept: the
    # last five minutes show the window of an hour that it is.
    assert shown(44) == pytest.approx(60)
    for minute in (30, 44, 45):
        assert said(at(minute)) == said(late(minute)) == (True, None, True), minute
        assert late(minute)["fresh_since"] is None, minute
    # Measured since the start, the window that is now open wide still
    # looks slow for minutes: at minute 50 it has no minutes at all, and
    # two minutes on it has 45 where 6 are left.
    assert said(at(50)) == (True, None, True)
    assert said(at(52)) == (False, 45, False)
    # A card without minutes measures the window from the newest reading
    # that is at least five minutes old instead. From minute 50 those five
    # minutes are all of the wide window, and show the ten minutes it
    # takes.
    assert [shown(minute) for minute in (50, 51, 52)] == [pytest.approx(10)] * 3
    assert room(57) > 700 > room(58)
    # The minutes come back once the readings have shown the same end, to
    # within five minutes, at this step and at each of the three before
    # it: what is looked back at is then the window as it is now. That is
    # at minute 52, with the 6 minutes there are.
    for minute in (50, 51):
        assert said(late(minute)) == (True, None, True), minute
    back = late(52)
    assert said(back) == (False, 6, False)
    assert (back["open_wider"], back["settles"]) == (False, False)
    # The reading it came back with is said, for the room to keep and hand
    # back: the minutes go on from it. So is the end, that of readings at
    # the bad end of what a sensor may have read: the one from five minutes
    # ago 15 ppm lower than it read, the one of now 15 ppm higher.
    assert back["fresh_since"] == [47.0, room(47)]
    assert shown(52, off=CO2_WOBBLE_PPM) == pytest.approx(11.4, abs=0.05)
    assert back["fresh_by"] == pytest.approx(58.7, abs=0.05)
    # Readings that are all younger than five minutes measure nothing, and
    # neither does a reading of now alone.
    assert kept(52, 48)[0][0] == 48
    for readings in ([], kept(52, 52), kept(52, 48)):
        none = late(52, readings=readings)
        assert said(none) == (True, None, True), readings
        assert (none["fresh_since"], none["fresh_by"]) == (None, None), readings
    # The end of each of the three steps before takes a reading that was
    # five minutes old at that step: for the step of minute 49 that is
    # the reading of minute 44.
    assert said(late(52, readings=kept(52, 45))) == (True, None, True)
    assert said(late(52, readings=kept(52, 44))) == (False, 6, False)
    # Before minute 50 the five minutes still hold some of the tilted
    # window. At minute 46 they show one that does not get the CO2 down to
    # where an airing is done. From minute 47 they do, with an end that
    # comes 18 and then 6 minutes earlier at each step. From minute 49 it
    # stays where it is, and three steps on the minutes are back.
    assert [round(shown(minute, off=CO2_WOBBLE_PPM), 1) for minute in (46, 47, 48, 49, 50, 51)] == [
        39.2, 23.8, 17.2, 13.5, 11.1, 11.2,
    ]
    assert 420 + 475 * 39.2 / 60 > 700 > 420 + 475 * 23.8 / 60
    for minute in (46, 47, 48, 49, 50, 51):
        early = late(minute)
        assert said(early) == (True, None, True), minute
        assert (early["fresh_since"], early["fresh_by"], early["open_wider"]) == (None, None, True), minute
    # Minutes that are back count on from the reading they came back with,
    # which the room hands back as `since`, and run out with the clock. The
    # end is from here that of the reading of now 15 ppm higher.
    since = (47.0, room(47))
    for minute, left in ((52, 6), (53, 5), (55, 3), (57, 1)):
        going = at(minute, since=since, fresh_by=back["fresh_by"])
        assert said(going) == (False, left, False), minute
        assert going["fresh_since"] == [47.0, room(47)], minute
        assert 57.9 < going["fresh_by"] < 58.3, minute
    done = at(58, since=since, fresh_by=back["fresh_by"])
    assert (done["state"], done["remaining_minutes"], done["fresh_since"]) == ("aired_enough", 0, None)
    # Without that reading the same steps measure from the start again.
    assert said(at(53, fresh_by=back["fresh_by"])) == (True, None, True)
    # The window goes back on tilt at minute 54. The minutes grow from
    # there, and are taken away once their end has moved more than five
    # minutes past the one that was kept, as for any end that moves away.
    def tilted_again(minute):
        return co2_after_presence(room(54), 1, 40, minute - 54, 1.0)

    again = {
        minute: at(minute, tilted_again(minute), since=since, fresh_by=back["fresh_by"])
        for minute in (55, 56, 57, 58, 59)
    }
    assert [said(again[minute]) for minute in (55, 56, 57, 58)] == [
        (False, left, False) for left in (4, 5, 6, 7)
    ]
    assert said(again[59]) == (True, None, True)
    assert (again[59]["fresh_since"], again[59]["open_wider"]) == (None, True)
    # A draught makes the CO2 at a sensor dip for a few minutes, as the
    # logged readings of a sensor in a home show. On the tilt, readings
    # that are 150 ppm lower for one, two or three minutes from minute 50
    # bring no minutes back at any step, and no bar: a dip is no window
    # opened wider. Neither does one that lasts longer. Its fourth reading
    # has three before it that show the same end, but behind a window that
    # was opened wider the CO2 goes on falling, and from the first of
    # those three to the reading of now it does not: they show a window
    # that takes 48 minutes for the air, which leaves 800 ppm.
    def dipped(minute, lasts):
        return [
            (float(step), room(step, 1.0) - (150 if 50 <= step < 50 + lasts else 0))
            for step in range(minute + 1)
        ]

    def draught(minute, lasts):
        readings = dipped(minute, lasts)
        return late(minute, co2=readings[-1][1], readings=readings)

    for lasts in (1, 2, 3, 4, 6, 8):
        for minute in range(46, 64):
            assert said(draught(minute, lasts)) == (True, None, True), (lasts, minute)
            assert draught(minute, lasts)["settles"] is False, (lasts, minute)
    low = dipped(53, 4)
    in_the_dip = measured_time_constant(low[50][1], low[53][1], 420, 3, 475)
    assert (in_the_dip, 420 + 475 * in_the_dip / 60) == (pytest.approx(48, abs=0.5), pytest.approx(800, abs=4))
    # The readings of the wide window do, at the step the minutes came
    # back: ten minutes for the air, as it takes.
    assert measured_time_constant(room(49), room(52), 420, 3, 475) == pytest.approx(10)
    # A window that is opened a little wider, and takes 20 minutes from
    # there, gets its minutes back a step later: 24, as there are.
    assert shown(51, 3.0) == pytest.approx(20)
    assert room(76, 3.0) > 700 > room(77, 3.0)
    assert said(late(52, wide=3.0)) == (True, None, True)
    wider = late(53, wide=3.0)
    assert said(wider) == (False, 24, False)
    assert wider["fresh_since"] == [48.0, room(48, 3.0)]
    # A sensor that had no value at minutes 47, 48 and 49 leaves a break
    # in the readings. The ones from minute 50 on have those from before
    # it to measure the window from, and for five minutes too little
    # before them to tell a dip by: the minutes come back at minute 55.
    def after_a_break(minute):
        readings = [reading for reading in kept(minute, wide=3.0) if not 47 <= reading[0] <= 49]
        return late(minute, wide=3.0, readings=readings, followed_from=50.0)

    assert [said(after_a_break(minute)) for minute in range(50, 55)] == [(True, None, True)] * 5
    assert said(after_a_break(55)) == (False, 22, False)
    # One that takes 25 minutes from there has 42 minutes to go at minute
    # 52. An end that far off moves by minutes on very little. The ends
    # of the three steps before lie more than five minutes from this one
    # and within a quarter of the minutes still to go, which is the same
    # end for one that far off: the minutes are back.
    assert RECENT_END_SHARE == 0.25
    assert shown(51, 2.4) == pytest.approx(25)
    assert room(93, 2.4) > 700 > room(94, 2.4)
    assert said(late(51, wide=2.4)) == (True, None, True)
    slower = late(52, wide=2.4)
    assert said(slower) == (False, 42, False)
    assert slower["fresh_since"] == [47.0, room(47, 2.4)]
    # Held to five minutes alone they would be a step later, as those of
    # the window of 20 minutes are: the ends that one showed before lie
    # further off than a quarter of its minutes.
    monkeypatch.setattr("custom_components.smarthomeshop.air_advice.RECENT_END_SHARE", 0.0)
    assert said(late(52, wide=2.4)) == (True, None, True)
    assert said(late(53, wide=2.4)) == (False, 41, False)
    monkeypatch.setattr("custom_components.smarthomeshop.air_advice.RECENT_END_SHARE", 0.5)
    assert said(late(52, wide=3.0)) == (False, 25, False)
    monkeypatch.undo()
    assert said(late(52, wide=3.0)) == (True, None, True)
    # One that takes half an hour from there gets the CO2 down to 658 ppm,
    # under the 700. With the readings 15 ppm to the bad side it shows 40
    # minutes or more, which leave the CO2 above the 700: a sensor cannot
    # tell, and no minutes come back. The airing ends where the window has
    # done what it can (the next test).
    assert 420 + 475 * 30 / 60 == pytest.approx(658, abs=1)
    assert shown(60, 2.0) == pytest.approx(30)
    assert shown(60, 2.0, off=CO2_WOBBLE_PPM) == pytest.approx(43.4, abs=0.05)
    for minute in (50, 60, 74):
        assert said(late(minute, wide=2.0)) == (True, None, True), minute
    # Minutes that are back are measured from the reading they came back
    # with at every step, whatever readings come along. Say that was the
    # reading of minute 45, behind a window that takes 33 minutes from
    # there: at minute 60 there are 58 minutes left, to where 95% of the
    # air is replaced, also when the reading of five minutes ago came out
    # 40 ppm too high or too low.
    slow = 60 / 33
    opened = (45.0, room(45))
    for off in (0.0, 40.0, -40.0):
        odd = [(minute, co2 + off if minute == 55 else co2) for minute, co2 in kept(59, 41, slow)]
        steady = at(60, wide=slow, since=opened, fresh_by=120.0, readings=odd)
        assert said(steady) == (False, 58, False), off
        assert steady["fresh_since"] == [45.0, room(45)], off
    # Whether their end has moved away is asked of a reading 15 ppm lower
    # as well, measured from that same reading. It ends at minute 113
    # here, where the reading as it came ends at 117: with 108 kept as
    # the earliest end the minutes stay, with 107 they go.
    assert said(at(60, wide=slow, since=opened, fresh_by=108.0)) == (False, 58, False)
    assert said(at(60, wide=slow, since=opened, fresh_by=107.0)) == (True, None, True)
    # A window that is wide for three minutes and then closed most of the
    # way, to where it takes 24 minutes: the five minutes looked back at
    # hold less of the wide window at every step, and the end they show
    # comes later each time. That is no end to count to either. From
    # minute 53 they are all of the window as it is now and the end stays
    # where it is: three steps on, the 28 minutes that are left are said.
    def narrowed(minute):
        wide = room(min(minute, 48))
        return co2_after_presence(wide, 1, 40, minute - 48, 2.5) if minute > 48 else wide

    def narrow(minute):
        readings = [(float(step), narrowed(step)) for step in range(minute + 1)]
        return late(minute, co2=narrowed(minute), readings=readings)

    assert narrowed(83) > 700 > narrowed(84)
    assert [said(narrow(minute)) for minute in range(49, 56)] == [(True, None, True)] * 7
    assert said(narrow(56)) == (False, 28, False)
    # Nobody known in the room: nothing is measured from the last minutes,
    # and nothing is said of them.
    empty = airing_progress(
        52, 30, start, replace(start, co2=room(52)), time_constant=20, targets=target,
        fresh_late=True, readings=kept(52), since=since,
    )
    assert (empty["unreachable"], empty["fresh_late"], empty["fresh_since"]) == (False, False, None)
    # Before the planned time is up the planned minutes are what is said.
    planned = airing_progress(
        52, 60, start, replace(start, co2=room(52)), time_constant=20, targets=target,
        fresh_late=True, readings=kept(52), since=since, **someone,
    )
    assert (planned["remaining_minutes"], planned["fresh_late"], planned["fresh_since"]) == (8, False, None)


def test_with_somebody_in_an_airing_is_done_once_the_window_has_done_what_it_can():
    # One person in 40 m3 behind a window that takes 40 minutes for the air
    # of the room. They and the window settle at 737 ppm: above the 700 at
    # which an airing is done, and well inside the range where the air is
    # fine, which ends at 800.
    start = Conditions(temperature=20, humidity=55, co2=1500, outdoor_temperature=17)
    target = {"co2": 650}
    someone = {"people": 1.0, "present": 1.0, "volume": 40.0}
    assert 420 + 475 * 40 / 60 == pytest.approx(737, abs=1)
    assert (NEARLY_ALL_REPLACED, AirSettings().co2_good) == (0.95, 800)

    def room(minute, rate=1.5, first=1500):
        return co2_after_presence(first, 1, 40, minute, rate)

    def at(minute, co2, first=1500, planned=30, who=someone, **kept):
        now = Conditions(temperature=20, humidity=54, co2=co2, outdoor_temperature=17)
        return airing_progress(
            minute, planned, replace(start, co2=first), now, time_constant=20, targets=target, **kept, **who
        )

    def said(progress):
        return (progress["state"], progress["remaining_minutes"], progress["unreachable"])

    # The CO2 never gets to 700 here. The airing is done once 95% of the
    # air is replaced, from where the card says that nearly all of it is:
    # at minute 120, with 775 ppm in the room.
    assert 40 * math.log(20) == pytest.approx(119.8, abs=0.05)
    assert room(120) == pytest.approx(775, abs=1)
    assert said(at(119, room(119))) == ("airing", 1, False)
    done = at(120, room(120))
    assert said(done) == ("aired_enough", 0, False)
    assert (done["replaced"], done["replaced_from"], done["unfinished"]) == (0.95, "co2", False)
    # Until five minutes before that the card has no minutes, and says
    # what to do about the window: it does not get the CO2 down to where
    # an airing is done.
    for minute in (30, 60, 114):
        waiting = at(minute, room(minute))
        assert said(waiting) == ("airing", None, True), minute
        assert (waiting["open_wider"], waiting["fresh_late"], waiting["fresh_by"]) == (True, True, None), minute
        assert waiting["replaced_from"] == "co2", minute
    assert [at(minute, room(minute))["replaced"] for minute in (30, 60, 114)] == [0.53, 0.78, 0.94]
    last = at(115, room(115))
    assert said(last) == ("airing", 5, False) and last["settles"] is False
    # It does have an end, the one above, and `settles` says so once the
    # readings show it: the window as the airing shows it has the CO2
    # under the 785 by the time 95% of the air is replaced, also for a
    # reading 15 ppm higher than the sensor gave. The share of the air
    # that is replaced then tells how far along the airing is. Behind
    # this window a reading shows that from minute 33. It is said once
    # the readings of the three minutes before showed it as well, each
    # as it was then, which is from minute 36: a dip of a few minutes in
    # a draught shows a faster window than there is.
    def seen(minute, rate=1.5, first=1500, back=19):
        """The readings the room has of the minutes before `minute`, oldest first."""
        return [(float(step), room(step, rate, first)) for step in range(max(minute - back, 1), minute)]

    def first_said(minute, back=19):
        return at(minute, room(minute), readings=seen(minute, back=back))["settles"]

    assert [first_said(minute) for minute in (30, 33, 35, 36, 60)] == [False, False, False, True, True]
    # That takes a reading of three minutes ago: without one, nothing is
    # said for the first time.
    assert [seen(60, back=back)[0][0] for back in (1, 2, 3)] == [59, 58, 57]
    assert [first_said(60, back) for back in (0, 1, 2, 3)] == [False, False, False, True]
    # Once said it is held while a reading 15 ppm lower still shows it,
    # whatever readings the room has. Near the end the CO2 hardly falls
    # any more and 15 ppm is the difference between this window and a
    # slower one: there it is not said for the first time, and held where
    # it was.
    assert first_said(114) is False
    assert [at(minute, room(minute), settled=True)["settles"] for minute in (30, 32, 60, 114)] == [True] * 4
    # Nothing is held before the planned time is up, or with the minutes
    # back: the bar then has its place beside the minutes.
    assert at(29, room(29), settled=True)["settles"] is False
    assert at(115, room(115), settled=True)["settles"] is False
    # A card that said so goes on saying it until the airing is done, with
    # or without readings of the last minutes: they show the same window.
    told = at(36, room(36), fresh_late=True, readings=seen(36))
    assert said(told) == ("airing", None, True)
    assert (told["fresh_by"], told["settles"]) == (None, True)
    for minute in (60, 115, 119):
        readings = [(float(step), room(step)) for step in range(minute - 19, minute + 1)]
        for more in ({}, {"readings": readings}):
            held = at(minute, room(minute), fresh_late=True, settled=True, **more)
            assert said(held) == ("airing", None, True), minute
            assert held["settles"] is True, minute
    assert said(at(120, room(120), fresh_late=True, settled=True)) == ("aired_enough", 0, False)
    assert at(120, room(120), fresh_late=True, settled=True)["settles"] is False
    # The window that only just ends the airing there is the one that
    # takes 41 minutes: with that person it leaves 747 ppm, and has the
    # CO2 at the 785 when 95% of the air is replaced. `settles` is said
    # for a reading that shows a faster one when taken 15 ppm higher, and
    # once said, held while it does when taken 15 ppm lower: a reading
    # that goes up and down does not take the bar away and bring it back.
    # (The three minutes before had the readings of the window above.)
    left = (785 - (1 - NEARLY_ALL_REPLACED) * 1500) / NEARLY_ALL_REPLACED
    takes = (left - 420) * 60 / 475
    assert (left, takes) == (pytest.approx(747.4, abs=0.05), pytest.approx(41.35, abs=0.005))
    assert co2_after_presence(1500, 1, 40, takes * math.log(20), 60 / takes) == pytest.approx(785)
    edge = co2_after_presence(1500, 1, 40, 60, 60 / takes)
    near = [(float(step), room(step)) for step in (57, 58, 59)]
    assert measured_time_constant(1500, edge, 420, 60, 475) == pytest.approx(takes)
    for reading, first, held in (
        (edge - CO2_WOBBLE_PPM - 1, True, True),
        (edge - CO2_WOBBLE_PPM + 1, False, True),
        (edge + CO2_WOBBLE_PPM - 1, False, True),
        (edge + CO2_WOBBLE_PPM + 1, False, False),
    ):
        assert at(60, reading, readings=near)["settles"] is first, reading
        assert at(60, reading, settled=True)["settles"] is held, reading
        assert said(at(60, reading, settled=True)) == ("airing", None, True), reading
    # Each of the three readings before is held against what that window
    # had in the room at its minute, in the same way. Held, it is not
    # asked of them.
    for ago in (1, 2, 3):
        then = co2_after_presence(1500, 1, 40, 60 - ago, 60 / takes)
        for off, first in ((-1, True), (1, False)):
            readings = [
                (minute, then - CO2_WOBBLE_PPM + off if minute == 60 - ago else co2)
                for minute, co2 in near
            ]
            assert at(60, room(60), readings=readings)["settles"] is first, (ago, off)
            assert at(60, room(60), settled=True, readings=readings)["settles"] is True, (ago, off)
    # A reading that is not under that of the start shows no window at
    # all, and so no end: nothing is said of it, and nothing is held.
    level = [(float(step), 1500.0) for step in (57, 58, 59)]
    assert said(at(60, 1500.0, readings=level)) == ("airing", None, True)
    assert at(60, 1500.0, readings=level)["settles"] is False
    assert at(60, 1520.0, settled=True)["settles"] is False
    # A window that leaves the CO2 in the range but ends the airing later
    # gets no bar: the one that takes 44 minutes leaves 768 ppm, has 805
    # in the room with 95% of the air replaced at minute 132, and goes on
    # until the CO2 is under the 785, at minute 167. The share of the air
    # that is replaced does not show that end.
    assert 420 + 475 * 44 / 60 == pytest.approx(768, abs=1)
    assert (44 * math.log(20), room(132, 60 / 44)) == (pytest.approx(131.8, abs=0.05), pytest.approx(805, abs=1))
    for minute in (30, 60, 100, 131, 132, 161):
        slower = at(minute, room(minute, 60 / 44), readings=seen(minute, 60 / 44))
        assert said(slower) == ("airing", None, True), minute
        assert slower["settles"] is False, minute
    assert [at(minute, room(minute, 60 / 44), settled=True)["settles"] for minute in (30, 60, 100, 132)] == [False] * 4
    assert [said(at(minute, room(minute, 60 / 44))) for minute in (162, 166, 167)] == [
        ("airing", 5, False), ("airing", 1, False), ("aired_enough", 0, False),
    ]
    # The whole airing may show another window than the one of now. Wide
    # open from 3000 ppm, 19 minutes for the air, and after half an hour
    # put on the tilt, which leaves 895 ppm with that person in. The fall
    # of the first half hour goes on showing a window that ends the
    # airing for another half hour. The readings of the last minutes do
    # not go along with that: ten minutes after the window was put on
    # the tilt, `settles` is not said for the first time any more. Said
    # before, it holds until four readings in a row do not go along,
    # and is gone three minutes later.
    def tilted(minute):
        if minute <= 30:
            return room(minute, 60 / 19, 3000)
        return co2_after_presence(room(30, 60 / 19, 3000), 1, 40, minute - 30, 1.0)

    def lately(minute):
        return [(float(step), tilted(step)) for step in range(minute - 20, minute + 1)]

    assert (tilted(30), tilted(40), tilted(59)) == (
        pytest.approx(1071, abs=1), pytest.approx(1044, abs=1), pytest.approx(1004, abs=1),
    )
    for minute, first, held in (
        (35, True, True), (39, True, True), (40, False, True), (42, False, True),
        (43, False, False), (59, False, False), (62, False, False),
    ):
        for kept, shown in ((False, first), (True, held)):
            lowered = at(minute, tilted(minute), 3000, fresh_late=True, settled=kept, readings=lately(minute))
            assert said(lowered) == ("airing", None, True), minute
            assert lowered["settles"] is shown, (minute, kept)
        # Without those readings the bar would stay.
        assert at(minute, tilted(minute), 3000, fresh_late=True, settled=True)["settles"] is True, minute
    # And it would be said for the first time with only the readings of
    # the last three minutes, which are too young to tell.
    assert at(59, tilted(59), 3000, fresh_late=True, readings=lately(59)[-4:])["settles"] is True
    assert at(59, tilted(59), 3000, fresh_late=True, readings=lately(59))["settles"] is False
    # A dip in a draught does not bring it back: with the readings from
    # minute 50 on 60 or 150 ppm lower for one, two or three minutes, no
    # step says it for the first time, and none has minutes: the readings
    # of the minutes before the dip did not go along with the older ones
    # when they came, and do not now.
    def dipped(minute, lasts, by):
        return [(step, co2 - (by if 50 <= step < 50 + lasts else 0)) for step, co2 in lately(minute)]

    for by in (60, 150):
        for lasts in (1, 2, 3):
            for minute in range(48, 60):
                readings = dipped(minute, lasts, by)
                draught = at(minute, readings[-1][1], 3000, fresh_late=True, readings=readings)
                assert said(draught) == ("airing", None, True), (by, lasts, minute)
                assert draught["settles"] is False, (by, lasts, minute)
    # Four such readings in a row are what a window that was opened a
    # little wider gives: from the fourth, the bar.
    assert [
        at(minute, dipped(minute, 4, 60)[-1][1], 3000, fresh_late=True, readings=dipped(minute, 4, 60))["settles"]
        for minute in (52, 53)
    ] == [False, True]
    assert at(63, tilted(63), 3000, fresh_late=True, settled=True)["settles"] is False
    # Each reading of five minutes ago or longer is held against the one
    # of now, both taken to their good side: the earlier one 15 ppm
    # higher and the one of now 15 ppm lower than the sensor gave. The
    # window that leaves the CO2 at the 785 takes 46 minutes, and where
    # it gets from the earlier reading is easily worked out: the reading
    # of now has to lie under that.
    now = room(60)
    slowest = (785 - 420) * 60 / 475
    assert (now, slowest) == (pytest.approx(907, abs=1), pytest.approx(46.1, abs=0.05))
    # (The three minutes before read what the sensor reads now, or what
    # the earlier reading was where that is lower: the oldest reading the
    # room has is taken for a dip when a higher one follows it within
    # three minutes.)
    for age in (5.0, 10.0, 20.0):
        least = 785 - CO2_WOBBLE_PPM + (now - CO2_WOBBLE_PPM - 785) * math.exp(age / slowest)
        for earlier, goes_along in ((least + 1, True), (least - 1, False)):
            still = [(float(step), min(now, earlier)) for step in (57, 58, 59)]
            # Said before, it holds: the readings of the three minutes
            # before go along with the earlier one, or have none that
            # old before them.
            for kept in (False, True):
                after = at(60, now, fresh_late=True, settled=kept, readings=[(60 - age, earlier), *still])
                assert said(after) == ("airing", None, True), (age, earlier)
                assert after["settles"] is (goes_along or kept), (age, earlier, kept)
    # It is gone once the reading of now and each of the three before it
    # do not go along with a reading that was five minutes before them.
    # While one of them still does, it holds.
    low = 785 - CO2_WOBBLE_PPM + (now - CO2_WOBBLE_PPM - 785) * math.exp(5 / slowest) - 1
    older = [(float(step), low) for step in (52, 53, 54, 55)]
    flat = [(float(step), now) for step in (57, 58, 59)]
    gone = at(60, now, fresh_late=True, settled=True, readings=[*older, *flat])
    assert (said(gone), gone["settles"]) == (("airing", None, True), False)
    one = [(52.0, low + 2), *older[1:], *flat]
    assert at(60, now, fresh_late=True, settled=True, readings=one)["settles"] is True
    assert at(60, now, fresh_late=True, readings=one)["settles"] is False
    # Five minutes ago that is 889 ppm at the least. The readings may
    # show a rise of 18 ppm: the 30 that the sensor may be off, less the
    # 12 that such a window takes off in that time. This window had the
    # CO2 at 930 then.
    assert 785 - 15 + (now - 15 - 785) * math.exp(5 / slowest) == pytest.approx(889.2, abs=0.05)
    assert (904.2 - 785) * (1 - math.exp(-5 / slowest)) == pytest.approx(12, abs=0.5)
    assert room(55) == pytest.approx(930, abs=1)
    # Each of the three readings before is held against those of five
    # minutes before it and longer in the same way, over the time between
    # the two: the one of minute 57 against one of minute 52.
    before = 785 - CO2_WOBBLE_PPM + (room(57) - CO2_WOBBLE_PPM - 785) * math.exp(5 / slowest)
    assert before == pytest.approx(904.0, abs=0.05)
    for earlier, goes_along in ((before + 1, True), (before - 1, False)):
        assert at(60, now, readings=[(52.0, earlier), *near])["settles"] is goes_along, earlier
        assert at(60, now, settled=True, readings=[(52.0, earlier), *near])["settles"] is True, earlier
    # Not against one of minute 55, which is as low as the reading of now
    # lets it be, and too low for that of minute 57 had it been asked.
    close = 785 - CO2_WOBBLE_PPM + (now - CO2_WOBBLE_PPM - 785) * math.exp(5 / slowest) + 1
    assert room(57) - CO2_WOBBLE_PPM > 785 + (close + CO2_WOBBLE_PPM - 785) * math.exp(-2 / slowest)
    assert at(60, now, readings=[(55.0, close), *near])["settles"] is True
    # Younger readings are too close to the one of now to tell anything.
    for age in (0.0, 1.0, 4.9):
        assert at(60, now, fresh_late=True, settled=True, readings=[(60 - age, 500.0)])["settles"] is True, age
    # One of five minutes ago is held against the reading of now, which
    # does not go along with it. Where it is the latest the room has, the
    # sensor reports now and then: the bar holds while its report before
    # still showed such a window, and goes when that one did not either.
    assert at(60, now, fresh_late=True, readings=[(55.0, 500.0)])["settles"] is False
    assert at(60, now, fresh_late=True, settled=True, readings=[(55.0, 500.0)])["settles"] is True
    assert at(60, now, fresh_late=True, settled=True, readings=[(50.0, 500.0), (55.0, now)])["settles"] is False
    # One reading that does not go along is enough, whatever the others
    # show, held or said for the first time.
    for kept in ({"settled": True}, {}):
        more = [] if kept else still
        goes = [(40.0, 1100.0), (50.0, 905.0), (55.0, 950.0), *more]
        fails = [(40.0, 1100.0), (50.0, 880.0), (55.0, 950.0), *more]
        assert at(60, now, fresh_late=True, readings=goes, **kept)["settles"] is True, kept
        assert at(60, now, fresh_late=True, readings=fails, **kept)["settles"] is False, kept
    # A reading that was in the range tells as much: from there such a
    # window takes the CO2 up to the 785 at the most, and slowly.
    assert at(60, now, fresh_late=True, settled=True, readings=[(50.0, 770.0), *flat])["settles"] is False
    # (As the only reading before, it is the report before of a sensor
    # that reports now and then, which still showed such a window.)
    assert at(60, now, fresh_late=True, settled=True, readings=[(50.0, 770.0)])["settles"] is True
    # From 3000 ppm the window that takes 40 minutes has replaced 95% of
    # the air with 849 ppm in the room, which is not in the range where
    # the air is fine. The airing goes on until it is, at minute 154, and
    # the last minutes count to that. The share of the air does not show
    # that end either: no `settles` on the whole way, said before or not.
    assert room(120, first=3000) == pytest.approx(849, abs=1)
    high = at(120, room(120, first=3000), 3000)
    assert said(high) == ("airing", None, True) and high["replaced"] == 0.95
    for minute in (30, 60, 90, 119, 120):
        for kept in (False, True):
            high = at(
                minute, room(minute, first=3000), 3000, settled=kept, readings=seen(minute, first=3000)
            )
            assert high["settles"] is False, minute
    assert said(at(151, room(151, first=3000), 3000)) == ("airing", 3, False)
    assert room(153, first=3000) > 785 > room(154, first=3000)
    assert said(at(153, room(153, first=3000), 3000)) == ("airing", 1, False)
    assert said(at(154, room(154, first=3000), 3000)) == ("aired_enough", 0, False)
    # In that range is under 785: a reading may lie 15 ppm above what the
    # air holds, and one that does must not end an airing over the 800.
    assert said(at(200, 784.9)) == ("aired_enough", 0, False)
    assert said(at(200, 785.0)) == ("airing", None, True)
    # With nearly all of the air replaced the reading is what the window
    # leaves. A bar that was shown stays while that is under the 800: the
    # next reading may be the one that ends the airing. None comes there.
    flat = [(197.0, 760.0), (198.0, 760.0), (199.0, 760.0)]
    for reading, held in ((785.0, True), (799.9, True), (800.0, False), (815.0, False)):
        assert at(200, reading, readings=flat)["settles"] is False, reading
        assert at(200, reading, settled=True)["settles"] is held, reading
    # The readings of the last minutes have their say there too: 790 ppm
    # ten minutes after 758 is what the sensor may make of a room that
    # stays as it is, and ten minutes after 757 it is not.
    assert 785 - 15 + (790 - 15 - 785) * math.exp(10 / slowest) == pytest.approx(757.6, abs=0.05)
    lately = [(197.0, 790.0), (198.0, 790.0), (199.0, 790.0)]
    for earlier, goes_along in ((758.0, True), (757.0, False), (700.0, False)):
        risen = at(200, 790.0, fresh_late=True, settled=True, readings=[(190.0, earlier), *lately])
        assert said(risen) == ("airing", None, True), earlier
        assert risen["settles"] is goes_along, earlier
        # As the only reading before, it is the report before of a sensor
        # that reports now and then, which still showed such a window:
        # the bar holds until two reports in a row do not.
        alone = at(200, 790.0, fresh_late=True, settled=True, readings=[(190.0, earlier)])
        assert (said(alone), alone["settles"]) == (("airing", None, True), True), earlier
    twice = at(200, 790.0, fresh_late=True, settled=True, readings=[(180.0, 700.0), (190.0, 790.0)])
    assert (said(twice), twice["settles"]) == (("airing", None, True), False)
    # A window that takes 50 minutes leaves 816 ppm with that person in,
    # which is above the range: this airing has no end to count to, and
    # is not done however long the window is open. From minute 196 more of
    # the air is replaced than a window can be read from, and the plan
    # would count 15 minutes at every step that never get fewer.
    assert 420 + 475 * 50 / 60 == pytest.approx(816, abs=1)
    assert measured_time_constant(1500, room(195, 1.2), 420, 195, 475) == pytest.approx(50)
    assert measured_time_constant(1500, room(196, 1.2), 420, 196, 475) is None
    for minute in (30, 120, 195, 196, 260):
        stays = at(minute, room(minute, 1.2), readings=seen(minute, 1.2))
        assert said(stays) == ("airing", None, True), minute
        assert (stays["open_wider"], stays["fresh_by"]) == (True, None), minute
        # No end, so nothing for the share that is replaced to tell.
        assert stays["settles"] is False, minute
        assert at(minute, room(minute, 1.2), settled=True)["settles"] is False, minute
    # Minutes that came back are measured from a reading the room kept
    # (`since`), and have the same two ends. From 3000 ppm behind a
    # window that takes 33 minutes, which leaves 681 ppm: the CO2 creeps
    # up to the 700 for an hour more, and the airing is done once 95% of
    # the air is replaced with the CO2 under the 785, at minute 103. For
    # a reading 15 ppm higher this window does not get to the 700 at all,
    # so the card has no minutes until that end is five minutes away, and
    # counts those down. It has no bar either: with 95% of the air
    # replaced, at minute 99, the CO2 is at 797 ppm.
    def back(minute, rate):
        """The step of minutes that came back with the reading of ten minutes ago."""
        since = (minute - 10.0, room(minute - 10, rate, 3000))
        return at(
            minute, room(minute, rate, 3000), 3000, since=since, fresh_by=140.0,
            readings=seen(minute, rate, 3000),
        )

    assert 420 + 475 * 33 / 60 == pytest.approx(681, abs=1)
    assert room(102, 60 / 33, 3000) > 785 > room(103, 60 / 33, 3000)
    assert (33 * math.log(20), room(99, 60 / 33, 3000)) == (pytest.approx(98.9, abs=0.05), pytest.approx(797, abs=1))
    creeping = back(95, 60 / 33)
    assert said(creeping) == ("airing", None, True)
    assert (creeping["settles"], creeping["replaced"]) == (False, 0.94)
    assert [said(back(minute, 60 / 33)) for minute in (98, 100, 102)] == [
        ("airing", left, False) for left in (5, 3, 1)
    ]
    assert said(back(103, 60 / 33)) == ("aired_enough", 0, False)
    # Behind the window that takes 50 minutes there is no such end,
    # however much of the air is replaced: no minutes at minute 160
    # either, with 96% of it replaced.
    endless = back(160, 1.2)
    assert said(endless) == ("airing", None, True)
    assert (endless["replaced"], endless["settles"]) == (0.96, False)
    # Nobody known to be in: nothing keeps the CO2 above where an airing
    # is done, and the minutes count to that as they did.
    assert said(at(120, room(120), who={})) == ("airing", 26, False)
    # Before the planned time is up the planned minutes are what is said.
    assert said(at(120, room(120), planned=150)) == ("airing", 30, False)
    # The sensor missed the start: how much of the air is replaced is then
    # worked out from the time, which no airing ends on.
    unseen = airing_progress(
        120, 30, replace(start, co2=None),
        Conditions(temperature=20, humidity=54, co2=room(120), outdoor_temperature=17),
        time_constant=20, targets=target, **someone,
    )
    assert said(unseen) == ("airing", 10, False) and unseen["replaced_from"] == "time"
    assert unseen["settles"] is False
    # Nothing known of the window either: no minutes, and nothing says
    # that too little fresh air comes in, as nothing shows that.
    blind = airing_progress(
        120, 30, replace(start, co2=None),
        Conditions(temperature=20, humidity=54, co2=room(120), outdoor_temperature=17),
        time_constant=None, targets=target, **someone,
    )
    assert said(blind) == ("airing", None, False)
    assert (blind["open_wider"], blind["fresh_late"], blind["fresh_by"]) == (False, False, None)
    assert blind["settles"] is False
    # In the heating season the minutes of such a window are those until
    # it closes for the warmth: the card counts down, and the bar has its
    # place beside the minutes as in any airing.
    warm = airing_progress(
        40, 30, replace(start, heating=True),
        Conditions(temperature=20, humidity=54, co2=room(40), outdoor_temperature=17, heating=True),
        time_constant=20, targets=target, **someone,
    )
    assert (warm["closes_first"], warm["remaining_minutes"], warm["open_wider"]) == (True, 20, True)
    assert (warm["unreachable"], warm["settles"]) == (False, False)
    # At twice the planned time it closes for the warmth, and the card
    # that says so has no bar.
    shut = airing_progress(
        60, 30, replace(start, heating=True),
        Conditions(temperature=20, humidity=54, co2=room(60), outdoor_temperature=17, heating=True),
        time_constant=20, targets=target, **someone,
    )
    assert (shut["state"], shut["close_reason"], shut["unfinished"]) == ("close_window", "long", True)
    assert (shut["remaining_minutes"], shut["settles"]) == (0, False)
    # A room nobody is in has none of this, however stuffy it was: nothing
    # keeps its CO2 up. From 8000 ppm the window has replaced 95% of the
    # air with 799 ppm left. Two minutes on it is at 779 ppm, under the
    # 785: the airing goes on, with the ten minutes to where it is done.
    def emptied(minute, first):
        return 420 + (first - 420) * math.exp(-minute / 40)

    assert (emptied(120, 8000), emptied(122, 8000)) == (pytest.approx(797, abs=1), pytest.approx(779, abs=1))
    going = at(122, emptied(122, 8000), 8000, who={})
    assert said(going) == ("airing", 10, False)
    assert (going["replaced"], going["open_wider"]) == (0.95, False)
    # Past what a window can be read from, the plan gives the minutes of
    # an empty room, as it did.
    assert emptied(165, 30000) == pytest.approx(898, abs=1)
    assert measured_time_constant(30000, emptied(165, 30000), 420, 165, 0) is None
    assert said(at(165, emptied(165, 30000), 30000, who={})) == ("airing", 11, False)


def test_the_readings_before_are_a_step_apart_and_one_the_co2_did_not_get_to_is_told_among_them():
    # The readings of the steps before the latest one: each the latest
    # that is a minute older than the one after it, newest first.
    before = advice_module._readings_before
    kept = [(float(minute), 1000.0 - minute) for minute in range(10)]
    assert before(kept, 9.0, 4) == [(8.0, 992.0), (7.0, 993.0), (6.0, 994.0), (5.0, 995.0)]
    # With or without the reading of now among them.
    assert before(kept[:-1], 9.0, 2) == [(8.0, 992.0), (7.0, 993.0)]
    # The room steps a few seconds early or late: a reading that is a
    # tenth of a minute short of a step older is a step older, and one
    # that is closer is not.
    assert advice_module.STEP_SLACK_MINUTES == 0.1
    assert before([(7.0, 3.0), (8.05, 2.0)], 9.0, 2) == [(8.05, 2.0), (7.0, 3.0)]
    assert before([(7.0, 3.0), (8.15, 2.0)], 9.0, 2) == [(7.0, 3.0), None]
    # Readings that are closer together than a step are not counted twice:
    # of a sensor that reports three times a minute, the steps before are
    # still a minute apart.
    often = [(third / 3, float(third)) for third in range(31)]
    assert [reading[0] for reading in before(often, 10.0, 3)] == [pytest.approx(9), pytest.approx(8), pytest.approx(7)]
    # Of a sensor that reports every five minutes, the reading before is
    # the report before.
    seldom = [(0.0, 5.0), (5.0, 4.0), (10.0, 3.0)]
    assert before(seldom, 12.0, 3) == [(10.0, 3.0), (5.0, 4.0), (0.0, 5.0)]
    # None where the room has no such reading.
    assert before([], 9.0, 2) == [None, None]
    assert before(kept[:2], 1.0, 3) == [(0.0, 1000.0), None, None]

    # What the CO2 changed by a minute over a few readings: the middle
    # one of the paces between every two of them.
    pace = advice_module._pace
    assert pace([]) is None
    assert pace([(0.0, 800.0)]) is None
    assert pace([(0.0, 800.0), (1.0, 790.0)]) == -10
    assert pace([(0.0, 800.0), (2.0, 790.0)]) == -5
    assert pace([(0.0, 800.0), (1.0, 815.0)]) == 15
    fall = [(float(minute), 1000.0 - 10 * minute) for minute in range(10)]
    assert pace(fall) == -10
    # One reading that is off does not move it, as it would the pace
    # between two readings a step apart.
    bumped = [(minute, co2 + (60 if minute == 5 else 0)) for minute, co2 in fall]
    assert pace(bumped) == -10
    assert pace(bumped[4:6]) == 50
    # Two readings of one minute have no pace between them.
    assert pace([(1.0, 800.0), (1.0, 790.0)]) is None

    # Behind a window that stays as it is the CO2 falls slower with every
    # minute. Here by 10 ppm a minute, to 910 at minute 9: from there the
    # next reading lies between 900, at the pace before, and 905, at half
    # of it. It may lie 30 ppm outside that, which is what two readings
    # may be off between them, and no further.
    off_side = advice_module._off_side
    assert (advice_module.PACE_READINGS, advice_module.PACE_KEPT) == (10, 0.5)
    assert 2 * CO2_WOBBLE_PPM == 30
    assert off_side((10.0, 900.0), fall) is None
    assert off_side((10.0, 870.0), fall) is None
    assert off_side((10.0, 869.0), fall) == "dip"
    # Above it the reading is held against each of those of the last
    # five minutes, from which the CO2 has gone on at half the pace at
    # the least. It sticks out when it does so above more than half of
    # them: two of the four here at 945 ppm, and three at 946.
    assert [910 - 5 * 1 + 30, 920 - 5 * 2 + 30, 930 - 5 * 3 + 30, 940 - 5 * 4 + 30] == [935, 940, 945, 950]
    assert off_side((10.0, 945.0), fall) is None
    assert off_side((10.0, 946.0), fall) == "spike"
    # The other way round where the CO2 was rising, by 10 ppm a minute to
    # 740: the next reading lies between 745 and 750.
    rise = [(float(minute), 700.0 + 10 * minute) for minute in range(5)]
    assert off_side((5.0, 780.0), rise) is None
    assert off_side((5.0, 781.0), rise) == "spike"
    assert off_side((5.0, 705.0), rise) is None
    assert off_side((5.0, 704.0), rise) == "dip"
    # Without two readings to take a pace from, the reading is taken as
    # it is. A dip is told from two.
    assert off_side((1.0, 500.0), []) is None
    assert off_side((1.0, 500.0), fall[:1]) is None
    assert off_side((2.0, 950.0), fall[:2]) is None
    assert off_side((2.0, 949.0), fall[:2]) == "dip"
    # A spike takes more than three: the pace between a few readings of
    # which most dipped would make one of every reading after them.
    assert off_side((3.0, 1100.0), fall[:3]) is None
    assert off_side((4.0, 1100.0), fall[:4]) == "spike"
    # Readings of five minutes ago or longer are not asked: what happened
    # since the report before of a sensor that reports now and then cannot
    # be told from a window that was opened wider.
    seldom = [(0.0, 1000.0), (5.0, 900.0)]
    assert off_side((9.9, 600.0), seldom) == "dip"
    assert off_side((10.0, 600.0), seldom) is None

    # Of a row of readings, each is held against those before it that the
    # CO2 got to. A dip or a spike of one, two or three readings: each of
    # them is one, and the first reading after it is none.
    off_trend = advice_module._off_trend
    assert off_trend([]) == []
    assert off_trend(fall) == [None] * 10
    for lasts in (1, 2, 3):
        low = [(minute, co2 - (100 if 5 <= minute < 5 + lasts else 0)) for minute, co2 in fall]
        assert off_trend(low) == [None] * 5 + ["dip"] * lasts + [None] * (5 - lasts), lasts
        high = [(minute, co2 + (100 if 5 <= minute < 5 + lasts else 0)) for minute, co2 in fall]
        assert off_trend(high) == [None] * 5 + ["spike"] * lasts + [None] * (5 - lasts), lasts
    # Four in a row are where the room is: none of them is off, and the
    # reading after them is held against these.
    low = [(minute, co2 - (100 if 5 <= minute < 9 else 0)) for minute, co2 in fall]
    assert off_trend(low[:8]) == [None] * 5 + ["dip"] * 3
    assert off_trend(low[:9]) == [None] * 9
    assert off_trend(low) == [None] * 9 + ["spike"]
    high = [(minute, co2 + (100 if 5 <= minute < 9 else 0)) for minute, co2 in fall]
    assert off_trend(high[:8]) == [None] * 5 + ["spike"] * 3
    assert off_trend(high) == [None] * 9 + ["dip"]
    # A dip and then a spike are not four in a row.
    mixed = [(minute, co2 + {5: -100, 6: -100, 7: 100, 8: 100}.get(minute, 0)) for minute, co2 in fall]
    assert off_trend(mixed) == [None] * 5 + ["dip", "dip", "spike", "spike", None]
    # A reading that is 45 ppm high is one the room may have read. The
    # next one lies further under it than the room fell, and is no dip:
    # it is where most of the readings before it lead. Held against that
    # one and the one before it alone, it would be.
    bumped = [(minute, co2 + (45 if minute == 8 else 0)) for minute, co2 in fall]
    assert off_trend(bumped) == [None] * 10
    assert off_side(bumped[9], bumped[7:9]) == "dip"

    # Minutes that were counted run to where an airing is done when there
    # are any and the window gets the CO2 there.
    gets_there = advice_module._gets_there
    assert gets_there((12.0, False)) is True
    assert gets_there((0.0, False)) is True
    assert gets_there((12.0, True)) is False
    assert gets_there((None, True)) is False
    assert gets_there((None, False)) is False

    # An earlier reading that dipped is taken as what it dipped from: the
    # lower of the highest readings within three steps on either side. A
    # reading of a fall has nothing higher after it, and is what it is.
    without_dip = advice_module._without_dip
    fall = [(float(minute), 1000.0 - 10 * minute) for minute in range(12)]
    assert [without_dip(fall, reading) for reading in fall] == [co2 for _, co2 in fall]
    for lasts in (1, 2, 3):
        low = [(minute, co2 - (100 if 5 <= minute < 5 + lasts else 0)) for minute, co2 in fall]
        after = fall[5 + lasts][1]
        assert [without_dip(low, reading) for reading in low[5 : 5 + lasts]] == [after] * lasts
        rest = low[:5] + low[5 + lasts :]
        assert [without_dip(low, reading) for reading in rest] == [co2 for _, co2 in rest]
    # Of four low readings in a row the first has no higher one within
    # three steps after it and the last has none before it: those stay
    # low, and say that the CO2 was there.
    low = [(minute, co2 - (100 if 5 <= minute < 9 else 0)) for minute, co2 in fall]
    assert [co2 for _, co2 in low[5:9]] == [850.0, 840.0, 830.0, 820.0]
    assert [without_dip(low, reading) for reading in low[5:9]] == [850.0, 910.0, 910.0, 850.0]
    # The oldest readings the room has kept do not have three steps before
    # them any more. What they dipped from may be gone with those: they
    # are taken as the highest within three steps after them.
    low = [(minute, co2 - (100 if 5 <= minute < 8 else 0)) for minute, co2 in fall]
    for first in (5, 6, 7):
        kept = low[first:]
        assert [without_dip(kept, reading) for reading in kept[: 8 - first]] == [920.0] * (8 - first), first
        assert [without_dip(kept, reading) for reading in kept[8 - first :]] == [co2 for _, co2 in kept[8 - first :]]
    # With all three steps before it still there, the first reading of
    # the dip has the reading it dipped from among them.
    assert without_dip(low[2:], low[5]) == 920.0
    assert without_dip(low[4:], low[4]) == 960.0


def test_an_airing_that_was_done_stays_done_while_the_air_is_fine():
    # One person behind a window that takes 20 minutes, 45 minutes into an
    # airing of half an hour. At 700 ppm the airing is done, at 701 not.
    start = Conditions(temperature=20, humidity=55, co2=1500, outdoor_temperature=17)
    someone = {"people": 1.0, "present": 1.0, "volume": 40.0}

    def at(co2, **more):
        now = Conditions(temperature=20, humidity=54, co2=co2, outdoor_temperature=17)
        progress = airing_progress(45, 30, start, now, time_constant=20, targets={"co2": 650}, **more)
        return progress["state"], progress["remaining_minutes"]

    assert at(700.0, **someone) == ("aired_enough", 0)
    assert at(701.0, **someone)[0] == "airing"
    # An airing that was done at an earlier step stays done until the CO2
    # lies above the range where the air is fine, which ends at 800 ppm,
    # at four readings in a row: this one and those of the three steps
    # before it.
    assert AirSettings().co2_good == 800

    def after(*before, co2, **who):
        readings = [(42.0 + step, value) for step, value in enumerate(before)] + [(45.0, co2)]
        return at(co2, ended=True, readings=readings, **who)

    for co2 in (701.0, 750.0, 799.0):
        assert after(900.0, 900.0, 900.0, co2=co2, **someone) == ("aired_enough", 0), co2
        assert after(900.0, 900.0, 900.0, co2=co2) == ("aired_enough", 0), co2
    for co2 in (800.0, 900.0, 2000.0):
        for before in ((799.0, 900.0, 900.0), (900.0, 799.0, 900.0), (900.0, 900.0, 799.0)):
            assert after(*before, co2=co2, **someone) == ("aired_enough", 0), (co2, before)
            assert after(*before, co2=co2) == ("aired_enough", 0), (co2, before)
        assert after(800.0, 800.0, 800.0, co2=co2, **someone)[0] == "airing", co2
        assert after(800.0, 800.0, 800.0, co2=co2)[0] == "airing", co2
    # With fewer readings before it, each of those there are is asked.
    assert at(900.0, ended=True, readings=[(44.0, 799.0), (45.0, 900.0)], **someone) == ("aired_enough", 0)
    assert at(900.0, ended=True, readings=[(44.0, 800.0), (45.0, 900.0)], **someone)[0] == "airing"
    # Where the caller gives none, the reading of now says it alone.
    for co2, state in ((701.0, "aired_enough"), (799.0, "aired_enough"), (800.0, "airing"), (900.0, "airing")):
        assert at(co2, ended=True, **someone)[0] == state, co2
        assert at(co2, ended=True)[0] == state, co2
    # A sensor that reports now and then has no reading of the last
    # minutes: its report before is asked in their place, and only that
    # one. Such an airing stays done until two reports in a row lie above
    # the range.
    for before, state in (((700.0, 700.0), "aired_enough"), ((800.0, 799.0), "aired_enough"), ((700.0, 800.0), "airing")):
        seldom = [(35.0, before[0]), (40.0, before[1]), (45.0, 900.0)]
        assert at(900.0, ended=True, readings=seldom, **someone)[0] == state, before
        assert at(900.0, ended=True, readings=seldom)[0] == state, before
    assert at(900.0, ended=True, readings=[(35.0, 700.0), (40.5, 700.0), (45.0, 900.0)], **someone)[0] == "aired_enough"
    assert at(900.0, ended=True, readings=[(35.0, 700.0), (40.5, 800.0), (45.0, 900.0)], **someone)[0] == "airing"
    # A room that has its readings from minute 43 only, as after a
    # restart of Home Assistant that lost the ones before, has too few
    # to say that the CO2 came back up: the airing stays done whatever
    # they are, until the room has followed the CO2 for five minutes.
    for co2 in (800.0, 900.0, 2000.0):
        few = [(43.0, co2), (44.0, co2), (45.0, co2)]
        assert at(co2, ended=True, readings=few, followed_from=43.0, **someone) == ("aired_enough", 0), co2
        assert at(co2, ended=True, readings=few, followed_from=43.0) == ("aired_enough", 0), co2
        five = [(40.0 + step, co2) for step in range(6)]
        assert at(co2, ended=True, readings=five, followed_from=40.0, **someone)[0] == "airing", co2
        assert at(co2, ended=True, readings=five, followed_from=40.0)[0] == "airing", co2
    # An airing that was not done is not held to be.
    assert after(700.0, 700.0, 700.0, co2=750.0, **someone)[0] == "aired_enough"
    assert at(750.0, readings=[(42.0, 700.0), (43.0, 700.0), (44.0, 700.0), (45.0, 750.0)], **someone)[0] == "airing"
    # It was done on what the sensors read: nothing is held for a room
    # whose other reading is not where it should be.
    damp = {"co2": 650, "absolute_humidity": 7.0}
    now = Conditions(temperature=20, humidity=54, co2=750.0, outdoor_temperature=17)
    held = airing_progress(45, 30, start, now, time_constant=20, targets=damp, outdoor_absolute=5.0, ended=True)
    assert absolute_humidity(20, 54) > 7.5
    assert held["state"] == "airing"


def test_the_bar_is_for_an_airing_that_only_waits_for_its_co2():
    # One person behind a window that takes 40 minutes, an hour into an
    # airing of half an hour: no minutes, and the bar. The share of the
    # air that is replaced says how far along the airing is.
    start = Conditions(temperature=20, humidity=55, co2=1500, outdoor_temperature=17)
    someone = {"people": 1.0, "present": 1.0, "volume": 40.0}
    now = Conditions(temperature=20, humidity=54, co2=co2_after_presence(1500, 1, 40, 60, 1.5), outdoor_temperature=17)

    def at(targets, **more):
        return airing_progress(60, 30, start, now, time_constant=20, targets=targets, settled=True, **more, **someone)

    alone = at({"co2": 650})
    assert (alone["state"], alone["unreachable"], alone["settles"]) == ("airing", True, True)
    # The room is aired for its humidity as well, and that is not where it
    # should be: the share of the air says nothing of when it will be, and
    # the card has no bar.
    assert absolute_humidity(20, 54) == pytest.approx(9.3, abs=0.1)
    damp = at({"co2": 650, "absolute_humidity": 7.0}, outdoor_absolute=5.0)
    assert (damp["state"], damp["unreachable"], damp["settles"]) == ("airing", True, False)
    # With the humidity reached the CO2 is the one reading the airing
    # waits for, and the bar is back.
    dry = at({"co2": 650, "absolute_humidity": 10.0}, outdoor_absolute=5.0)
    assert (dry["state"], dry["unreachable"], dry["settles"]) == ("airing", True, True)


def test_a_window_that_closes_as_the_advice_planned_is_routine():
    # The planned time or its limit is reached, or the outdoor air no
    # longer dries the room: nothing went wrong.
    for reason in ("limit", "brief", "humid"):
        assert routine_close(reason, None) is True, reason
        assert routine_close(reason, {"unfinished": False}) is True, reason
    # The heating season ends an airing that ran past its time before the
    # air is fresh, in this room or in a room at the same window: the card
    # counted down to that.
    assert routine_close("long", {"unfinished": True}) is True
    assert routine_close("long", {"unfinished": False, "unfinished_for": ["Study"]}) is True
    # A window that was left open after the air got fresh was forgotten.
    for airing in (None, {}, {"unfinished": False}, {"unfinished": False, "unfinished_for": []}):
        assert routine_close("long", airing) is False, airing
    # The other reasons are about what the open window does to the room.
    for reason in ("cooled", "heat", "not_cooler", None):
        assert routine_close(reason, {"unfinished": True, "unfinished_for": ["Study"]}) is False, reason


def test_a_reading_that_goes_up_and_down_a_little_does_not_move_the_end_away(monkeypatch):
    # One person in 40 m3 behind a window that takes 30 minutes for the air
    # of the room. They settle at 657 ppm, under the 700 at which the airing
    # is done, and it gets there after 90 minutes. That close to where it
    # settles the CO2 falls slowly: near the end a reading 10 ppm higher is
    # counted to be done seven minutes later.
    start = Conditions(temperature=20, humidity=55, co2=1500, outdoor_temperature=17)
    target = {"co2": 650}
    someone = {"people": 1.0, "present": 1.0, "volume": 40.0}
    assert 420 + 475 * 30 / 60 == pytest.approx(657, abs=1)

    def replay(people, rate, wobble, seed, steps=1, bell=False):
        """The steps of an airing whose readings go up and down, as a room keeps them.

        `wobble` is how far a reading may lie off, or how far most do when
        they spread like a `bell`. `steps` is the number of readings a minute.
        """
        noise = random.Random(seed)
        kept, late, said = None, False, []
        for step in range(1, 150 * steps + 1):
            minute = step / steps
            off = noise.gauss(0.0, wobble) if bell else noise.uniform(-wobble, wobble)
            co2 = co2_after_presence(1500, people, 40, minute, rate) + off
            now = Conditions(temperature=20, humidity=54, co2=co2, outdoor_temperature=17)
            progress = airing_progress(
                minute, 30, start, now, time_constant=20, targets=target, fresh_by=kept, fresh_late=late, **someone
            )
            if progress["fresh_by"] is not None:
                kept = progress["fresh_by"] if kept is None else min(kept, progress["fresh_by"])
            late = progress["fresh_late"]
            said.append((minute, progress["state"], progress["unreachable"], progress["remaining_minutes"]))
            if progress["state"] != "airing":
                break
        return said

    def changes(said):
        """How often the card went from minutes to none or back, past the planned time."""
        told = [unreachable for minute, _, unreachable, _ in said[:-1] if minute >= 30]
        return sum(1 for before, after in zip(told, told[1:]) if before != after)

    # Readings without any wobble: 60 minutes at the half hour, 1 at the last.
    clean = replay(1, 2.0, 0.0, 0)
    assert [clean[29][3], clean[88][3]] == [60, 1]
    assert clean[-1][:2] == (90, "aired_enough")
    assert not any(unreachable for _, _, unreachable, _ in clean)
    # Readings that go 10 ppm up and down, twenty-five times over: the card
    # never says that too little fresh air comes in, has minutes at every
    # step, and the airing is done around its ninetieth minute.
    for seed in range(25):
        said = replay(1, 2.0, 10.0, seed)
        assert not any(unreachable for _, _, unreachable, _ in said), seed
        assert all(left is not None for _, _, _, left in said[:-1]), seed
        assert said[-1][1] == "aired_enough" and 83 <= said[-1][0] <= 97, (seed, said[-1])
    # The same of readings that spread like those of a real sensor do, most
    # of them within 5 ppm, at one reading a minute and at four.
    for steps in (1, 4):
        for seed in range(25):
            said = replay(1, 2.0, 5.0, seed, steps, bell=True)
            assert not any(unreachable for _, _, unreachable, _ in said), (steps, seed)
            assert said[-1][1] == "aired_enough" and 78 <= said[-1][0] <= 97, (steps, seed, said[-1])
    # One and a half person behind a window of 20 minutes settle at 657 ppm
    # as well. The count of one person is too short for them at first, and
    # catches up: no word about the window, and done around the hour.
    for seed in range(25):
        said = replay(1.5, 3.0, 10.0, seed)
        assert not any(unreachable for _, _, unreachable, _ in said), seed
        assert said[-1][1] == "aired_enough" and 52 <= said[-1][0] <= 66, (seed, said[-1])
    # Two people behind that window settle at 737 ppm, over the 700: with
    # the same wobble the card says so from between minute 40 and 56, keeps
    # saying it, and the airing is done once nearly all of the air is
    # replaced, between minute 100 and 112.
    for seed in range(25):
        said = replay(2, 3.0, 10.0, seed)
        switched = [minute for minute, _, unreachable, _ in said if unreachable]
        assert switched and 40 <= switched[0] <= 56, (seed, switched[:1])
        assert changes(said) == 1, seed
        assert said[-1][1] == "aired_enough" and 100 <= said[-1][0] <= 112, (seed, said[-1])
    # One person behind a window of 50 minutes settles at 816 ppm, above
    # the range where the air is fine: the card says so from the end of the
    # planned time, and no reading that lies a little low ends the airing.
    for seed in range(25):
        said = replay(1, 1.2, 10.0, seed)
        assert all(unreachable for minute, _, unreachable, _ in said if minute >= 30), seed
        assert said[-1][:2] == (150, "airing"), seed
    # Without the allowance for the sensor most of the airings of one
    # person would have said it, for a window that does get the air fresh.
    monkeypatch.setattr(advice_module, "CO2_WOBBLE_PPM", 0.0)
    flagged = sum(
        any(unreachable for _, _, unreachable, _ in replay(1, 2.0, 10.0, seed)) for seed in range(25)
    )
    assert flagged >= 20, flagged


def test_a_co2_that_does_not_get_fresh_leaves_no_minutes_for_another_reading_either():
    # One person in 40 m3 behind a window that takes 40 minutes for the air
    # of the room: they settle at 737 ppm, and the airing is done at 700.
    # The room is aired for its humidity as well, which is three minutes
    # from where it is done.
    start = Conditions(temperature=20, humidity=60, co2=1500, outdoor_temperature=14)
    targets = {"co2": 650, "absolute_humidity": 7.0}
    someone = {"people": 1.0, "present": 1.0, "volume": 40.0}
    assert 420 + 475 * 40 / 60 == pytest.approx(737, abs=1)

    def reading(heating=False, **values):
        return Conditions(**{
            "temperature": 20, "humidity": 51, "co2": co2_after_presence(1500, 1, 40, 15, 1.5),
            "outdoor_temperature": 14, "heating": heating, **values,
        })

    def judge(now, **values):
        return airing_progress(
            15, 11, replace(start, heating=now.heating), now, time_constant=7,
            targets=targets, outdoor_absolute=5.0, **{**someone, **values},
        )

    # With fresh air in the room the humidity has the say: three minutes.
    dry_soon = judge(reading(co2=600))
    assert (dry_soon["state"], dry_soon["extended"]) == ("airing", True)
    assert (dry_soon["remaining_minutes"], dry_soon["unreachable"], dry_soon["open_wider"]) == (3, False, False)
    # With a CO2 that this window does not get down, those three minutes
    # are not the airing's: it would not be done when they are over. No
    # minutes, and what to do about the window.
    stuck = judge(reading())
    assert (stuck["state"], stuck["extended"]) == ("airing", True)
    assert (stuck["remaining_minutes"], stuck["unreachable"], stuck["closes_first"]) == (None, True, False)
    assert stuck["open_wider"] is True
    # While the heating is on the window closes at twice the planned time,
    # seven minutes on. Those are the minutes, not the three of the
    # humidity: the card says that the window closes after them, and that
    # opening it wider is what helps until then.
    warm = judge(reading(heating=True))
    assert (warm["state"], warm["extended"]) == ("airing", True)
    assert (warm["remaining_minutes"], warm["unreachable"], warm["closes_first"]) == (7, False, True)
    assert warm["open_wider"] is True
    # Fresh air and the heating on: the three minutes of the humidity come
    # before the window closes, and are what is said.
    soon = judge(reading(heating=True, co2=600))
    assert (soon["remaining_minutes"], soon["unreachable"], soon["closes_first"]) == (3, False, False)
    assert soon["open_wider"] is False
    # A CO2 that is only estimated and still asks: the same. A window of an
    # hour and a half does not get the estimate under where it keeps the
    # window open; one of an hour does, in 46 minutes.
    guessed = reading(co2=1400, co2_estimated=True)
    for constant, minutes, cannot in ((60, 46, False), (90, None, True)):
        estimate = airing_progress(
            15, 11, replace(start, co2=None), guessed, time_constant=constant,
            targets=targets, outdoor_absolute=5.0, **someone,
        )
        assert (estimate["state"], estimate["extended"]) == ("airing", True), constant
        assert (estimate["remaining_minutes"], estimate["unreachable"]) == (minutes, cannot), constant


def test_while_the_heating_is_on_the_minutes_end_where_the_window_closes():
    # One person in 40 m3. The plan took the window for one of 7 minutes
    # and gave the airing 11; the readings show one of 20. The heating is
    # on, so the window closes at twice the planned time, minute 22.
    start = Conditions(temperature=20, humidity=50, co2=1500, outdoor_temperature=14, heating=True)
    target = {"co2": 650}
    someone = {"people": 1.0, "present": 1.0, "volume": 40.0}

    def reading(minute, constant=20.0, heating=True):
        return Conditions(
            temperature=19.5, humidity=50, co2=co2_after_presence(1500, 1, 40, minute, 60 / constant),
            outdoor_temperature=14, heating=heating,
        )

    assert reading(15).co2 == pytest.approx(1014, abs=1)
    # Fresh air would take 26 more minutes at minute 15. The card does not
    # promise minutes the heating will not give: it says the 7 until the
    # window closes, and that they are those.
    progress = airing_progress(15, 11, start, reading(15), time_constant=7, targets=target, **someone)
    assert (progress["state"], progress["close_reason"], progress["extended"]) == ("airing", None, True)
    assert (progress["closes_first"], progress["remaining_minutes"], progress["unreachable"]) == (True, 7, False)
    # This window would get the air fresh, given the time: nothing about
    # opening it wider.
    assert progress["open_wider"] is False
    # They count down to the minute the window closes.
    said = {
        minute: airing_progress(minute, 11, start, reading(minute), time_constant=7, targets=target, **someone)
        for minute in (11, 21, 22)
    }
    assert [(said[minute]["closes_first"], said[minute]["remaining_minutes"]) for minute in (11, 21)] == [(True, 11), (True, 1)]
    assert (said[22]["state"], said[22]["close_reason"], said[22]["closes_first"]) == ("close_window", "long", False)
    # It closes with the air not fresh yet, which the card then says. A
    # window that was left open after the air got fresh has none of that.
    assert [said[minute]["unfinished"] for minute in (11, 21, 22)] == [True, True, True]
    forgotten = airing_progress(
        22, 11, start, replace(reading(22), co2=600), time_constant=7, targets=target, **someone
    )
    assert (forgotten["state"], forgotten["close_reason"], forgotten["unfinished"]) == ("close_window", "long", False)
    # Without heating nothing closes it: the minutes are those to fresh air.
    off = replace(start, heating=False)
    mild = airing_progress(15, 11, off, reading(15, heating=False), time_constant=7, targets=target, **someone)
    assert (mild["closes_first"], mild["remaining_minutes"], mild["unreachable"]) == (False, 26, False)
    # Fresh before the window closes: the minutes to fresh air, as always.
    sooner = airing_progress(11, 11, start, reading(11, 9.0), time_constant=7, targets=target, **someone)
    assert (sooner["extended"], sooner["closes_first"], sooner["remaining_minutes"]) == (True, False, 4)
    # Fresh at the minute the window closes is fresh: the minutes are
    # those to fresh air, and one minute more are those until it closes.
    just = airing_progress(15, 11, start, reading(15, 12.8), time_constant=7, targets=target, **someone)
    assert (just["closes_first"], just["remaining_minutes"]) == (False, 7)
    late = airing_progress(15, 11, start, reading(15, 13.2), time_constant=7, targets=target, **someone)
    assert (late["closes_first"], late["remaining_minutes"]) == (True, 7)
    assert mild["remaining_minutes"] > late["remaining_minutes"]
    # A window that does not get the air fresh at all with that person in
    # says so where nothing closes it. With the heating on it closes before
    # that matters: the minutes until then, and not what cannot be.
    slow = reading(15, 60.0)
    stuck = airing_progress(15, 11, off, replace(slow, heating=False), time_constant=7, targets=target, **someone)
    assert (stuck["unreachable"], stuck["closes_first"], stuck["remaining_minutes"]) == (True, False, None)
    warm = airing_progress(15, 11, start, slow, time_constant=7, targets=target, **someone)
    assert (warm["unreachable"], warm["closes_first"], warm["remaining_minutes"]) == (False, True, 7)
    # That too little fresh air comes in is still said, apart from the
    # minutes: the card adds to open the window wider.
    assert (stuck["open_wider"], warm["open_wider"]) == (True, True)
    # An estimate that still asks: the same.
    guessed = Conditions(temperature=19.5, humidity=54, co2=1262, co2_estimated=True, outdoor_temperature=14, heating=True)
    estimate = airing_progress(12, 11, replace(start, co2=None), guessed, time_constant=60, targets=target, **someone)
    assert (estimate["extended"], estimate["closes_first"], estimate["remaining_minutes"]) == (True, True, 10)
    # However short the plan, the window gets ten minutes in all.
    short = airing_progress(4, 3, start, replace(reading(4), co2=1300), time_constant=7, targets=target, **someone)
    assert (short["extended"], short["closes_first"], short["remaining_minutes"]) == (True, True, 6)
    # A plan that was kept short for the warmth ends at its time, as before:
    # nothing is left to count.
    limited = airing_progress(
        11, 11, start, reading(11), time_constant=7, targets=target, limited_by="temperature", **someone
    )
    assert (limited["state"], limited["close_reason"], limited["closes_first"]) == ("close_window", "limit", False)
    # Before the planned time is up the planned minutes are what is said.
    early = airing_progress(6, 11, start, reading(6), time_constant=7, targets=target, **someone)
    assert (early["extended"], early["closes_first"], early["remaining_minutes"]) == (False, False, 5)
    assert early["unfinished"] is False
    # Also behind the window that is too slow: nothing is said about it
    # until the planned time is up, with the heating on or off.
    for heating in (True, False):
        soon = airing_progress(
            6, 11, replace(start, heating=heating), reading(6, 60.0, heating), time_constant=7, targets=target, **someone
        )
        assert (soon["extended"], soon["remaining_minutes"]) == (False, 5), heating
        assert (soon["unreachable"], soon["open_wider"], soon["unfinished"]) == (False, False, False), heating
    # An airing without a planned time has no minutes that could run past
    # anything: it says none, as before.
    untimed = airing_progress(12, None, start, reading(12), time_constant=7, targets=target, **someone)
    assert (untimed["state"], untimed["extended"]) == ("airing", False)
    assert (untimed["closes_first"], untimed["remaining_minutes"]) == (False, None)


def test_the_planned_time_does_not_end_an_airing_whose_estimate_still_asks():
    # A room in use behind a slow window. Its CO2 is an estimate, so the
    # planned half hour decides. At the end of it the estimate is still
    # where the room would ask for air again soon after the window closes.
    start = Conditions(temperature=20, humidity=55, outdoor_temperature=17)
    stuffy = Conditions(temperature=20, humidity=54, co2=1262, co2_estimated=True, outdoor_temperature=17)
    target = {"co2": 650}
    early = airing_progress(20, 30, start, stuffy, time_constant=60, targets=target)
    assert (early["state"], early["extended"], early["remaining_minutes"]) == ("airing", False, 10)
    progress = airing_progress(30, 30, start, stuffy, time_constant=60, targets=target, limited_by="maximum")
    # Not done, and not closed either: it is not the heating season.
    assert (progress["state"], progress["close_reason"]) == ("airing", None)
    assert (progress["extended"], progress["timed"], progress["unmeasured"]) == (True, False, False)
    # For how long: until the estimate is under where it stops asking.
    # Nobody is known to be in this room, so it falls as an empty room does:
    # from 1262 to 1130 ppm behind a window that takes an hour.
    assert progress["remaining_minutes"] == math.ceil(60 * math.log((1262 - 420) / (1130 - 420))) == 11
    assert progress["unreachable"] is False
    # It keeps asking down to where a room that asked stops asking, a little
    # under the level that asks. From there the clock calls it done, and
    # says that it is the clock.
    assert need_score(1140, 800, 1200, 1600) >= advice_module.hold_levels(AirSettings())["co2"]
    assert need_score(1120, 800, 1200, 1600) < advice_module.hold_levels(AirSettings())["co2"]
    for co2, state in ((1600, "airing"), (1200, "airing"), (1140, "airing"), (1120, "aired_enough"), (700, "aired_enough")):
        progress = airing_progress(45, 30, start, replace(stuffy, co2=co2), time_constant=60, targets=target)
        assert progress["state"] == state, co2
        assert progress["timed"] is (state == "aired_enough"), co2
        assert progress["extended"] is (state == "airing"), co2
        assert progress["judged"] is False, co2

    # The same for a sensor that measured the start and went quiet since:
    # what the airing made of its last reading is the estimate.
    measured_start = replace(start, co2=1500)
    progress = airing_progress(30, 30, measured_start, stuffy, time_constant=60, targets=target)
    assert (progress["state"], progress["extended"], progress["unmeasured"]) == ("airing", True, True)
    progress = airing_progress(30, 30, measured_start, replace(stuffy, co2=1100), time_constant=60, targets=target)
    assert (progress["state"], progress["extended"], progress["unmeasured"]) == ("aired_enough", False, True)
    # A reading that stands in for a missed one is a measurement and goes by
    # its target, like any reading.
    held = replace(stuffy, co2_held=True)
    progress = airing_progress(30, 30, measured_start, held, time_constant=60, targets=target)
    assert (progress["state"], progress["extended"], progress["unmeasured"]) == ("airing", True, False)
    assert progress["remaining_minutes"] is not None

    # The level it counts to is the lowest CO2 that still asks.
    level = advice_module._value_at_need(advice_module.hold_levels(AirSettings())["co2"], 800, 1200, 1600)
    assert level == pytest.approx(1130)
    for need in (10, 30, 50, 60, 75, 90):
        edge = advice_module._value_at_need(need, 800, 1200, 1600)
        assert need_score(edge + 0.01, 800, 1200, 1600) == need
        assert need_score(edge - 0.5, 800, 1200, 1600) == need - 1

    # An airing for something else is not kept open by an estimate, nor one
    # that had nothing to reach.
    assert airing_progress(30, 30, start, stuffy, time_constant=60)["state"] == "aired_enough"
    damp = airing_progress(30, 30, start, replace(stuffy, humidity=40), time_constant=60, targets={"absolute_humidity": 9.0})
    assert damp["state"] == "aired_enough"
    # Also when its humidity went quiet and the clock ends it: that airing
    # was not for the CO2.
    quiet = airing_progress(30, 30, start, replace(stuffy, humidity=None), time_constant=60, targets={"absolute_humidity": 9.0})
    assert (quiet["state"], quiet["unmeasured"]) == ("aired_enough", True)

    # In the heating season the limits end it, as they end an airing that is
    # measured: a time that was kept short closes the window at its end.
    heated = replace(stuffy, heating=True)
    for limit in ("maximum", "temperature"):
        progress = airing_progress(30, 30, start, heated, time_constant=60, targets=target, limited_by=limit)
        assert (progress["state"], progress["close_reason"]) == ("close_window", "limit"), limit
    # One that was not kept short runs on to twice its time, and no longer.
    progress = airing_progress(12, 12, start, heated, time_constant=60, targets=target)
    assert (progress["state"], progress["extended"]) == ("airing", True)
    progress = airing_progress(24, 12, start, heated, time_constant=60, targets=target)
    assert (progress["state"], progress["close_reason"]) == ("close_window", "long")
    # Advised briefly: the planned time ends it, as the message said.
    progress = airing_progress(5, 5, start, stuffy, time_constant=60, targets=target, brief="humid")
    assert (progress["state"], progress["close_reason"]) == ("close_window", "brief")
    # Under the level, each of these is done by the clock as it was.
    low = replace(heated, co2=1000)
    assert airing_progress(30, 30, start, low, time_constant=60, targets=target, limited_by="maximum")["state"] == "aired_enough"
    assert airing_progress(5, 5, start, replace(stuffy, co2=1000), time_constant=60, targets=target, brief="humid")["state"] == "aired_enough"


def test_an_airing_with_nothing_to_reach_is_measured_only_by_a_fresh_co2_reading():
    # A routine airing: no target, only the planned time.
    start = Conditions(temperature=20, humidity=50, outdoor_temperature=6)
    now = Conditions(temperature=19.5, humidity=48, outdoor_temperature=6)
    progress = airing_progress(4, 6, start, now, time_constant=4)
    assert progress["state"] == "airing"
    assert progress["timed"] is False
    progress = airing_progress(6, 6, start, now, time_constant=4)
    # The clock ended it and no reading says the air is fresh.
    assert progress["state"] == "aired_enough"
    assert progress["timed"] is True and progress["judged"] is False
    assert progress["unmeasured"] is False
    # A CO2 reading in the good range says it.
    fresh = Conditions(temperature=19.5, humidity=48, co2=620, outdoor_temperature=6)
    aired = Conditions(temperature=20, humidity=50, co2=700, outdoor_temperature=6)
    progress = airing_progress(6, 6, aired, fresh, time_constant=4)
    assert progress["state"] == "aired_enough"
    assert progress["timed"] is False and progress["judged"] is True
    # One estimated from presence does not, nor one above the good range.
    for co2, estimated in ((620, True), (900, False)):
        now = Conditions(temperature=19.5, humidity=48, co2=co2, co2_estimated=estimated, outdoor_temperature=6)
        progress = airing_progress(6, 6, start, now, time_constant=4)
        assert progress["state"] == "aired_enough"
        assert progress["timed"] is True and progress["judged"] is False


def test_a_still_day_still_moves_some_air():
    calm = Conditions(temperature=20, outdoor_temperature=20, wind_speed=0.0)
    breeze = Conditions(temperature=20, outdoor_temperature=20, wind_speed=advice_module.MIN_WIND_M_S)
    minutes = advice_module.exchange_minutes(BEDROOM, calm)
    assert minutes is not None
    assert minutes == advice_module.exchange_minutes(BEDROOM, breeze)


def test_the_mould_need_follows_the_day_not_a_shower():
    shower = Conditions(
        temperature=20, humidity=88, outdoor_temperature=0, outdoor_humidity=90,
        day_absolute_humidity=7.0,
    )
    advice = evaluate(shower, BEDROOM)
    # The peak asks for air through the humidity score, not the mould one.
    assert advice.scores["mould"] == need_score(
        advice.surface_humidity_day, *advice_module.MOULD_ANCHORS
    )
    assert advice.reason != "mould"



def test_a_dry_room_is_not_asked_to_air_for_the_mould_risk_of_the_day():
    # Damp for most of the day, but dry now: airing has nothing left to dry.
    dry_now = Conditions(
        temperature=20, humidity=45, outdoor_temperature=0, outdoor_humidity=90,
        day_absolute_humidity=11.0,
    )
    advice = evaluate(dry_now, BEDROOM)
    assert advice.mould_level == "high"
    assert advice.recommended is False
    assert advice.state == "ok"
    # Still damp now: the same risk does ask for air.
    damp_now = Conditions(
        temperature=20, humidity=70, outdoor_temperature=0, outdoor_humidity=90,
        day_absolute_humidity=11.0,
    )
    advice = evaluate(damp_now, BEDROOM)
    assert advice.recommended is True
    assert advice.reason == "mould"
    # Dry now while the air outside is damper: no "wait before airing"
    # either, the mould risk of earlier that day is no reason for anything.
    humid_outside = Conditions(
        temperature=20, humidity=45, outdoor_temperature=16, outdoor_humidity=95,
        outdoor_mean_temperature=0, day_absolute_humidity=11.0,
    )
    advice = evaluate(humid_outside, BEDROOM)
    assert advice.effect == "moistens"
    assert advice.mould_level == "high"
    assert advice.state == "ok"
    assert "mould" not in advice.blocked


def test_the_mould_risk_waits_for_hours_of_history():
    first_hours = Conditions(
        temperature=20, humidity=70, outdoor_temperature=0, outdoor_humidity=90,
        day_absolute_humidity=11.0, day_hours=3,
    )
    advice = evaluate(first_hours, BEDROOM)
    # One shower in the first hours is not a damp day.
    assert advice.mould_level is None
    assert "mould" not in advice.scores
    advice = evaluate(replace(first_hours, day_hours=8.4), BEDROOM)
    assert advice.mould_level == "high"
    # Said in hours until a whole day is known.
    assert advice.day_hours == 8
    assert advice.as_dict()["day_hours"] == 8
    advice = evaluate(replace(first_hours, day_hours=30), BEDROOM)
    assert advice.day_hours == 24


def test_a_room_that_asks_for_air_keeps_asking_until_clearly_better():
    def asks(co2, was_recommended):
        conditions = Conditions(temperature=20, humidity=50, co2=co2, outdoor_temperature=5, outdoor_humidity=85)
        return evaluate(conditions, BEDROOM, was_recommended=was_recommended).recommended

    assert asks(1210, False) is True
    assert asks(1190, False) is False
    # Once asked, a reading just under the limit does not undo it.
    assert asks(1190, True) is True
    assert asks(1130, True) is True
    assert asks(1100, True) is False


def test_humidity_and_heat_that_hover_around_the_limit_keep_asking_until_clearly_better():
    def asks(was_recommended, humidity):
        # Mild outside, so the coldest wall is no reason by itself.
        conditions = Conditions(
            temperature=20, humidity=humidity, co2=600, outdoor_temperature=15, outdoor_humidity=50
        )
        advice = evaluate(conditions, BEDROOM, was_recommended=was_recommended)
        assert advice.scores["mould"] < 50
        return advice.recommended

    # Humidity, target 60: asks from 68 percent, then keeps asking down to 64.
    assert asks(False, humidity=68.2) is True
    assert asks(False, humidity=67.5) is False
    assert asks(True, humidity=66.5) is True
    assert asks(True, humidity=64.2) is True
    assert asks(True, humidity=63.5) is False
    # Cooling from 24 degrees: asks from 26, then keeps asking down to 25.
    def cools(temperature, was_recommended):
        conditions = Conditions(
            temperature=temperature, humidity=50, co2=600, outdoor_temperature=15, outdoor_humidity=60
        )
        return evaluate(conditions, BEDROOM, was_recommended=was_recommended).recommended

    assert cools(26.1, False) is True
    assert cools(25.6, False) is False
    assert cools(25.6, True) is True
    assert cools(25.1, True) is True
    assert cools(24.8, True) is False


def test_a_request_keeps_asking_only_for_what_it_asked_for():
    # Stale and a little warm: the request is for fresh air.
    warm = Conditions(temperature=25.5, humidity=50, co2=1300, outdoor_temperature=20, outdoor_humidity=60)
    first = evaluate(warm, BEDROOM)
    assert first.asking == ["co2"]
    # The warmth is in the band where a cooling request would keep asking.
    assert 30 <= first.scores["cooling"] < 60
    kept = evaluate(warm, BEDROOM, was_recommended=True, held=first.asking)
    assert kept.asking == ["co2"]
    # Still an airing for fresh air: the same time and target, no open end.
    assert kept.minutes == first.minutes is not None
    assert kept.targets["co2"] == first.targets["co2"]
    # Held at 1150 ppm while the warmth scores higher but does not ask: the
    # request is still about CO2.
    held = evaluate(
        replace(warm, temperature=25.9, co2=1150), BEDROOM, was_recommended=True, held=["co2"]
    )
    assert held.scores["cooling"] > held.scores["co2"]
    assert held.asking == ["co2"]
    assert held.reason == "co2"
    # CO2 went down without an airing: damp that never asked ends it.
    damp = Conditions(temperature=20, humidity=65, co2=1000, outdoor_temperature=15, outdoor_humidity=50)
    assert evaluate(damp, BEDROOM, was_recommended=True, held=["co2"]).recommended is False
    assert evaluate(damp, BEDROOM, was_recommended=True, held=["co2", "humidity"]).recommended is True


def test_a_cooling_request_stays_a_cooling_airing_while_it_keeps_asking():
    warm = Conditions(temperature=25.85, humidity=50, co2=600, outdoor_temperature=18, outdoor_humidity=70)
    assert evaluate(warm, BEDROOM).recommended is False
    kept = evaluate(warm, BEDROOM, was_recommended=True)
    assert kept.recommended is True
    assert kept.reason == "cooling"
    # Still cooling for as long as it is cooler outside, not a routine time.
    assert kept.minutes is None
    assert kept.targets == {}


def test_an_airing_for_humidity_closes_once_the_outdoor_air_cannot_dry_it():
    start = Conditions(temperature=20, humidity=75, co2=1300, outdoor_temperature=14)
    # About 12.3 g/m3 in the room, 11 outside: the target of 9 is out of
    # reach, but airing still dries the room, so it goes on.
    now = Conditions(temperature=19.8, humidity=72, co2=700, outdoor_temperature=14)
    targets = {"co2": 650, "absolute_humidity": 9.0}
    progress = airing_progress(8, 8, start, now, time_constant=4, targets=targets, outdoor_absolute=11.0)
    assert progress["state"] == "airing"
    assert progress["extended"] is True
    assert progress["remaining_minutes"] >= 1
    # About 11.3 g/m3: as humid as the outdoor air can make it. Longer does
    # not dry it, so close and wait for drier air.
    dried = Conditions(temperature=19.8, humidity=66, co2=700, outdoor_temperature=14)
    progress = airing_progress(9, 8, start, dried, time_constant=4, targets=targets, outdoor_absolute=11.0)
    assert progress["state"] == "close_window"
    assert progress["close_reason"] == "humid"
    assert progress["extended"] is False
    # The stale air is not gone yet: that is still worth the open window.
    stale = Conditions(temperature=19.8, humidity=66, co2=1000, outdoor_temperature=14)
    progress = airing_progress(4, 8, start, stale, time_constant=4, targets=targets, outdoor_absolute=11.0)
    assert progress["state"] == "airing"
    # Outdoor air more humid than the room, with only humidity to reach:
    # close right away, the planned time does not have to pass.
    progress = airing_progress(2, 8, start, now, time_constant=4, targets={"absolute_humidity": 9.0}, outdoor_absolute=13.0)
    assert progress["state"] == "close_window"
    assert progress["close_reason"] == "humid"
    # Dry air outside: the airing goes on until the room is dry.
    progress = airing_progress(8, 8, start, now, time_constant=4, targets=targets, outdoor_absolute=6.0)
    assert progress["state"] == "airing"
    assert progress["extended"] is True


def test_without_the_outdoor_air_a_humidity_airing_ends_on_time_without_calling_it_dry():
    settings = AirSettings()
    room = Conditions(temperature=21, humidity=78)
    advice = evaluate(room, RoomModel(), settings)
    assert advice.recommended is True and advice.reason == "humidity"
    # The room still checks its own humidity.
    assert "absolute_humidity" in advice.targets
    start = Conditions(temperature=21, humidity=78)
    damp = Conditions(temperature=20.8, humidity=76)
    progress = airing_progress(2, advice.minutes, start, damp, settings, 4, targets=advice.targets)
    assert progress["state"] == "airing"
    progress = airing_progress(advice.minutes, advice.minutes, start, damp, settings, 4, targets=advice.targets)
    # Time is up, but nobody knows it is dry: not "the air is fresh".
    assert progress["state"] == "aired_enough"
    assert progress["timed"] is True
    dry = Conditions(temperature=20.8, humidity=55)
    progress = airing_progress(3, advice.minutes, start, dry, settings, 4, targets=advice.targets)
    assert progress["state"] == "aired_enough"
    assert progress["timed"] is False


def test_the_hint_to_air_once_cooler_stays_steady():
    def hints(temperature, was_hinting):
        advice = evaluate(Conditions(temperature=temperature, humidity=50, co2=600), BEDROOM, was_hinting=was_hinting)
        return advice.state == "air" and advice.reason == "cooling" and not advice.recommended

    # Find where the hint starts, then just under it.
    start = next(value / 10 for value in range(240, 300) if hints(value / 10, False))
    assert hints(start, False) is True
    assert hints(start - 0.1, False) is False
    # Once shown, a reading just under it does not take it away.
    assert hints(start - 0.1, True) is True


def test_a_drying_airing_without_the_outdoor_temperature_is_not_cut_to_minutes():
    advice = evaluate(Conditions(temperature=21, humidity=82, co2=700), BEDROOM)
    assert advice.reason == "humidity"
    assert advice.minutes is not None
    known = evaluate(
        Conditions(temperature=21, humidity=82, co2=700, outdoor_temperature=5, outdoor_humidity=80), BEDROOM
    )
    # A good airing, not the shortest one.
    assert advice.minutes >= 0.75 * known.minutes


def test_a_brief_airing_in_the_heat_gets_its_minutes_first():
    start = Conditions(temperature=26, humidity=50, co2=1500, outdoor_temperature=29)
    now = Conditions(temperature=26.2, humidity=50, co2=1100, outdoor_temperature=29)
    # Asked to air briefly for fresh air: not closed for the heat at once.
    assert airing_progress(1, 3, start, now)["state"] == "airing"
    # Past its minutes the heat closes it.
    late = airing_progress(4, 3, start, now)
    assert (late["state"], late["close_reason"]) == ("close_window", "heat")


def test_the_next_airing_follows_humidity_and_co2_not_the_mould_risk():
    def forecast(outdoor):
        conditions = Conditions(
            temperature=20, humidity=55, co2=650, outdoor_temperature=outdoor, outdoor_humidity=80
        )
        return minutes_until_needed(conditions, humidity_rise_per_hour=0.5)

    # A colder wall raises the mould risk, not the moment the room asks for
    # air: that risk follows a whole day, not the rise of the last hours.
    assert forecast(-5) is not None
    assert forecast(-5) == pytest.approx(forecast(8))


def test_between_two_reports_a_card_goes_by_the_readings_it_went_by_at_the_report():
    # One person behind a window that takes 20 minutes, past the planned
    # half hour of an airing. The sensor reports every other minute, and
    # its report of minute 44 sticks out above the four before it: the
    # card goes on with those, to the latest of their ends.
    start = Conditions(temperature=20, humidity=55, co2=1500, outdoor_temperature=17)
    reports = [(36.0, 812.0), (38.0, 796.0), (40.0, 780.0), (42.0, 764.0)]

    def card(minute):
        now = Conditions(temperature=20, humidity=54, co2=900.0, outdoor_temperature=17)
        progress = airing_progress(
            minute, 30, start, now, time_constant=20, targets={"co2": 650},
            people=1.0, present=1.0, volume=40.0,
            # The room reads the report again at every step until the next.
            readings=[*reports, (float(minute), 900.0)], read_minute=44.0,
        )
        return progress["remaining_minutes"], round(progress["fresh_shown"], 2)

    assert card(44) == (12, 55.44)
    # A minute on the room reads that report again. The reports of the
    # five minutes before it are counted back from the minute the sensor
    # gave it, so the one of minute 40 is still among them: the same
    # end, a minute less.
    assert RECENT_MINUTES == 5
    assert card(45) == (11, 55.44)


def test_nothing_new_is_said_on_a_reading_with_too_little_before_it():
    alone = advice_module._stands_alone
    # The room has its readings from minute 40 of the airing, after a
    # break. For five minutes from there a reading stands alone: the
    # ones before it are too few to tell a dip or a breath by.
    since = [(40.0 + step, 900.0) for step in range(7)]
    assert RECENT_MINUTES == 5
    assert [alone(since[: step + 1], 40.0 + step, 40.0) for step in range(7)] == [
        True, True, True, True, True, False, False,
    ]
    # Readings from before the break do not count for it.
    earlier = [(30.0 + step, 900.0) for step in range(5)]
    assert alone(earlier + since[:3], 42.0, 40.0) is True
    assert alone(earlier + since[:6], 45.0, 40.0) is False
    # A sensor that reports now and then: its reading stands alone for
    # as long as it is the only one since the break, however long.
    assert alone([(40.0, 900.0)], 49.0, 40.0) is True
    assert alone(earlier + [(40.0, 900.0)], 49.0, 40.0) is True
    assert alone([(40.0, 900.0), (50.0, 880.0)], 50.0, 40.0) is False
    # A reading that lies away from the ones before it, as a dip or a
    # spike does, is held against those of the last five minutes. For
    # five minutes more those are the readings nothing could be told of:
    # one of them may be what stuck out. Such a reading stands alone
    # for twice as long.
    longer = [(40.0 + step, 900.0) for step in range(12)]
    assert [alone(longer[: step + 1], 40.0 + step, 40.0, True) for step in range(12)] == [True] * 10 + [False] * 2
    # Without a break no reading does.
    assert alone([(45.0, 900.0)], 45.0, None) is False
    assert alone(since, 46.0, None) is False
    assert alone(since, 46.0, None, True) is False

    # One person behind a window that takes 20 minutes, 45 minutes into
    # an airing of half an hour.
    start = Conditions(temperature=20, humidity=55, co2=1500, outdoor_temperature=17)

    def card(co2, **more):
        now = Conditions(temperature=20, humidity=54, co2=co2, outdoor_temperature=17)
        progress = airing_progress(
            45, 30, start, now, time_constant=20, targets={"co2": 650},
            people=1.0, present=1.0, volume=40.0, **more,
        )
        return progress["state"], progress["remaining_minutes"], progress["unreachable"]

    falling = [(40.0 + step, 760.0 - 8 * step) for step in range(6)]
    assert falling[-1] == (45.0, 720.0)
    # With five minutes of readings behind it the card counts from the
    # reading of now, and an airing whose reading says so is done.
    counted = card(720.0, readings=falling, followed_from=40.0, fresh_by=52.0, fresh_shown=50.0)
    assert counted[0] == "airing" and counted[2] is False
    assert card(690.0, readings=falling[:-1] + [(45.0, 690.0)], followed_from=40.0) == ("aired_enough", 0, False)

    # The minute a card counts to is told with it, for the caller to
    # keep: minute 49 here. A card that stops counting tells none: with
    # the CO2 at 1000 ppm, falling 2 ppm a minute, the end has moved
    # away from the one that is kept.
    def shown(co2, **more):
        now = Conditions(temperature=20, humidity=54, co2=co2, outdoor_temperature=17)
        progress = airing_progress(
            45, 30, start, now, time_constant=20, targets={"co2": 650},
            people=1.0, present=1.0, volume=40.0, **more,
        )
        return progress["unreachable"], progress["fresh_shown"]

    assert shown(720.0, readings=falling, fresh_by=52.0) == (False, pytest.approx(49.03, abs=0.01))
    hardly = [(40.0 + step, 1010.0 - 2 * step) for step in range(6)]
    assert shown(1000.0, readings=hardly, fresh_by=52.0, fresh_shown=52.0) == (True, None)
    # A dip that the room can tell, with the readings of the whole airing
    # behind it: the card goes on with those before it, to the latest of
    # their ends, and to no later minute than it was counting to.
    dip = [*falling[:-1], (45.0, 600.0)]
    assert card(600.0, readings=dip, fresh_by=52.0) == ("airing", 6, False)
    assert card(600.0, readings=dip, fresh_by=52.0, fresh_shown=60.0) == ("airing", 6, False)
    assert card(600.0, readings=dip, fresh_by=52.0, fresh_shown=48.0) == ("airing", 3, False)
    # In the ten minutes after a break the readings it is told by may be
    # the ones that stuck out: it stands alone, and the card goes on to
    # the minute it was counting to.
    for since_break in (40.0, 36.0):
        said = card(600.0, readings=dip, followed_from=since_break, fresh_by=52.0, fresh_shown=60.0)
        assert said == ("airing", 15, False), since_break
    assert card(600.0, readings=dip, followed_from=35.0, fresh_by=52.0, fresh_shown=60.0) == ("airing", 6, False)
    # With three minutes of them it does neither. The card goes on to
    # the minute it counted to at the last step, which the caller kept,
    # whatever the reading is: one that would end the airing, one that
    # dips to outdoor air, or one so high that the window does not get
    # it down.
    few = falling[3:-1]
    for co2 in (720.0, 690.0, 430.0, 1400.0):
        readings = [*few, (45.0, co2)]
        said = card(co2, readings=readings, followed_from=43.0, fresh_by=52.0, fresh_shown=50.0)
        assert said == ("airing", 5, False), co2
        # Where the caller did not keep it, to the end that is kept.
        assert card(co2, readings=readings, followed_from=43.0, fresh_by=52.0) == ("airing", 7, False), co2
    # Without either there is no end to go on to: the planned time ended
    # in those minutes. The card has no minutes then, whatever the
    # reading is, and keeps no end from it: a dip would leave one that
    # every reading after it lies past.
    def waiting(co2, readings, **more):
        now = Conditions(temperature=20, humidity=54, co2=co2, outdoor_temperature=17)
        progress = airing_progress(
            45, 30, start, now, time_constant=20, targets={"co2": 650},
            people=1.0, present=1.0, volume=40.0, readings=[*readings, (45.0, co2)], **more,
        )
        return progress["state"], progress["remaining_minutes"], progress["unreachable"], progress["fresh_by"]

    for co2 in (720.0, 690.0, 430.0, 1400.0):
        assert waiting(co2, few, followed_from=43.0) == ("airing", None, False, None), co2
    # Nor does it say that the window lets too little air in, where the
    # few readings before showed no end either. With all of the readings
    # behind them they say so.
    high = [(43.0, 1404.0), (44.0, 1402.0)]
    assert waiting(1400.0, high, followed_from=43.0) == ("airing", None, False, None)
    assert waiting(1400.0, [(41.0, 1408.0), (42.0, 1406.0), *high])[:3] == ("airing", None, True)
    # A card that had no minutes stays without: the readings of three
    # minutes do not bring them back. The bar it had stays as well, at a
    # reading that would take it away.
    late = card(720.0, readings=[*few, (45.0, 720.0)], followed_from=43.0, fresh_by=52.0, fresh_late=True)
    assert late == ("airing", None, True)

    def bar(**more):
        now = Conditions(temperature=20, humidity=54, co2=1100.0, outdoor_temperature=17)
        return airing_progress(
            45, 30, start, now, time_constant=20, targets={"co2": 650}, people=1.0, present=1.0, volume=40.0,
            readings=[(45.0, 1100.0)], fresh_by=52.0, fresh_late=True, settled=True, **more,
        )["settles"]

    assert (bar(), bar(followed_from=45.0)) == (False, True)
    # Before the planned time is over, an airing does not end on such a
    # reading either.
    def early(co2, **more):
        now = Conditions(temperature=20, humidity=54, co2=co2, outdoor_temperature=17)
        progress = airing_progress(
            20, 30, start, now, time_constant=20, targets={"co2": 650},
            people=1.0, present=1.0, volume=40.0, **more,
        )
        return progress["state"], progress["remaining_minutes"]

    assert early(690.0) == ("aired_enough", 0)
    assert early(690.0, readings=[(18.0, 800.0), (19.0, 780.0), (20.0, 690.0)], followed_from=18.0) == ("airing", 10)

