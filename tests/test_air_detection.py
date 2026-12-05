"""Tests for noticing an airing without a sensor on the window."""

import math

from custom_components.smarthomeshop.air_detection import (
    airing_end,
    airing_started,
    airing_stopped,
    detected_by,
)


def _series(values, key="co2", start_minute=0):
    return [
        {"minute": start_minute + index, "co2": None, "absolute_humidity": None,
         "temperature": None, key: value}
        for index, value in enumerate(values)
    ]


def _airing(start, minutes, time_constant=4):
    return [420 + (start - 420) * math.exp(-minute / time_constant) for minute in range(minutes)]


def test_a_fast_co2_drop_is_an_open_window():
    samples = _series([1180, 1190, 1200] + _airing(1200, 4)[1:])
    start = airing_started(samples)
    assert start is not None
    # The window opened between the highest reading and the next one.
    assert start["minute"] == 2.5
    assert start["co2"] == 1200


def test_the_start_is_the_last_reading_at_the_top():
    # A level room: the fall began after the last high reading, not the first.
    samples = _series([1203, 1200, 1204, 1198, 1201] + _airing(1200, 4)[1:])
    start = airing_started(samples)
    assert start is not None
    assert start["minute"] == 4.5


def test_slow_co2_decay_of_an_empty_room_is_not_an_airing():
    # Half an air change per hour: about four percent in five minutes.
    samples = _series([1200 - index * 6 for index in range(8)])
    assert airing_started(samples) is None


def test_a_co2_drop_near_outdoor_level_is_noise():
    assert airing_started(_series([560, 540, 520, 500, 480, 470])) is None


def test_rising_co2_is_never_an_airing():
    assert airing_started(_series([800, 850, 900, 950, 1000, 1050])) is None


def test_too_few_samples_decide_nothing():
    assert airing_started(_series([1200, 900])) is None
    assert airing_started([]) is None


def _climate(temperatures, humidities):
    return [
        {"minute": index, "co2": None, "temperature": temperature,
         "absolute_humidity": humidity}
        for index, (temperature, humidity) in enumerate(zip(temperatures, humidities))
    ]


def test_cooling_and_drying_together_show_an_airing_without_co2():
    samples = _climate(
        [21.0, 21.0, 20.8, 20.5, 20.2, 20.0],
        [9.0, 9.0, 8.7, 8.4, 8.2, 8.0],
    )
    start = airing_started(samples, outdoor_temperature=5)
    assert start is not None and start["temperature"] == 21.0


def test_cooling_alone_is_the_thermostat_not_a_window():
    samples = _climate([21.0, 20.8, 20.6, 20.4, 20.2, 20.0], [9.0] * 6)
    assert airing_started(samples, outdoor_temperature=5) is None


def test_without_a_cold_outside_the_climate_says_nothing():
    samples = _climate(
        [21.0, 21.0, 20.8, 20.5, 20.2, 20.0],
        [9.0, 9.0, 8.7, 8.4, 8.2, 8.0],
    )
    assert airing_started(samples, outdoor_temperature=19) is None
    assert airing_started(samples, outdoor_temperature=None) is None


def test_a_room_with_co2_is_never_judged_by_a_draught():
    samples = _climate(
        [21.0, 21.0, 20.8, 20.5, 20.2, 20.0],
        [9.0, 9.0, 8.7, 8.4, 8.2, 8.0],
    )
    for sample in samples:
        sample["co2"] = 900
    assert airing_started(samples, outdoor_temperature=5) is None


def test_the_airing_ends_when_co2_stops_falling():
    start = {"co2": 1200}
    falling = _series(_airing(1200, 6))
    assert airing_stopped(falling, start, 5) is False
    closed = _series([520, 522, 525, 530, 536])
    assert airing_stopped(closed, start, 12) is True
    flat = _series([430, 428, 427, 427, 426])
    assert airing_stopped(flat, start, 20) is True


def test_the_end_is_where_the_readings_bottomed_out():
    # Open from minute 2, shut after minute 8, noticed four readings later.
    falling = _airing(1200, 7)
    samples = _series([1190, 1195, 1200] + falling[1:] + [falling[-1] + 2, falling[-1] + 5, falling[-1] + 9, falling[-1] + 14])
    end = airing_end(samples, 2.5)
    assert end is not None
    assert end["co2"] == falling[-1]
    assert end["minute"] == 7.5
    # Too few readings to tell.
    assert airing_end(samples[-2:], 2.5) is None


