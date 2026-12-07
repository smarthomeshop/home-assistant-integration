"""Building physics behind the room air advice.

Everything here is a plain function on numbers, so the advice can be checked
without Home Assistant. Temperatures are in degrees Celsius, relative
humidity in percent, absolute humidity in grams of water per cubic metre of
air and time in minutes unless a name says otherwise.
"""

from __future__ import annotations

import math

# Magnus coefficients for the saturation vapour pressure over water, as the
# WMO recommends them. They hold from -45 to 60 degrees Celsius.
_MAGNUS_A_HPA = 6.112
_MAGNUS_B = 17.62
_MAGNUS_C = 243.12

# Grams of water per cubic metre for one hectopascal of vapour pressure at one
# kelvin: the molar mass of water divided by the gas constant.
_VAPOUR_GRAMS_PER_HPA_K = 216.7
_KELVIN = 273.15

GRAVITY_M_S2 = 9.81
# How much of a window opening really carries air: the usual discharge
# coefficient of a sharp-edged opening.
DISCHARGE_COEFFICIENT = 0.6
# Outdoor air holds roughly this much CO2.
OUTDOOR_CO2_PPM = 420.0
# CO2 a resting adult breathes out, in cubic metres per hour.
CO2_PER_PERSON_M3_H = 0.019
# Water vapour a person at rest gives off, breathing and through the skin.
MOISTURE_PER_PERSON_G_H = 45.0


def saturation_vapour_pressure(temperature: float) -> float:
    """Return the most water vapour air can hold, as a pressure in hPa."""
    return _MAGNUS_A_HPA * math.exp(
        _MAGNUS_B * temperature / (_MAGNUS_C + temperature)
    )


def vapour_pressure(temperature: float, humidity: float) -> float:
    """Return the vapour pressure in hPa of air at a relative humidity."""
    return saturation_vapour_pressure(temperature) * _percent(humidity) / 100


def absolute_humidity(temperature: float, humidity: float) -> float:
    """Return the grams of water in one cubic metre of air."""
    return (
        _VAPOUR_GRAMS_PER_HPA_K
        * vapour_pressure(temperature, humidity)
        / (_KELVIN + temperature)
    )


def absolute_humidity_at(
    absolute: float, temperature: float, at_temperature: float
) -> float:
    """Return the grams of water per cubic metre once this air has another temperature.

    Air keeps its vapour pressure when it warms up or cools down, but it
    expands as it warms: the same water then fills more space. Outdoor air is
    compared with the room this way, once it has the room's temperature,
    which is what opening a window mixes in.
    """
    return absolute * (_KELVIN + temperature) / (_KELVIN + at_temperature)


def relative_humidity_from_absolute(temperature: float, absolute: float) -> float:
    """Return the relative humidity of air holding `absolute` g/m3."""
    pressure = max(0.0, absolute) * (_KELVIN + temperature) / _VAPOUR_GRAMS_PER_HPA_K
    return min(100.0, 100 * pressure / saturation_vapour_pressure(temperature))


def dew_point(temperature: float, humidity: float) -> float | None:
    """Return the temperature at which this air starts to condense."""
    pressure = vapour_pressure(temperature, humidity)
    if pressure <= 0:
        return None
    ratio = math.log(pressure / _MAGNUS_A_HPA)
    return _MAGNUS_C * ratio / (_MAGNUS_B - ratio)


def surface_temperature(
    indoor_temperature: float, outdoor_temperature: float, temperature_factor: float
) -> float:
    """Return the temperature of the coldest inside surface of an outer wall.

    The temperature factor (fRsi in EN ISO 13788) says how far the surface
    follows the room instead of the weather: 1 is as warm as the room, 0 as
    cold as outside. A thermal bridge in an older home sits near 0.5, a well
    insulated wall near 0.85.
    """
    if outdoor_temperature >= indoor_temperature:
        return indoor_temperature
    factor = min(1.0, max(0.0, temperature_factor))
    return outdoor_temperature + factor * (indoor_temperature - outdoor_temperature)


def surface_relative_humidity(
    indoor_temperature: float,
    indoor_humidity: float,
    outdoor_temperature: float,
    temperature_factor: float,
) -> float:
    """Return the relative humidity right at the coldest wall surface.

    The air against a cold wall holds the same amount of water as the room,
    but it is colder, so its relative humidity is higher. Mould grows where
    that stays above roughly 80 percent.
    """
    surface = surface_temperature(
        indoor_temperature, outdoor_temperature, temperature_factor
    )
    pressure = vapour_pressure(indoor_temperature, indoor_humidity)
    return min(100.0, 100 * pressure / saturation_vapour_pressure(surface))


