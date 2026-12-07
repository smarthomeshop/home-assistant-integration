"""Tests for the building physics behind the room air advice."""

import math

import pytest

from custom_components.smarthomeshop import air_physics as physics


def test_absolute_humidity_matches_known_values():
    # Reference points from psychrometric tables.
    assert physics.absolute_humidity(20, 50) == pytest.approx(8.6, abs=0.1)
    assert physics.absolute_humidity(0, 100) == pytest.approx(4.8, abs=0.1)
    assert physics.absolute_humidity(30, 100) == pytest.approx(30.4, abs=0.3)


def test_relative_humidity_is_the_inverse_of_absolute_humidity():
    absolute = physics.absolute_humidity(21.5, 63)
    assert physics.relative_humidity_from_absolute(21.5, absolute) == pytest.approx(63)


def test_dew_point_matches_known_values():
    assert physics.dew_point(20, 50) == pytest.approx(9.3, abs=0.1)
    assert physics.dew_point(20, 100) == pytest.approx(20, abs=0.01)
    assert physics.dew_point(20, 0) is None


def test_outdoor_air_keeps_its_vapour_pressure_at_the_room_temperature():
    outdoor = physics.absolute_humidity(40, 26)
    indoors = physics.absolute_humidity_at(outdoor, 40, 20)
    # Cooled down it takes less space, so a cubic metre holds more water.
    assert indoors == pytest.approx(outdoor * (273.15 + 40) / (273.15 + 20))
    # Its relative humidity in the room follows from the same vapour pressure.
    assert physics.relative_humidity_from_absolute(20, indoors) == pytest.approx(
        100 * physics.vapour_pressure(40, 26) / physics.saturation_vapour_pressure(20)
    )
    assert physics.absolute_humidity_at(outdoor, 40, 40) == pytest.approx(outdoor)


def test_cold_outdoor_air_is_dry_once_it_warms_up():
    outdoor = physics.absolute_humidity(5, 90)
    assert physics.humidity_after_full_exchange(20, outdoor) == pytest.approx(35, abs=1)


def test_wall_surface_follows_the_weather_by_its_temperature_factor():
    assert physics.surface_temperature(20, 0, 0.7) == pytest.approx(14)
    assert physics.surface_temperature(20, 0, 1.0) == pytest.approx(20)
    # A warm day never makes the wall warmer than the room.
    assert physics.surface_temperature(20, 28, 0.7) == pytest.approx(20)


def test_air_against_a_cold_wall_is_more_humid_than_the_room():
    surface = physics.surface_relative_humidity(20, 60, 0, 0.7)
    assert surface == pytest.approx(88, abs=1)
    assert physics.surface_relative_humidity(20, 60, 20, 0.7) == pytest.approx(60)
    assert physics.surface_relative_humidity(20, 95, -10, 0.5) == 100


def test_a_window_exchanges_more_air_when_it_is_colder_outside():
    frost = physics.window_airflow(1.2, 1.2, 20, -5)
    mild = physics.window_airflow(1.2, 1.2, 20, 15)
    assert frost > mild > 0
    assert frost / mild == pytest.approx(math.sqrt(25 / 5), rel=0.03)
    assert physics.window_airflow(0, 1.2, 20, 5) == 0


def test_wind_keeps_air_moving_without_a_temperature_difference():
    assert physics.window_airflow(1.2, 1.2, 20, 20) == 0
    assert physics.window_airflow(1.2, 1.2, 20, 20, wind_speed=2) == pytest.approx(216)


def test_time_constant_of_an_ordinary_bedroom():
    airflow = physics.window_airflow(1.2, 1.2, 20, 5)
    assert physics.exchange_time_constant(41.6, airflow) == pytest.approx(3.7, abs=0.1)
    assert physics.exchange_time_constant(41.6, 0) is None
    assert physics.exchange_time_constant(0, airflow) is None


