"""Noticing that a room is being aired without a sensor on the window.

An open window shows in the room itself: CO2 falls far faster than it ever
does through gaps and vents, and in cold weather the temperature and the
amount of moisture in the air drop together. Samples are taken about once a
minute; each is a mapping with `minute`, `co2`, `absolute_humidity` and
`temperature`, of which any value may be missing.

A sensor may report less often than that. The samples in between repeat
its last value, which shows nothing of what the air did meanwhile: a flat
run of them is no room that stopped changing. So the readings are taken as
the sensors gave them (`_readings`), told by `co2_reported` and
`climate_reported` in each sample: the minute the sensors behind the CO2,
and behind the temperature and humidity, last reported. Where a sample has
none, it is a reading.
"""

from __future__ import annotations

from typing import Any

from .air_physics import OUTDOOR_CO2_PPM

# How far back a drop is looked for, in minutes.
START_WINDOW = 6.0
STOP_WINDOW = 4.0
# CO2 has to be this far above outdoors before a drop means anything.
MIN_CO2_EXCESS = 200.0
# Share of that excess that has to disappear within the window. Leaks and
# mechanical ventilation manage a few percent in that time, a window far more.
CO2_DROP_SHARE = 0.15
MIN_CO2_DROP = 60.0
# Without CO2: the room has to cool and dry at the same time.
MIN_TEMPERATURE_DROP = 0.7
MIN_HUMIDITY_DROP = 0.4
MIN_OUTDOOR_DIFFERENCE = 5.0
# An airing found this way never lasts longer than this.
MAX_DETECTED_MINUTES = 60.0
# CO2 that noticed an airing is waited for this long when its readings stop,
# as long as the advice holds a missing CO2 reading.
CO2_GAP_MINUTES = 10.0
# Readings this close together count as the same level.
CO2_NOISE = 10.0
CO2_NOISE_SHARE = 0.02
TEMPERATURE_NOISE = 0.05
# A sensor that reports at least this often is read at every sample: when
# it says nothing, its value did not change.
EVERY_SAMPLE_MINUTES = 1.5
# Reports this close together are one report: two sensors of one room.
SAME_REPORT_MINUTES = 0.5
# How late a report may be before its sensor counts as quiet.
LATE_REPORT_MINUTES = 0.1
# An airing begins and ends between two readings. Further apart than
# this, that is too loosely timed to learn from.
LEARN_APART_MINUTES = 2.5

# Which report time tells whether a value was read anew. The temperature
# and humidity go by one: a sensor that reports either has read both.
_REPORTED = {
    "co2": "co2_reported",
    "temperature": "climate_reported",
    "absolute_humidity": "climate_reported",
}


def _recent(samples: list[dict[str, Any]], minutes: float) -> list[dict[str, Any]]:
    if not samples:
        return []
    newest = samples[-1]["minute"]
    return [sample for sample in samples if newest - sample["minute"] <= minutes + 1e-6]


def _values(samples: list[dict[str, Any]], key: str) -> list[tuple[float, float]]:
    return [
        (sample["minute"], sample[key])
        for sample in samples
        if sample.get(key) is not None
    ]


def repeats(sample: dict[str, Any], before: dict[str, Any] | None, key: str = "co2") -> bool:
    """Tell whether a sample only repeats the reading of the sample before it.

    It does when its value and the report of its sensor are both still
    those of that sample. Where nothing says when the sensor reported, no
    sample is a repeat.
    """
    reported = sample.get(_REPORTED[key])
    return (
        before is not None
        and reported is not None
        and reported == before.get(_REPORTED[key])
        and sample[key] == before[key]
    )


def _report_gap(samples: list[dict[str, Any]], key: str) -> float | None:
    """Return the minutes the sensor of a reading leaves between two reports.

    The shortest it left among the samples, so a report that brought no
    new value does not make it look slower. None when nothing tells.
    """
    times = sorted(
        {
            sample[_REPORTED[key]]
            for sample in samples
            if sample.get(key) is not None and sample.get(_REPORTED[key]) is not None
        }
    )
    gaps = [
        later - earlier
        for earlier, later in zip(times, times[1:])
        if later - earlier >= SAME_REPORT_MINUTES
    ]
    return min(gaps) if gaps else None


def _readings(
    samples: list[dict[str, Any]], key: str
) -> tuple[list[dict[str, Any]], float | None]:
    """Return the samples that hold a reading of their own, oldest first.

    With them, the minutes between two reports of a sensor that reports
    less often than the samples are taken, None for any other.

    A sample that only repeats the one before it is a reading where the
    sensor reports about every sample: it would have told of a change. A
    sensor that reports less often says nothing between two reports
    whatever the air does, so its repeats are no readings, nor are any
    while nothing tells how often a sensor reports. Once it has been
    quiet for longer than it usually is, a report was due that brought
    nothing new: the same value is a reading then, at the minute it was
    due.
    """
    gap = _report_gap(samples, key)
    sparse = gap is not None and gap > EVERY_SAMPLE_MINUTES
    read: list[dict[str, Any]] = []
    before: dict[str, Any] | None = None
    for sample in samples:
        if sample.get(key) is None:
            continue
        again = repeats(sample, before, key)
        before = sample
        if not again or (gap is not None and not sparse):
            read.append(sample)
        elif sparse and sample["minute"] - read[-1]["minute"] > gap + LATE_REPORT_MINUTES:
            read.append({**sample, "minute": read[-1]["minute"] + gap})
    return read, gap if sparse else None