def test_the_end_without_co2_is_the_coldest_reading():
    samples = _climate([21.0, 20.4, 19.8, 19.4, 19.4, 19.6, 19.9], [8.0] * 7)
    end = airing_end(samples, 0)
    assert end is not None
    assert end["temperature"] == 19.4
    assert end["minute"] == 2.5


def test_the_airing_ends_when_the_room_warms_up_again():
    start = {"co2": None, "temperature": 21.0}
    cooling = _climate([20.0, 19.7, 19.4, 19.2, 19.0], [8.0] * 5)
    assert airing_stopped(cooling, start, 6) is False
    warming = _climate([19.0, 18.9, 19.0, 19.2, 19.4], [8.0] * 5)
    assert airing_stopped(warming, start, 9) is True


def test_an_airing_noticed_by_cooling_ends_when_its_temperature_is_gone():
    # Noticed by cooling and drying; its temperature stops, the flat CO2 keeps
    # coming in but cannot show the window shut. Ten minutes on, it ends.
    start = {"co2": 520.0, "temperature": 21.0, "signal": "climate"}
    samples = _climate([20.0, 19.7, 19.4], [8.0] * 3) + [
        {"minute": minute, "co2": 520.0, "temperature": None, "absolute_humidity": None}
        for minute in range(3, 16)
    ]
    assert airing_stopped(samples[:12], start, 14) is False
    assert airing_stopped(samples, start, 18) is True
    # Noticed by its CO2, a CO2 that still comes in keeps it going.
    by_co2 = {**start, "signal": "co2", "co2": 1300.0}
    flat = [{**sample, "co2": 1000.0 - sample["minute"] * 20} for sample in samples]
    assert airing_stopped(flat, by_co2, 18) is False


def test_a_detected_airing_never_lasts_for_hours():
    assert airing_stopped(_series(_airing(1200, 6)), {"co2": 1200}, 61) is True


def test_an_airing_noticed_by_cooling_ends_on_the_room_not_on_flat_co2():
    # Little CO2 to lose: the room cooling and drying showed the airing.
    samples = _climate([21.0, 21.0, 20.8, 20.5, 20.2, 20.0], [9.0, 9.0, 8.7, 8.4, 8.2, 8.0])
    for sample in samples:
        sample["co2"] = 430
    start = airing_started(samples, outdoor_temperature=5)
    assert start is not None and start["signal"] == "climate"
    # Still cooling, with CO2 as flat as before: the window is still open.
    cooling = _climate([19.8, 19.6, 19.4, 19.2, 19.0], [7.9] * 5)
    for sample in cooling:
        sample["co2"] = 430
    assert airing_stopped(cooling, start, 12) is False
    # Warming up again: shut.
    warming = _climate([19.0, 19.1, 19.3, 19.5, 19.6], [7.9] * 5)
    for sample in warming:
        sample["co2"] = 430
    assert airing_stopped(warming, start, 16) is True
    # It ended where the temperature bottomed out, not at the first flat CO2.
    whole = _climate([21.0, 20.4, 19.8, 19.4, 19.4, 19.6, 19.9], [8.0] * 7)
    for sample in whole:
        sample["co2"] = 430
    end = airing_end(whole, 0, start)
    assert end is not None
    assert end["temperature"] == 19.4
    assert end["minute"] == 2.5


def test_a_fast_co2_drop_is_noticed_and_ended_by_co2():
    samples = _series([1180, 1190, 1200] + _airing(1200, 4)[1:])
    assert airing_started(samples)["signal"] == "co2"
    start = samples[2]
    # CO2 stops reporting while the temperature stays level: still open.
    gap = samples + [
        {"minute": 6 + index, "co2": None, "absolute_humidity": None, "temperature": 21.0}
        for index in range(5)
    ]
    assert airing_stopped(gap, start, 12) is False
    # Gone for longer than the advice holds it: the temperature decides again.
    long_gap = gap + [
        {"minute": 11 + index, "co2": None, "absolute_humidity": None, "temperature": 21.0}
        for index in range(6)
    ]
    assert airing_stopped(long_gap, start, 18) is True
    # An airing stored before the signal was kept: told by its CO2 at the start.
    assert detected_by({"co2": 1200}) == "co2"
    assert detected_by({"co2": 430, "temperature": 21.0}) == "climate"
    assert detected_by({"co2": None, "temperature": 21.0}) == "climate"

