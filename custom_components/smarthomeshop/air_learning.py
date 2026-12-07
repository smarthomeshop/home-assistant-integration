"""What a room teaches about itself every time it is aired.

The floor plan gives a first estimate of how fast a room exchanges air. Real
rooms differ: a window that only opens halfway, a door left open, a draught
through the house. Each airing shows how fast CO2, moisture and warmth really
left, and that corrects the estimate for the next time. Between airings the
room shows how fast CO2 and moisture build up again, which is what the
forecast of the next airing runs on.

The correction is stored relative to the estimate for the weather at that
moment, so an airing on a frosty day also improves the advice for a mild one.
"""

from __future__ import annotations

from typing import Any

from .air_physics import (
    CO2_PER_PERSON_M3_H,
    MOISTURE_PER_PERSON_G_H,
    OUTDOOR_CO2_PPM,
    absolute_humidity_at,
    measured_time_constant,
)

# An airing shorter or longer than this says little about the room.
MIN_AIRING_MINUTES = 2.0
MAX_AIRING_MINUTES = 60.0
# How far a value has to be from outdoors before its drop can be trusted.
MIN_CO2_SPAN = 150.0
MIN_HUMIDITY_SPAN = 1.0
MIN_TEMPERATURE_SPAN = 4.0

EXCHANGE_FACTOR_RANGE = (0.2, 5.0)
THERMAL_FACTOR_RANGE = (2.0, 40.0)
CO2_RISE_RANGE = (-500.0, 2000.0)
HUMIDITY_RISE_RANGE = (-2.0, 2.0)

# Walls and furniture keep giving off warmth, so a thermometer in the room
# drops far slower than the air is replaced: about twelve times in an
# ordinary furnished room.
DEFAULT_THERMAL_FACTOR = 12.0
# From this many airings on the room counts as known.
LEARNED_AFTER = 3
# A new measurement never weighs less than this, so a room that changes
# (new windows, different habits) is picked up within a few airings.
_MIN_WEIGHT = 0.25


def default_model() -> dict[str, Any]:
    """Return the model of a room nothing is known about yet."""
    return {
        "exchange_factor": 1.0,
        "exchange_samples": 0,
        "thermal_factor": DEFAULT_THERMAL_FACTOR,
        "thermal_samples": 0,
        "co2_rise_per_hour": None,
        "co2_rise_samples": 0,
        "humidity_rise_per_hour": None,
        "humidity_rise_samples": 0,
    }


def normalise_model(raw: Any) -> dict[str, Any]:
    """Return a stored model with every value present and within its range."""
    model = default_model()
    if not isinstance(raw, dict):
        return model
    model["exchange_factor"] = _within(
        raw.get("exchange_factor"), EXCHANGE_FACTOR_RANGE, 1.0
    )
    model["thermal_factor"] = _within(
        raw.get("thermal_factor"), THERMAL_FACTOR_RANGE, DEFAULT_THERMAL_FACTOR
    )
    model["co2_rise_per_hour"] = _within(
        raw.get("co2_rise_per_hour"), CO2_RISE_RANGE, None
    )
    model["humidity_rise_per_hour"] = _within(
        raw.get("humidity_rise_per_hour"), HUMIDITY_RISE_RANGE, None
    )
    for key in (
        "exchange_samples",
        "thermal_samples",
        "co2_rise_samples",
        "humidity_rise_samples",
    ):
        model[key] = _count(raw.get(key))
    return model


def is_learned(model: dict[str, Any]) -> bool:
    """Tell whether enough airings were seen to trust the room's own numbers."""
    return _count(model.get("exchange_samples")) >= LEARNED_AFTER