def _lately(
    samples: list[dict[str, Any]], key: str, minutes: float
) -> tuple[list[dict[str, Any]], float | None]:
    """Return the readings of the last minutes, or none when they are too few.

    Three are needed to tell anything. Of a sensor that reports less often
    than the samples are taken, they are the minutes before its last
    reading, which may be as old as it gets between two reports. Two of
    them are enough, and where its last reading has none before it in
    those minutes, the one before it is taken: what the air did between
    the two reports is all there is to go by. The minutes between two of
    its reports come with them.
    """
    read, gap = _readings(samples, key)
    newest = samples[-1]["minute"]
    if gap is None:
        read = [sample for sample in read if newest - sample["minute"] <= minutes + 1e-6]
        return (read if len(read) >= 3 else []), gap
    if not read or newest - read[-1]["minute"] > minutes + gap + 1e-6:
        return [], gap
    last = read[-1]["minute"]
    within = [sample for sample in read if last - sample["minute"] <= minutes + 1e-6]
    # Two reports make the minutes between them, so there are two readings.
    return (within if len(within) >= 2 else read[-2:]), gap


def detected_by(start: dict[str, Any]) -> str:
    """Tell which readings noticed an airing: "co2" or "climate".

    The same readings tell when it ends. A room with little CO2 to lose was
    noticed by cooling and drying, and its flat CO2 says nothing about the
    window.
    """
    signal = start.get("signal")
    if signal in ("co2", "climate"):
        return signal
    # Noticed before this was kept: CO2 high enough to show a fall was the sign.
    co2 = start.get("co2")
    return "co2" if co2 is not None and co2 - OUTDOOR_CO2_PPM >= MIN_CO2_EXCESS else "climate"


def airing_started(
    samples: list[dict[str, Any]],
    outdoor_temperature: float | None = None,
) -> dict[str, Any] | None:
    """Return the sample at which an airing began, or None when none did.

    The sample says which readings noticed it in `signal`, and in `apart`
    how many minutes lie between the two readings it began between.
    """
    recent = _recent(samples, START_WINDOW)
    if len(recent) < 3:
        return None

    read, _gap = _lately(samples, "co2", START_WINDOW)
    co2 = _values(read, "co2")
    if co2:
        peak = max(value for _minute, value in co2)
        latest_minute, latest = co2[-1]
        excess = peak - OUTDOOR_CO2_PPM
        drop = peak - latest
        still_falling = latest < co2[-2][1]
        # The last reading that was still at the top: the fall began after it.
        peak_minute = max(
            minute
            for minute, value in co2
            if peak - value <= max(CO2_NOISE, CO2_NOISE_SHARE * excess)
        )
        if (
            latest_minute > peak_minute
            and excess >= MIN_CO2_EXCESS
            and drop
            >= max(MIN_CO2_DROP, CO2_DROP_SHARE * excess)
            * _longer(latest_minute - peak_minute, START_WINDOW)
            and still_falling
        ):
            return {**_between(read, peak_minute, +1), "signal": "co2"}
        if excess >= MIN_CO2_EXCESS:
            # With enough CO2 in the room to show a fall, a cold draught alone
            # is no airing, nor is one before a sensor that reports now and
            # then has shown what the CO2 did. With little CO2 to lose, the
            # room cooling and drying together is still a sign.
            return None

    # The temperature and the humidity go by one report: the humidity is
    # taken at the readings of the temperature.
    warm, _gap = _lately(samples, "temperature", START_WINDOW)
    temperature = _values(warm, "temperature")
    humidity = _values(warm, "absolute_humidity")
    if not temperature or not humidity or outdoor_temperature is None:
        return None
    warmest = max(value for _minute, value in temperature)
    if warmest - outdoor_temperature < MIN_OUTDOOR_DIFFERENCE:
        return None
    warm_minute = max(
        minute for minute, value in temperature if warmest - value <= TEMPERATURE_NOISE
    )
    start = _sample_at(warm, warm_minute)
    start_humidity = start.get("absolute_humidity")
    if start_humidity is None or temperature[-1][0] <= warm_minute:
        return None
    longer = _longer(temperature[-1][0] - warm_minute, START_WINDOW)
    if (
        warmest - temperature[-1][1] >= MIN_TEMPERATURE_DROP * longer
        and start_humidity - humidity[-1][1] >= MIN_HUMIDITY_DROP * longer
    ):
        return {**_between(warm, warm_minute, +1), "signal": "climate"}
    return None


