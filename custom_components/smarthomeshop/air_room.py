"""One room followed through time: airings, learning and the next advice.

`step_room` is called about once a minute with what the room measures at that
moment. It keeps the small amount of state a room needs between calls (when
it was last aired, an airing in progress, what it learned) and returns the
advice to show, together with the things that just happened. It does not know
Home Assistant, so a whole day can be replayed in a test.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
import math
from typing import Any

from .air_advice import (
    RECENT_MINUTES,
    RECENT_STEP_MINUTES,
    RECENT_STEPS,
    STEP_SLACK_MINUTES,
    AirSettings,
    Conditions,
    RoomModel,
    airing_progress,
    evaluate,
    exchange_minutes,
    fresh_co2_target,
    hold_levels,
    minutes_until_needed,
)
from .air_detection import (
    LEARN_APART_MINUTES,
    airing_end,
    airing_started,
    airing_stopped,
    repeats,
)
from .air_geometry import DEFAULT_OPENING, DEFAULT_ROOM_VOLUME_M3, Opening
from .air_learning import is_learned, learn_build_up, learn_from_airing, normalise_model
from .air_physics import (
    OUTDOOR_CO2_PPM,
    absolute_humidity,
    absolute_humidity_at,
    co2_after_presence,
    fraction_replaced,
)
from .room_config import plausible_climate

# Air a closed room exchanges through gaps and vents, in room volumes per hour.
CLOSED_AIR_CHANGES_PER_HOUR = 0.5
# Time is never advanced by more than this in one call, so a restart or a
# pause does not count as hours of presence.
MAX_STEP_MINUTES = 5.0
# How long samples are kept for noticing an airing.
SAMPLE_MINUTES = 20.0
# The phones hear that too little fresh air comes in through a window once
# the card has said so for this many minutes on end. With a sensor that
# reports every minute, that is longer than the minutes take to come back
# after the window is opened wider: whoever read the card and did so right
# away gets no message about it.
WIDER_MESSAGE_MINUTES = 10.0
# Not when the window closes within this many minutes to keep the warmth
# in: by the time somebody has read the message, the next one says to
# close the window they were told to open wider.
WIDER_MESSAGE_LEFT_MINUTES = 5.0
# An open window shorter than this is not an airing.
MIN_AIRING_MINUTES = 2.0
# Where an estimate starts for a room said to be aired: fresh, as far as
# anyone knows.
AIRED_CO2_PPM = OUTDOOR_CO2_PPM + 100
# An airing whose window sensor stopped reporting is closed after this long.
MAX_UNKNOWN_MINUTES = 720.0
# Not followed for longer than this, with the advice off or Home Assistant
# stopped: an airing going on is ended where it was last seen.
SESSION_GAP_MINUTES = 15.0
# Right after an airing the room gives moisture back; that is no build-up.
REBOUND_MINUTES = 20.0
# After "I did not air" the readings that fooled the recognition are ignored
# for this long, so the same fall does not start a new airing.
DETECT_PAUSE_MINUTES = 20.0
# After an airing that had to stop to keep the warmth in, the room is given
# this long to warm up again before it is asked to air once more.
WARM_UP_MINUTES = 20.0
# Warm again: back within this many degrees of where the airing started.
WARM_UP_MARGIN = 0.5
# Closed to keep the warmth in, the window stays closed at least this long,
# also when the room did not cool: it is not asked to open right after it was
# asked to close.
WARM_UP_SHORTEST_MINUTES = 10.0
# How long a room's cooling still counts against the next airing.
WARM_UP_MEMORY_MINUTES = 180.0
# The temperatures the advice judges a room at: its humidity formulas hold up
# to 60 °C, and a room below -30 °C is not one in use. A room sensor can
# report more (room_config); outside this the room counts as not measured.
ADVICE_TEMPERATURE = (-30.0, 60.0)
# The mould risk follows the humidity averaged over about a day.
DAY_HUMIDITY_MINUTES = 24 * 60.0
# Readings further apart than this count as a gap: the time in between is not
# a time the room was measured, for the day average and for its hours.
DAY_HUMIDITY_GAP_MINUTES = 15.0
# A sensor that misses a reading or two: its last value stands this long, for
# CO2 as well as for temperature and humidity.
CO2_HOLD_MINUTES = 10.0
# What an airing teaches about the room is worked out against the outdoor
# air as the window opened. When that air changed more than this while the
# window was open, the airing teaches nothing about warmth or drying.
OUTDOOR_TEMPERATURE_DRIFT = 1.5
OUTDOOR_HUMIDITY_DRIFT_G_M3 = 0.5
# Build-up is learned over stretches of about an hour.
BUILD_UP_HOURS = 1.0
MAX_BUILD_UP_HOURS = 1.5


def default_room_state() -> dict[str, Any]:
    """Return the state of a room that was never followed before."""
    return {
        "model": normalise_model(None),
        "updated": None,
        "last_aired": None,
        "presence_minutes": 0.0,
        "estimated_co2": None,
        "co2_seen": None,
        # The last temperature and humidity, standing in for a missed reading.
        "held": {},
        # The sensors each reading came from at the last step.
        "sources": {},
        # Readings whose sensors changed during an airing: their earlier
        # samples are set aside once it is over.
        "unsettled": [],
        "today": None,
        "airings_today": 0,
        "minutes_today": 0.0,
        "snoozed_until": None,
        # The rooms paused together with this one.
        "paused_with": [],
        "notified": {},
        "session": None,
        "build_up": None,
        "rebound_until": None,
        "recommended_since": None,
        # The `airing_recommended` event went out for this request: not
        # during a pause, so an automation does not act on a paused room.
        "recommended_sent": False,
        # The last advice was the hint to air once it is cooler outside.
        "cool_hint": False,
        # The reasons this request asked for; None for a request stored
        # before this was kept, which holds every reason.
        "asked_reasons": None,
        "detect_after": None,
        "warm_up": None,
        "day_humidity": None,
    }


def _plan_at(
    earlier: list[tuple[datetime, dict[str, Any] | None]],
    moment: datetime,
    current: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Return the plan that was in force at `moment`."""
    found = current
    for since, plan in reversed(earlier):
        found = plan
        if since <= moment:
            break
    return found


def normalise_room_state(raw: Any) -> dict[str, Any]:
    """Return a stored room state with every value present."""
    state = default_room_state()
    if not isinstance(raw, dict):
        return state
    for key in state:
        if key in raw:
            state[key] = raw[key]
    state["model"] = normalise_model(raw.get("model"))
    state["presence_minutes"] = _positive(raw.get("presence_minutes"))
    state["minutes_today"] = _positive(raw.get("minutes_today"))
    state["airings_today"] = int(_positive(raw.get("airings_today")))
    if not isinstance(state["notified"], dict):
        state["notified"] = {}
    if not isinstance(state["session"], dict):
        state["session"] = None
    if not isinstance(state["build_up"], dict):
        state["build_up"] = None
    if not isinstance(state["warm_up"], dict):
        state["warm_up"] = None
    if not isinstance(state["day_humidity"], dict):
        state["day_humidity"] = None
    if not isinstance(state["co2_seen"], dict):
        state["co2_seen"] = None
    if not isinstance(state["held"], dict):
        state["held"] = {}
    if not isinstance(state["sources"], dict):
        state["sources"] = {}
    if not isinstance(state["unsettled"], list):
        state["unsettled"] = []
    if not isinstance(state["paused_with"], list):
        state["paused_with"] = []
    if "recommended_sent" not in raw:
        # Stored before this was kept: a request that was running had its event.
        state["recommended_sent"] = state["recommended_since"] is not None
    state["recommended_sent"] = bool(state["recommended_sent"])
    state["cool_hint"] = bool(state["cool_hint"])
    asked = state["asked_reasons"]
    state["asked_reasons"] = (
        [reason for reason in asked if isinstance(reason, str)] if isinstance(asked, list) else None
    )
    estimate = raw.get("estimated_co2")
    state["estimated_co2"] = (
        float(estimate) if _is_number(estimate) and estimate >= 300 else None
    )
    return state


