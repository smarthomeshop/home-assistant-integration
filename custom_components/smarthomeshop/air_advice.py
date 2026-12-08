"""The air advice for one room, worked out from its measurements.

The advice answers four questions: does the room need fresh air, does opening
a window help right now, for how long, and when is it needed next. It looks at
CO2, humidity, the risk of mould on the coldest wall and, in summer, at free
cooling. Plain functions on plain values, so every rule can be tested.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
import math
import statistics
from typing import Any

from .air_physics import (
    CO2_PER_PERSON_M3_H,
    OUTDOOR_CO2_PPM,
    absolute_humidity,
    absolute_humidity_at,
    dew_point,
    exchange_time_constant,
    fraction_replaced,
    fraction_to_reach,
    humidity_after_full_exchange,
    measured_time_constant,
    minutes_to_replace,
    minutes_until_co2,
    minutes_until_drop,
    relative_humidity_from_absolute,
    replaced_with_source,
    saturation_vapour_pressure,
    surface_relative_humidity,
    surface_temperature,
    window_airflow,
)

# A need of this much or more means: time to act.
ACTION_NEED = 60
# Once a room asks for air it keeps asking until its need is this much lower,
# so a reading that hovers around the limit does not ask again and again.
ACTION_HYSTERESIS = 10
# In need points the humidity and the temperature move fast, so they keep
# asking until they are clearly better in their own units: the humidity until
# it is this many percent above its target, the temperature until it is this
# many degrees above where cooling starts.
HOLD_HUMIDITY_PERCENT = 4.0
HOLD_COOLING_DEGREES = 1.0
# The mould risk needs this many hours of humidity history: in the first
# hours one shower would count as the whole day.
MOULD_HISTORY_HOURS = 6.0

# Two humidity sensors are each a few percent off. Outdoor air only counts as
# drier or more humid when it differs by more than they can be wrong together.
HUMIDITY_MARGIN_G_M3 = 0.5

# The relative humidity at the coldest wall: fine below the first value, mould
# can grow from the second (the limit building standards use), urgent at the third.
MOULD_ANCHORS = (70.0, 80.0, 90.0)
# Minutes somebody spent in a room since it was aired, for rooms without CO2
# or volume data.
PRESENCE_ANCHORS = (60.0, 180.0, 360.0)

# Wind assumed when the weather does not report any, in metres per second.
DEFAULT_WIND_M_S = 1.5
# The least air movement counted at an open window, in metres per second.
MIN_WIND_M_S = 0.5
# Temperature difference assumed when the outdoor temperature is unknown.
DEFAULT_TEMPERATURE_DIFFERENCE = 8.0
# Outdoor relative humidity assumed when only the temperature is known.
DEFAULT_OUTDOOR_HUMIDITY = 80.0
# Without a target that outdoor air can reach, air until this much is replaced.
BEST_EFFORT_FRACTION = 0.86
# A routine airing with nothing urgent replaces this much of the air.
ROUTINE_FRACTION = 0.78
# Below this indoor humidity cold outdoor air makes a room uncomfortably dry.
DRY_AIR_HUMIDITY = 35.0
# Outdoor air has to be this much cooler before it cools a warm room.
COOLING_MARGIN = 2.0
# An airing that was told to close, as it is warmer outside or no longer
# cooler, stays that way until the outdoor air is this much cooler again.
COOLER_HOLD_DEGREES = 0.5
# For a room that airs to cool down, outdoor air up to this much warmer still
# counts as just as warm: an outdoor reading and a room's do not agree to the
# tenth of a degree, and that little is no heat to close a shared window for.
AS_WARM_DEGREES = 0.5
# The minutes still to go of an airing with somebody in the room count one
# person. When they end this many minutes later than the earliest end they
# were counted to, more is added to the air than that, or the window lets
# less through than it did: no count to go on promising, and the advice is
# that of a window that lets too little air through. It stays that until
# the last minutes show a window that gets there, as after the window was
# opened wider, so readings that go up and down a little do not make the
# card change its mind at every step. Minutes that are nearly over, this
# many or fewer, are left to run out.
GROWING_MINUTES = 5.0
# A CO2 sensor does not read the same air the same twice: a reading may
# lie this much above or under what the air holds. Near its end an airing
# with somebody in the room falls slowly, and so little moves the minute
# it is counted to be over by several. The end that is kept is therefore
# that of a reading this much higher, and an end has only moved away from
# it when it also has for a reading this much lower: for one person and a
# window that stay as they are, the second never comes after the first.
# Minutes are only given while a reading this much higher has them too,
# and a reading is in the range where the air is fine when it is this much
# under the limit of that range.
CO2_WOBBLE_PPM = 15.0
# Once a card has no minutes, the readings since the window opened say
# little of the window as it is now: it may have been opened wider. The
# window is then measured from the latest reading that is this many minutes
# old, and the minutes come back when that shows a window that gets there.
RECENT_MINUTES = 5.0
# They only come back when the reading before the latest one showed the
# same end, to within `GROWING_MINUTES`: while the end still moves that
# fast, part of what is looked back at is the window as it was. The
# reading before another is the latest one that is this many minutes
# older.
RECENT_STEP_MINUTES = 1.0
# The room steps once a minute, a few seconds early or late: a reading
# that is this much less than a step older is a step older.
STEP_SLACK_MINUTES = 0.1
# And when each of this many readings before did, every one a step before
# the next. A draught makes the CO2 at a sensor dip for two or three
# minutes at a time, as the logged readings of a sensor in a home show,
# and a breath at it makes it stick out above the room for as long.
# Neither is a window that was opened wider or put on the tilt, and what a
# card says does not change on one: it takes this many readings before
# the one of now that say the same, four in a row. Only readings that the
# sensor reported count, each of them once: a value that is still the one
# of an earlier step shows nothing new.
RECENT_STEPS = 3
# How fast the CO2 fell or rose before a reading is taken from this many
# of the readings before it: the middle one of the paces between every
# two of them, which a few readings that are a little off do not move.
PACE_READINGS = 10
# A fall slows down as the room gets to where the window leaves it, and so
# does a rise, but not at once: over the minutes that are looked back at,
# the CO2 is taken to have kept at least this share of the pace before.
PACE_KEPT = 0.5
# The further off an end is, the more a reading that is a little off moves
# it: half an hour ahead, 10 ppm makes several minutes. The same end is
# therefore one within `GROWING_MINUTES`, or within this share of the
# minutes that are still to go when that is more. Without it the minutes
# of a window that takes its time would not come back for a sensor whose
# readings go up and down a little.
RECENT_END_SHARE = 0.25
# With somebody in the room the CO2 does not fall to the outdoor air but
# to what they and the window leave between them, which may lie above
# where an airing is done. Once this much of the air is replaced the
# window has done what it can: the card says from here that nearly all of
# the air is replaced, and the airing is done when the CO2 is in the range
# where the air is fine.
NEARLY_ALL_REPLACED = 0.95

STATES = (
    "ok",
    "air",
    "air_briefly",
    "wait",
    "keep_closed",
    "airing",
    "aired_enough",
    "close_window",
    "warming_up",
    "unknown",
)

# Closing for these reasons is routine: the planned time or limit is
# reached, or the outdoor air no longer dries the room.
ROUTINE_CLOSE = ("limit", "brief", "humid")


def routine_close(close_reason: str | None, airing: dict[str, Any] | None) -> bool:
    """Tell whether a window closes as the advice planned it.

    Also when the heating season ends an airing that ran past its time
    before the air is fresh, in this room or in a room at the same window:
    its card counted down to that, so it is no window that was left open.
    """
    if close_reason in ROUTINE_CLOSE:
        return True
    airing = airing or {}
    return close_reason == "long" and bool(
        airing.get("unfinished") or airing.get("unfinished_for")
    )


@dataclass(frozen=True)
class AirSettings:
    """The limits the advice works with."""

    humidity_target: float = 60.0
    co2_good: float = 800.0
    co2_action: float = 1200.0
    co2_urgent: float = 1600.0
    temperature_factor: float = 0.7
    max_temperature_drop: float = 2.0
    cooling_from: float = 24.0
    min_minutes: float = 3.0
    max_minutes: float = 30.0


@dataclass(frozen=True)
class RoomModel:
    """How fast a room exchanges air: floor plan first, then what was learned."""

    volume_m3: float = 40.0
    opening_area_m2: float = 1.2
    opening_height_m: float = 1.2
    slowdown: float = 1.0
    exchange_factor: float = 1.0
    thermal_factor: float = 12.0


@dataclass(frozen=True)
class Conditions:
    """What is known about a room and the weather at one moment."""

    temperature: float | None = None
    humidity: float | None = None
    co2: float | None = None
    co2_estimated: bool = False
    # The CO2 sensor missed a reading or two and `co2` is its last one: still
    # a measurement for an airing, not an estimate.
    co2_held: bool = False
    presence_minutes: float | None = None
    outdoor_temperature: float | None = None
    outdoor_mean_temperature: float | None = None
    outdoor_humidity: float | None = None
    wind_speed: float | None = None
    heating: bool = False
    window_open: bool | None = None
    # The indoor absolute humidity averaged over about a day, in g/m3. Mould
    # needs a wall that stays damp for days, so the mould risk follows this
    # rather than a single shower or cooking peak.
    day_absolute_humidity: float | None = None
    # How many hours of readings that average stands on (None: not known).
    day_hours: float | None = None


@dataclass
class Advice:
    """The outcome for one room."""

    state: str = "unknown"
    need: int = 0
    recommended: bool = False
    reason: str | None = None
    scores: dict[str, int] = field(default_factory=dict)
    blocked: list[str] = field(default_factory=list)
    effect: str | None = None
    outdoor_humidity_assumed: bool = False
    minutes: int | None = None
    limited_by: str | None = None
    # The reasons that ask for air now, each from its own level.
    asking: list[str] = field(default_factory=list)
    # The longest this room may be aired now, and why: "maximum" (the
    # setting) or "temperature" (the warmth it may lose while heating).
    # Rooms that share a window keep their one airing within it.
    limit_minutes: int | None = None
    limit_reason: str | None = None
    time_constant: float | None = None
    absolute_humidity: float | None = None
    outdoor_absolute_humidity: float | None = None
    # The water of the outdoor air once it has the room's temperature: what
    # airing mixes in, so what the room is compared with. Not shown.
    outdoor_absolute_in_room: float | None = None
    dew_point: float | None = None
    surface_humidity: float | None = None
    surface_humidity_day: float | None = None
    surface_temperature: float | None = None
    mould_level: str | None = None
    # The hours of readings the mould risk stands on, at most a day.
    day_hours: int | None = None
    humidity_after: float | None = None
    # What the airing should bring the room to, so an airing in progress can
    # check the measurements instead of the clock: "co2" in ppm and
    # "absolute_humidity" in g/m3.
    targets: dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        """Return the advice as plain values for entities and the panel."""
        return {
            "state": self.state,
            "need": self.need,
            "recommended": self.recommended,
            "reason": self.reason,
            "scores": dict(self.scores),
            "blocked": list(self.blocked),
            "effect": self.effect,
            "outdoor_humidity_assumed": self.outdoor_humidity_assumed,
            "minutes": self.minutes,
            "limited_by": self.limited_by,
            "limit_minutes": self.limit_minutes,
            "limit_reason": self.limit_reason,
            "time_constant": _rounded(self.time_constant, 1),
            "absolute_humidity": _rounded(self.absolute_humidity, 1),
            "outdoor_absolute_humidity": _rounded(self.outdoor_absolute_humidity, 1),
            "dew_point": _rounded(self.dew_point, 1),
            "surface_humidity": _rounded(self.surface_humidity, 0),
            "surface_humidity_day": _rounded(self.surface_humidity_day, 0),
            "surface_temperature": _rounded(self.surface_temperature, 1),
            "mould_level": self.mould_level,
            "day_hours": self.day_hours,
            "humidity_after": _rounded(self.humidity_after, 0),
        }


def need_score(value: float, comfortable: float, action: float, urgent: float) -> int:
    """Turn a measurement into a need from 0 to 100.

    Nothing at the comfortable value, exactly the action need at the action
    value and 100 at the urgent value, in straight lines between them.
    """
    if value <= comfortable:
        return 0
    if value >= urgent:
        return 100
    if value <= action:
        share = (value - comfortable) / (action - comfortable)
        return round(share * ACTION_NEED)
    share = (value - action) / (urgent - action)
    return round(ACTION_NEED + share * (100 - ACTION_NEED))


def mould_level(surface_humidity: float | None) -> str | None:
    """Name the mould risk at the coldest wall."""
    if surface_humidity is None:
        return None
    if surface_humidity >= MOULD_ANCHORS[1]:
        return "high"
    if surface_humidity >= MOULD_ANCHORS[0]:
        return "raised"
    return "low"


def airing_effect(
    indoor_absolute: float, outdoor_absolute: float
) -> str:
    """Tell what opening a window does to the humidity of a room."""
    difference = indoor_absolute - outdoor_absolute
    if difference >= HUMIDITY_MARGIN_G_M3:
        return "dries"
    if difference <= -HUMIDITY_MARGIN_G_M3:
        return "moistens"
    return "neutral"


def exchange_minutes(model: RoomModel, conditions: Conditions) -> float | None:
    """Return the minutes in which 63 percent of the room air is replaced."""
    indoor = conditions.temperature if conditions.temperature is not None else 20.0
    outdoor = conditions.outdoor_temperature
    if outdoor is None:
        outdoor = indoor - DEFAULT_TEMPERATURE_DIFFERENCE
    wind = conditions.wind_speed if conditions.wind_speed is not None else DEFAULT_WIND_M_S
    # Some air always moves through an open window, also on a still day
    # with the same temperature inside and out.
    wind = max(MIN_WIND_M_S, wind)
    airflow = window_airflow(
        model.opening_area_m2, model.opening_height_m, indoor, outdoor, wind
    )
    base = exchange_time_constant(model.volume_m3, airflow)
    if base is None:
        return None
    return base * model.slowdown * model.exchange_factor


def _humidity_goal(
    conditions: Conditions, settings: AirSettings, scores: dict[str, int]
) -> float | None:
    """Return the absolute humidity an airing should bring the room down to."""
    assert conditions.temperature is not None
    goals: list[float] = []
    if scores.get("humidity"):
        goals.append(
            absolute_humidity(conditions.temperature, settings.humidity_target - 5)
        )
    if scores.get("mould"):
        outdoor = _wall_outdoor(conditions)
        if outdoor is not None:
            surface = surface_temperature(
                conditions.temperature, outdoor, settings.temperature_factor
            )
            # The vapour pressure at which the wall sits at the safe limit.
            safe = saturation_vapour_pressure(surface) * MOULD_ANCHORS[0] / 100
            room = saturation_vapour_pressure(conditions.temperature)
            goals.append(
                absolute_humidity(conditions.temperature, min(100.0, 100 * safe / room))
            )
    return min(goals) if goals else None


def _wall_outdoor(conditions: Conditions) -> float | None:
    """Walls follow the weather slowly, so they are judged by its average."""
    if conditions.outdoor_mean_temperature is not None:
        return conditions.outdoor_mean_temperature
    return conditions.outdoor_temperature


def _humidity_need(humidity: float, settings: AirSettings) -> int:
    target = settings.humidity_target
    return need_score(humidity, target, target + 8, target + 20)


def _cooling_need(temperature: float, settings: AirSettings) -> int:
    start = settings.cooling_from
    return need_score(temperature, start, start + 2, start + 5)


def hold_levels(settings: AirSettings) -> dict[str, int]:
    """The need at which each reason keeps asking once a room asks for air."""
    return {
        "co2": ACTION_NEED - ACTION_HYSTERESIS,
        "mould": ACTION_NEED - ACTION_HYSTERESIS,
        "humidity": _humidity_need(settings.humidity_target + HOLD_HUMIDITY_PERCENT, settings),
        "cooling": _cooling_need(settings.cooling_from + HOLD_COOLING_DEGREES, settings),
    }


def evaluate(
    conditions: Conditions,
    model: RoomModel | None = None,
    settings: AirSettings | None = None,
    *,
    was_recommended: bool = False,
    was_hinting: bool = False,
    held: Collection[str] | None = None,
) -> Advice:
    """Work out the advice for one room.

    `was_recommended` tells that the room already asked for air: it then keeps
    asking until the need is clearly lower, not at the first reading below it.
    `held` names the reasons it asked for: only those keep asking below the
    action need, so a request for fresh air does not turn into one for a
    little warmth or damp that never asked. None holds every reason.
    `was_hinting` does the same for the hint to air once it is cooler outside.
    """
    model = model or RoomModel()
    settings = settings or AirSettings()
    advice = Advice()
    temperature, humidity = conditions.temperature, conditions.humidity
    outdoor = conditions.outdoor_temperature
    scores: dict[str, int] = {}

    if conditions.co2 is not None:
        scores["co2"] = need_score(
            conditions.co2, settings.co2_good, settings.co2_action, settings.co2_urgent
        )
    elif conditions.presence_minutes is not None:
        scores["co2"] = need_score(conditions.presence_minutes, *PRESENCE_ANCHORS)

    if temperature is not None and humidity is not None:
        advice.absolute_humidity = absolute_humidity(temperature, humidity)
        advice.dew_point = dew_point(temperature, humidity)
        scores["humidity"] = _humidity_need(humidity, settings)
        wall_outdoor = _wall_outdoor(conditions)
        if wall_outdoor is not None:
            advice.surface_temperature = surface_temperature(
                temperature, wall_outdoor, settings.temperature_factor
            )
            advice.surface_humidity = surface_relative_humidity(
                temperature, humidity, wall_outdoor, settings.temperature_factor
            )
        history = conditions.day_hours
        if wall_outdoor is not None and (history is None or history >= MOULD_HISTORY_HOURS):
            if history is not None:
                advice.day_hours = round(min(24.0, history))
            day_humidity = humidity
            if conditions.day_absolute_humidity is not None:
                day_humidity = min(
                    100.0,
                    relative_humidity_from_absolute(
                        temperature, conditions.day_absolute_humidity
                    ),
                )
            advice.surface_humidity_day = surface_relative_humidity(
                temperature, day_humidity, wall_outdoor, settings.temperature_factor
            )
            advice.mould_level = mould_level(advice.surface_humidity_day)
            # Mould needs damp that lasts: one shower is a matter for the
            # humidity score, the day average is one for the mould score.
            scores["mould"] = need_score(advice.surface_humidity_day, *MOULD_ANCHORS)

    if outdoor is not None:
        outdoor_humidity = conditions.outdoor_humidity
        if outdoor_humidity is None:
            outdoor_humidity = DEFAULT_OUTDOOR_HUMIDITY
            advice.outdoor_humidity_assumed = True
        advice.outdoor_absolute_humidity = absolute_humidity(outdoor, outdoor_humidity)
        if advice.absolute_humidity is not None and temperature is not None:
            # Outdoor air warms up or cools down to the room once it is in:
            # warm summer air spreads its water over more space before it
            # dries the room, if it does.
            advice.outdoor_absolute_in_room = absolute_humidity_at(
                advice.outdoor_absolute_humidity, outdoor, temperature
            )
            advice.effect = airing_effect(
                advice.absolute_humidity, advice.outdoor_absolute_in_room
            )
            if advice.outdoor_humidity_assumed and advice.effect == "dries":
                # Unknown outdoor humidity: only promise drying when even
                # soaked outdoor air, as in rain, would still dry the room.
                soaked = absolute_humidity_at(absolute_humidity(outdoor, 100), outdoor, temperature)
                if airing_effect(advice.absolute_humidity, soaked) != "dries":
                    advice.effect = "neutral"

    # Without an outdoor temperature cooling is not ruled out: the advice
    # then says to open the windows once it is cooler outside.
    cooling_possible = (
        temperature is not None
        and not conditions.heating
        and (outdoor is None or outdoor <= temperature - COOLING_MARGIN)
    )
    if temperature is not None and not conditions.heating:
        cooling = _cooling_need(temperature, settings)
        if cooling:
            scores["cooling"] = cooling

    advice.scores = scores
    advice.time_constant = exchange_minutes(model, conditions)
    if advice.time_constant is not None:
        # Known in every state: a shared window asks no more of this room.
        longest, reason = _ceiling(conditions, model, settings, advice.time_constant)
        advice.limit_minutes = max(1, math.floor(longest + 1e-6))
        advice.limit_reason = reason

    # The mould risk follows the day average and stays up for a while after
    # the room has dried. It only asks for airing, or for waiting, while the
    # room is damper now than the coldest wall can take, with a margin so it
    # does not ask right after an airing that reached it. The level stays.
    dry_now = False
    if scores.get("mould") and temperature is not None and advice.absolute_humidity is not None:
        goal = _humidity_goal(conditions, settings, {"mould": scores["mould"]})
        dry_now = goal is not None and advice.absolute_humidity <= goal + 2 * HUMIDITY_MARGIN_G_M3
    # A reason only counts when opening a window does something about it.
    blocked: list[str] = []
    for reason in ("humidity", "mould"):
        if reason == "mould" and dry_now:
            continue
        if scores.get(reason) and advice.effect in ("moistens", "neutral"):
            blocked.append(reason)
    if scores.get("cooling") and not cooling_possible:
        blocked.append("cooling")
    advice.blocked = blocked
    helped = {
        reason: score
        for reason, score in scores.items()
        if reason not in blocked and not (reason == "mould" and dry_now)
    }
    # Cooling while the outdoor temperature is unknown is a hint to open the
    # windows once it is cooler, not a request: nothing tells when that is.
    cool_later = helped.pop("cooling", 0) if outdoor is None and "cooling" in helped else 0

    advice.need = max(scores.values(), default=0)
    if helped:
        advice.reason = max(helped, key=lambda reason: (helped[reason], reason == "co2"))
        if helped[advice.reason] == 0:
            advice.reason = None
    top_helped = max(helped.values(), default=0)
    top_blocked = max((scores[reason] for reason in blocked), default=0)

    if not scores:
        advice.state = "unknown"
        return advice

    levels = (
        {
            reason: level
            for reason, level in hold_levels(settings).items()
            if held is None or reason in held
        }
        if was_recommended
        else {}
    )
    advice.asking = sorted(
        reason for reason, score in helped.items() if score >= levels.get(reason, ACTION_NEED)
    )
    if advice.asking:
        # The reason said is one that asks: a held CO2 request in a warm room
        # stays about CO2, also when the warmth scores a little higher.
        advice.reason = max(advice.asking, key=lambda reason: (helped[reason], reason == "co2"))
        advice.recommended = True
        advice.minutes, advice.limited_by = _duration(
            conditions, model, settings, advice, helped, levels
        )
        # Fresh air is needed, but the open window also makes something worse.
        worsens = (
            advice.effect == "moistens"
            and max(scores.get("humidity", 0), scores.get("mould", 0)) >= ACTION_NEED
        ) or (
            scores.get("cooling", 0) >= ACTION_NEED
            and temperature is not None
            and outdoor is not None
            and outdoor > temperature
        )
        # Briefly needs a time: cooling has none and goes on while it helps,
        # whatever the humidity outside does.
        advice.state = (
            "air_briefly"
            if (worsens or advice.limited_by == "dry_air") and advice.minutes is not None
            else "air"
        )
    elif top_blocked >= ACTION_NEED:
        advice.reason = max(blocked, key=lambda reason: scores[reason])
        advice.state = "keep_closed" if advice.reason == "cooling" else "wait"
    elif cool_later >= (hold_levels(settings)["cooling"] if was_hinting else ACTION_NEED):
        # "Open a window once it is cooler outside": no time, no request.
        advice.state = "air"
        advice.reason = "cooling"
    else:
        advice.state = "ok"
        # Still say how long a routine airing takes, for whoever wants one.
        advice.minutes, advice.limited_by = _duration(
            conditions, model, settings, advice, helped
        )
    advice.humidity_after = _humidity_after(advice, temperature)
    return advice


def _humidity_after(advice: Advice, temperature: float | None) -> float | None:
    """Return the humidity once the advised airing is over and the room is warm again."""
    if (
        temperature is None
        or advice.minutes is None
        or not advice.time_constant
        or advice.absolute_humidity is None
        or advice.outdoor_absolute_in_room is None
    ):
        return None
    share = fraction_replaced(advice.minutes, advice.time_constant)
    after = advice.absolute_humidity + share * (
        advice.outdoor_absolute_in_room - advice.absolute_humidity
    )
    return humidity_after_full_exchange(temperature, after)


def _duration(
    conditions: Conditions,
    model: RoomModel,
    settings: AirSettings,
    advice: Advice,
    helped: dict[str, int],
    levels: dict[str, int] | None = None,
) -> tuple[int | None, str | None]:
    """Return the minutes to air and what, if anything, cut them short.

    `levels` holds the need at which each reason asks for air right now:
    lower while the room already asks, so a request keeps the same kind of
    airing. A reason not in it asks from the action need.
    """

    def asks(reason: str) -> bool:
        return helped.get(reason, 0) >= (levels or {}).get(reason, ACTION_NEED)

    time_constant = advice.time_constant
    if time_constant is None:
        return None, None
    temperature = conditions.temperature
    longest, longest_reason = _ceiling(conditions, model, settings, time_constant)
    fractions: list[float] = []
    fresh_air_fraction: float | None = None
    targets: dict[str, float] = {}

    if helped.get("co2") and conditions.co2 is not None:
        target = fresh_co2_target(settings)
        targets["co2"] = target
        fraction = fraction_to_reach(conditions.co2, target, OUTDOOR_CO2_PPM)
        fresh_air_fraction = BEST_EFFORT_FRACTION if fraction is None else fraction
        fractions.append(fresh_air_fraction)
    elif helped.get("co2"):
        fresh_air_fraction = BEST_EFFORT_FRACTION
        fractions.append(fresh_air_fraction)

    wants_drying = (helped.get("humidity") or helped.get("mould")) and (
        advice.effect == "dries"
    )
    if (
        wants_drying
        and temperature is not None
        and advice.absolute_humidity is not None
        and advice.outdoor_absolute_in_room is not None
    ):
        goal = _humidity_goal(conditions, settings, helped)
        if goal is not None:
            fraction = fraction_to_reach(
                advice.absolute_humidity, goal, advice.outdoor_absolute_in_room
            )
            # Checked during the airing also when the outdoor air cannot reach
            # it: the airing then goes on while it still dries the room.
            targets["absolute_humidity"] = round(goal, 2)
            fractions.append(BEST_EFFORT_FRACTION if fraction is None else fraction)
    elif (
        (helped.get("humidity") or helped.get("mould"))
        and advice.effect is None
        and temperature is not None
        and advice.absolute_humidity is not None
    ):
        # The outdoor air is unknown: the room still checks its humidity, and
        # without reaching it the planned time ends the airing, not a claim
        # that the air is dry again. That time is a good airing, as for CO2
        # without a sensor, not the shortest one.
        goal = _humidity_goal(conditions, settings, helped)
        if goal is not None:
            targets["absolute_humidity"] = round(goal, 2)
        fractions.append(BEST_EFFORT_FRACTION)

    if asks("cooling"):
        # Cooling works for as long as it is cooler outside: no fixed time.
        # Fresh air comes along with it, so the window does not close early
        # for a CO2 or humidity goal that is reached on the way.
        advice.targets = {}
        return None, None
    advice.targets = targets

    fraction = max(fractions, default=0.0)
    if fraction < ROUTINE_FRACTION and not any(asks(reason) for reason in helped):
        fraction = ROUTINE_FRACTION
    minutes = minutes_to_replace(min(fraction, 0.98), time_constant)
    if minutes is None:
        return None, None

    limited_by: str | None = None
    if minutes > longest:
        minutes, limited_by = longest, longest_reason

    if (
        conditions.humidity is not None
        and conditions.humidity < DRY_AIR_HUMIDITY
        and advice.effect == "dries"
    ):
        # Dry already: only stay open as long as the stale air needs.
        needed = (
            minutes_to_replace(min(fresh_air_fraction, 0.98), time_constant)
            if fresh_air_fraction
            else settings.min_minutes
        )
        if needed is not None and minutes > max(needed, settings.min_minutes):
            minutes, limited_by = max(needed, settings.min_minutes), "dry_air"

    if limited_by in ("temperature", "maximum"):
        # A ceiling is never rounded past, not even to reach the usual minimum:
        # in hard frost a minute or two is all a room can take.
        return max(1, math.floor(minutes + 1e-6)), limited_by
    rounded = math.ceil(max(settings.min_minutes, minutes) - 1e-6)
    ceiling = max(1, math.floor(longest + 1e-6))
    if rounded > ceiling or (rounded >= longest - 1e-6 and limited_by is None):
        # Neither the usual minimum nor rounding up goes past the ceiling,
        # and a time rounded up to reach it is that limit: the airing stops there.
        return ceiling, longest_reason
    return rounded, limited_by


def _ceiling(
    conditions: Conditions,
    model: RoomModel,
    settings: AirSettings,
    time_constant: float,
) -> tuple[float, str]:
    """Return the longest this room may be aired, and what sets it."""
    # Without a room temperature it is taken as 20 °C, as for the airflow.
    temperature = conditions.temperature if conditions.temperature is not None else 20.0
    outdoor = conditions.outdoor_temperature
    longest, reason = float(settings.max_minutes), "maximum"
    if conditions.heating and outdoor is not None:
        limit = minutes_until_drop(
            temperature,
            outdoor,
            settings.max_temperature_drop,
            time_constant * model.thermal_factor,
        )
        if limit is not None and limit < longest:
            longest, reason = limit, "temperature"
    return longest, reason


def fresh_co2_target(settings: AirSettings) -> float:
    """Return the CO2 level at which an airing has done its work."""
    return max(OUTDOOR_CO2_PPM + 150, settings.co2_good - 150)


def airing_progress(
    elapsed_minutes: float,
    planned_minutes: float | None,
    start: Conditions,
    now: Conditions,
    settings: AirSettings | None = None,
    time_constant: float | None = None,
    *,
    targets: dict[str, float] | None = None,
    limited_by: str | None = None,
    outdoor_absolute: float | None = None,
    cooling: bool = False,
    brief: str | None = None,
    co2_measured: bool = False,
    closing: str | None = None,
    outdoor_seen: bool = False,
    people: float | None = None,
    present: float | None = None,
    volume: float | None = None,
    fresh_by: float | None = None,
    fresh_late: bool = False,
    readings: Sequence[tuple[float, float]] = (),
    since: tuple[float, float] | None = None,
    settled: bool = False,
    ended: bool = False,
    read_minute: float | None = None,
    followed_from: float | None = None,
    fresh_shown: float | None = None,
) -> dict[str, Any]:
    """Judge an airing that is going on: enough yet, or open for too long?

    Returns the state ("airing", "aired_enough" or "close_window"), why the
    window should close ("cooled", "long", "limit", "brief", "heat",
    "not_cooler" or "humid"), the part of the
    air that is fresh by now, the minutes still to go, whether the airing
    runs past its planned time because the air is not fresh yet, whether
    a sensor the airing counted on stopped reporting (then the planned time
    decides, without calling the air fresh), and whether nothing at all can
    tell when it is done (`open_ended`). An airing to cool down whose
    temperature is not reported any more is done as far as the advice can
    tell (`cool_unknown`): the window is for the user to check, once the CO2
    is fresh when the room was stuffy as the window opened.

    The measurements decide when an airing has done its work. The clock only
    decides for what no sensor can check, and for the limits: in the heating
    season a planned time that was cut short to keep the warmth in ends the
    airing, also when the air is not fresh yet. An estimated CO2 is judged
    by the clock as well, with one thing the estimate does say: while it is
    still where the room would go on asking for air, the planned time does
    not call the airing done.

    An airing to cool the room (`cooling`) has no planned time and is done
    once the room is back at the temperature where cooling starts; fresh air
    reached on the way does not end it. The open window only cools while it
    is cooler outside. Warmer outside closes the window for the heat
    ("heat"), as for any airing. Only as warm outside as inside lets no heat
    in, but cools this room no more ("not_cooler"): that is about this room,
    not about the window. `closing` is the reason this airing was already
    told to close for, and holds either until the outdoor air is clearly
    cooler again, also while the outdoor temperature is not reported.
    Without an outdoor temperature nothing tells whether the window still
    helps (`outdoor_unknown`). When this airing had one before
    (`outdoor_seen`), it counted on it, and the window is for the user to
    check (`cool_unknown`).

    An airing advised briefly (`brief`: "humid", "hot" or "dry", why it was
    kept short) ends at its planned time, also when the air is not fresh yet:
    longer would make the room more humid, warmer or too dry.

    `co2_measured`: the CO2 target was judged by a reading during this
    airing, also when the sensor missed its start.

    Who is in the room goes on breathing while it is aired: `people` is how
    many are in it now, `present` how many were on average since the window
    opened (None for either: nobody knows) and `volume` the room they are
    in, in m3. Its CO2 then falls towards what they and the window leave
    between them, not towards the outdoor air. The share of the air that is
    replaced and the minutes still to go count that in. Past the planned
    time such an airing is done at the level of any other, or once
    `NEARLY_ALL_REPLACED` of the air is replaced and the CO2 is in the
    range where the air is fine: the window has done what it can then. The
    minutes are those to the end that comes first. A window that does not
    get the CO2 down to where an airing is done while they are in gets no
    minutes and says so (`unreachable`): too little fresh air comes in.
    Presence says that somebody is in, not how many: the count is that of
    one person. `fresh_by` is the earliest minute of the airing by which
    those minutes were counted to be over before (None: not counted yet).
    An end that keeps moving away from it says that more is added than one
    person does, and that is `unreachable` as well, once the readings of
    the last minutes showed no end to count to either. The minute this step
    counts to comes back as `fresh_by`, for the caller to keep the earliest
    of. Both allow for a reading that goes up and down a little: the minute
    that comes back is that of a reading `CO2_WOBBLE_PPM` higher, minutes
    are only given while that reading has some, and the end has moved away
    when it is past the earliest one for a reading that much lower as well.
    `readings` are the CO2 readings the room still has of this airing,
    oldest first, each the minute of the airing and the CO2: every report
    of the sensor once, of which the one of now may be the last.
    `read_minute` is the minute of the airing at which the sensor gave the
    reading of now, for a room that reads its value again between two
    reports (None: now). `followed_from` is the minute of the airing
    from which the room has its readings without a break, where that is
    not from its start: Home Assistant did not run for a while, a
    restart lost them, or the sensor had no value (None: no break).
    Nothing new is said on a reading that has too little before it to be
    held against, as `_stands_alone` tells: no airing ends on it and no
    card stops counting. A card with minutes goes on to the minute it
    counted to at the last step. That one comes back as `fresh_shown`
    with every step that has minutes past the planned time with somebody
    in the room, for the caller to hand back at the next (None: the end
    that is kept stands in for it, which may be a few minutes later). In
    a draught the CO2 at a sensor dips for a few minutes, and a breath at
    it makes it stick out above the room for as long: what is said of an
    airing does not change on either. The minute that comes back is
    therefore the latest of those of this reading and of each of the
    `RECENT_STEPS` readings before it, every one `RECENT_STEP_MINUTES`
    before the next: the end that is kept is not brought forward by a
    reading that dips, and the minutes are still there after it.
    `fresh_late` says that the last step gave no minutes, and comes back as
    it is after this step. The readings since the window opened then say
    little of the window as it is now, which may have been opened wider:
    it is measured from the last minutes instead. The minutes come back
    when the readings of the last `RECENT_MINUTES` show a window that gets
    there, also when the earlier one read `CO2_WOBBLE_PPM` high and the
    one of now that much low, and showed the same end at each of the
    `RECENT_STEPS` readings before, to within `GROWING_MINUTES` or within
    `RECENT_END_SHARE` of the minutes still to go when that is more: a dip
    is no window opened wider. The reading they came back with is
    `fresh_since`:
    the caller hands it back as `since` for as long as there are minutes,
    and the window is measured from there. The end of that step is the
    first of the window as it is now, for the caller to keep in place of
    the earliest one before.

    `settles` says of an airing without minutes that it is expected to be
    done once nearly all of the air is replaced: the window as the airing
    shows it has the CO2 in the range where the air is fine by then, also
    for a reading `CO2_WOBBLE_PPM` higher, and the share that is replaced
    tells how far along it is. It is what the readings so far predict for
    the window and the people as they are, not an end: more people than
    the one the count is for, or a window that is closed part of the way,
    leave the CO2 higher, and `settles` goes off once the readings show
    that. The airing is done when its reading says so. Not for a window
    that gets the CO2 into that range later or not at all, and not while
    another reading of the room is still to be reached, which the share
    of the air says nothing of. The `readings` of `RECENT_MINUTES` before
    and longer have to go along with it: where they show a slower window
    than the whole airing does, as after it was closed most of the way,
    `settles` is off. One of them that dipped is taken as what it dipped
    from. It is first said when each of the `RECENT_STEPS` readings before
    showed all of that as well, as it was then: a dip does not bring it,
    and where the CO2 did not rise to one of them, the one before it is
    asked in its place. `settled` is what the last step said, and holds
    it until this reading and each of those of the last minutes show
    another window, each taken to have read `CO2_WOBBLE_PPM` high.

    No airing ends on a reading the CO2 did not fall to, and no card
    stops counting on one it did not rise to. Each reading is held
    against those before it that the CO2 got to. From one of the last
    `RECENT_MINUTES` the CO2 has since gone on at the pace before at the
    most and at `PACE_KEPT` of it at the least, the pace being the middle
    one of those between every two of the last `PACE_READINGS` of them.
    A reading that lies further outside that than two readings may be
    off by between them, against more than half of those readings, is
    one the CO2 did not get to: a dip in a draught or a breath at the
    sensor, or a window that was opened wider or somebody who came in a
    moment ago. An airing goes on through a dip, and is done at the
    fourth such reading in a row, which are what the room reads, or at
    the first reading after them that says so. A card with minutes goes
    on with those of the readings before it through either, and what is
    kept of their end stays as it is.

    What the card says changes when the readings of the last minutes say
    so as well: those of the `RECENT_STEPS` steps before this one, as far
    back as `RECENT_MINUTES`, which makes four readings in a row of a
    sensor that reports every minute. The minutes go when each of those
    the CO2 got to showed no end to count to either. They come back, and
    `settles` is first said and taken back, as told above. A sensor that
    reports now and then has no readings of the last minutes: its report
    before stands in for them, and what the card says changes on two
    reports in a row. For a caller that gives no readings, the reading
    of now says it alone. A room whose readings begin again after a
    break says nothing new on them until it has followed the CO2 for
    `RECENT_MINUTES`, as told of `followed_from` above.
    `ended` says that this airing was done at an earlier step, on what
    the sensors read. It stays done until the CO2 lies above the range
    where the air is fine at this reading and at each of those of the
    last minutes: a dip, a reading that comes back up, or a few that
    stick out above the others do not take the card back to its minutes.

    In the heating season an airing past its time is closed once it has
    been open twice as long as planned, fresh or not. Minutes still to go
    that would run past that are the minutes until then (`closes_first`),
    also for a window that lets too little air in: `open_wider` says that
    of it whatever the minutes are, where `unreachable` is only on when
    there are none. `unfinished` says that the airing is past its time and
    not done, also when the window is to close: `extended` is off by then.
    """
    settings = settings or AirSettings()
    targets = targets or {}
    replaced = (
        fraction_replaced(elapsed_minutes, time_constant) if time_constant else None
    )
    # What who is in the room adds to its CO2, in ppm an hour: on average
    # since the window opened, and now.
    breathed = _breathed(present, volume)
    breathing = _breathed(people, volume)
    # Somebody was in and nothing says what they added: the size of the room
    # is not known.
    unsized = bool(present and present > 0) and not breathed
    # A held reading is the sensor's last one: it still judges the airing, so
    # one missed reading does not hand the decision to the clock.
    measured_co2 = now.co2 is not None and (not now.co2_estimated or now.co2_held)
    if (
        measured_co2
        and start.co2 is not None
        and start.co2 - OUTDOOR_CO2_PPM > 150
        and not unsized
    ):
        # The CO2 sensor shows directly how much of the old air is gone. With
        # somebody in the room it fell less than the air was replaced: the
        # share is then that of the exchange whose balance ends at the
        # reading, as the room learns it. Without the size of the room the
        # fall says too little, and the time is what there is.
        replaced = replaced_with_source(
            start.co2, now.co2, OUTDOOR_CO2_PPM, elapsed_minutes, breathed
        )
        replaced_from = "co2"
    else:
        replaced_from = "time" if replaced is not None else None

    # Every target a sensor can check right now: (reached, minutes to go).
    checks: list[tuple[bool, float | None]] = []
    # A target whose sensor stopped reporting during the airing.
    unmeasured = False
    co2_target = targets.get("co2")
    # Cooling ends on the temperature, not on fresh air. Once the temperature
    # is not reported any more, a room that was stuffy when the window opened
    # still waits for its CO2 to be fresh.
    if (
        co2_target is None
        and (not cooling or now.temperature is None)
        and start.co2 is not None
        and start.co2 >= settings.co2_good
    ):
        co2_target = fresh_co2_target(settings)
    # A reading of this room judges a target, not only the clock.
    sensed = False
    # The CO2 was only estimated from presence, so the clock judged it.
    clocked = False
    time_done = planned_minutes is not None and elapsed_minutes >= planned_minutes
    # An estimate never says the air is fresh, so the planned time decides.
    # It does say that the room would ask for air again soon after the
    # window closes: the planned time does not call an airing for CO2 done
    # while the estimate is still where a room that asks keeps asking, the
    # same margin under the level at which it starts to. (A reading that
    # high is far from its target, which holds the airing.)
    asks = (
        now.co2 is not None
        and targets.get("co2") is not None
        and need_score(now.co2, settings.co2_good, settings.co2_action, settings.co2_urgent)
        >= hold_levels(settings)["co2"]
    )
    # With who is in the room now, this window does not get the CO2 down to
    # where the airing is done.
    unreachable = False
    # The minute of the airing at which the minutes still to go of a reading
    # with somebody in the room are over, as this step counts them.
    counted_to = None
    # The minute the card of this step counts the CO2 to: that of the
    # reading as it is, where the one that is kept is of a higher one.
    shown_to = None
    # That end has moved away from the earliest one, and is not back at it.
    late = False
    # The reading the minutes of this step measure the window from, when
    # that is not the one of the start.
    measured_from = None
    # No minutes, and the window leaves the CO2 in the range where the air
    # is fine.
    settles = False
    # The minutes until an estimate that still asks is under the level down
    # to which it keeps the window open.
    held_for = None
    if asks and not measured_co2:
        held_for, unreachable = _minutes_with_source(
            now.co2,
            _value_at_need(
                hold_levels(settings)["co2"],
                settings.co2_good,
                settings.co2_action,
                settings.co2_urgent,
            ),
            breathing,
            time_constant,
        )
    if measured_co2 and co2_target is not None:
        # Also when the sensor missed the start: its reading now still says
        # whether the air is fresh, only the share replaced is then guessed.
        done_at = co2_target + 50
        to_go = None
        # In the range where the air is fine, also for a reading that lies
        # as far above what the air holds as a reading can.
        fine = settings.co2_good - CO2_WOBBLE_PPM

        def counted(
            co2: float,
            earlier: tuple[float, float] | None = None,
            allowed: float = 0.0,
            minute: float = elapsed_minutes,
        ) -> tuple[float | None, bool]:
            """Return the minutes a reading of `co2` has to go, and whether it gets there.

            `earlier` is the reading (minute of the airing, CO2) to measure
            the window from in place of the one of the start, taken to have
            been `allowed` lower than it read. `minute` is that of the
            reading itself, when it is not the one of now.
            """
            if earlier is not None:
                # The window as the readings since then show it, with who
                # is in the room now. One that did not bring the CO2 down
                # since has no minutes.
                shown = measured_time_constant(
                    earlier[1] - allowed,
                    co2,
                    OUTDOOR_CO2_PPM,
                    minute - earlier[0],
                    breathing,
                )
                if shown is None:
                    return None, True
                minutes, stuck = _minutes_with_source(co2, done_at, breathing, shown)
                under, above = _minutes_with_source(co2, fine, breathing, shown)
                if not above and replaced_from == "co2":
                    # Done as well once nearly all of the air is replaced
                    # and the CO2 is in the range where the air is fine,
                    # from the share that is replaced by now.
                    share = replaced_with_source(
                        start.co2, co2, OUTDOOR_CO2_PPM, minute, breathed
                    )
                    replaced_in = (
                        shown * math.log((1 - share) / (1 - NEARLY_ALL_REPLACED))
                        if share < NEARLY_ALL_REPLACED
                        else 0.0
                    )
                    settled = max(0.0, replaced_in, under or 0.0)
                    minutes = settled if minutes is None else min(minutes, settled)
                return minutes, stuck
            # The minutes are counted to where the airing is done, for an
            # empty room as for one in use, which the CO2 may only creep up
            # to. What the readings of this airing showed of the window
            # counts before the plan, when they showed enough: the window
            # may be open wider than the plan took it for, or less wide.
            shown = (
                measured_time_constant(
                    start.co2, co2, OUTDOOR_CO2_PPM, minute, breathed
                )
                if start.co2 is not None
                else None
            )
            if breathing and start.co2 is not None and co2 >= start.co2:
                # Somebody in, and no lower than as the window opened. A
                # rise is not read as an exchange, and the plan would
                # promise minutes that these readings contradict: this
                # window does not get it down.
                return None, True
            if (
                breathing
                and shown is None
                and start.co2 is not None
                and replaced_with_source(
                    start.co2, co2, OUTDOOR_CO2_PPM, minute, breathed
                )
                >= NEARLY_ALL_REPLACED
            ):
                # More of the air is replaced than a window can be read
                # from: the reading is where this one leaves it, and the
                # plan would promise minutes it does not get any lower in.
                return None, True
            minutes, stuck = _minutes_with_source(
                co2, done_at, breathing, shown or time_constant
            )
            if breathing and shown:
                # With somebody in, the airing is also done once nearly
                # all of the air is replaced and the CO2 is in the range
                # where the air is fine: the minutes are those to the end
                # that comes first. A window that leaves the CO2 above
                # that range has no such end.
                under, above = _minutes_with_source(co2, fine, breathing, shown)
                if not above:
                    replaced_in = (
                        minutes_to_replace(NEARLY_ALL_REPLACED, shown) - minute
                    )
                    settled = max(0.0, replaced_in, under or 0.0)
                    minutes = settled if minutes is None else min(minutes, settled)
            return minutes, stuck

        # The readings of the steps before the one of now, newest first.
        # What the card says only changes on what the last of these showed
        # as well: `RECENT_STEPS` of them, with the one of now four
        # readings in a row.
        steps = _readings_before(
            readings, elapsed_minutes, max(RECENT_STEPS, len(readings))
        )
        lately = steps[:RECENT_STEPS]
        # The minute the reading of now is of: the one its sensor gave it
        # at. A value the room reads again between two reports is no
        # newer for that, and what it was at its report it still is a
        # minute on.
        read_at = (
            elapsed_minutes if read_minute is None else min(read_minute, elapsed_minutes)
        )
        # Those of them from the last minutes before it, counted back
        # from that minute: in the minute between two reports the card
        # goes by the same readings as at the report. A sensor that
        # reports now and then has none: its report before stands in for
        # them, so that what the card says changes on two reports in a
        # row.
        recent = [
            reading
            for reading in lately
            if reading is not None and read_at - reading[0] < RECENT_MINUTES
        ] or [reading for reading in steps[:1] if reading is not None]
        # Which of the readings the CO2 did not get to, the one of now
        # last. That one is held against those before it as at the minute
        # its sensor gave it.
        series = [reading for reading in reversed(steps) if reading is not None]
        series.append((read_at, now.co2))
        off = dict(zip(series, _off_trend(series)))
        # The CO2 did not fall to this reading: it lies further under the
        # readings before than the room got there. A dip in a draught, or
        # a window that was opened wider a moment ago. No airing ends on
        # it.
        dipped = off[series[-1]] == "dip"
        # Nor did it rise to this one: it sticks out above the readings
        # before. A breath at the sensor, or somebody who came in a
        # moment ago. A card with minutes goes on with those of the
        # readings before, as through a dip.
        rose = off[series[-1]] == "spike"
        # The reading of now has too little before it to be held
        # against: the room has its readings from the middle of the
        # airing, as after a restart of Home Assistant that lost them or
        # a while without any, and not yet for `RECENT_MINUTES`. Nothing
        # new is said on such a reading: no airing ends on it, and no
        # card stops counting. One that lies away from those few is held
        # so for as long again: which of them stuck out is not told yet.
        lone = _stands_alone(series, elapsed_minutes, followed_from)
        alone = lone or _stands_alone(series, elapsed_minutes, followed_from, dipped or rose)
        # An airing does end on a reading that sticks out above the few
        # before it: whichever of them the room is at, the CO2 is down.
        # One that was done at an earlier step stays done until the CO2
        # lies above the range where the air is fine at this reading and
        # at each of those of the last minutes, four in a row: one that
        # comes back up, or a few that stick out above the others, do
        # not take the card back to its minutes.
        reached = (now.co2 <= done_at and not dipped and not lone) or (
            ended
            and (
                alone
                or any(
                    reading[1] < settings.co2_good
                    for reading in ((elapsed_minutes, now.co2), *recent)
                )
            )
        )
        if (
            not reached
            and not dipped
            and not lone
            and breathing
            and time_done
            and replaced_from == "co2"
            and replaced >= NEARLY_ALL_REPLACED
            and now.co2 < fine
        ):
            # Past its time with somebody in, nearly all of the air is
            # replaced and the CO2 is in the range where the air is fine:
            # the window has done what it can, also when what they and the
            # window leave between them lies above where an airing is done.
            reached = True
        if not reached:
            # No minutes at the last step: the window is measured from the
            # last minutes. Minutes that came back that way go on from the
            # reading they came back with.
            aged = [
                reading
                for reading in readings
                if elapsed_minutes - reading[0] >= RECENT_MINUTES
            ]
            if breathing and time_done:
                measured_from = (aged[-1] if aged else None) if fresh_late else since
            # A reading from the last minutes may have read that much high,
            # as the one of now may read low: nothing comes back on that.
            allowed = CO2_WOBBLE_PPM if fresh_late else 0.0
            if fresh_late and breathing and time_done and measured_from is None:
                # Nothing to measure the window from yet.
                to_go, stuck = None, True
            else:
                to_go, stuck = counted(now.co2, measured_from)

            def away(reading: tuple[float, float]) -> bool:
                """Tell whether a reading before showed no end to count to.

                It had no minutes of any kind, the window did not get the
                CO2 down for a reading `CO2_WOBBLE_PPM` higher, or its
                end lay past the one that is kept, also for a reading
                that much lower.
                """
                minute, co2 = reading
                left = counted(co2, measured_from, 0.0, minute)[0]
                if left is None or not _gets_there(
                    counted(co2 + CO2_WOBBLE_PPM, measured_from, allowed, minute)
                ):
                    return True
                lower = counted(co2 - CO2_WOBBLE_PPM, measured_from, 0.0, minute)[0]
                sooner = left if lower is None else min(left, lower)
                return (
                    fresh_by is not None
                    and minute + sooner > fresh_by + GROWING_MINUTES
                )

            # The readings of the last minutes that the CO2 got to, up
            # to `RECENT_STEPS` of them. A card stops counting when each
            # of them showed no end to count to either: a few readings
            # that stick out above the others are no window that lets
            # too little air in. Where none of the last minutes is such
            # a reading, the latest one before them stands in: the report
            # before of a sensor that reports now and then, or the one
            # before two that stick out of a sensor that reports every
            # other minute.
            on_trend = [
                reading
                for reading in steps
                if reading is not None and off.get(reading) is None
            ]
            got_to = [
                reading
                for reading in on_trend
                if read_at - reading[0] < RECENT_MINUTES
            ][:RECENT_STEPS] or on_trend[:1]
            agreed = not alone and all(away(reading) for reading in got_to)
            # The CO2 did not fall or rise to this reading: past the
            # planned time, a card that had minutes goes on with those of
            # the readings before that the CO2 did get to, to the latest
            # of their ends. A dip would show fewer for as long as it
            # lasts, or none where it reads as low as outdoor air; a
            # reading that sticks out above the others would show a
            # window that lets too little air in. One whose own end is
            # no later than the end that is kept shows no such window:
            # it is counted from as it is, as are the readings that
            # follow a dip the room could not tell: one in the minutes
            # after a break in its readings.
            fits = (
                fresh_by is not None
                and to_go is not None
                and elapsed_minutes + to_go <= fresh_by
            )
            holds = (
                (dipped or (rose and not fits))
                and breathing
                and time_done
                and not fresh_late
            )
            held = [
                reading[0] + minutes
                for reading in (got_to if holds else ())
                for minutes in (counted(reading[1], measured_from, 0.0, reading[0])[0],)
                if minutes is not None
            ]
            if held and fresh_shown is not None:
                # And to no later minute than the card was counting to:
                # one of those readings may have stuck out itself, where
                # the room had too few before it to tell.
                held = [min(max(held), fresh_shown)]
            # Nor is anything counted from a reading with nothing before
            # it: the card goes on to the end it counted to at the last
            # step, or to the one that is kept where the caller did not
            # keep that.
            going_to = fresh_by if fresh_shown is None else fresh_shown
            waits = alone and breathing and time_done and not fresh_late
            if waits:
                held = [] if going_to is None else [going_to]
            if held:
                to_go, stuck = max(0.0, max(held) - elapsed_minutes), False
            elif waits:
                # Without either there is no end to go on to: the planned
                # time ended in these minutes. The card has no minutes
                # until the room has followed the CO2 for long enough,
                # and no end is kept from this reading or from the few
                # before it: a dip here would leave one that every
                # reading after it lies past.
                to_go, stuck = None, True
            # Without minutes of any kind the window does not get it down.
            unreachable = stuck and to_go is None
            if held:
                # Nothing is counted from such a reading: the end that is
                # kept stays. At the first step past the planned time no
                # end is kept yet, and the readings before say whether
                # the card has minutes.
                counted_to = fresh_by
                late = fresh_by is None and to_go > GROWING_MINUTES and agreed
                unreachable = late
            elif breathing and time_done and to_go is not None:
                # The end to keep the earliest of is that of a reading at
                # the upper end of what the sensor may have read of this
                # air: the airing is over by then, wobble or not.
                higher, beyond = counted(now.co2 + CO2_WOBBLE_PPM, measured_from, allowed)
                end = None if higher is None else elapsed_minutes + higher
                # For a reading at that upper end the window does not get
                # the CO2 down to where an airing is done, as it then does
                # not for any lower one it does not get there for either:
                # these minutes only run to where it has done what it can,
                # or hang on what a sensor cannot tell apart.
                slow = not _gets_there((higher, beyond))
                if fresh_late:
                    # No minutes at the last step. They come back when the
                    # last minutes show a window that gets there, as after
                    # it was opened wider, and showed the same end at each
                    # of the steps before: what is looked back at is then
                    # the window as it is now, and no dip in a draught.
                    # The same end is one within what a reading that is a
                    # little off moves it by, which is more for an end
                    # that is further off.
                    earlier = [
                        _end_at(readings, reading, counted, allowed)
                        for reading in lately
                    ]
                    # And when the CO2 still falls that way: the readings
                    # since the earliest of those show a window that gets
                    # there by themselves, as they were read. A window
                    # that was open wide for two minutes leaves the same
                    # fall in each of the five minutes looked back at,
                    # and none in the minutes since.
                    still = (
                        lately[-1] is not None
                        and counted(now.co2, lately[-1])[0] is not None
                    )
                    late = dipped or rose or alone or slow or not still or any(
                        then is None
                        or abs(end - then)
                        > max(GROWING_MINUTES, RECENT_END_SHARE * higher)
                        for then in earlier
                    )
                    if not late:
                        counted_to = end
                elif slow:
                    # No minutes, unless they are nearly over: those are
                    # left to run out. And only when the readings before
                    # showed no end to count to either.
                    late = to_go > GROWING_MINUTES and agreed
                else:
                    # The end of this step is the latest of those of this
                    # reading and of each reading before it, counted the
                    # same way: a reading that dips for a few minutes then
                    # does not bring forward the end that is kept the
                    # earliest of, and the minutes stay once it is over.
                    # Where there is no reading a step before, as after
                    # a step the room missed, or it has no end to count,
                    # the end that is kept stands in for it.
                    ends = [end]
                    for reading in lately if readings else ():
                        then = (
                            None
                            if reading is None
                            else counted(
                                reading[1] + CO2_WOBBLE_PPM, measured_from, allowed, reading[0]
                            )[0]
                        )
                        if then is not None:
                            ends.append(reading[0] + then)
                        elif fresh_by is not None:
                            ends.append(fresh_by)
                    counted_to = max(ends)
                    # It has only moved away when it also has for a reading
                    # at the lower end, should that one be over sooner.
                    lower = counted(now.co2 - CO2_WOBBLE_PPM, measured_from)[0]
                    sooner = to_go if lower is None else min(to_go, lower)
                    # The end keeps moving away: more is added to the air
                    # than by the one person the count is for. Minutes
                    # that are nearly over are left to run out here too.
                    # It keeps doing so when the readings before showed
                    # no end to count to either.
                    late = (
                        fresh_by is not None
                        and sooner > GROWING_MINUTES
                        and elapsed_minutes + sooner > fresh_by + GROWING_MINUTES
                        and agreed
                    )
                unreachable = late
            elif breathing and time_done:
                # No minutes of any kind for this reading. A card that
                # had none stays as it is. One that had minutes stops
                # counting when the readings before showed no end to
                # count to either, and goes on to the end that is kept
                # until then.
                late = unreachable and (fresh_late or agreed)
                if unreachable and not late and fresh_by is not None:
                    to_go = max(0.0, fresh_by - elapsed_minutes)
                unreachable = late
            if late and replaced_from == "co2":
                # No minutes, but an end: where the window as this airing
                # shows it has the CO2 in the range where the air is fine
                # by the time nearly all of the air is replaced, the airing
                # is done then. For a reading at the upper end of what the
                # sensor may have read; once said, it holds while a reading
                # at the lower end still shows it.
                def goes_along(minute: float, co2: float) -> bool:
                    # The whole airing may show another window than the one
                    # of that minute, as when it was closed most of the
                    # way. The readings of `RECENT_MINUTES` before it and
                    # longer have to go along with it, each taken to its
                    # good side: the earlier one as high and the later one
                    # as low as the sensor may have read. An earlier one
                    # that dipped is taken as what it dipped from: a dip
                    # is no window that was open wider for a while.
                    return all(
                        _falls_as_under(
                            fine,
                            _without_dip(readings, reading) + CO2_WOBBLE_PPM,
                            co2 - CO2_WOBBLE_PPM,
                            minute - reading[0],
                            breathing,
                        )
                        for reading in readings
                        if minute - reading[0] >= RECENT_MINUTES
                    )

                # It is first said when the readings of the steps before
                # showed it as well, each as it was then: a dip of a few
                # minutes shows a faster window than there is. One of
                # them that the CO2 did not rise to says nothing of the
                # window: the one before it is asked in its place.
                settles = all(
                    reading is not None
                    and _settles_under(
                        fine, start.co2, reading[1] + CO2_WOBBLE_PPM, reading[0], breathed, breathing
                    )
                    and goes_along(*reading)
                    for reading in (
                        (elapsed_minutes, now.co2),
                        *[
                            reading
                            for reading in steps
                            if reading is None or off.get(reading) != "spike"
                        ][:RECENT_STEPS],
                    )
                ) or (
                    # Once said, it holds until this reading and each of
                    # those of the last minutes show another window, each
                    # taken to have read that much high: a few that stick
                    # out above the others do not take it back.
                    settled
                    and any(
                        _settles_under(
                            fine, start.co2, reading[1] - CO2_WOBBLE_PPM, reading[0], breathed, breathing
                        )
                        and goes_along(*reading)
                        for reading in ((elapsed_minutes, now.co2), *recent)
                    )
                )
                if dipped or rose or alone:
                    # The reading of now is one the CO2 did not get to,
                    # or one with nothing before it: the card says of
                    # this what it said.
                    settles = settled
        if breathing and time_done and not reached and not late and to_go is not None:
            shown_to = elapsed_minutes + to_go
        checks.append((reached, to_go))
        sensed = True
    elif targets.get("co2") is not None and (start.co2 is not None or co2_measured):
        # The sensor measured the start or the airing, and went quiet since.
        unmeasured = True
    elif targets.get("co2") is not None:
        # Never measured, only estimated from presence: the time decides, as
        # planned, and no sensor stopped reporting.
        clocked = True
        checks.append((time_done and not asks, held_for))
    humidity_target = targets.get("absolute_humidity")
    # The room is about as humid as the outdoor air: airing longer does not
    # dry it any more.
    humid = False
    # The planned time ended the airing: the humidity could not be judged,
    # the CO2 was only estimated, or there was no target and no CO2 reading
    # that says the air is fresh.
    timed = clocked and time_done
    if humidity_target is not None and now.temperature is not None and now.humidity is not None:
        current = absolute_humidity(now.temperature, now.humidity)
        reached = current <= humidity_target + HUMIDITY_MARGIN_G_M3
        sensed = sensed or reached or outdoor_absolute is not None
        if reached:
            checks.append((True, None))
        elif outdoor_absolute is None:
            # Nothing says how far the outdoor air can dry the room.
            timed = time_done
            checks.append((time_done, None))
        elif outdoor_absolute > humidity_target + HUMIDITY_MARGIN_G_M3:
            # Too humid outside for the target: dry as far as it can.
            floor = outdoor_absolute + HUMIDITY_MARGIN_G_M3
            humid = current <= floor
            if not humid:
                checks.append((False, _minutes_to_go(current, floor, outdoor_absolute, time_constant)))
        else:
            # To where the airing is done, as the check just above.
            checks.append(
                (
                    False,
                    _minutes_to_go(
                        current,
                        humidity_target + HUMIDITY_MARGIN_G_M3,
                        outdoor_absolute,
                        time_constant,
                    ),
                )
            )
    elif humidity_target is not None:
        unmeasured = True
    # Aired to cool down without a time, and the temperature is not reported
    # any more (past the minutes a missed reading is held): nothing can tell
    # when the room is cool enough, so the advice says to check the window.
    cool_unknown = cooling and now.temperature is None and planned_minutes is None
    # Aired to cool down, the room is not cool yet, and the outdoor
    # temperature is not reported: the open window only helps while it is
    # cooler outside, and nothing tells whether it still is.
    outdoor_unknown = (
        cooling
        and planned_minutes is None
        and now.temperature is not None
        and now.temperature > settings.cooling_from
        and now.outdoor_temperature is None
    )
    # This airing had an outdoor temperature and counted on it: without it
    # the advice says to check the window. An airing that never had one goes
    # on as it started, on the hint to air once it is cooler outside.
    outdoor_lost = outdoor_unknown and outdoor_seen
    if cooling:
        if now.temperature is not None:
            checks.append((now.temperature <= settings.cooling_from or outdoor_lost, None))
            sensed = True
        else:
            unmeasured = True

    if unmeasured:
        # Without its reading a target can only be judged by the planned time,
        # and never before it: no airing ends early on a sensor that went away.
        checks.append(((time_done and not asks) or cool_unknown, held_for))
    if not checks and not humid:
        # No target to reach: a routine airing, or a room that follows the
        # time of its request. A CO2 reading in the good range says the air
        # is fresh; without one the planned time ends the airing and nothing
        # measured it.
        if measured_co2 and now.co2 < settings.co2_good:
            sensed = True
        else:
            timed = time_done
    # Nothing left to wait for when the room no longer dries.
    enough = all(reached for reached, _ in checks) if checks else (humid or time_done)
    extended = time_done and not enough

    close_reason: str | None = None
    cooled = None
    if start.temperature is not None and now.temperature is not None:
        cooled = start.temperature - now.temperature
    # In the heating season no airing stays open longer than this.
    longest = max(10.0, 2 * (planned_minutes or settings.max_minutes / 2))
    if now.heating:
        if cooled is not None and cooled >= settings.max_temperature_drop:
            close_reason = "cooled"
        elif extended and limited_by in ("temperature", "maximum"):
            # The time was kept short on purpose: stop now, air again later.
            close_reason = "limit"
        elif elapsed_minutes >= longest:
            close_reason = "long"
    elif (
        now.temperature is not None
        and now.outdoor_temperature is not None
        and now.temperature >= settings.cooling_from
        and (
            now.outdoor_temperature
            > now.temperature + (AS_WARM_DEGREES if cooling else 0.0)
            or (
                closing == "heat"
                and now.outdoor_temperature >= now.temperature - COOLER_HOLD_DEGREES
            )
        )
        and (planned_minutes is None or time_done)
    ):
        # A warm day: the open window now lets the heat in. An airing that was
        # advised briefly in the heat for fresh air gets its planned minutes
        # first; only past them does the heat close it. Once said, it holds
        # until the outdoor air is clearly cooler again, so a reading that
        # wavers around the room's temperature does not take the advice back
        # and say it again.
        close_reason = "heat"
    elif (
        cooling
        and now.temperature is not None
        and now.outdoor_temperature is not None
        and now.temperature > settings.cooling_from
        and now.outdoor_temperature
        >= now.temperature - (COOLER_HOLD_DEGREES if closing == "not_cooler" else 0.0)
    ):
        # Aired to cool down, and it is about as warm outside as inside: no
        # heat to speak of comes in, but the open window does not cool this
        # room any more. It holds like the heat does.
        close_reason = "not_cooler"
    elif (
        closing in ("heat", "not_cooler")
        and now.outdoor_temperature is None
        and (
            now.temperature is None
            or (
                now.temperature > settings.cooling_from
                if cooling
                else now.temperature >= settings.cooling_from
            )
        )
    ):
        # Told to close as it was no longer cooler outside, and the outdoor
        # temperature is not reported any more: nothing says it got cooler,
        # so the advice to close stands, rather than become a weaker one.
        close_reason = closing
    if close_reason is None and brief and extended:
        # Advised briefly, as the open window also makes something worse:
        # the planned time ends it, as the message said.
        close_reason = "brief"
    if close_reason is None and humid and enough:
        # Everything else is reached and longer would not dry the room any
        # more: close and wait for drier air, rather than call it aired enough.
        close_reason = "humid"

    remaining = None
    if enough or close_reason:
        # Done, or the window is to close: none of its minutes are left,
        # also when that comes before the planned time.
        remaining = 0
    elif planned_minutes is not None and not time_done:
        remaining = max(0, math.ceil(planned_minutes - elapsed_minutes - 1e-6))
    elif extended:
        to_go = [minutes for reached, minutes in checks if not reached and minutes is not None]
        # A CO2 that this window does not get down leaves the airing no
        # minutes, whatever another reading still needs: they would be
        # over with the air not fresh.
        if to_go and not unreachable:
            remaining = max(1, math.ceil(max(to_go) - 1e-6))
    # The heating is on and the window closes for the warmth before the air
    # is fresh, or before anything says when it will be: the minutes are
    # those until then, and the room airs again later.
    closes_first = False
    if now.heating and extended and close_reason is None:
        allowed = max(1, math.ceil(longest - elapsed_minutes - 1e-6))
        if remaining is None or remaining > allowed:
            remaining, closes_first = allowed, True
    return {
        "state": (
            "close_window" if close_reason else "aired_enough" if enough else "airing"
        ),
        "close_reason": close_reason,
        "replaced": None if replaced is None else round(replaced, 2),
        # Measured by the CO2 sensor, or worked out from the time.
        "replaced_from": replaced_from,
        "remaining_minutes": remaining,
        "extended": extended and not close_reason,
        # Past its time and not done, also once the window is to close: an
        # airing that the heating season ends says that the air is not
        # fresh yet, where a window left open has nothing more to say.
        "unfinished": extended,
        # Past its time, and with who is in the room too little fresh air
        # comes in through this window to count the minutes it still needs.
        "unreachable": unreachable and extended and not close_reason and not closes_first,
        # The same of the window, also while the minutes are those until
        # it closes for the warmth: opening it wider is what helps.
        "open_wider": unreachable and extended and not close_reason,
        # No minutes, and the window leaves the CO2 in the range where the
        # air is fine: the share of the air that is replaced tells how far
        # along the airing is, and ends it.
        "settles": settles
        and not close_reason
        and not closes_first
        and sum(1 for reached, _ in checks if not reached) == 1,
        # The minutes are those until the window closes to keep the warmth
        # in, which comes before the air is fresh.
        "closes_first": closes_first,
        # The minute of the airing this step counts the CO2 to be done by
        # at the latest, past the planned time with somebody in the room.
        "fresh_by": counted_to,
        # The minute the card of this step counts the CO2 to, then: what
        # a card goes on to at a reading nothing can be counted from.
        "fresh_shown": shown_to,
        # This step gave the CO2 no minutes with somebody in the room: the
        # window does not get it down, the end moved away from the earliest
        # of those, or it did at an earlier step and is not clearly back.
        "fresh_late": late,
        # The reading the window is measured from since the minutes came
        # back, for the caller to keep while there are minutes.
        "fresh_since": None if late or measured_from is None else list(measured_from),
        "cooled": _rounded(cooled, 1),
        "unmeasured": unmeasured,
        "timed": timed and enough and not close_reason,
        # No reading and no planned time can tell when this airing is done,
        # also when the one reading it counted on stopped reporting.
        "open_ended": planned_minutes is None
        and (not checks or (unmeasured and len(checks) == 1)),
        # Cooling, and its temperature is not reported any more, or the
        # outdoor temperature it counted on: check the window.
        "cool_unknown": (cool_unknown or outdoor_lost) and not close_reason,
        # Cooling, and the outdoor temperature is not reported.
        "outdoor_unknown": outdoor_unknown and not close_reason,
        # A reading of the room itself judges the airing, not only the clock.
        "judged": sensed,
    }


def _breathed(people: float | None, volume: float | None) -> float:
    """Return what `people` add to the CO2 of a room of `volume` m3, in ppm an hour."""
    if not people or people <= 0 or not volume or volume <= 0:
        return 0.0
    return people * CO2_PER_PERSON_M3_H / volume * 1_000_000


def _value_at_need(need: int, comfortable: float, action: float, urgent: float) -> float:
    """Return the lowest measurement that `need_score` gives `need` for."""
    edge = need - 0.5
    if edge <= ACTION_NEED:
        return comfortable + (action - comfortable) * edge / ACTION_NEED
    return action + (urgent - action) * (edge - ACTION_NEED) / (100 - ACTION_NEED)


def _settles_under(
    level: float,
    start: float,
    co2: float,
    minutes: float,
    breathed: float,
    breathing: float,
) -> bool:
    """Tell whether the CO2 is under `level` once nearly all of the air is replaced.

    The window is the one a fall from `start` to `co2` in `minutes` shows,
    with `breathed` added to the air meanwhile, in ppm an hour. What it and
    `breathing` leave between them is where the CO2 ends up, and what the
    CO2 is above that shrinks with the air that is still to be replaced.
    Under `level` by then, the airing ends when nearly all of the air is
    replaced; above it, it would go on for as long as the CO2 takes to
    creep into the range, which the share of the air does not show.
    """
    share = replaced_with_source(start, co2, OUTDOOR_CO2_PPM, minutes, breathed)
    if share >= NEARLY_ALL_REPLACED:
        # Nearly all of it is replaced: the reading is the CO2 by then.
        return co2 < level
    shown = measured_time_constant(start, co2, OUTDOOR_CO2_PPM, minutes, breathed)
    if shown is None:
        return False
    left = OUTDOOR_CO2_PPM + breathing * shown / 60
    return left + (co2 - left) * (1 - NEARLY_ALL_REPLACED) / (1 - share) < level


def _falls_as_under(
    level: float, earlier: float, co2: float, minutes: float, breathing: float
) -> bool:
    """Tell whether a fall is that of a window that leaves the CO2 under `level`.

    From `earlier` to `co2` in `minutes`, with the `breathing` of who is in
    the room added to the air, in ppm an hour. The window that leaves the
    CO2 at `level` itself takes it from `earlier` to a reading that is
    easily worked out, down to it or up to it; one that leaves it lower
    takes it lower than that, and one that leaves it higher does not get
    it there.
    """
    slowest = (level - OUTDOOR_CO2_PPM) * 60 / breathing
    return co2 < level + (earlier - level) * math.exp(-minutes / slowest)


def _readings_before(
    readings: Sequence[tuple[float, float]], elapsed_minutes: float, steps: int
) -> list[tuple[float, float] | None]:
    """Return the reading of each of the `steps` steps before the one of now, newest first.

    Each is the latest reading that is `RECENT_STEP_MINUTES` older than
    the one after it, to within `STEP_SLACK_MINUTES`, the first of them
    than the reading of now: readings that are closer together than a step
    are not taken for two. None where the room has no such reading.
    """
    after: float | None = elapsed_minutes
    found: list[tuple[float, float] | None] = []
    for _ in range(steps):
        older = [
            reading
            for reading in readings
            if after is not None
            and after - reading[0] >= RECENT_STEP_MINUTES - STEP_SLACK_MINUTES
        ]
        found.append(older[-1] if older else None)
        after = older[-1][0] if older else None
    return found


def _gets_there(counted: tuple[float | None, bool]) -> bool:
    """Tell whether minutes that were counted run to where an airing is done.

    `counted` is what a reading has to go and whether the window gets the
    CO2 there, as counted for it. Without minutes it does not; with
    minutes that only run to where the window has done what it can, it
    does not either.
    """
    minutes, stuck = counted
    return minutes is not None and not stuck


def _pace(readings: Sequence[tuple[float, float]]) -> float | None:
    """Return what the CO2 changed by a minute over a few readings.

    In ppm, under zero for a fall, and None for fewer than two readings.
    It is the middle one of the paces between every two of them: a few
    readings that are a little off do not move it, as one would the pace
    between two readings a step apart.
    """
    paces = [
        (later[1] - earlier[1]) / (later[0] - earlier[0])
        for index, earlier in enumerate(readings)
        for later in readings[index + 1 :]
        if later[0] > earlier[0]
    ]
    return statistics.median(paces) if paces else None


def _off_side(
    reading: tuple[float, float], trend: Sequence[tuple[float, float]]
) -> str | None:
    """Tell whether the CO2 got to a reading from those before it: None, "dip" or "spike".

    `trend` are the readings before it that the CO2 got to, oldest first.
    Behind a window that stays as it is, the CO2 of a room falls slower
    with every minute, though not all at once. From one of those
    readings it has since gone on at the pace before at the most, and at
    `PACE_KEPT` of that pace at the least, the pace before being the one
    over the last `PACE_READINGS` of them. A reading that lies further
    under that, or further above it, than two readings may be off by
    between them is no reading of the room. It is a dip or a spike when
    it is so against more than half of the readings of the last
    `RECENT_MINUTES`: one of them that was a little off itself does not
    make a dip of the reading after it. Older ones are not asked: what
    happened since, as with a sensor that reports now and then, cannot
    be told from a window that was opened wider. Without two readings to
    take a pace from, and without one to hold it against, the reading is
    taken as it is. A dip is told from two readings, as no airing ends
    on one. A spike takes more than `RECENT_STEPS` of them: the pace
    between a few readings of which most dipped would make one of every
    reading after them.
    """
    minute, co2 = reading
    pace = _pace(trend[-PACE_READINGS:])
    if pace is None:
        return None
    asked = [
        (minute - then, was) for then, was in trend if minute - then < RECENT_MINUTES
    ]
    for side, way in (("dip", -1.0), ("spike", 1.0)):
        if side == "spike" and len(trend) <= RECENT_STEPS:
            continue
        # The most the CO2 went that way in a minute: the whole pace
        # where it was going that way, and the share it kept of it the
        # other way where it was not.
        most = max(way * pace, PACE_KEPT * way * pace)
        past = sum(
            way * (co2 - was) > most * since + 2 * CO2_WOBBLE_PPM
            for since, was in asked
        )
        if 2 * past > len(asked):
            return side
    return None


def _stands_alone(
    series: Sequence[tuple[float, float]],
    elapsed_minutes: float,
    followed_from: float | None,
    away: bool = False,
) -> bool:
    """Tell whether the last of the readings has too little before it to be held against.

    `series` are the readings of an airing, oldest first, the one of now
    last. What a card says changes on what the readings of the last
    `RECENT_MINUTES` showed as well: a dip in a draught or a breath at
    the sensor lasts a few minutes, and is told by the readings before
    it. The room has those from `followed_from` on, the minute of the
    airing at which its readings begin again after a break. Until it
    has followed the CO2 for `RECENT_MINUTES` from there, a reading
    stands alone: any of them may be a dip or a breath, with nothing to
    tell it by. So does the reading of a sensor that reports now and
    then for as long as it is the only one since the break: its next
    report is the first that has one before it.

    `away` says that the reading lies away from the ones before it, as
    a dip or a spike does. It is held against those of the last
    `RECENT_MINUTES`, and for as long again after the break those were
    themselves read while nothing could be told: a breath in them that
    passed for the room makes a dip of the readings that follow it.
    Which of them stuck out, the room cannot tell: such a reading
    stands alone for twice as long.

    Without a break no reading does: there the airing itself has only
    just begun, or the room has all there is.
    """
    if followed_from is None:
        return False
    since = [
        reading
        for reading in series[:-1]
        if reading[0] > followed_from - STEP_SLACK_MINUTES
    ]
    followed = elapsed_minutes - followed_from + STEP_SLACK_MINUTES
    return not since or followed < (2 if away else 1) * RECENT_MINUTES


def _off_trend(readings: Sequence[tuple[float, float]]) -> list[str | None]:
    """Tell of each of the `readings` whether the CO2 got to it: None, "dip" or "spike".

    Oldest first, each a step after the one before. In a draught the CO2
    at a sensor dips for two or three minutes at a time, and a breath
    makes it stick out above the room for as long. Each reading is held
    against those before it that the CO2 got to, as `_off_side` does: one
    that is off is not among them for the readings after it, so the first
    reading after a dip is no rise and the first one after a breath no
    dip. More than `RECENT_STEPS` in a row that are off the same way are
    where the room is, as after the window was opened wider or somebody
    came in: from the last of them on they are readings the CO2 got to,
    all of them, and the readings after them are held against these.
    """
    flags: list[str | None] = []
    trend: list[tuple[float, float]] = []
    # How many readings in a row were off just now, all the same way.
    run = 0
    for index, reading in enumerate(readings):
        side = _off_side(reading, trend)
        flags.append(side)
        if side is None:
            trend.append(reading)
            run = 0
            continue
        run = run + 1 if run and flags[-2] == side else 1
        if run > RECENT_STEPS:
            trend = list(readings[index - RECENT_STEPS : index + 1])
            flags[index - RECENT_STEPS :] = [None] * (RECENT_STEPS + 1)
            run = 0
    return flags


def _without_dip(
    readings: Sequence[tuple[float, float]], reading: tuple[float, float]
) -> float:
    """Return the CO2 of one of the `readings`, or what it dipped from.

    A reading that lies under one of the `RECENT_STEPS` steps before it
    and under one of the steps after it dipped, as in a draught at the
    sensor: it is taken as the lower of the highest on either side. Four
    low readings in a row are no dip, and a fall has nothing higher after
    it: those stay what they are. The oldest readings the room has kept
    do not have all of the steps before them any more: what they dipped
    from may be gone, and they are taken as the highest after them.
    """
    steps = RECENT_STEPS * RECENT_STEP_MINUTES
    span = steps + STEP_SLACK_MINUTES
    after = max(other[1] for other in readings if 0 <= other[0] - reading[0] <= span)
    if reading[0] - readings[0][0] < steps - STEP_SLACK_MINUTES:
        return after
    before = max(other[1] for other in readings if 0 <= reading[0] - other[0] <= span)
    return min(before, after)


def _end_at(
    readings: Sequence[tuple[float, float]],
    reading: tuple[float, float] | None,
    counted: Any,
    allowed: float,
) -> float | None:
    """Return the minute the CO2 was counted to be done by at an earlier reading.

    From the readings there were then: the reading itself, taken to read as
    high as a reading may, and the window measured from the one
    `RECENT_MINUTES` before it. None when the room has no such readings,
    or when they showed no end.
    """
    if reading is None:
        return None
    minute, co2 = reading
    aged = [other for other in readings if minute - other[0] >= RECENT_MINUTES]
    if not aged:
        return None
    left = counted(co2 + CO2_WOBBLE_PPM, aged[-1], allowed, minute)[0]
    return None if left is None else minute + left


def _minutes_with_source(
    current: float, level: float, source_per_hour: float, time_constant: float | None
) -> tuple[float | None, bool]:
    """Return the minutes until the CO2 is down to `level`, and whether it gets there.

    With `source_per_hour` added in the room, the CO2 falls towards the
    balance of that and what the open window takes away, which lies above
    the outdoor air. A balance at or above the level is never under it: no
    minutes, and the second value says so. Without a time constant nothing
    is known of either.
    """
    if not time_constant:
        return None, False
    balance = OUTDOOR_CO2_PPM + source_per_hour * time_constant / 60
    if level <= balance:
        return None, True
    if current <= level:
        return 0.0, False
    return time_constant * math.log((current - balance) / (level - balance)), False


def _minutes_to_go(
    current: float, target: float, outdoor: float, time_constant: float | None
) -> float | None:
    """Return the minutes of airing still needed to bring a value to its target."""
    if not time_constant:
        return None
    fraction = fraction_to_reach(current, target, outdoor)
    if fraction is None:
        return None
    return minutes_to_replace(min(fraction, 0.98), time_constant)


def minutes_until_needed(
    conditions: Conditions,
    settings: AirSettings | None = None,
    *,
    co2_rise_per_hour: float | None = None,
    humidity_rise_per_hour: float | None = None,
    occupied: bool = False,
    co2_closed_room: tuple[float, float] | None = None,
) -> float | None:
    """Return in how many minutes the room will ask for fresh air.

    Uses how fast CO2 and moisture built up in this room before. Zero when it
    is needed now, None when nothing points to a moment within two days. The
    mould risk is not forecast: it follows the humidity of a whole day, not
    the rise of the last hours. `co2_closed_room` (volume, air changes per
    hour) is for an estimated CO2: it follows the balance of one person in
    the closed room, which may level off below the limit.
    """
    settings = settings or AirSettings()
    estimates: list[float] = []

    if conditions.co2 is not None:
        if conditions.co2 >= settings.co2_action:
            return 0.0
        if occupied and co2_closed_room is not None:
            minutes = minutes_until_co2(
                conditions.co2, settings.co2_action, 1.0, *co2_closed_room
            )
            if minutes is not None:
                estimates.append(minutes)
        elif occupied and co2_rise_per_hour and co2_rise_per_hour > 1:
            estimates.append(
                (settings.co2_action - conditions.co2) / co2_rise_per_hour * 60
            )

    temperature, humidity = conditions.temperature, conditions.humidity
    if temperature is not None and humidity is not None:
        indoor = absolute_humidity(temperature, humidity)
        outdoor = conditions.outdoor_temperature
        # Unknown outdoor humidity: as in the advice itself, only count on
        # drying when even soaked outdoor air would still dry the room.
        outdoor_humidity = (
            conditions.outdoor_humidity
            if conditions.outdoor_humidity is not None
            else 100.0
        )
        dries = outdoor is None or airing_effect(
            indoor,
            absolute_humidity_at(absolute_humidity(outdoor, outdoor_humidity), outdoor, temperature),
        ) == "dries"
        # Where the humidity score reaches the action need.
        limit = absolute_humidity(temperature, settings.humidity_target + 8)
        if dries:
            if indoor >= limit:
                return 0.0
            if humidity_rise_per_hour and humidity_rise_per_hour > 0.01:
                estimates.append((limit - indoor) / humidity_rise_per_hour * 60)

    if not estimates:
        return None
    soonest = min(estimates)
    return soonest if soonest <= 48 * 60 else None


def _rounded(value: float | None, digits: int) -> float | None:
    if value is None:
        return None
    return round(value, digits) if digits else float(round(value))
