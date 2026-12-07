"""Tests for noticing an airing without a sensor on the window."""

import math

import pytest

from custom_components.smarthomeshop.air_detection import (
    _REPORTED,
    _lately,
    _readings,
    _report_gap,
    airing_end,
    airing_started,
    airing_stopped,
    detected_by,
    repeats,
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



def _reports(reports, until, key="co2"):
    """Samples of a minute each, of a sensor that gave `reports`.

    Each report is the minute and the value. In between the room reads its
    last value again, with the minute that was reported at.
    """
    samples = []
    for minute in range(reports[0][0], until + 1):
        at, value = [report for report in reports if report[0] <= minute][-1]
        samples.append(
            {"minute": minute, "co2": None, "absolute_humidity": None, "temperature": None,
             key: value, _REPORTED[key]: float(at)}
        )
    return samples


def _climate_reports(reports, until):
    """The same for a sensor of the temperature and the humidity.

    Each report is the minute, the temperature and the absolute humidity.
    """
    samples = []
    for minute in range(reports[0][0], until + 1):
        at, temperature, humidity = [report for report in reports if report[0] <= minute][-1]
        samples.append(
            {"minute": minute, "co2": None, "temperature": temperature,
             "absolute_humidity": humidity, "climate_reported": float(at)}
        )
    return samples


def test_what_a_sensor_did_not_report_is_no_reading_of_it():
    def minutes(samples, key="co2"):
        return [sample["minute"] for sample in _readings(samples, key)[0]]

    # Nothing says when the sensor reported: every sample is a reading.
    plain = _series([1000, 1000, 990, 990])
    assert minutes(plain) == [0, 1, 2, 3]
    assert _readings(plain, "co2")[1] is None
    assert repeats(plain[1], plain[0]) is False
    # A sensor that reports every minute: a value it did not report again
    # did not change, and is a reading.
    often = _reports([(0, 1000), (1, 990), (3, 980)], 4)
    assert _report_gap(often, "co2") == 1.0
    assert repeats(often[2], often[1]) is True
    assert minutes(often) == [0, 1, 2, 3, 4]
    assert _readings(often, "co2")[1] is None
    # One that reports every five: what the room read in between is its
    # last value again, and no reading.
    seldom = _reports([(0, 1000), (5, 800), (10, 650)], 12)
    assert _report_gap(seldom, "co2") == 5.0
    assert minutes(seldom) == [0, 5, 10]
    assert _readings(seldom, "co2")[1] == 5.0
    assert repeats(seldom[1], seldom[0]) is True
    assert repeats(seldom[5], seldom[4]) is False
    assert repeats(seldom[0], None) is False
    # A value that changed is a reading, also where the time of the report
    # did not, and so is the same value reported anew.
    assert repeats({**seldom[1], "co2": 990}, seldom[0]) is False
    assert repeats({**seldom[1], "co2_reported": 1.0}, seldom[0]) is False
    # It went quiet for longer than that: a report was due at minute 15
    # and brought nothing new. From the sample after it the room has that,
    # as a reading of that minute, and again five minutes on.
    quiet = _reports([(0, 1000), (5, 800), (10, 650)], 21)
    assert minutes(quiet[:16]) == [0, 5, 10]
    assert minutes(quiet[:17]) == [0, 5, 10, 15]
    assert minutes(quiet) == [0, 5, 10, 15, 20]
    assert [sample["co2"] for sample in _readings(quiet, "co2")[0]] == [1000, 800, 650, 650, 650]
    # While nothing tells how often a sensor reports, only its reports are
    # readings.
    once = _reports([(0, 1000)], 8)
    assert _report_gap(once, "co2") is None
    assert minutes(once) == [0]
    assert _readings(once, "co2")[1] is None
    # Two sensors of one room that report seconds after each other do not
    # make it one that reports all the time.
    pair = _reports([(0, 1000), (5, 800)], 7)
    for sample in pair:
        if sample["minute"] % 5:
            sample["co2"] += 2
            sample["co2_reported"] += 0.2
    assert _report_gap(pair, "co2") == pytest.approx(4.8)
    assert minutes(pair) == [0, 1, 5, 6]
    # A sample without a value is none, and the temperature and the
    # humidity go by one report time of their own.
    assert minutes([*seldom, {"minute": 13, "co2": None, "co2_reported": 13.0}]) == [0, 5, 10]
    cooled = _climate_reports([(0, 21.0, 9.0), (5, 20.0, 8.2)], 7)
    assert minutes(cooled, "temperature") == minutes(cooled, "absolute_humidity") == [0, 5]
    assert minutes(cooled) == []


def test_the_readings_of_the_last_minutes_are_those_before_the_last_report():
    def minutes(samples, window=6.0):
        read, gap = _lately(samples, "co2", window)
        return [sample["minute"] for sample in read], gap

    # A sensor that reports every minute, or of which nothing says when it
    # reported: the readings of the last six minutes, when there are three.
    plain = _series([1000, 990, 980, 970, 960, 950, 940, 930, 920])
    assert minutes(plain) == ([2, 3, 4, 5, 6, 7, 8], None)
    assert minutes(plain[:3]) == ([0, 1, 2], None)
    assert minutes(plain[:2]) == ([], None)
    # One that reports every three: the six minutes before its last
    # report, which is two minutes old here. Counted back from now, the
    # report of minute 3 would not be among them.
    seldom = _reports([(0, 1000), (3, 900), (6, 820), (9, 760)], 11)
    assert minutes(seldom) == ([3, 6, 9], 3.0)
    assert minutes(seldom, 4.0) == ([6, 9], 3.0)
    # Where its last report has none before it in those minutes, the one
    # before it is taken: two readings are what there is to go by.
    assert minutes(_reports([(0, 1000), (10, 700)], 12)) == ([0, 10], 10.0)
    assert minutes(seldom, 1.0) == ([6, 9], 3.0)
    # A sensor that has been quiet for longer than the minutes asked for
    # and its own pace together has no readings of the last minutes.
    assert minutes(_reports([(0, 1000), (3, 900)], 7), 1.0)[0] == [3, 6]
    assert minutes([*_reports([(0, 1000), (3, 900)], 3), {"minute": 13, "co2": None, "co2_reported": 3.0}]) == ([], 3.0)


def test_an_airing_is_noticed_at_the_report_that_shows_it_and_timed_between_two_reports():
    # A sensor that reports every five minutes, in a level room. A window
    # opens after minute 0: nothing shows until the report of minute 5.
    level = [(-10, 990), (-5, 1000), (0, 1000)]
    for minute in range(1, 5):
        assert airing_started(_reports(level, minute)) is None
    start = airing_started(_reports([*level, (5, 800)], 5))
    # It opened somewhere in those five minutes: halfway, with the room as
    # it was at the report before.
    assert (start["minute"], start["co2"], start["apart"], start["signal"]) == (2.5, 1000, 5.0, "co2")
    # The report of minute 0 brought nothing new: the CO2 was still as high
    # then, and the fall began after it all the same.
    quiet = airing_started(_reports([(-10, 990), (-5, 1000), (5, 800)], 5))
    assert (quiet["minute"], quiet["apart"]) == (2.5, 5.0)
    # Read at every sample, it is a minute apart.
    assert airing_started(_series([1180, 1190, 1200] + _airing(1200, 4)[1:]))["apart"] == 1.0

    # Every two minutes: a fall of 70 ppm is none yet, 150 ppm is one, and
    # it began after the last report at the top.
    two = [(-2, 1000), (0, 1000), (2, 930)]
    assert airing_started(_reports(two, 3)) is None
    start = airing_started(_reports([*two, (4, 850)], 4))
    assert (start["minute"], start["apart"]) == (1.0, 2.0)

    # Every ten minutes: the fall is held against the minutes it took.
    # 87 ppm tell a window in six minutes or less (15% of the 580 ppm above
    # outdoors), so 145 ppm do in ten.
    def ten(value):
        return airing_started(_reports([(-10, 1000), (0, 1000), (10, value)], 10))

    assert ten(870) is None
    start = ten(850)
    assert (start["minute"], start["apart"]) == (5.0, 10.0)
    # The 130 ppm that are too little for ten minutes are a window in five.
    assert airing_started(_reports([*level, (5, 870)], 5)) is not None
    assert airing_started(_reports([*level, (5, 920)], 5)) is None


def test_a_sensor_that_has_not_reported_since_does_not_end_an_airing():
    # Noticed at 1000 ppm, by a sensor that reports every five minutes:
    # 1000 ppm at minute 0 and 800 ppm at minute 5.
    start = {"co2": 1000}
    seen = [(-5, 990), (0, 1000), (5, 800)]

    def stopped(minute, *later):
        return airing_stopped(_reports([*seen, *later], minute), start, minute - 2.5)

    # What the room reads at minutes 6 to 9 is the 800 ppm of minute 5
    # again. Four level minutes of that are no window that shut.
    assert [stopped(minute) for minute in range(5, 10)] == [False] * 5
    # The next report is lower still: open.
    assert [stopped(minute, (10, 650)) for minute in range(10, 15)] == [False] * 5
    # It is higher: shut.
    assert stopped(10, (10, 820)) is True
    # What it fell is held against the minutes that took. A window that is
    # shut shows in less than 17 ppm in four minutes (3% of the 580 ppm it
    # began above outdoors): 30 ppm in five are 24 in four, 20 are 16.
    assert stopped(10, (10, 770)) is False
    assert stopped(10, (10, 780)) is True
    # No report at minute 10: it was due and brought nothing new, so the
    # CO2 is still at 800 ppm. The sample after it has that.
    assert stopped(10) is False
    assert stopped(11) is True

    # Every three minutes: 14 ppm in three are 19 in four, 12 are 16.
    def three(value):
        return airing_stopped(_reports([(0, 1000), (3, 900), (6, 820), (9, value)], 9), start, 8)

    assert three(806) is False
    assert three(808) is True

    # Every ten minutes: nothing ends between two reports, and 50 ppm in
    # ten minutes are 20 in four, 40 are 16.
    slow = [(0, 1000), (10, 700)]
    assert [
        airing_stopped(_reports(slow, minute), start, minute - 5.0) for minute in range(10, 20)
    ] == [False] * 10
    assert airing_stopped(_reports([*slow, (20, 650)], 20), start, 15.0) is False
    assert airing_stopped(_reports([*slow, (20, 660)], 20), start, 15.0) is True

    # A sensor that stopped is another matter. Its CO2 is waited for as
    # long as the advice holds it, and then the temperature decides.
    gone = _reports(seen, 5) + [
        {"minute": minute, "co2": None, "absolute_humidity": None, "temperature": 21.0}
        for minute in range(6, 17)
    ]
    assert airing_stopped(gone[:-1], start, 12.5) is False
    assert airing_stopped(gone, start, 13.5) is True


def test_the_end_of_an_airing_lies_between_two_reports_as_well():
    start = {"co2": 1000}
    reports = [(-5, 990), (0, 1000), (5, 800), (10, 650), (15, 560), (20, 600)]
    # It began at minute 2.5 and bottomed out at the report of minute 15:
    # shut halfway between that one and the one before.
    end = airing_end(_reports(reports, 20), 2.5, start)
    assert (end["minute"], end["co2"], end["apart"]) == (12.5, 560, 5.0)
    # Two readings since it began are enough of such a sensor. With none
    # before the lowest, that one is the end.
    short = airing_end(_reports([*reports[:3], (10, 820)], 10), 2.5, start)
    assert short["minute"] == 5
    assert "apart" not in short
    # One is not.
    assert airing_end(_reports(reports[:3], 9), 2.5, start) is None
    # Read at every sample, the two are a minute apart.
    falling = _airing(1200, 7)
    samples = _series([1190, 1195, 1200] + falling[1:] + [falling[-1] + 2, falling[-1] + 5])
    assert airing_end(samples, 2.5)["apart"] == 1.0


def test_a_cold_draught_waits_for_what_the_co2_did_where_its_sensor_reports_now_and_then():
    def draught(co2, until):
        """A room that cools and dries from minute 0 on, as every sample reads."""
        samples = _reports(co2, until)
        for sample in samples:
            minute = max(0, sample["minute"])
            sample["temperature"] = 21.0 - 0.3 * minute
            sample["absolute_humidity"] = 9.0 - 0.25 * minute
        return airing_started(samples, outdoor_temperature=5)

    # With little CO2 to lose, cooling and drying together is an airing.
    assert draught([(-10, 500), (-5, 505), (0, 500)], 4)["signal"] == "climate"
    # With enough of it to show a fall, the CO2 has to. Its sensor has not
    # reported since the room began to cool: no airing yet.
    high = [(-10, 990), (-5, 1000), (0, 1000)]
    assert [draught(high, minute) for minute in range(1, 5)] == [None] * 4
    # Its report shows the CO2 where it was: a draught, no airing.
    assert draught([*high, (5, 995)], 5) is None
    # It shows a fall: an airing, noticed by its CO2.
    assert draught([*high, (5, 800)], 5)["signal"] == "co2"


def test_a_room_does_not_cool_or_stop_cooling_on_what_its_sensor_did_not_report():
    # No CO2 here, and a sensor that reports every five minutes.
    level = [(-10, 21.0, 9.0), (-5, 21.1, 9.0), (0, 21.0, 9.0)]
    for minute in range(1, 5):
        assert airing_started(_climate_reports(level, minute), 5) is None
    start = airing_started(_climate_reports([*level, (5, 20.0, 8.2)], 5), 5)
    assert (start["minute"], start["temperature"], start["apart"], start["signal"]) == (
        2.5, 21.0, 5.0, "climate",
    )
    # Cooling by 0.7 degrees tells a window in six minutes or less, so by
    # 1.2 degrees in ten, with as much more of the drying.
    def ten(temperature, humidity):
        reports = [(-10, 21.0, 9.0), (0, 21.0, 9.0), (10, temperature, humidity)]
        return airing_started(_climate_reports(reports, 10), 5)

    assert ten(19.9, 8.0) is None
    assert ten(19.8, 8.4) is None
    assert ten(19.8, 8.3)["minute"] == 5.0

    begun = {"co2": None, "temperature": 21.0, "signal": "climate"}
    cooled = [*level, (5, 20.0, 8.2), (10, 19.2, 7.8)]

    def stopped(minute, *later):
        return airing_stopped(_climate_reports([*cooled, *later], minute), begun, minute - 2.5)

    # More than ten minutes on, the room reads the 19.2 degrees of minute
    # 10 again and again: no room that stopped cooling.
    assert [stopped(minute) for minute in range(13, 16)] == [False] * 3
    # The next report tells: still cooling, level or warming up again.
    assert stopped(15, (15, 18.6, 7.6)) is False
    assert stopped(15, (15, 19.2, 7.8)) is True
    assert stopped(15, (15, 19.6, 7.9)) is True
    # None came: the one that was due brought nothing new.
    assert stopped(16) is True
    # The end lies between two reports here too.
    end = airing_end(_climate_reports([*cooled, (15, 19.6, 7.9)], 15), 2.5, begun)
    assert (end["minute"], end["temperature"], end["apart"]) == (7.5, 19.2, 5.0)