def mark_aired(state: dict[str, Any], now: datetime, local_date: str) -> dict[str, Any]:
    """Return the state after somebody said the room was aired."""
    state = normalise_room_state(state)
    _roll_day(state, local_date)
    state["last_aired"] = now.isoformat()
    state["airings_today"] += 1
    state["presence_minutes"] = 0.0
    if state["estimated_co2"] is not None:
        state["estimated_co2"] = AIRED_CO2_PPM
    seen = state["co2_seen"]
    if seen is not None:
        # Said to be fresh. That also goes for the last reading of a CO2
        # sensor that is quiet: it is from before this airing, so an
        # estimate starts at fresh air instead of at that reading.
        state["co2_seen"] = {**seen, "lowered": AIRED_CO2_PPM}
    state["session"] = None
    state["build_up"] = None
    state["rebound_until"] = (now + timedelta(minutes=REBOUND_MINUTES)).isoformat()
    # The window may still be open, or was closed just now: the readings go
    # on falling or settle for a while, and that is this airing, not a new
    # one to recognise and count.
    state["detect_after"] = (now + timedelta(minutes=DETECT_PAUSE_MINUTES)).isoformat()
    # recommended_since stays: if the sensors still ask for air, that is the
    # same request and no new `airing_recommended` event.
    state["snoozed_until"] = None
    state["paused_with"] = []
    return state