def humidity_after_full_exchange(
    indoor_temperature: float, outdoor_absolute: float
) -> float:
    """Return the room's relative humidity once outdoor air has warmed up in it."""
    return relative_humidity_from_absolute(indoor_temperature, outdoor_absolute)


def window_airflow(
    opening_area: float,
    opening_height: float,
    indoor_temperature: float,
    outdoor_temperature: float,
    wind_speed: float = 0.0,
) -> float:
    """Return the air a window on one side of a room exchanges, in m3 per hour.

    Warm air leaves through the top of the opening and cold air enters at the
    bottom; the flow grows with the square root of the temperature difference.
    Wind adds to it. The two are combined the usual way, as the root of the
    summed squares.
    """
    if opening_area <= 0:
        return 0.0
    height = max(0.1, opening_height)
    mean_kelvin = _KELVIN + (indoor_temperature + outdoor_temperature) / 2
    difference = abs(indoor_temperature - outdoor_temperature)
    stack = (
        DISCHARGE_COEFFICIENT
        * opening_area
        / 3
        * math.sqrt(GRAVITY_M_S2 * height * difference / mean_kelvin)
    )
    wind = 0.025 * opening_area * max(0.0, wind_speed)
    return math.hypot(stack, wind) * 3600


def exchange_time_constant(volume: float, airflow: float) -> float | None:
    """Return the minutes in which 63 percent of the room air is replaced."""
    if volume <= 0 or airflow <= 0:
        return None
    return volume / airflow * 60


def fraction_replaced(minutes: float, time_constant: float) -> float:
    """Return which part of the room air is fresh after `minutes` of airing."""
    if minutes <= 0 or time_constant <= 0:
        return 0.0
    return 1 - math.exp(-minutes / time_constant)


def minutes_to_replace(fraction: float, time_constant: float) -> float | None:
    """Return the minutes of airing that replace `fraction` of the room air."""
    if time_constant <= 0:
        return None
    if fraction <= 0:
        return 0.0
    if fraction >= 1:
        return None
    return -time_constant * math.log(1 - fraction)


def fraction_to_reach(start: float, target: float, outdoor: float) -> float | None:
    """Return the part of the air to replace to bring a value to its target.

    Works for anything that mixes with outdoor air: CO2, absolute humidity or
    temperature. Returns 0 when the target is already met and None when
    outdoor air can never get the room there.
    """
    span = start - outdoor
    if abs(span) < 1e-9:
        return 0.0 if _reached(start, target, outdoor) else None
    fraction = (start - target) / span
    if fraction <= 0:
        return 0.0
    if fraction >= 1:
        return None
    return fraction


def minutes_until_drop(
    indoor_temperature: float,
    outdoor_temperature: float,
    max_drop: float,
    thermal_time_constant: float,
) -> float | None:
    """Return how long a window may stay open before the room cools too far.

    None means the room never cools that much, so no limit applies.
    """
    difference = indoor_temperature - outdoor_temperature
    if thermal_time_constant <= 0 or max_drop <= 0 or difference <= max_drop:
        return None
    return -thermal_time_constant * math.log(1 - max_drop / difference)


def measured_time_constant(
    start: float, end: float, outdoor: float, minutes: float, source_per_hour: float = 0.0
) -> float | None:
    """Return the time constant an airing showed, from its start and end value.

    `source_per_hour` is what the room itself added meanwhile, in the unit of
    the values: the CO2 or the moisture of who was in it. The value then
    fell slower than the air was replaced, and the time constant is the one
    whose balance ends where the airing did: `co2_after_presence`, read the
    other way round. A value that did not fall teaches nothing then: how
    much it rose says more about how many were in the room, which nothing
    counts, than about the window.
    """
    span = start - outdoor
    remaining = end - outdoor
    if minutes <= 0 or abs(span) < 1e-9:
        return None
    if source_per_hour > 0 and span > 0:
        if end >= start:
            return None
        hours = minutes / 60
        # The same bounds as without a source: an airing that replaced nearly
        # nothing or nearly everything of the air says too little.
        rate = _exchange_rate(
            start, end, outdoor, hours, source_per_hour,
            -math.log(0.98) / hours, -math.log(0.02) / hours,
        )
        return None if rate is None else 60 / rate
    ratio = remaining / span
    if ratio <= 0.02 or ratio >= 0.98:
        # Nearly everything or nearly nothing changed: too little to learn from.
        return None
    return -minutes / math.log(ratio)