def test_replacing_air_follows_an_exponential():
    assert physics.fraction_replaced(4, 4) == pytest.approx(0.632, abs=0.001)
    assert physics.minutes_to_replace(0.632, 4) == pytest.approx(4, abs=0.01)
    assert physics.minutes_to_replace(0, 4) == 0
    assert physics.minutes_to_replace(1, 4) is None
    assert physics.fraction_replaced(0, 4) == 0


def test_fraction_to_reach_a_target():
    assert physics.fraction_to_reach(1400, 800, 420) == pytest.approx(0.612, abs=0.001)
    assert physics.fraction_to_reach(700, 800, 420) == 0
    # Outdoor air can never bring a room below what it holds itself.
    assert physics.fraction_to_reach(10, 8, 9) is None
    assert physics.fraction_to_reach(10, 8, 6) == pytest.approx(0.5)


def test_temperature_limit_only_applies_when_the_room_can_cool_that_far():
    assert physics.minutes_until_drop(20, 0, 2, 12) == pytest.approx(1.26, abs=0.01)
    assert physics.minutes_until_drop(20, 19, 2, 12) is None
    assert physics.minutes_until_drop(20, 0, 2, 0) is None


def test_measured_time_constant_reads_back_an_airing():
    end = 420 + (1400 - 420) * math.exp(-6 / 4)
    assert physics.measured_time_constant(1400, end, 420, 6) == pytest.approx(4)
    # Hardly any change, or a start at outdoor level, teaches nothing.
    assert physics.measured_time_constant(1400, 1395, 420, 6) is None
    assert physics.measured_time_constant(420, 420, 420, 6) is None
    assert physics.measured_time_constant(1400, 425, 420, 6) is None


def test_measured_time_constant_takes_out_what_the_room_itself_added():
    # One person in 40 m3 adds 475 ppm an hour. Through a window that
    # replaces the air in an hour, half an hour leaves 1500 ppm at 1262.
    breathed = physics.CO2_PER_PERSON_M3_H / 40 * 1_000_000
    assert breathed == pytest.approx(475)
    end = physics.co2_after_presence(1500, 1, 40, 30, 1.0)
    assert end == pytest.approx(1262, abs=1)
    # Read as a plain drop that is a window twice as slow. With what the
    # person added it is the hour that it was.
    assert physics.measured_time_constant(1500, end, 420, 30) == pytest.approx(120, abs=1)
    assert physics.measured_time_constant(1500, end, 420, 30, breathed) == pytest.approx(60, abs=0.01)
    # The balance read the other way round, for fast and slow windows.
    for constant, minutes in ((4, 6), (15, 30), (60, 10), (110, 30), (110, 60)):
        end = physics.co2_after_presence(1500, 1, 40, minutes, 60 / constant)
        assert physics.measured_time_constant(1500, end, 420, minutes, breathed) == pytest.approx(
            constant, rel=1e-6
        ), (constant, minutes)
    # A room that got stuffier with the window open teaches nothing, as it
    # did before: one person behind this slow window makes that rise, and so
    # do two behind a faster one, and nothing counts who was in.
    rose = physics.co2_after_presence(600, 1, 40, 30, 60 / 110)
    assert rose > 700
    assert physics.measured_time_constant(600, rose, 420, 30) is None
    assert physics.measured_time_constant(600, rose, 420, 30, breathed) is None
    assert physics.measured_time_constant(600, 600, 420, 30, breathed) is None
    assert physics.measured_time_constant(600, 599, 420, 30, breathed) is not None
    # Nothing added is the plain drop.
    plain = 420 + (1400 - 420) * math.exp(-6 / 4)
    assert physics.measured_time_constant(1400, plain, 420, 6, 0.0) == pytest.approx(4)
    # Nearly nothing or nearly everything of the air replaced teaches
    # nothing here either: the same bounds as for the plain drop.
    # No exchange at all would leave the start and half an hour of breath.
    assert physics.measured_time_constant(1500, 1500 + breathed / 2, 420, 30, breathed) is None
    assert physics.measured_time_constant(1500, 1800, 420, 30, breathed) is None
    assert physics.measured_time_constant(1500, 425, 420, 30, breathed) is None
    # (With a fiftieth of a person, so that the CO2 still falls behind the
    # slowest of these windows.)
    for share, taught in ((0.985, False), (0.97, True), (0.03, True), (0.015, False)):
        rate = -math.log(share) / 0.5
        end = physics.co2_after_presence(1500, 0.02, 40, 30, rate)
        assert end < 1500
        assert (physics.measured_time_constant(1500, end, 420, 30, breathed / 50) is not None) is taught, share
        assert (physics.measured_time_constant(1500, 420 + 1080 * share, 420, 30) is not None) is taught, share