def learn_from_airing(
    model: dict[str, Any],
    *,
    minutes: float,
    modelled_time_constant: float | None,
    start: dict[str, float | None],
    end: dict[str, float | None],
    outdoor: dict[str, float | None],
    people: float | None = None,
    volume: float | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return the model after one airing, and what that airing showed.

    `start` and `end` hold `co2`, `absolute_humidity` and `temperature` of the
    room when the window opened and closed; `outdoor` the same for outside.
    `modelled_time_constant` is the estimate for that moment without any
    learned correction. `people` is how many were in the room on average
    while it was aired (None: nobody knows) and `volume` the room they were
    in, in m3.
    """
    model = normalise_model(model)
    seen: dict[str, Any] = {"minutes": round(minutes, 1)}
    if not MIN_AIRING_MINUTES <= minutes <= MAX_AIRING_MINUTES:
        return model, seen

    air_time = None
    # Who was in the room went on breathing, so its CO2 fell slower than the
    # air was replaced. What is learned is the exchange of the window itself:
    # the balance an estimate runs on adds who is in the room again, and
    # would count them twice on a time that already had them in it.
    occupied = bool(people and people > 0)
    breathed = moisture = 0.0
    if occupied and volume and volume > 0:
        breathed = people * CO2_PER_PERSON_M3_H / volume * 1_000_000
        # In grams per m3 an hour, as the humidity is compared.
        moisture = people * MOISTURE_PER_PERSON_G_H / volume
    # Without the size of the room nothing says what its people added: such
    # an airing is not learned from, rather than read as a slower window.
    sized = bool(breathed) or not occupied
    # CO2 is the cleanest tracer: nothing in the room stores or releases it.
    co2_time = None
    if sized:
        co2_time = _decay(start, end, {"co2": outdoor.get("co2") or OUTDOOR_CO2_PPM},
                          "co2", minutes, MIN_CO2_SPAN, breathed)
    # Moisture mixes by its vapour pressure: every reading is taken at the
    # room's temperature as the window opened before the drop is measured.
    # Who was in the room added moisture as well, which is taken out as
    # their CO2 is: a room that is aired while it is in use goes on learning.
    room_temperature = start.get("temperature")
    humidity_time = None
    if sized:
        humidity_time = _decay(
            _moisture_at(start, room_temperature),
            _moisture_at(end, room_temperature),
            _moisture_at(outdoor, room_temperature),
            "absolute_humidity",
            minutes,
            MIN_HUMIDITY_SPAN,
            moisture,
        )
    if co2_time is not None:
        air_time, seen["tracer"] = co2_time, "co2"
    elif humidity_time is not None:
        air_time, seen["tracer"] = humidity_time, "humidity"

    if air_time is not None:
        seen["time_constant"] = round(air_time, 1)
        if modelled_time_constant and modelled_time_constant > 0:
            sample = _within(
                air_time / modelled_time_constant, EXCHANGE_FACTOR_RANGE, 1.0
            )
            model["exchange_factor"] = round(
                _blend(model["exchange_factor"], sample, model["exchange_samples"]), 3
            )
            model["exchange_samples"] += 1

    thermal_time = _decay(
        start, end, outdoor, "temperature", minutes, MIN_TEMPERATURE_SPAN
    )
    reference = air_time
    if reference is None and modelled_time_constant:
        reference = modelled_time_constant * model["exchange_factor"]
    if thermal_time is not None and reference:
        seen["thermal_time_constant"] = round(thermal_time, 1)
        sample = _within(
            thermal_time / reference, THERMAL_FACTOR_RANGE, DEFAULT_THERMAL_FACTOR
        )
        model["thermal_factor"] = round(
            _blend(model["thermal_factor"], sample, model["thermal_samples"]), 3
        )
        model["thermal_samples"] += 1
    return model, seen


def learn_build_up(
    model: dict[str, Any],
    *,
    hours: float,
    occupied_share: float,
    co2_start: float | None = None,
    co2_end: float | None = None,
    humidity_start: float | None = None,
    humidity_end: float | None = None,
) -> dict[str, Any]:
    """Return the model after a stretch with the windows closed.

    CO2 only counts while somebody was in the room nearly all the time, since
    that is the situation the forecast is about. Humidity counts always.
    """
    model = normalise_model(model)
    if hours < 0.5:
        return model
    if co2_start is not None and co2_end is not None and occupied_share >= 0.8:
        sample = _within((co2_end - co2_start) / hours, CO2_RISE_RANGE, 0.0)
        previous = model["co2_rise_per_hour"]
        model["co2_rise_per_hour"] = round(
            sample
            if previous is None
            else _blend(previous, sample, model["co2_rise_samples"]),
            1,
        )
        model["co2_rise_samples"] += 1
    if humidity_start is not None and humidity_end is not None:
        sample = _within(
            (humidity_end - humidity_start) / hours, HUMIDITY_RISE_RANGE, 0.0
        )
        previous = model["humidity_rise_per_hour"]
        model["humidity_rise_per_hour"] = round(
            sample
            if previous is None
            else _blend(previous, sample, model["humidity_rise_samples"]),
            3,
        )
        model["humidity_rise_samples"] += 1
    return model


def _decay(
    start: dict[str, float | None],
    end: dict[str, float | None],
    outdoor: dict[str, float | None],
    key: str,
    minutes: float,
    min_span: float,
    source_per_hour: float = 0.0,
) -> float | None:
    first, last, outside = start.get(key), end.get(key), outdoor.get(key)
    if first is None or last is None or outside is None:
        return None
    if first - outside < min_span:
        return None
    return measured_time_constant(first, last, outside, minutes, source_per_hour)


def _moisture_at(
    reading: dict[str, float | None], temperature: float | None
) -> dict[str, float | None]:
    """The reading with its absolute humidity as if the air had `temperature`."""
    absolute, own = reading.get("absolute_humidity"), reading.get("temperature")
    if absolute is None or own is None or temperature is None:
        return reading
    return {**reading, "absolute_humidity": absolute_humidity_at(absolute, own, temperature)}


def _blend(previous: float, sample: float, samples: int) -> float:
    weight = max(_MIN_WEIGHT, 1 / (samples + 1))
    return previous + (sample - previous) * weight


def _within(value: Any, bounds: tuple[float, float], fallback: float | None) -> Any:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    if value != value:  # NaN
        return fallback
    return min(bounds[1], max(bounds[0], float(value)))


def _count(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return max(0, int(value))