def end_airing(
    state: dict[str, Any],
    now: datetime,
    *,
    latest: dict[str, Any] | None,
    aired: bool,
    local_date: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return the state after somebody ended a recognised airing by hand.

    `aired` True means the window was closed just now: the airing counts and
    is learned from. False means the readings fooled the recognition and no
    window was open: the airing is dropped without a trace. `local_date` is
    the day it ends on, so an airing ended just after midnight, before the
    room was looked at again, counts for the new day.
    """
    state = normalise_room_state(state)
    session = state["session"]
    if session is None:
        return state, []
    if local_date is not None:
        _roll_day(state, local_date)
    events: list[dict[str, Any]] = []
    if not aired:
        # No window was open: the estimated CO2 of a room without a sensor
        # goes back to what the closed room reached meanwhile.
        if state["estimated_co2"] is not None and _is_number(session.get("closed_co2")):
            state["estimated_co2"] = float(session["closed_co2"])
        seen = state["co2_seen"]
        if session.get("lowered_reading") and seen is not None:
            # Nor did it lower the last reading of a CO2 sensor that is quiet.
            state["co2_seen"] = {key: value for key, value in seen.items() if key != "lowered"}
        state["session"] = None
        state["detect_after"] = (now + timedelta(minutes=DETECT_PAUSE_MINUTES)).isoformat()
        events.append(
            {
                "type": "airing_finished",
                "aired_minutes": 0,
                "source": "manual",
                "counted": False,
                "learned": False,
            }
        )
        return state, events
    started = _parse(session.get("started")) or now
    elapsed = max(0.0, (now - started).total_seconds() / 60)
    ending = {
        key: (latest or {}).get(key)
        for key in ("co2", "absolute_humidity", "temperature")
    }
    _finish(state, events, elapsed, ending, now)
    events[-1]["source"] = "manual"
    if session.get("source") == "detected":
        # The readings settle for a while after the window closed: that is
        # not a new airing.
        state["detect_after"] = (now + timedelta(minutes=DETECT_PAUSE_MINUTES)).isoformat()
    return state, events


def _co2_readings(
    samples: list[dict[str, Any]], opened: float, moved: bool = True
) -> list[tuple[float, float]]:
    """Return the CO2 readings since the window opened, oldest first.

    Each is the minute of the airing and the CO2, `opened` being the minute
    the window opened at. Every report of the sensor is in it once, at the
    step that first had it: a step whose value and report are still those
    of the step before is no new reading. The last one is the reading of
    now, at the minute of now, also when the sensor reported it earlier:
    it is what the room reads. Without `moved` it stays at the step that
    first had it. Where nothing says when the sensor reported, every step
    is a reading.
    """
    readings: list[tuple[float, float]] = []
    last: dict[str, Any] | None = None
    for sample in samples:
        if sample["co2"] is None:
            continue
        repeated = repeats(sample, last)
        last = sample
        if sample["minute"] < opened:
            continue
        if not repeated or not readings:
            # The first one since the window opened is the room as it
            # was then, whenever the sensor reported it.
            readings.append((sample["minute"] - opened, sample["co2"]))
    if moved and readings and last is samples[-1] and last["minute"] >= opened:
        readings[-1] = (last["minute"] - opened, readings[-1][1])
    return readings


def _followed_from(samples: list[dict[str, Any]], opened: float) -> float | None:
    """Return the minute of the airing from which the room has its CO2 without a break.

    None where that is from the start of the airing, `opened` being the
    minute the window opened at, or for as far back as the room keeps
    its samples. The room has one at every step, and what a card says
    changes on the `RECENT_STEPS` readings before the one of now, all
    of the last `RECENT_MINUTES`. With one step missed those are still
    there. A break is a longer while without a CO2: Home Assistant did
    not run, or the sensor had no value. Samples that begin later than
    the room would still have them are one too: a restart of Home
    Assistant lost the ones before, or what it had stored of them was
    too old to keep. A sensor that reports now and then leaves no break:
    the room reads its last value at every step in between.
    """
    minutes = [sample["minute"] for sample in samples if sample["co2"] is not None]
    if not minutes:
        return None
    began = minutes[0]
    broken = minutes[-1] - began < SAMPLE_MINUTES - RECENT_MINUTES
    # The longest two samples lie apart with the readings of the last
    # minutes all there: one missed step.
    apart = RECENT_MINUTES - RECENT_STEPS * RECENT_STEP_MINUTES + STEP_SLACK_MINUTES
    for earlier, later in zip(minutes, minutes[1:]):
        if later - earlier > apart:
            began, broken = later, True
    since = began - opened
    # From the step the window opened at, the room has all there is.
    missed = since >= RECENT_STEP_MINUTES - STEP_SLACK_MINUTES
    return since if broken and missed else None


def step_room(
    state: dict[str, Any],
    *,
    now: datetime,
    local_date: str,
    temperature: float | None,
    humidity: float | None,
    co2: float | None,
    occupied: bool | None,
    window_open: bool | None,
    outdoor: dict[str, float | None],
    heating: bool,
    limits: AirSettings,
    samples: list[dict[str, Any]],
    volume: float | None = None,
    airing_volume: float | None = None,
    opening: Opening | None = None,
    slowdown: float = 1.0,
    wait_until: datetime | None = None,
    plan: dict[str, Any] | None = None,
    earlier_plans: list[tuple[datetime, dict[str, Any] | None]] | None = None,
    sources: dict[str, list[str]] | None = None,
    detect: bool = True,
    day_start: datetime | None = None,
    co2_sensor: bool | None = None,
    presence_sensor: bool = True,
    co2_reported: float | None = None,
    climate_reported: float | None = None,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Advance one room to `now`.

    `wait_until` is for a room aired through other rooms: their windows are
    not opened again before then, because those rooms warm up after airing.

    `plan` is the one airing asked for the rooms at a shared window: an
    airing that starts follows its time and what kept it short, so the
    window closes when the message said, for every room at it.
    `earlier_plans` are the plans of the past hour, oldest first, each with
    the moment it came: an airing noticed later follows the one of the
    moment the window opened.

    Returns the new state to keep, the advice to show and a list of events:
    `airing_recommended`, `airing_started`, `aired_enough`, `close_window`
    and `airing_finished`.

    `volume` is the room itself, `airing_volume` everything the open windows
    have to refresh (larger for a room aired through its neighbours).

    `sources` names the sensors each reading is the average of. When they
    change, a reading is not compared with one from other sensors. `detect`
    False is for a room without a way to air it: its readings do not start an
    airing, as there is no window to have opened.

    `day_start` is the moment the day of `local_date` began. An airing found
    to have ended before it, noticed late or after a gap, was yesterday's: it
    counts and is learned from, but not in the counters of today.

    `co2_sensor` and `presence_sensor` say whether a sensor linked to the room
    measures CO2 or tells who is in it, reporting or not. A sensor that is
    quiet can come back; one that was taken out of the room cannot. For the
    CO2, None is for when nothing says which sensors the room has.

    `co2_reported` is when the sensors behind the CO2 reading last
    reported, in minutes, where Home Assistant tells. The room reads once
    a minute and a sensor may report less often: a value that is still the
    one of the report before shows nothing new of an airing, and is not
    counted as another reading of it. None takes every step for one.
    `climate_reported` is the same for the sensors behind the temperature
    and the humidity: an airing that no sensor on a window tells of is
    noticed, and ended, on the readings as the sensors gave them.
    """
    state = normalise_room_state(state)
    events: list[dict[str, Any]] = []
    _roll_day(state, local_date)

    def today(moment: datetime) -> bool:
        return day_start is None or moment >= day_start

    # A reading no room can have counts as missed: it does not end an airing
    # and is not learned from, and the last real reading stands in for it.
    # Each sensor's readings are checked before the room averages them
    # (room_runtime); this catches whatever reaches the room another way.
    temperature = plausible_climate("temperature", temperature)
    if temperature is not None and not ADVICE_TEMPERATURE[0] <= temperature <= ADVICE_TEMPERATURE[1]:
        temperature = None
    humidity = plausible_climate("humidity", humidity)
    co2 = plausible_climate("co2", co2)
    # A room measured by more than one sensor: when one stops or comes back,
    # the average jumps without the air changing. Readings from before are
    # not compared with it, so the jump does not start an airing and is no
    # build-up of CO2 or moisture. During an airing such a reading counts as
    # missed until it ends: the last comparable reading stands in, then the
    # estimate, and an airing noticed from the readings ends as for a sensor
    # gone quiet, on the readings from before. That part of the airing is
    # not learned from, and its earlier readings are set aside once it is
    # over, before a new airing is looked for.
    changed = _sources_changed(state, sources)
    running = state["session"]
    if isinstance(running, dict):
        if changed:
            running["mixed"] = sorted(set(running.get("mixed") or []) | changed)
            state["unsettled"] = sorted(set(state["unsettled"]) | changed)
        clear = set()
    else:
        clear = changed | set(state["unsettled"])
        state["unsettled"] = []
    mixed = set(running.get("mixed") or []) if isinstance(running, dict) else set()
    if "temperature" in mixed:
        temperature = None
    if "humidity" in mixed:
        humidity = None
    if "co2" in mixed:
        co2 = None
    for metric in clear:
        for sample in samples:
            sample[metric] = None
            if metric in ("temperature", "humidity"):
                sample["absolute_humidity"] = None
    if changed or clear:
        state["build_up"] = None
    # Noticing an airing looks at what was measured, gaps included: a held
    # reading would look like a room that stopped cooling.
    measured_temperature, measured_humidity = temperature, humidity
    # A missed temperature or humidity reading stands in for a few minutes,
    # like a missed CO2 reading: an airing is not handed to the clock, and the
    # room does not look different for a moment.
    temperature = _hold_reading(state, "temperature", temperature, now)
    humidity = _hold_reading(state, "humidity", humidity, now)
    held_now = [
        key
        for key, measured, used in (
            ("temperature", measured_temperature, temperature),
            ("humidity", measured_humidity, humidity),
        )
        if measured is None and used is not None
    ]
    # A presence sensor that misses a few readings is no different: what it
    # last said stands for those minutes. After that nobody knows whether the
    # room is in use, and that is not an empty room.
    occupied = _hold_presence(state, occupied, now)

    volume = volume or DEFAULT_ROOM_VOLUME_M3
    opening = opening or DEFAULT_OPENING
    learned = state["model"]
    model = RoomModel(
        volume_m3=airing_volume or volume,
        opening_area_m2=opening.area_m2,
        opening_height_m=opening.height_m,
        slowdown=slowdown,
        exchange_factor=learned["exchange_factor"],
        thermal_factor=learned["thermal_factor"],
    )

    previous = _parse(state["updated"])
    step = 0.0
    if previous is not None:
        step = min(MAX_STEP_MINUTES, max(0.0, (now - previous).total_seconds() / 60))
    state["updated"] = now.isoformat()

    indoor_absolute = (
        absolute_humidity(temperature, humidity)
        if temperature is not None and humidity is not None
        else None
    )
    outdoor_temperature = outdoor.get("temperature")
    outdoor_humidity = outdoor.get("humidity")
    outdoor_absolute = (
        absolute_humidity(outdoor_temperature, outdoor_humidity)
        if outdoor_temperature is not None and outdoor_humidity is not None
        else None
    )

    if occupied:
        state["presence_minutes"] += step

    running = state["session"]
    if (
        isinstance(running, dict)
        and previous is not None
        and (now - previous).total_seconds() / 60 > SESSION_GAP_MINUTES
    ):
        # Not followed for a while, with the advice off or Home Assistant
        # stopped: when the window closed is not known. The airing ends where
        # it was last seen, counts when it was long enough and is not learned
        # from. A window that is still open starts a new airing.
        started = _parse(running.get("started")) or previous
        _finish(
            state,
            events,
            max(0.0, (previous - started).total_seconds() / 60),
            {},
            previous,
            learn=False,
            today=today(previous),
        )
    running = state["session"]
    if isinstance(running, dict) and not detect:
        # The room lost its way to air it during this airing (its window was
        # set to none, say): there is no window left to close or to follow.
        # The airing ends now, counts when it was long enough and is not
        # learned from.
        started = _parse(running.get("started")) or now
        _finish(state, events, max(0.0, (now - started).total_seconds() / 60), {}, now, learn=False)

    day_absolute, day_hours = _day_humidity(state, now, indoor_absolute)
    warm_up, still_cooled = _warm_up(state, now, temperature)
    running = state["session"]
    if isinstance(running, dict) and _is_number(running.get("max_drop")):
        # Set when the airing started: the cooling of this airing itself does
        # not shrink what it may cool.
        limits = replace(limits, max_temperature_drop=running["max_drop"])
    elif still_cooled > 0:
        # The room has not warmed up yet: what the last airing cooled it by
        # counts against the next one.
        limits = replace(
            limits,
            max_temperature_drop=max(0.5, limits.max_temperature_drop - still_cooled),
        )

    minute = now.timestamp() / 60
    samples.append(
        {
            "minute": minute,
            "co2": co2,
            "co2_reported": co2_reported,
            "climate_reported": climate_reported,
            "absolute_humidity": (
                absolute_humidity(measured_temperature, measured_humidity)
                if measured_temperature is not None and measured_humidity is not None
                else None
            ),
            "temperature": measured_temperature,
            "humidity": measured_humidity,
        }
    )
    while samples and minute - samples[0]["minute"] > SAMPLE_MINUTES:
        samples.pop(0)

    session = state["session"]
    # A room without a CO2 sensor is judged by who was in it: the same mass
    # balance a sensor would show, fed by the radar instead.
    seen = state["co2_seen"] or {}
    seen_at = _parse(seen.get("at"))
    held = float(seen["value"]) if seen_at is not None and _is_number(seen.get("value")) else None
    # What an airing has made of that reading since, while the sensor was
    # quiet: an open window lowers the air whether it is measured or not.
    lowered = float(seen["lowered"]) if held is not None and _is_number(seen.get("lowered")) else None
    # A window is open, and whether this is the step it is found closed.
    aired = session is not None and bool(session.get("time_constant"))
    ends = aired and _airing_ends(session, window_open, samples, now)
    # Who is in the room, where that is known. Nobody knows is not nobody.
    people = None if occupied is None else (1.0 if occupied else 0.0)
    co2_held = False
    co2_standing = False
    effective_co2: float | None = None
    if co2 is not None:
        state["estimated_co2"] = None
        state["co2_seen"] = {"value": co2, "at": now.isoformat()}
        effective_co2 = co2
    elif (
        held is not None
        and seen_at is not None
        # No estimate took over from it: the room was not said to be aired.
        and state["estimated_co2"] is None
        # Nor did an airing that is over lower it: what that airing left of
        # the reading is what the room has from the step the window closes.
        and (lowered is None or (aired and not ends))
        and (now - seen_at).total_seconds() <= CO2_HOLD_MINUTES * 60
    ):
        # The sensor missed a reading or two: the last one still stands, so a
        # stuffy room does not look fresh for a moment.
        effective_co2 = held
        co2_held = True
        if aired and step > 0:
            # The window is open meanwhile. What that does to the air is
            # kept next to the reading: it is where the estimate starts if
            # the sensor stays quiet, however short or long the airing was.
            lowered = _aired_co2(
                held if lowered is None else lowered, people, volume, step, session["time_constant"]
            )
            state["co2_seen"] = {**seen, "lowered": round(lowered, 1)}
            session["lowered_reading"] = True
    else:
        # Nobody knows whether the room is in use: that is not an empty room.
        # What the closed room does meanwhile cannot be worked out, so its
        # estimate stands where it was and a room that asked for air goes on
        # asking. An open window still lowers it: that is the airing,
        # whoever is in the room.
        # Whether anything of the room itself still reports.
        alive = temperature is not None or humidity is not None
        estimate = state["estimated_co2"]
        # Where an estimate starts once the sensor is quiet: its last
        # reading, as an airing since has left it.
        seed = held if lowered is None else lowered
        # What the closed room has, for an airing that turns out to be none.
        closed = held if estimate is None and held is not None else None
        if people is not None:
            # Gone quiet: carry on from what it last measured, not from
            # fresh air.
            estimate = estimate or seed or OUTDOOR_CO2_PPM
        elif co2_sensor is False and not presence_sensor:
            # No sensor of this room measures CO2 or tells who is in it any
            # more: nothing can come back, so nothing is kept to wait for.
            estimate = state["estimated_co2"] = None
        elif estimate is None and seed is not None and co2_sensor is not False:
            # The CO2 sensor went quiet in a room nobody is known to be in:
            # that is no sign of fresh air, so its last reading is where the
            # estimate stands.
            estimate = seed
        if estimate is None:
            # Never measured and nobody known to be in: nothing to go on.
            pass
        elif people is None and not aired and not alive:
            # Every reading of the room is gone, so its sensor is offline:
            # the room has no measurements, like any room whose sensor is.
            # What was estimated is kept for when it reports again, and an
            # airing meanwhile still lowers it.
            state["estimated_co2"] = round(estimate, 1)
            co2_standing = True
        else:
            # An airing recognised from the readings can still turn out to
            # be none ("I did not air"): what the closed room would have
            # reached meanwhile is kept with it, to go back to.
            provisional = session is not None and session.get("source") == "detected"
            if provisional and not _is_number(session.get("closed_co2")):
                session["closed_co2"] = round(estimate if closed is None else closed, 1)
            if step > 0:
                if provisional and people is not None:
                    session["closed_co2"] = round(
                        co2_after_presence(
                            float(session["closed_co2"]),
                            people,
                            volume,
                            step,
                            CLOSED_AIR_CHANGES_PER_HOUR,
                        ),
                        1,
                    )
                if aired:
                    estimate = _aired_co2(estimate, people, volume, step, session["time_constant"])
                elif people is not None:
                    estimate = co2_after_presence(
                        estimate,
                        people,
                        volume,
                        step,
                        CLOSED_AIR_CHANGES_PER_HOUR,
                    )
            state["estimated_co2"] = round(estimate, 1)
            effective_co2 = estimate
            # From the step the window is found closed the airing lowers
            # nothing more: with nobody known to be in, the number stands.
            co2_standing = people is None and (not aired or ends)
    # The CO2 of the room is an estimate, or kept out of sight, while a
    # sensor linked to the room measures CO2 and has reported before: that
    # sensor is what is quiet, whether the estimate stands still or moves
    # with who is in the room. A CO2 entity that never gave a reading is
    # not called quiet: nothing says a sensor is behind it.
    co2_sensor_silent = bool(
        co2_sensor is True
        and co2 is None
        and not co2_held
        and held is not None
        and (co2_standing or effective_co2 is not None)
    )
    # The number that stands is that sensor's last reading, untouched.
    co2_last_reading = bool(
        co2_sensor_silent
        and co2_standing
        and effective_co2 is not None
        and held is not None
        and lowered is None
        and round(effective_co2) == round(held)
    )

    conditions = Conditions(
        temperature=temperature,
        humidity=humidity,
        co2=effective_co2,
        co2_estimated=co2 is None and effective_co2 is not None,
        co2_held=co2_held,
        outdoor_temperature=outdoor_temperature,
        outdoor_mean_temperature=outdoor.get("mean_temperature"),
        outdoor_humidity=outdoor_humidity,
        wind_speed=outdoor.get("wind_speed"),
        heating=heating,
        window_open=window_open,
        day_absolute_humidity=day_absolute,
        day_hours=day_hours,
    )
    advice = evaluate(
        conditions,
        model,
        limits,
        was_recommended=state["recommended_since"] is not None,
        was_hinting=state["cool_hint"],
        held=state["asked_reasons"],
    )
    state["cool_hint"] = (
        advice.state == "air" and advice.reason == "cooling" and not advice.recommended
    )

    def start_session(source: str, started: datetime, first: dict[str, Any]) -> None:
        nonlocal session
        plain = RoomModel(
            volume_m3=model.volume_m3,
            opening_area_m2=model.opening_area_m2,
            opening_height_m=model.opening_height_m,
            slowdown=model.slowdown,
        )
        basis = advice
        if source == "detected":
            # Noticed after a few minutes: plan the airing from the room as it
            # was when the window opened, not from the air it already got.
            basis = evaluate(
                replace(
                    conditions,
                    temperature=_first(first.get("temperature"), temperature),
                    humidity=_first(first.get("humidity"), humidity),
                    co2=_first(first.get("co2"), effective_co2),
                ),
                model,
                limits,
                # The same steady threshold as the advice itself, so a
                # cooling request stays a cooling airing.
                was_recommended=state["recommended_since"] is not None,
                held=state["asked_reasons"],
            )
        # Aired to cool the room: done once it is cool, not on fresh air.
        # A room that already asked keeps asking a little below the action
        # level, and so does its cooling.
        cooling = (
            basis.scores.get("cooling", 0) >= hold_levels(limits)["cooling"]
            and "cooling" not in basis.blocked
            and basis.minutes is None
        )
        planned, limited_by, limit_room = basis.minutes, basis.limited_by, None
        chosen = plan
        if source == "detected" and earlier_plans:
            # Noticed after a few minutes: the plan of the request as it was
            # when the window opened.
            chosen = _plan_at(earlier_plans, started, plan)
        borrowed = False
        if chosen and chosen.get("minutes") is not None and not cooling:
            # Asked together with the other rooms at this window: one time,
            # and the room whose limit kept it short closes it. A room with no
            # time of its own, such as one without readings, follows it too.
            planned, limited_by = chosen["minutes"], chosen.get("limited_by")
            limit_room = chosen.get("limit_room_id")
            borrowed = basis.minutes is None
        # Advised briefly: the planned time ends it, unless the request airs
        # this room longer for another one, or keeps the window open while a
        # room cools down.
        open_request = bool(chosen and chosen.get("minutes") is None and chosen.get("cooling"))
        brief = None
        if (
            basis.state == "air_briefly"
            and basis.minutes is not None
            and planned is not None
            and planned <= basis.minutes
            and not open_request
        ):
            brief = _brief_reason(basis, _first(first.get("temperature"), temperature), outdoor_temperature)
        session = {
            "started": started.isoformat(),
            "source": source,
            "planned_minutes": planned,
            "reason": basis.reason,
            "targets": dict(basis.targets),
            "limited_by": limited_by,
            "limit_room": limit_room,
            # Why an airing advised briefly was kept short.
            "brief": brief,
            # The time is the request's: this room had none of its own.
            "borrowed": borrowed,
            "start": {
                # A reading or two the sensor missed as the window opened: its
                # last one, held, is the start.
                "co2": first.get("co2")
                if first.get("co2") is not None or source != "window" or not co2_held
                else effective_co2,
                # That held reading may be minutes old: not one to learn from.
                "co2_held": first.get("co2") is None and source == "window" and co2_held,
                "any_co2": effective_co2 if first.get("co2") is None else first["co2"],
                "absolute_humidity": first.get("absolute_humidity"),
                "temperature": first.get("temperature"),
                # A temperature or humidity that was a held reading.
                "held": list(first.get("held") or []),
                # Which readings noticed it, and so tell when it ends.
                "signal": first.get("signal"),
                # The minutes between the two readings it was noticed to
                # have begun between.
                "apart": first.get("apart"),
            },
            "outdoor": {
                "absolute_humidity": outdoor_absolute,
                "temperature": outdoor_temperature,
            },
            "modelled_time_constant": exchange_minutes(plain, conditions),
            "time_constant": advice.time_constant,
            # The minutes of this airing it is known who was in the room, and
            # the minutes somebody was: their CO2 is what the learning takes
            # out of the drop, in a room of this size.
            "presence": {"known": 0.0, "occupied": 0.0},
            "volume": volume,
            "heating": heating,
            "max_drop": limits.max_temperature_drop,
            "cooling": cooling,
            "enough_sent": False,
            "guess_sent": False,
            "close_sent": False,
            # The room itself was done at an earlier step, on what its
            # sensors read. Kept apart from whether that was sent: a
            # room whose window stays open for another one is shown as
            # still airing, and is done all the same.
            "done": False,
        }
        state["session"] = session
        state["build_up"] = None
        events.append({"type": "airing_started", "source": source})

    current = {
        "co2": co2,
        "absolute_humidity": indoor_absolute,
        "temperature": temperature,
        # Readings that stand in for a missed one: fine to show and to judge
        # the airing by, but minutes old, so not what an airing teaches.
        "held": held_now,
    }
    if session is None:
        if window_open is True:
            start_session("window", now, current)
        elif window_open is None and detect and not _detection_paused(state, now):
            first = airing_started(samples, outdoor_temperature)
            if first is not None:
                started = now - timedelta(minutes=minute - first["minute"])
                before = _parse(state["last_aired"])
                # A fall that began before the last airing ended is the
                # fall of that airing, read once more: no new one.
                if before is None or started > before:
                    start_session("detected", started, first)
    else:
        started = _parse(session.get("started")) or now
        elapsed = max(0.0, (now - started).total_seconds() / 60)
        if people is not None and step > 0:
            tally = session.get("presence")
            tally = tally if isinstance(tally, dict) else {}
            session["presence"] = {
                "known": _positive(tally.get("known")) + step,
                "occupied": _positive(tally.get("occupied")) + step * people,
            }
        if session.get("source") == "detected" and window_open is True:
            # A sensor on the window turned up: it knows better from here on.
            session["source"] = "window"
        if session.get("source") == "window":
            # A window sensor that went quiet for half a day says nothing any
            # more. The half day counts from when it went quiet, so a short
            # gap after a long airing does not end it.
            if window_open is None:
                if not session.get("unknown_since"):
                    session["unknown_since"] = now.isoformat()
            else:
                session.pop("unknown_since", None)
        ended = _airing_ends(session, window_open, samples, now)
        if ended:
            ending, finished = current, now
            # How loosely the airing is timed: the minutes between the two
            # readings it began between, and those it ended between.
            apart = [(session.get("start") or {}).get("apart")]
            if session.get("source") == "detected" and window_open is not False:
                # Noticed late: the airing stopped where the readings bottomed out.
                last = airing_end(samples, started.timestamp() / 60, session.get("start") or {})
                if last is not None:
                    late = max(0.0, minute - last["minute"])
                    elapsed = max(0.0, elapsed - late)
                    finished = now - timedelta(minutes=late)
                    ending = {key: last.get(key) for key in current}
                    apart.append(last.get("apart"))
            session = None
            _finish(
                state,
                events,
                elapsed,
                ending,
                finished,
                today=today(finished),
                # Begun or ended somewhere between two readings that are
                # minutes apart, of a sensor that reports now and then: it
                # counts, and how long it took is too much of a guess to
                # learn from.
                learn=not any(
                    _is_number(minutes) and minutes > LEARN_APART_MINUTES for minutes in apart
                ),
            )

    session = state["session"]
    airing: dict[str, Any] | None = None
    shown_state = advice.state
    close_reason = None
    if session is not None:
        started = _parse(session.get("started")) or now
        elapsed = max(0.0, (now - started).total_seconds() / 60)
        first = session.get("start") or {}
        targets = session.get("targets") if isinstance(session.get("targets"), dict) else None
        if (
            co2 is not None
            and not session.get("cooling")
            and (targets or {}).get("co2") is None
            and (first.get("co2") is None or co2 >= limits.co2_good)
        ):
            # The CO2 sensor had nothing at the start and reports again, or the
            # CO2 rose during an airing for something else (people came in):
            # from now on its readings judge the airing too.
            targets = {**(targets or {}), "co2": fresh_co2_target(limits)}
            session["targets"] = targets
        if co2 is not None and (targets or {}).get("co2") is not None:
            # Measured during this airing: should the sensor go quiet later,
            # the planned time decides without calling the air fresh.
            session["co2_measured"] = True
        if outdoor_temperature is not None:
            # This airing has had an outdoor temperature: an airing to cool
            # down counts on it from here on.
            session["outdoor_seen"] = True
        _note_outdoor(session, outdoor_temperature, outdoor_absolute)
        # The earliest minute this airing was counted to be done by, for as
        # long as the same number of people is known to be in the room.
        counted = session.get("fresh_by")
        if (
            not isinstance(counted, dict)
            or counted.get("people") != people
            # No minute yet when the window never had any to give.
            or not (_is_number(counted.get("minute")) or counted.get("late") is True)
        ):
            counted = None
        earliest = (
            counted["minute"] if counted and _is_number(counted.get("minute")) else None
        )
        # The card had no minutes at the last step: the window is measured
        # from the last minutes, in case it was opened wider since.
        late = bool(counted) and counted.get("late") is True
        # The reading the window is measured from since minutes came back.
        since = _reading(counted.get("since")) if counted else None
        opened = started.timestamp() / 60
        progress = airing_progress(
            elapsed,
            session.get("planned_minutes"),
            Conditions(
                temperature=first.get("temperature"),
                co2=first.get("co2"),
                outdoor_temperature=(session.get("outdoor") or {}).get("temperature"),
            ),
            conditions,
            limits,
            session.get("time_constant"),
            targets=targets,
            limited_by=session.get("limited_by"),
            # Compared with the room once it has the room's temperature.
            outdoor_absolute=absolute_humidity_at(outdoor_absolute, outdoor_temperature, temperature)
            if outdoor_absolute is not None and outdoor_temperature is not None and temperature is not None
            else None,
            cooling=bool(session.get("cooling")),
            brief=session.get("brief"),
            co2_measured=bool(session.get("co2_measured")),
            # What it said at the last step: closing for the heat holds.
            closing=session.get("close_reason"),
            outdoor_seen=bool(session.get("outdoor_seen"))
            or (session.get("outdoor") or {}).get("temperature") is not None,
            # Who is in the room goes on breathing while it is aired.
            people=people,
            present=_people(session.get("presence")),
            volume=volume,
            fresh_by=earliest,
            fresh_late=late,
            # The CO2 readings of this airing that the room still has,
            # each report of the sensor once.
            readings=_co2_readings(samples, opened),
            # The step that first had the reading of now.
            read_minute=next(
                (minute for minute, _co2 in _co2_readings(samples, opened, False)[-1:]),
                None,
            ),
            # From when it has them without a break, where that is not
            # from the start of the airing.
            followed_from=_followed_from(samples, opened),
            # The minute the card counted to at the last step.
            fresh_shown=session.get("shown_by")
            if counted and _is_number(session.get("shown_by"))
            else None,
            since=since,
            settled=late and counted.get("settles") is True,
            # It was done before, on what the sensors read.
            ended=session.get("done") is True,
        )
        if progress["fresh_by"] is not None or progress["fresh_late"]:
            ends = [
                minute
                for minute in (
                    progress["fresh_by"],
                    # Minutes that came back are those of the window as it
                    # is now: the ends counted before were another one's.
                    None if late and not progress["fresh_late"] else earliest,
                )
                if minute is not None
            ]
            session["fresh_by"] = {
                "minute": round(min(ends), 2) if ends else None,
                "people": people,
            }
            if progress["fresh_late"]:
                # No minutes: none again until the last minutes show a
                # window that gets there.
                session["fresh_by"]["late"] = True
                if progress["settles"]:
                    session["fresh_by"]["settles"] = True
            elif progress["fresh_since"]:
                session["fresh_by"]["since"] = [
                    round(value, 2) for value in progress["fresh_since"]
                ]
        elif not counted:
            # Somebody came in or left: what was counted before is about
            # another room than this one is now.
            session.pop("fresh_by", None)
        # The minute the card counts to at this step. A reading with
        # nothing before it to be held against, as the first ones after
        # a restart that lost the others, leaves the card going on to it.
        if progress["fresh_shown"] is not None:
            session["shown_by"] = round(progress["fresh_shown"], 2)
        else:
            session.pop("shown_by", None)
        # Since when the card says, without a break, that too little fresh
        # air comes in through the window.
        if progress["open_wider"]:
            session.setdefault("wider_since", round(elapsed, 2))
        else:
            session.pop("wider_since", None)
        # It has for `WIDER_MESSAGE_MINUTES` on end: the phones may hear
        # it too. Unless the window closes within a few minutes for the
        # warmth, which the phones hear instead. That holds at every
        # step: a message that had to wait, as in the quiet hours, is
        # not sent in those last minutes either. A phone that has it
        # keeps it for as long as the card says it (`_withdraw_wider`
        # in `air_runtime.py`).
        tell_wider = (
            progress["open_wider"]
            and elapsed - session["wider_since"] >= WIDER_MESSAGE_MINUTES
            and (
                not progress["closes_first"]
                or (progress["remaining_minutes"] or 0) >= WIDER_MESSAGE_LEFT_MINUTES
            )
        )
        shown_state = progress["state"]
        close_reason = progress["close_reason"]
        session["close_reason"] = close_reason
        if shown_state in ("aired_enough", "close_window") and not session.get("reached"):
            # What the room measured when the advice first said to close: an
            # interval of known length to learn the air exchange from.
            session["reached"] = {
                "minutes": round(elapsed, 2),
                "co2": co2,
                "absolute_humidity": indoor_absolute,
                "temperature": temperature,
                "held": held_now,
                # How far the outdoor air moved up to here.
                "outdoor_span": {
                    key: list(value) for key, value in session["outdoor_span"].items()
                },
                # Who was in the room up to here.
                "presence": dict(session.get("presence") or {}),
            }
        # The clock ended it, so nothing says the air is fresh; also for a
        # room that only followed the time of the request.
        timed = progress["timed"] or (
            bool(session.get("borrowed"))
            and not progress["judged"]
            and shown_state == "aired_enough"
        )
        if shown_state == "aired_enough":
            # Done by the time alone (a reading, the outdoor humidity, or the
            # room or outdoor temperature of an airing to cool down is
            # missing) is a guess: the measured end may follow it once, not
            # the other way round.
            guess = bool(progress["unmeasured"] or timed or progress["cool_unknown"])
            if not guess:
                session["done"] = True
            sent = "guess_sent" if guess else "enough_sent"
            if not session.get("enough_sent") and not session.get(sent):
                session[sent] = True
                events.append({"type": "aired_enough", "measured": not guess})
        if shown_state == "close_window" and not session.get("close_sent"):
            session["close_sent"] = True
            events.append(
                {
                    "type": "close_window",
                    "close_reason": close_reason,
                    # The air was not fresh: with `long`, the heating
                    # season ended this airing, nobody forgot the window.
                    "unfinished": progress["unfinished"],
                }
            )
        airing = {
            "started": session.get("started"),
            "source": session.get("source"),
            "elapsed_minutes": round(elapsed, 1),
            "planned_minutes": session.get("planned_minutes"),
            # The room whose limit ends this airing, when another room's.
            "limit_room": session.get("limit_room"),
            # What kept the time short: the warmth, the longest airing.
            "limited_by": session.get("limited_by"),
            # Advised briefly, and why: the close message says it.
            "brief": session.get("brief"),
            # The time came from the request: this room had no need of its own.
            "borrowed": bool(session.get("borrowed")),
            "remaining_minutes": progress["remaining_minutes"],
            "extended": progress["extended"],
            # With who is in the room too little fresh air comes in: no
            # minutes.
            "unreachable": progress["unreachable"],
            # The minutes are those until the window closes for the warmth.
            "closes_first": progress["closes_first"],
            # Too little fresh air comes in, whatever the minutes are.
            "open_wider": progress["open_wider"],
            # The card has said so for `WIDER_MESSAGE_MINUTES` on end: the
            # phones may hear it too, once for this airing.
            "tell_wider": tell_wider,
            # No minutes, and the airing ends once nearly all of the air
            # is replaced: the share replaced tells how far along it is.
            "settles": progress["settles"],
            # Past its time and not done, also once the window is to close.
            "unfinished": progress["unfinished"],
            "replaced": progress["replaced"],
            "replaced_from": progress["replaced_from"],
            "cooled": progress["cooled"],
            "unmeasured": progress["unmeasured"],
            "timed": timed,
            "open_ended": progress["open_ended"],
            # Cooling, and the temperature is not reported any more, or the
            # outdoor temperature this airing counted on.
            "cool_unknown": progress["cool_unknown"],
            # Cooling, and the outdoor temperature is not reported.
            "outdoor_unknown": progress["outdoor_unknown"],
            # Readings whose sensors changed during this airing: they are
            # not compared with its start.
            "sensors_changed": sorted(session.get("mixed") or []),
            # Aired to cool the room: "cool enough" is about this, not about
            # which need was highest when it started.
            "cooling": bool(session.get("cooling")),
            # The temperature at which such an airing is done.
            "cool_to": limits.cooling_from if session.get("cooling") else None,
        }

    snoozed_until = _parse(state["snoozed_until"])
    snoozed = snoozed_until is not None and snoozed_until > now
    if not snoozed:
        state["snoozed_until"] = None
        state["paused_with"] = []
    recommended = advice.recommended and session is None
    warm_up_minutes = None
    # True while the wait is for the rooms this room is aired through.
    warm_up_via = False
    if session is None:
        # An airing that ended just now may have started the wait.
        warm_up, _ = _warm_up(state, now, temperature)
        if wait_until is not None and wait_until > now and (warm_up is None or wait_until > warm_up):
            # The rooms this room is aired through warm up first.
            warm_up = wait_until
            warm_up_via = True
    if recommended and warm_up is not None:
        # "Air again a little later": the room warms up first.
        shown_state = "warming_up"
        recommended = False
        warm_up_minutes = max(1, math.ceil((warm_up - now).total_seconds() / 60 - 1e-6))
    if recommended:
        if state["recommended_since"] is None:
            state["recommended_since"] = now.isoformat()
            state["asked_reasons"] = []
        # A reason that asks during the request keeps asking with it.
        state["asked_reasons"] = sorted({*(state["asked_reasons"] or []), *advice.asking})
        if not snoozed and not state["recommended_sent"]:
            # Not during a pause: the event comes when the pause ends and
            # the room still asks.
            state["recommended_sent"] = True
            events.append({"type": "airing_recommended"})
    else:
        state["recommended_since"] = None
        state["recommended_sent"] = False
        state["asked_reasons"] = None

    _learn_build_up(state, now, step, co2, indoor_absolute, occupied, session)

    next_airing = None
    if session is None:
        if recommended:
            # The moment it was first asked for: steady while it lasts.
            next_airing = _parse(state["recommended_since"]) or now
        elif warm_up_minutes is not None and warm_up is not None:
            next_airing = warm_up
        else:
            # Without a measured CO2 the forecast follows the mass balance
            # of one person in the closed room, as the estimate does. A
            # reading that is only held still counts as measured.
            closed_room = (
                (volume, CLOSED_AIR_CHANGES_PER_HOUR)
                if co2 is None and not co2_held and effective_co2 is not None and occupied
                else None
            )
            minutes = minutes_until_needed(
                conditions,
                limits,
                co2_rise_per_hour=state["model"]["co2_rise_per_hour"],
                co2_closed_room=closed_room,
                humidity_rise_per_hour=state["model"]["humidity_rise_per_hour"],
                occupied=bool(occupied),
            )
            if minutes is not None:
                # Whole minutes, so the estimate does not change every update.
                next_airing = (now + timedelta(minutes=minutes)).replace(
                    second=0, microsecond=0
                )

    # A temperature alone says nothing about the air itself, and an estimate
    # that stands still because nobody knows whether the room is in use says
    # nothing about the air now: with nothing else judged, the room has
    # advice only while it asks for something or while it is being aired.
    # With its humidity judged it has advice, but `co2_standing` goes with
    # it: the card and the Air advice sensor then say that the humidity is
    # fine, never that the air is.
    judged = set(advice.scores) - ({"co2"} if co2_standing else set())
    available = bool(advice.scores) and not (
        judged <= {"cooling"} and advice.state in ("ok", "unknown") and airing is None
    )
    result = advice.as_dict()
    result.update(
        {
            "state": shown_state,
            "recommended": recommended and not snoozed,
            "available": available,
            "temperature": temperature,
            "humidity": humidity,
            "co2": None if effective_co2 is None else round(effective_co2),
            "co2_estimated": conditions.co2_estimated,
            # The last reading, standing in for a few missed ones.
            "co2_held": co2_held,
            # An estimate that stands still: whether the room is in use is
            # not known. Without its number while nothing else of the room
            # reports either.
            "co2_standing": co2_standing,
            # A CO2 sensor of the room that reported before is quiet, while
            # the estimate stands or moves, and whether the number is still
            # that sensor's last reading.
            "co2_sensor_silent": co2_sensor_silent,
            "co2_last_reading": co2_last_reading,
            # The temperature a room that asks to cool down goes to, for the
            # message that asks to open the window. Also when the reason it
            # names is another one, the CO2 of a room that is warm as well:
            # cooling among what asks is what leaves the airing without a time.
            "cool_to": limits.cooling_from if "cooling" in advice.asking else None,
            "occupied": occupied,
            "window_open": window_open,
            "heating": heating,
            "outdoor_temperature": outdoor_temperature,
            "outdoor_humidity": outdoor_humidity,
            "airing": airing,
            "airing_reason": None if session is None else session.get("reason"),
            "close_reason": close_reason,
            "last_aired": state["last_aired"],
            "next_airing": None if next_airing is None else next_airing.isoformat(),
            "airings_today": state["airings_today"],
            "minutes_today": round(state["minutes_today"]),
            "presence_minutes": round(state["presence_minutes"]),
            "snoozed_until": state["snoozed_until"],
            "recommended_since": state["recommended_since"],
            "warm_up_minutes": warm_up_minutes,
            "warm_up_via": warm_up_via and warm_up_minutes is not None,
            "learned": is_learned(state["model"]),
            "model": dict(state["model"]),
            "volume_m3": round(volume, 1),
            "opening_area_m2": round(opening.area_m2, 2),
        }
    )
    return state, result, events


def _brief_reason(advice: Any, temperature: float | None, outdoor: float | None) -> str:
    """Why an airing was advised briefly, as the message says it."""
    if advice.limited_by == "dry_air":
        return "dry"
    if (
        "cooling" in advice.blocked
        and temperature is not None
        and outdoor is not None
        and outdoor > temperature
    ):
        return "hot"
    return "humid"


def _aired_co2(
    start: float, people: float | None, volume: float, minutes: float, time_constant: float
) -> float:
    """Return what `minutes` of an open window leave of `start` ppm.

    The window replaces the room air at the rate of this airing. Whoever is
    known to be in the room goes on breathing meanwhile: the same balance as
    in the closed room, with the window as the way out. So a slow airing of
    a room in use ends higher than the same airing of an empty one. When
    nobody knows who is in, only the window counts.
    """
    if not people or volume <= 0:
        return OUTDOOR_CO2_PPM + (start - OUTDOOR_CO2_PPM) * math.exp(-minutes / time_constant)
    return co2_after_presence(start, people, volume, minutes, 60 / time_constant)


def _airing_ends(
    session: dict[str, Any],
    window_open: bool | None,
    samples: list[dict[str, Any]],
    now: datetime,
) -> bool:
    """Whether the airing in progress is over at this step.

    `samples` holds the readings of this step already. Nothing is changed
    here, so the room step can ask before it follows the airing.
    """
    if window_open is False:
        return True
    if window_open is True:
        return False
    if session.get("source") == "window":
        # A window sensor that went quiet for half a day says nothing any
        # more. The half day counts from when it went quiet, so a short gap
        # after a long airing does not end it.
        quiet = _parse(session.get("unknown_since")) or now
        return (now - quiet).total_seconds() / 60 > MAX_UNKNOWN_MINUTES
    started = _parse(session.get("started")) or now
    elapsed = max(0.0, (now - started).total_seconds() / 60)
    return airing_stopped(samples, session.get("start") or {}, elapsed)


def _finish(
    state: dict[str, Any],
    events: list[dict[str, Any]],
    elapsed: float,
    current: dict[str, Any],
    now: datetime,
    *,
    learn: bool = True,
    today: bool = True,
) -> None:
    """Close the airing in progress and say so with an `airing_finished` event.

    It counts as an airing from two minutes on, or sooner when the advice
    itself asked for less than that. Learning needs two minutes or more, which
    `learn_from_airing` checks for itself. `learn` False is for an airing
    whose end is not known: it counts, but nothing is learned from it. `today`
    False is for an airing that ended before this day began: it is not added
    to the counters of today.
    """
    session = state["session"] or {}
    state["session"] = None
    planned = session.get("planned_minutes")
    counted = elapsed >= MIN_AIRING_MINUTES or (
        _is_number(planned) and planned > 0 and elapsed >= max(0.5, planned - 0.25)
    )
    if not counted:
        events.append(
            {
                "type": "airing_finished",
                "aired_minutes": round(elapsed),
                "source": session.get("source"),
                "counted": False,
                "learned": False,
            }
        )
        return
    learn_minutes, learn_end = elapsed, current
    outdoor_span = session.get("outdoor_span")
    present = session.get("presence")
    reached = session.get("reached")
    if (
        isinstance(reached, dict)
        and _is_number(reached.get("minutes"))
        and MIN_AIRING_MINUTES <= reached["minutes"] < elapsed
    ):
        # Long after the target the readings sit close to the outdoor value,
        # where a small sensor error becomes a large error in the measured
        # exchange. The moment the target was reached measures it better.
        learn_minutes = reached["minutes"]
        learn_end = {
            key: reached.get(key) for key in ("co2", "absolute_humidity", "temperature", "held")
        }
        outdoor_span = reached.get("outdoor_span")
        present = reached.get("presence")
    seen = False
    start = session.get("start") or {}
    if start.get("co2_held"):
        # The CO2 at the start was a held reading: learn from the rest.
        start = {**start, "co2": None}
    mixed = set(session.get("mixed") or [])
    # A temperature or humidity that stood in for a missed reading at either
    # end may be minutes old, like the held CO2 at the start: the change since
    # then is not what this airing did.
    mixed |= set(start.get("held") or []) | set(learn_end.get("held") or [])
    if mixed:
        # Other sensors at the end than at the start, or a reading that was
        # not measured there: those readings are not compared, the rest is
        # learned from.
        drop = {"co2"} & mixed
        if "temperature" in mixed:
            drop |= {"temperature", "absolute_humidity"}
        if "humidity" in mixed:
            drop.add("absolute_humidity")
        start = {**start, **{key: None for key in drop}}
        learn_end = {**learn_end, **{key: None for key in drop}}
    outdoor = session.get("outdoor") or {}
    drifted = _outdoor_drift(outdoor_span)
    if drifted:
        # The outdoor air did not stay as it was when the window opened: what
        # is compared with it is not learned from. The CO2 still is.
        outdoor = {**outdoor, **{key: None for key in drifted}}
    if learn:
        state["model"], seen = learn_from_airing(
            state["model"],
            minutes=learn_minutes,
            modelled_time_constant=session.get("modelled_time_constant"),
            start=start,
            end=learn_end,
            outdoor=outdoor,
            people=_people(present),
            volume=session.get("volume") if _is_number(session.get("volume")) else None,
        )
    replaced = (
        fraction_replaced(elapsed, session["time_constant"])
        if session.get("time_constant")
        else 1.0
    )
    state["presence_minutes"] *= 1 - replaced
    state["last_aired"] = now.isoformat()
    if today:
        state["airings_today"] += 1
        state["minutes_today"] += elapsed
    state["build_up"] = None
    state["rebound_until"] = (now + timedelta(minutes=REBOUND_MINUTES)).isoformat()
    start_temperature = (session.get("start") or {}).get("temperature")
    # Closed to keep the warmth in: cooled down, kept short, or open long.
    kept_warm = session.get("heating") and (
        session.get("limited_by") == "temperature"
        or session.get("close_reason") in ("cooled", "limit", "long")
        # Closed for a room aired through the same window.
        or session.get("group_close_reason") in ("cooled", "limit", "long")
    )
    if kept_warm and not _is_number(start_temperature):
        # Nothing tells when it is warm again: it waits the usual time.
        until = (now + timedelta(minutes=WARM_UP_MINUTES)).isoformat()
        state["warm_up"] = {"until": until, "forget": until, "temperature": None}
    elif kept_warm:
        # The airing stopped to keep the warmth in: let the room warm up
        # before it asks again, and remember where it started. An earlier
        # airing the room has not warmed up from yet keeps its higher start.
        baseline = start_temperature
        previous = state.get("warm_up")
        if isinstance(previous, dict) and _is_number(previous.get("temperature")):
            forget = _parse(previous.get("forget"))
            if forget is not None and forget > now:
                baseline = max(baseline, previous["temperature"])
        state["warm_up"] = {
            "until": (now + timedelta(minutes=WARM_UP_MINUTES)).isoformat(),
            "after": (now + timedelta(minutes=WARM_UP_SHORTEST_MINUTES)).isoformat(),
            "forget": (now + timedelta(minutes=WARM_UP_MEMORY_MINUTES)).isoformat(),
            "temperature": baseline,
        }
    events.append(
        {
            "type": "airing_finished",
            "aired_minutes": round(elapsed),
            "source": session.get("source"),
            "counted": True,
            "learned": seen,
        }
    )


def _people(tally: Any) -> float | None:
    """Return how many were in the room on average, over the minutes that is known of.

    None when nothing is known: the room has no presence sensor, or it said
    nothing during the airing.
    """
    if not isinstance(tally, dict):
        return None
    known, occupied = tally.get("known"), tally.get("occupied")
    if not _is_number(known) or not _is_number(occupied) or known <= 0:
        return None
    return min(1.0, max(0.0, occupied / known))


def warming_until(state: dict[str, Any] | None, now: datetime) -> datetime | None:
    """Return until when a room warms up after airing before it airs again."""
    record = state.get("warm_up") if isinstance(state, dict) else None
    if not isinstance(record, dict):
        return None
    until = _parse(record.get("until"))
    return until if until is not None and until > now else None


def _warm_up(
    state: dict[str, Any], now: datetime, temperature: float | None
) -> tuple[datetime | None, float]:
    """Return until when the room warms up first, and how far it is still cooled.

    The first is None once the wait is over or the room is warm again. The
    second counts against the next airing until the room is warm again.
    """
    record = state.get("warm_up")
    if not isinstance(record, dict):
        return None, 0.0
    until = _parse(record.get("until"))
    forget = _parse(record.get("forget"))
    start = record.get("temperature")
    cooled = (
        max(0.0, start - temperature)
        if _is_number(start) and temperature is not None
        else 0.0
    )
    # Without a temperature at the start it waits until `until` is over.
    warm = _is_number(start) and temperature is not None and cooled <= WARM_UP_MARGIN
    shortest = _parse(record.get("after"))
    if warm and shortest is not None and shortest > now and (forget is None or forget > now):
        # Warm already, but closed for a little while first; a room aired
        # through it waits as long.
        record["until"] = shortest.isoformat()
        return shortest, cooled
    if warm or forget is None or forget <= now:
        state["warm_up"] = None
        return None, 0.0
    waiting = until if until is not None and until > now else None
    return waiting, cooled


def _day_humidity(
    state: dict[str, Any], now: datetime, absolute: float | None
) -> tuple[float | None, float | None]:
    """Return the indoor absolute humidity averaged over about a day.

    The second value is the hours of readings behind it. In the first day the
    average covers only the hours there are, each counting the same. A gap
    without readings, such as a restart or a sensor that went quiet, counts
    for no more than a short while: the reading after it does not stand for
    the whole gap, and the hours only grow with time that was measured. Readings
    from before the past day no longer count: after a long gap only the part
    of the record that still lies within the past day stays, and after a gap
    of a day the average starts again.
    """
    record = state.get("day_humidity")
    record = record if isinstance(record, dict) else {}
    value = record.get("value")
    previous = _parse(record.get("at"))
    observed = record.get("observed")
    if not _is_number(observed):
        # An older record: the time since it began, or a full day when it
        # is from before that was kept.
        since = _parse(record.get("since"))
        observed = (
            max(0.0, (previous - since).total_seconds() / 60)
            if previous is not None and since is not None
            else DAY_HUMIDITY_MINUTES
        )
    observed = float(observed)
    # The whole record lies before the past day.
    expired = False
    if previous is not None:
        gap = max(0.0, (now - previous).total_seconds() / 60)
        expired = gap >= DAY_HUMIDITY_MINUTES
        observed = max(0.0, min(observed, DAY_HUMIDITY_MINUTES - gap))
    if absolute is None:
        return (value, observed / 60) if _is_number(value) and not expired else (None, None)
    if not _is_number(value) or previous is None or expired:
        value, observed = absolute, 0.0
    else:
        step = min(max(0.0, (now - previous).total_seconds() / 60), DAY_HUMIDITY_GAP_MINUTES)
        if observed + step < DAY_HUMIDITY_MINUTES:
            # Until there is a day of readings: the plain mean of what there is.
            weight = step / (observed + step) if observed + step > 0 else 1.0
        else:
            weight = 1 - math.exp(-step / DAY_HUMIDITY_MINUTES)
        value += (absolute - value) * weight
        observed = min(DAY_HUMIDITY_MINUTES, observed + step)
    state["day_humidity"] = {"value": value, "at": now.isoformat(), "observed": round(observed, 2)}
    return value, observed / 60


def _note_outdoor(
    session: dict[str, Any], temperature: float | None, absolute: float | None
) -> None:
    """Keep the lowest and highest outdoor readings of an airing so far."""
    span = session.get("outdoor_span")
    if not isinstance(span, dict):
        span = session["outdoor_span"] = {}
    for key, value in (("temperature", temperature), ("absolute_humidity", absolute)):
        if value is None:
            continue
        low, high = span.get(key) or (value, value)
        span[key] = [min(low, value), max(high, value)]


def _outdoor_drift(span: Any) -> set[str]:
    """The outdoor readings that moved too far during an airing to learn from."""

    def moved(key: str) -> float:
        values = span.get(key) if isinstance(span, dict) else None
        if not isinstance(values, (list, tuple)) or len(values) != 2:
            return 0.0
        low, high = values
        return high - low if _is_number(low) and _is_number(high) else 0.0

    drifted: set[str] = set()
    if moved("temperature") > OUTDOOR_TEMPERATURE_DRIFT:
        # The moisture of the outdoor air is compared at its temperature.
        drifted |= {"temperature", "absolute_humidity"}
    if moved("absolute_humidity") > OUTDOOR_HUMIDITY_DRIFT_G_M3:
        drifted.add("absolute_humidity")
    return drifted


def _hold_reading(
    state: dict[str, Any], key: str, value: float | None, now: datetime
) -> float | None:
    """Return a reading, or for a few minutes the last one while it is missing."""
    held = state["held"]
    if value is not None:
        held[key] = {"value": value, "at": now.isoformat()}
        return value
    seen = held.get(key)
    if isinstance(seen, dict) and _is_number(seen.get("value")):
        at = _parse(seen.get("at"))
        if at is not None and 0 <= (now - at).total_seconds() <= CO2_HOLD_MINUTES * 60:
            return float(seen["value"])
    return None


def _hold_presence(
    state: dict[str, Any], occupied: bool | None, now: datetime
) -> bool | None:
    """Return whether the room is in use, or for a few minutes what was last known."""
    held = state["held"]
    if isinstance(occupied, bool):
        held["presence"] = {"value": occupied, "at": now.isoformat()}
        return occupied
    seen = held.get("presence")
    if isinstance(seen, dict) and isinstance(seen.get("value"), bool):
        at = _parse(seen.get("at"))
        if at is not None and 0 <= (now - at).total_seconds() <= CO2_HOLD_MINUTES * 60:
            return seen["value"]
    return None


def _sources_changed(
    state: dict[str, Any], sources: dict[str, list[str]] | None
) -> set[str]:
    """Return the readings that come from other sensors than at the last step.

    A reading without sensors (missed) changes nothing: the same sensors
    coming back are no change.
    """
    if not sources:
        return set()
    known = state["sources"]
    changed: set[str] = set()
    for metric, ids in sources.items():
        current = sorted({str(item) for item in ids or []})
        if not current:
            continue
        if known.get(metric) and known[metric] != current:
            changed.add(metric)
        known[metric] = current
    return changed


def _detection_paused(state: dict[str, Any], now: datetime) -> bool:
    """Tell whether recognising an airing from the readings is paused."""
    until = _parse(state.get("detect_after"))
    if until is not None and until > now:
        return True
    state["detect_after"] = None
    return False


def _learn_build_up(
    state: dict[str, Any],
    now: datetime,
    step: float,
    co2: float | None,
    indoor_absolute: float | None,
    occupied: bool | None,
    session: dict[str, Any] | None,
) -> None:
    rebound_until = _parse(state["rebound_until"])
    if session is not None or (rebound_until is not None and rebound_until > now):
        state["build_up"] = None
        return
    state["rebound_until"] = None
    anchor = state["build_up"]
    started = _parse(anchor.get("at")) if anchor else None
    fresh = {
        "at": now.isoformat(),
        "co2": co2,
        "absolute_humidity": indoor_absolute,
        "occupied_minutes": 0.0,
    }
    if anchor is None or started is None:
        state["build_up"] = fresh
        return
    if occupied:
        anchor["occupied_minutes"] = _positive(anchor.get("occupied_minutes")) + step
    hours = (now - started).total_seconds() / 3600
    if hours > MAX_BUILD_UP_HOURS:
        # A gap, such as a restart: nothing reliable to compare with.
        state["build_up"] = fresh
    elif hours >= BUILD_UP_HOURS:
        state["model"] = learn_build_up(
            state["model"],
            hours=hours,
            occupied_share=min(1.0, _positive(anchor.get("occupied_minutes")) / (hours * 60)),
            co2_start=anchor.get("co2"),
            co2_end=co2,
            humidity_start=anchor.get("absolute_humidity"),
            humidity_end=indoor_absolute,
        )
        state["build_up"] = fresh


def _roll_day(state: dict[str, Any], local_date: str) -> None:
    if state["today"] != local_date:
        state["today"] = local_date
        state["airings_today"] = 0
        state["minutes_today"] = 0.0


def _first(value: Any, fallback: Any) -> Any:
    return fallback if value is None else value


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _reading(value: Any) -> tuple[float, float] | None:
    """Return a kept reading as the minute of the airing and its CO2."""
    if (
        isinstance(value, (list, tuple))
        and len(value) == 2
        and all(_is_number(item) for item in value)
    ):
        return float(value[0]), float(value[1])
    return None


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _positive(value: Any) -> float:
    return max(0.0, float(value)) if _is_number(value) else 0.0