def replaced_with_source(
    start: float, end: float, outdoor: float, minutes: float, source_per_hour: float
) -> float:
    """Return the share of the air an airing has replaced so far, from 0 to 1.

    For the bar of an airing that is going on. Without a source it is the
    share of the way to the outdoor value that the value went. With what the
    room itself added meanwhile (`source_per_hour`, as for
    `measured_time_constant`) the value went less far than the air did: the
    share is that of the exchange whose balance ends where the value is.
    """
    span = start - outdoor
    if span <= 0:
        return 0.0
    if source_per_hour <= 0 or minutes <= 0:
        return min(1.0, max(0.0, (start - end) / span))
    hours = minutes / 60
    # From next to nothing replaced to all but a thousandth of the air.
    slow, fast = 1e-6, -math.log(0.001) / hours
    if end >= _left_after(start, outdoor, hours, source_per_hour, slow):
        return 0.0
    if end <= _left_after(start, outdoor, hours, source_per_hour, fast):
        return 1.0
    rate = _exchange_rate(start, end, outdoor, hours, source_per_hour, slow, fast)
    return 1.0 - math.exp(-rate * hours)


def _left_after(
    start: float, outdoor: float, hours: float, source_per_hour: float, rate: float
) -> float:
    """What `rate` air changes per hour leave of the start value after `hours`."""
    balance = outdoor + source_per_hour / rate
    return balance + (start - balance) * math.exp(-rate * hours)


def _exchange_rate(
    start: float,
    end: float,
    outdoor: float,
    hours: float,
    source_per_hour: float,
    slow: float,
    fast: float,
) -> float | None:
    """Return the air changes per hour whose balance ends at `end`.

    Looked for between `slow` and `fast`; None when `end` is not between
    what those two leave.
    """
    if not (
        _left_after(start, outdoor, hours, source_per_hour, fast)
        < end
        < _left_after(start, outdoor, hours, source_per_hour, slow)
    ):
        return None
    # More exchange always leaves less, so halving the range finds it.
    for _ in range(60):
        rate = (slow + fast) / 2
        if _left_after(start, outdoor, hours, source_per_hour, rate) > end:
            slow = rate
        else:
            fast = rate
    return (slow + fast) / 2


def co2_after_presence(
    start: float,
    people: float,
    volume: float,
    minutes: float,
    air_changes_per_hour: float,
    outdoor: float = OUTDOOR_CO2_PPM,
) -> float:
    """Return the CO2 level after people spent `minutes` in a closed room.

    A mass balance: people add CO2, leaks through the building take it away.
    This is what a room without a CO2 sensor is judged by.
    """
    if volume <= 0 or minutes <= 0:
        return start
    hours = minutes / 60
    source = max(0.0, people) * CO2_PER_PERSON_M3_H / volume * 1_000_000
    leak = max(0.0, air_changes_per_hour)
    if leak < 1e-6:
        return start + source * hours
    balance = outdoor + source / leak
    return balance + (start - balance) * math.exp(-leak * hours)


def minutes_until_co2(
    start: float,
    target: float,
    people: float,
    volume: float,
    air_changes_per_hour: float,
    outdoor: float = OUTDOOR_CO2_PPM,
) -> float | None:
    """Return in how many minutes people bring a closed room to `target` ppm.

    The inverse of `co2_after_presence`. None when the room levels off below
    the target, where the leaks take away as much as the people add.
    """
    if start >= target:
        return 0.0
    if volume <= 0 or people <= 0:
        return None
    source = people * CO2_PER_PERSON_M3_H / volume * 1_000_000
    leak = max(0.0, air_changes_per_hour)
    if leak < 1e-6:
        return (target - start) / source * 60
    balance = outdoor + source / leak
    if balance <= target:
        return None
    return -math.log((balance - target) / (balance - start)) / leak * 60


def _reached(start: float, target: float, outdoor: float) -> bool:
    return (start <= target) if outdoor <= start else (start >= target)


def _percent(value: float) -> float:
    return min(100.0, max(0.0, value))