def test_the_share_of_the_air_replaced_counts_what_the_room_itself_added():
    breathed = physics.CO2_PER_PERSON_M3_H / 40 * 1_000_000
    # The example again: half an hour behind a window that takes an hour has
    # replaced 39% of the air. The CO2 went only 22% of its way down.
    end = physics.co2_after_presence(1500, 1, 40, 30, 1.0)
    assert physics.replaced_with_source(1500, end, 420, 30, 0.0) == pytest.approx(0.22, abs=0.005)
    assert physics.replaced_with_source(1500, end, 420, 30, breathed) == pytest.approx(1 - math.exp(-0.5), abs=1e-6)
    # For any window and any minute it is the share that window replaced.
    for constant, minutes in ((4, 3), (15, 30), (60, 10), (110, 45), (110, 1)):
        end = physics.co2_after_presence(1500, 1, 40, minutes, 60 / constant)
        assert physics.replaced_with_source(1500, end, 420, minutes, breathed) == pytest.approx(
            1 - math.exp(-minutes / constant), abs=1e-6
        ), (constant, minutes)
    # Also where the CO2 rose meanwhile: air was replaced all the same.
    rose = physics.co2_after_presence(600, 1, 40, 30, 60 / 110)
    assert rose > 700
    assert physics.replaced_with_source(600, rose, 420, 30, breathed) == pytest.approx(1 - math.exp(-30 / 110), abs=1e-6)
    assert physics.replaced_with_source(600, rose, 420, 30, 0.0) == 0.0
    # Where no exchange at all would leave it, or higher: nothing replaced.
    assert physics.replaced_with_source(1500, 1500 + breathed / 2, 420, 30, breathed) == 0.0
    assert physics.replaced_with_source(1500, 1900, 420, 30, breathed) == 0.0
    # At the outdoor air, or under it: everything.
    assert physics.replaced_with_source(1500, 420, 420, 30, breathed) == 1.0
    assert physics.replaced_with_source(1500, 400, 420, 30, breathed) == 1.0
    # Without a source it is the way the value went, also before any time
    # has passed, and nothing for a start at or under the outdoor value.
    assert physics.replaced_with_source(1500, 960, 420, 10, 0.0) == pytest.approx(0.5)
    assert physics.replaced_with_source(1500, 960, 420, 0, breathed) == pytest.approx(0.5)
    assert physics.replaced_with_source(1500, 1600, 420, 10, 0.0) == 0.0
    assert physics.replaced_with_source(1500, 300, 420, 10, 0.0) == 1.0
    assert physics.replaced_with_source(420, 400, 420, 10, breathed) == 0.0


def test_co2_builds_up_while_people_are_in_a_closed_room():
    after = physics.co2_after_presence(420, 1, 40, 180, 0.4)
    assert after == pytest.approx(1250, abs=10)
    # An empty room slowly returns to outdoor level.
    assert physics.co2_after_presence(1250, 0, 40, 600, 0.4) == pytest.approx(435, abs=5)
    # A sealed room keeps rising in a straight line.
    assert physics.co2_after_presence(420, 1, 40, 60, 0) == pytest.approx(895)
    assert physics.co2_after_presence(900, 1, 0, 60, 0.4) == 900
