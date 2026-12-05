"""Noticing that a room is being aired without a sensor on the window.

An open window shows in the room itself: CO2 falls far faster than it ever
does through gaps and vents, and in cold weather the temperature and the
amount of moisture in the air drop together. Samples are taken about once a
minute; each is a mapping with `minute`, `co2`, `absolute_humidity` and
`temperature`, of which any value may be missing.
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

    The sample says which readings noticed it in `signal`.
    """
    recent = _recent(samples, START_WINDOW)
    if len(recent) < 3:
        return None

    co2 = _values(recent, "co2")
    if len(co2) >= 3:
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
            and drop >= max(MIN_CO2_DROP, CO2_DROP_SHARE * excess)
            and still_falling
        ):
            return {**_between(recent, peak_minute, +1), "signal": "co2"}
        if excess >= MIN_CO2_EXCESS:
            # With enough CO2 in the room to show a fall, a cold draught alone
            # is no airing. With little CO2 to lose, the room cooling and
            # drying together is still a sign.
            return None

    temperature = _values(recent, "temperature")
    humidity = _values(recent, "absolute_humidity")
    if len(temperature) < 3 or len(humidity) < 3 or outdoor_temperature is None:
        return None
    warmest = max(value for _minute, value in temperature)
    if warmest - outdoor_temperature < MIN_OUTDOOR_DIFFERENCE:
        return None
    warm_minute = max(
        minute for minute, value in temperature if warmest - value <= TEMPERATURE_NOISE
    )
    start = _sample_at(recent, warm_minute)
    start_humidity = start.get("absolute_humidity")
    if start_humidity is None or temperature[-1][0] <= warm_minute:
        return None
    if (
        warmest - temperature[-1][1] >= MIN_TEMPERATURE_DROP
        and start_humidity - humidity[-1][1] >= MIN_HUMIDITY_DROP
    ):
        return {**_between(recent, warm_minute, +1), "signal": "climate"}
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

    co2 = _values(recent, "co2")
    if detected_by(start) == "co2" and start.get("co2") is not None:
        if len(co2) >= 3:
            excess = max(1.0, start["co2"] - OUTDOOR_CO2_PPM)
            fell = co2[0][1] - co2[-1][1]
            # Hardly falling any more, or rising again: the window is shut.
            # That also covers a room that simply ran out of CO2 to lose.
            return fell < 0.03 * excess
        seen = _values(samples, "co2")
        if seen and recent[-1]["minute"] - seen[-1][0] <= CO2_GAP_MINUTES + 1e-6:
            # The CO2 sensor missed a few readings: a level temperature says
            # nothing about an airing that CO2 noticed, so wait for it.
            return False

    temperature = _values(recent, "temperature")
    if len(temperature) >= 3:
        coldest = min(value for _minute, value in temperature)
        return temperature[-1][1] - coldest >= 0.3 or (
            temperature[0][1] - temperature[-1][1] < 0.1 and elapsed_minutes >= 10
        )
    # Neither the CO2 nor the temperature has been read for a while: the
    # sensors stopped, or changed and are not compared with the start.
    # Nothing can show the window shut any more, so the airing ends, on the
    # readings from before (airing_end).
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
    judged first by the readings that noticed it.
    """
    since = [sample for sample in samples if sample["minute"] >= started_minute - 1e-6]
    order = [("co2", CO2_NOISE), ("temperature", TEMPERATURE_NOISE)]
    if start is not None and detected_by(start) == "climate":
        order.reverse()
    for key, noise in order:
        values = _values(since, key)
        if len(values) < 3:
            continue
        lowest = min(value for _minute, value in values)
        low_minute = min(minute for minute, value in values if value - lowest <= noise)
        return _between(since, low_minute, -1)
    return None


def _sample_at(samples: list[dict[str, Any]], minute: float) -> dict[str, Any]:
    return next(sample for sample in samples if sample["minute"] == minute)


def _between(
    samples: list[dict[str, Any]], minute: float, direction: int
) -> dict[str, Any]:
    """Return a sample, timed halfway towards its neighbour.

    A window opens or shuts somewhere between two readings. Halfway is the
    fairest guess, and it keeps the length of an airing from being overstated
    by a whole reading at either end.
    """
    index = next(i for i, sample in enumerate(samples) if sample["minute"] == minute)
    sample = dict(samples[index])
    neighbour = index + direction
    if 0 <= neighbour < len(samples):
        sample["minute"] = (minute + samples[neighbour]["minute"]) / 2
    return sample