def airing_stopped(
    samples: list[dict[str, Any]],
    start: dict[str, Any],
    elapsed_minutes: float,
) -> bool:
    """Tell whether an airing that was noticed this way has ended."""
    if elapsed_minutes >= MAX_DETECTED_MINUTES:
        return True
    recent = _recent(samples, STOP_WINDOW)
    if len(recent) < 3:
        return False

    if detected_by(start) == "co2" and start.get("co2") is not None:
        read, gap = _lately(samples, "co2", STOP_WINDOW)
        co2 = _values(read, "co2")
        if co2:
            excess = max(1.0, start["co2"] - OUTDOOR_CO2_PPM)
            fell = co2[0][1] - co2[-1][1]
            if gap is not None:
                # The readings of a sensor that reports less often are not
                # the minutes of the window apart: what it fell in as many.
                fell *= STOP_WINDOW / (co2[-1][0] - co2[0][0])
            # Hardly falling any more, or rising again: the window is shut.
            # That also covers a room that simply ran out of CO2 to lose.
            return fell < 0.03 * excess
        seen = _values(samples, "co2")
        if seen and recent[-1]["minute"] - seen[-1][0] <= CO2_GAP_MINUTES + 1e-6:
            # The CO2 sensor missed a few readings, or has not reported
            # since its last one: a level temperature says nothing about an
            # airing that CO2 noticed, so wait for it.
            return False

    temperature = _values(_lately(samples, "temperature", STOP_WINDOW)[0], "temperature")
    if temperature:
        coldest = min(value for _minute, value in temperature)
        return temperature[-1][1] - coldest >= 0.3 or (
            temperature[0][1] - temperature[-1][1] < 0.1 and elapsed_minutes >= 10
        )
    # Neither the CO2 nor the temperature has been read for a while: the
    # sensors stopped, or changed and are not compared with the start.
    # Nothing can show the window shut any more, so the airing ends, on the
    # readings from before (airing_end). A sensor that has not reported
    # since its last reading is not one that stopped: its value is still in
    # the samples, and the airing waits for its report.
    # An airing noticed by cooling and drying is not ended by the CO2.
    keys = ("temperature",) if detected_by(start) == "climate" else ("co2", "temperature")
    seen = [
        sample["minute"]
        for sample in samples
        if any(sample.get(key) is not None for key in keys)
    ]
    # Nothing seen at all (the history starts empty after a restart): wait
    # the same ten minutes from the first sample.
    last = seen[-1] if seen else samples[0]["minute"]
    return recent[-1]["minute"] - last > CO2_GAP_MINUTES + 1e-6


def airing_end(
    samples: list[dict[str, Any]],
    started_minute: float,
    start: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Return the sample at which an airing that was noticed really ended.

    The end only shows minutes after the window shut, once the readings have
    been level for a while. The airing itself stopped where they bottomed out,
    judged first by the readings that noticed it. `apart` in the sample is
    how many minutes lie between the two readings it ended between.
    """
    order = [("co2", CO2_NOISE), ("temperature", TEMPERATURE_NOISE)]
    if start is not None and detected_by(start) == "climate":
        order.reverse()
    for key, noise in order:
        read, gap = _readings(samples, key)
        since = [sample for sample in read if sample["minute"] >= started_minute - 1e-6]
        values = _values(since, key)
        if len(values) < (3 if gap is None else 2):
            continue
        lowest = min(value for _minute, value in values)
        low_minute = min(minute for minute, value in values if value - lowest <= noise)
        return _between(since, low_minute, -1)
    return None


def _longer(minutes: float, window: float) -> float:
    """Return how many times longer than a window some minutes are, 1 at least.

    A fall is held against what a window of minutes may show. Readings
    further apart than the window have had that many times longer for it.
    """
    return max(1.0, minutes / window)


def _sample_at(samples: list[dict[str, Any]], minute: float) -> dict[str, Any]:
    return next(sample for sample in samples if sample["minute"] == minute)


def _between(
    samples: list[dict[str, Any]], minute: float, direction: int
) -> dict[str, Any]:
    """Return a sample, timed halfway towards its neighbour.

    A window opens or shuts somewhere between two readings. Halfway is the
    fairest guess, and it keeps the length of an airing from being overstated
    by a whole reading at either end. `apart` in the sample says how many
    minutes the two are apart: how loosely it is timed.
    """
    index = next(i for i, sample in enumerate(samples) if sample["minute"] == minute)
    sample = dict(samples[index])
    neighbour = index + direction
    if 0 <= neighbour < len(samples):
        other = samples[neighbour]["minute"]
        sample["minute"] = (minute + other) / 2
        sample["apart"] = abs(other - minute)
    return sample
