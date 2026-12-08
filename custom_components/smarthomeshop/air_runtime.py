"""The room air advice inside Home Assistant.

Once a minute, and whenever a window opens or closes, every room is brought
up to date: what it measures comes from the combined room values, the weather
from a weather entity or outdoor sensors, the windows from the contacts in the
room's area. The outcome feeds the room entities, the panel and Live Home,
fires an event for automations and, when switched on, sends a notification to
the people who are at home.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from datetime import datetime, timedelta
import math
from typing import Any
from urllib.parse import quote
import zlib

import voluptuous as vol

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState, Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify
from homeassistant.util.unit_conversion import SpeedConverter, TemperatureConverter

from .air_advice import COOLER_HOLD_DEGREES
from .air_geometry import airing_capacity, airing_routes, room_volume
from .air_learning import default_model
from .air_messages import action_titles, build_message, still_open_message, test_message
from .air_room import end_airing, mark_aired, normalise_room_state, step_room, warming_until
from .air_settings import advice_limits, default_room_air_settings, in_quiet_hours
from .const import DOMAIN, LOGGER, SIGNAL_AIR_CHANGED, SIGNAL_ROOMS_CHANGED
from .room_runtime import ROOM_RUNTIME_COORDINATOR


class WindowStillOpen(HomeAssistantError):
    """A window contact reports the window open right now."""


class AiringGoesOn(HomeAssistantError):
    """A window contact reported this airing: there was one, it is not dropped."""

AIR_ADVICE_COORDINATOR = "air_advice"
EVENT_AIR_ADVICE = f"{DOMAIN}_air_advice"

SERVICE_MARK_AIRED = "mark_room_aired"
SERVICE_PAUSE = "pause_air_advice"
SERVICE_RESET_LEARNING = "reset_air_learning"

# The buttons on a notification come back as an action that names the room.
ACTION_DONE = "SHS_AIR_DONE_"
ACTION_SNOOZE = "SHS_AIR_SNOOZE_"
# Between the room and the request in the action of a button: the buttons of
# a message act for the rooms that message asked for.
ACTION_REQUEST = "~"
# At the end of the action of a button: when its message was sent, in seconds
# since 1970, so each message tells itself apart from a later one.
ACTION_SENT = "~t"
# The requests of a room whose buttons still act: a phone that missed a newer
# message may show an older one for a while.
REQUESTS_KEPT = 8

UPDATE_INTERVAL = timedelta(seconds=60)
# Walls follow the weather of about the last day.
OUTDOOR_MEAN_MINUTES = 24 * 60
# How long the day average holds without outdoor readings.
OUTDOOR_MEAN_MAX_GAP_MINUTES = 12 * 60
# An outdoor reading that misses an update or two: its last value stands this
# long, as the readings of a room do.
OUTDOOR_HOLD_MINUTES = 10
# Where the runtime keeps what belongs to the home instead of one room.
HOME_KEY = "_home"
# A phone that does not answer within this long counts as not reached.
NOTIFY_TIMEOUT_SECONDS = 15
# A phone that does not take a message is tried this often in all, on the
# next updates while the message still applies.
NOTIFY_TRIES = 3
# During quiet hours a message to close an open window still goes out when
# the window was opened this recently: somebody was just at it.
QUIET_HOURS_WINDOW_MINUTES = 60
# When rooms share a window and one says close, this reason wins.
_CLOSE_PRIORITY = ("heat", "cooled", "limit", "brief", "long", "not_cooler", "humid")
# Reasons that are about the window and so close it for every room at it.
# "humid" and "not_cooler" are about one room: its target is out of reach,
# as the outdoor air is as humid or as warm as the room, not the window.
# The heat of a room behind the window is about that room alone as well,
# while the room at the window still loses warmth through it.
_WINDOW_LIMITS = ("heat", "cooled", "limit", "brief", "long")
# What an airing says once its window is to close, as `airing_progress`
# says of a room that closes by itself: none of its minutes are left, and
# nothing that is only said of an airing that goes on.
_CLOSED = {
    "remaining_minutes": 0,
    "extended": False,
    "closes_first": False,
    "unreachable": False,
    "open_wider": False,
    "settles": False,
}
# The advice takes these back once it is clearly cooler outside again: their
# message then comes off the phones, and may be sent again.
_TAKEN_BACK = ("heat", "not_cooler")
# Where the room runtime lists the sensors that tell who is in a room.
_PRESENCE_SOURCES = ("positive_sources", "negative_sources", "unknown_sources")
# Thermostat modes in which it can heat.
_HEATING_MODES = ("heat", "auto", "heat_cool")
# A thermostat that stopped heating a moment ago still means heating season.
HEATING_HOLD_MINUTES = 120
# The message that belongs to each state of an airing.
_AIRING_KIND = {"aired_enough": "enough", "close_window": "close"}
# After the start of an airing in `notified`: its message only guessed that
# the room is done ("Check the window" when the temperature of a room aired to
# cool down is unknown, "Airing time is over" when a reading is missing). The
# measured "Cool enough" or "Aired enough" of the same airing may follow it.
_UNSURE = "~unsure"
# That guess was taken off the phones because the readings came back and the
# room needs more air: a new one may be sent.
_WITHDRAWN = "~withdrawn"

_INVALID = {"", "unknown", "unavailable", "none", "null", "nan"}
_ROOM_PREFIX = "room:"


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _state_number(hass: HomeAssistant, entity_id: str | None) -> tuple[float | None, Any]:
    """Return the numeric state of an entity and the state object itself."""
    if not entity_id:
        return None, None
    state = hass.states.get(entity_id)
    if state is None or str(state.state).lower() in _INVALID:
        return None, state
    return _number(state.state), state


def _celsius(value: float | None, unit: Any) -> float | None:
    if value is None:
        return None
    if isinstance(unit, str) and unit.strip() in ("°F", "K"):
        return TemperatureConverter.convert(value, unit.strip(), "°C")
    return value


# What the outdoor air can be. A reading outside this (a sensor starting up or
# failing, a weather service with a fault) is no reading: the weather entity
# fills in for an own sensor, and otherwise the value is unknown. A humidity
# just over 100% counts as 100%.
OUTDOOR_RANGES: dict[str, tuple[float, float]] = {
    "temperature": (-60.0, 60.0),
    "humidity": (1.0, 100.0),
    "wind_speed": (0.0, 75.0),
}


def plausible_outdoor(metric: str, value: float | None) -> float | None:
    """Return the outdoor reading, or None when the outdoor air cannot have it."""
    if value is None:
        return None
    low, high = OUTDOOR_RANGES[metric]
    if metric == "humidity" and high < value <= high + 5.0:
        return high
    return value if low <= value <= high else None


def _metres_per_second(value: float | None, unit: Any) -> float | None:
    if value is None:
        return None
    unit = unit.strip() if isinstance(unit, str) else "km/h"
    if unit == "m/s":
        return value
    try:
        return SpeedConverter.convert(value, unit, "m/s")
    except Exception:  # noqa: BLE001 - an unknown unit only costs the wind value
        return None


def find_weather_entity(hass: HomeAssistant) -> str | None:
    """Return the weather entity to use when none was chosen."""
    fallback = None
    for state in hass.states.async_all("weather"):
        if str(state.state).lower() in _INVALID:
            continue
        # Checked as they would be used: one with a fault is passed over.
        attributes = state.attributes
        temperature = plausible_outdoor(
            "temperature",
            _celsius(_number(attributes.get("temperature")), attributes.get("temperature_unit")),
        )
        if temperature is None:
            continue
        if plausible_outdoor("humidity", _number(attributes.get("humidity"))) is not None:
            return state.entity_id
        fallback = fallback or state.entity_id
    return fallback


def read_outdoor(hass: HomeAssistant, outdoor: dict[str, Any]) -> dict[str, Any]:
    """Return the outdoor temperature, humidity and wind that are known.

    Own outdoor sensors win over the weather entity, which fills in whatever
    they do not measure, or measure as something the outdoor air cannot be.
    """
    result: dict[str, Any] = {
        "temperature": None,
        "humidity": None,
        "wind_speed": None,
        "weather_entity": None,
    }
    # A chosen weather entity Home Assistant no longer has: the one found
    # automatically fills in, so the outdoor air is not lost.
    chosen = outdoor.get("weather_entity")
    weather_id = chosen if chosen and not entity_gone(hass, chosen) else find_weather_entity(hass)
    weather = hass.states.get(weather_id) if weather_id else None
    if weather is not None and str(weather.state).lower() not in _INVALID:
        attributes = weather.attributes
        result["weather_entity"] = weather_id
        result["temperature"] = plausible_outdoor("temperature", _celsius(
            _number(attributes.get("temperature")), attributes.get("temperature_unit")
        ))
        result["humidity"] = plausible_outdoor("humidity", _number(attributes.get("humidity")))
        result["wind_speed"] = plausible_outdoor("wind_speed", _metres_per_second(
            _number(attributes.get("wind_speed")), attributes.get("wind_speed_unit")
        ))

    temperature, state = _state_number(hass, outdoor.get("temperature_entity"))
    if temperature is not None:
        temperature = plausible_outdoor("temperature", _celsius(
            temperature, state.attributes.get("unit_of_measurement")
        ))
    if temperature is not None:
        result["temperature"] = temperature
    humidity, _state = _state_number(hass, outdoor.get("humidity_entity"))
    humidity = plausible_outdoor("humidity", humidity)
    if humidity is not None:
        result["humidity"] = humidity
    return result


def is_heating(
    hass: HomeAssistant,
    heating: dict[str, Any],
    outdoor_mean: float | None,
    outdoor_temperature: float | None,
) -> bool:
    """Tell whether the home is being heated these days."""
    mode = heating.get("mode")
    if mode == "on":
        return True
    if mode == "off":
        return False
    reference = outdoor_mean if outdoor_mean is not None else outdoor_temperature
    cold = reference is not None and reference < heating.get("below", 15.0)
    if mode == "entity" and heating.get("entity"):
        state = hass.states.get(heating["entity"])
        if state is not None and str(state.state).lower() not in _INVALID:
            value = str(state.state).lower()
            if state.entity_id.startswith("climate."):
                if value not in ("heat", "auto", "heat_cool"):
                    return False
                # Heating right now counts in every mode that can heat.
                action = str(state.attributes.get("hvac_action") or "").lower()
                if action in ("heating", "preheating"):
                    return True
                # Thermostats often stay in heat or auto mode all summer: when
                # they are not heating, the weather says whether it is the season.
                return cold or reference is None
            return value in ("on", "heat", "heating", "true", "home")
    return cold


def area_window_entities(hass: HomeAssistant, area_id: str | None) -> list[str]:
    """Return the window contacts in a Home Assistant area."""
    if not area_id:
        return []
    entities = er.async_get(hass)
    devices = dr.async_get(hass)
    found: list[str] = []
    candidates = list(er.async_entries_for_area(entities, area_id))
    for device in dr.async_entries_for_area(devices, area_id):
        for entry in er.async_entries_for_device(entities, device.id):
            # An entity moved to another area no longer belongs to this one.
            if entry.area_id in (None, area_id):
                candidates.append(entry)
    for entry in candidates:
        if entry.domain != "binary_sensor" or entry.disabled_by is not None:
            continue
        if (entry.device_class or entry.original_device_class) != "window":
            continue
        if entry.entity_id not in found:
            found.append(entry.entity_id)
    return sorted(found)


def room_contacts(
    hass: HomeAssistant, choice: dict[str, Any], area_id: str | None
) -> list[str]:
    """Return the window contacts a room follows, as its settings say."""
    mode = choice.get("contact_mode", "auto")
    if mode == "none":
        return []
    if mode == "chosen":
        return list(choice.get("window_entities") or [])
    return area_window_entities(hass, area_id)


def window_state(hass: HomeAssistant, entity_ids: list[str]) -> bool | None:
    """Tell whether a window is open.

    One open contact is enough to say open. Closed needs every contact to
    report closed: a contact that went quiet may hide an open window, so the
    answer is then None and the measurements decide.
    """
    if not entity_ids:
        return None
    unknown = False
    for entity_id in entity_ids:
        state = hass.states.get(entity_id)
        value = str(state.state).lower() if state is not None else ""
        if value == "on":
            return True
        if value != "off":
            unknown = True
    return None if unknown else False


def entity_gone(hass: HomeAssistant, entity_id: str) -> bool:
    """Return whether Home Assistant no longer has an entity.

    No state, and no entry in the entity registry or one that is disabled:
    removed or switched off, not just offline. Not judged while Home
    Assistant starts, when an entity may not have its state yet.
    """
    if hass.states.get(entity_id) is not None or hass.state is not CoreState.running:
        return False
    entry = er.async_get(hass).async_get(entity_id)
    return entry is None or entry.disabled_by is not None


def missing_contacts(hass: HomeAssistant, entity_ids: list[str]) -> list[str]:
    """Return the followed contacts that Home Assistant no longer has.

    Such a contact keeps the window from counting as closed, so the card
    names it.
    """
    return [entity_id for entity_id in entity_ids if entity_gone(hass, entity_id)]


def contact_names(hass: HomeAssistant, entity_ids: list[str]) -> dict[str, str]:
    """Return the names Home Assistant still knows for contacts without a state.

    A disabled contact keeps its registry entry and so its name, as Home
    Assistant would show it; a removed one has none and is shown by its ID.
    """
    if not entity_ids:
        return {}
    entities = er.async_get(hass)
    names: dict[str, str] = {}
    for entity_id in entity_ids:
        entry = entities.async_get(entity_id)
        if entry is None:
            continue
        name = entry.name or entry.original_name
        if not entry.name and getattr(entry, "has_entity_name", False) and entry.device_id:
            device = dr.async_get(hass).async_get(entry.device_id)
            device_name = device and (device.name_by_user or device.name)
            if device_name:
                name = f"{device_name} {name}" if name else device_name
        if name:
            names[entity_id] = str(name)
    return names


def mobile_notify_services(hass: HomeAssistant) -> list[str]:
    """Return the notify services of every phone with the companion app."""
    services = hass.services.async_services().get("notify", {})
    return sorted(name for name in services if name.startswith("mobile_app_"))


def notify_services_at_home(hass: HomeAssistant) -> tuple[list[str], bool]:
    """Return the phones of the people at home.

    The second value tells whether any person is linked to a phone at all;
    without that nobody's whereabouts are known.
    """
    entities = er.async_get(hass)
    at_home: list[str] = []
    linked = False
    for person in hass.states.async_all("person"):
        services: list[str] = []
        for tracker in person.attributes.get("device_trackers") or []:
            entry = entities.async_get(tracker)
            if entry is None or entry.platform != "mobile_app":
                continue
            config_entry = (
                hass.config_entries.async_get_entry(entry.config_entry_id)
                if entry.config_entry_id
                else None
            )
            name = config_entry.data.get("device_name") if config_entry else None
            if not name:
                continue
            service = f"mobile_app_{slugify(name)}"
            if hass.services.has_service("notify", service):
                services.append(service)
        if services:
            linked = True
        if person.state == "home":
            at_home.extend(service for service in services if service not in at_home)
    return at_home, linked


def phone_names(hass: HomeAssistant) -> dict[str, str]:
    """Return the name of each phone with the companion app, by notify service."""
    names: dict[str, str] = {}
    for entry in hass.config_entries.async_entries("mobile_app"):
        name = entry.data.get("device_name")
        if name:
            names[f"mobile_app_{slugify(name)}"] = str(name)
    return names


# What a room keeps of each step: when it was, and what it read.
_SAMPLE_KEYS = (
    "co2", "co2_reported", "climate_reported", "absolute_humidity", "temperature", "humidity",
)


def kept_samples(stored: Any, now: datetime) -> dict[str, list[dict[str, Any]]]:
    """Return the readings of the last minutes as they were stored, per room.

    Only what a room can go on with: steps in the order they were taken,
    none later than now, each with a minute and with numbers or nothing
    for what it read. A room whose steps are not like that starts without
    them, as it did before they were kept. Steps that are too old go at
    the next step of the room.
    """
    latest = now.timestamp() / 60

    def number(value: Any) -> bool:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    kept: dict[str, list[dict[str, Any]]] = {}
    for room_id, samples in (stored.items() if isinstance(stored, dict) else ()):
        if not isinstance(samples, list):
            continue
        steps = [
            {"minute": float(sample["minute"]), **{key: sample.get(key) for key in _SAMPLE_KEYS}}
            for sample in samples
            if isinstance(sample, dict) and number(sample.get("minute"))
        ]
        if (
            len(steps) == len(samples)
            and all(earlier["minute"] < later["minute"] for earlier, later in zip(steps, steps[1:]))
            and all(step["minute"] <= latest for step in steps)
            and all(step[key] is None or number(step[key]) for step in steps for key in _SAMPLE_KEYS)
        ):
            kept[str(room_id)] = steps
    return kept


def phones_linked(hass: HomeAssistant) -> bool:
    """Tell whether any person in Home Assistant is linked to a phone."""
    return notify_services_at_home(hass)[1]


def notify_targets(hass: HomeAssistant, notify: dict[str, Any]) -> list[str]:
    """Return the notify services a message goes to right now."""
    if notify.get("targets") == "services":
        return [
            service
            for service in notify.get("services") or []
            if hass.services.has_service("notify", service)
        ]
    if notify.get("targets") == "all":
        return mobile_notify_services(hass)
    at_home, linked = notify_services_at_home(hass)
    # Nobody linked to a phone: presence is unknown, so tell every phone.
    return at_home if linked else mobile_notify_services(hass)


class AirAdviceCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Keep the air advice of every room up to date."""

    def __init__(self, hass: HomeAssistant, store: Any) -> None:
        super().__init__(
            hass,
            LOGGER,
            config_entry=None,
            name="SmartHomeShop air advice",
            update_interval=UPDATE_INTERVAL,
        )
        self.store = store
        self.outdoor: dict[str, Any] = {}
        self._runtime: dict[str, Any] = {}
        self._tracked: set[str] = set()
        self._remove_state_listener: Any = None
        self._remove_keepalive_listener: Any = None
        self._unsubscribe: list[Any] = []
        # The notifications of the last update, sent next to the updates.
        self._sending: Any = None
        # When the messages now on their way started out (`_remember`).
        self._send_began: datetime | None = None
        # The one airing asked for each room at a shared window, from the last
        # update: an airing that starts follows it (`_window_requests`).
        self._plans: dict[str, dict[str, Any]] = {}
        # The plans of the past hour, each with the moment it came: an airing
        # noticed a few minutes late follows the plan of when it began.
        self._plan_history: dict[str, list[tuple[datetime, dict[str, Any] | None]]] = {}
        self.data = {}

    @property
    def _samples(self) -> dict[str, list[dict[str, Any]]]:
        """The readings of the last minutes of every room, kept over a restart.

        A reading is held against those before it. With them a room goes
        on after a restart of Home Assistant as it would have. Without,
        it says nothing new on a reading for the first minutes
        (`_followed_from` in `air_room.py`). They are saved with the rest
        of the runtime, at the latest when Home Assistant stops.
        """
        home = self._runtime.get(HOME_KEY)
        if not isinstance(home, dict):
            home = self._runtime[HOME_KEY] = {}
        samples = home.get("samples")
        if not isinstance(samples, dict):
            samples = home["samples"] = {}
        return samples

    @property
    def _clearing(self) -> dict[str, dict[str, Any]]:
        """Messages still to take off the phones, per room, kept over a restart.

        Each has the phones that did not take the clear yet (None: every
        phone), the tries so far and when it was asked (`at`).
        """
        home = self._runtime.get(HOME_KEY)
        if not isinstance(home, dict):
            home = self._runtime[HOME_KEY] = {}
        clearing = home.get("clearing")
        if not isinstance(clearing, dict):
            clearing = home["clearing"] = {}
        for room_id in [key for key, value in clearing.items() if not isinstance(value, dict)]:
            del clearing[room_id]
        return clearing

    @property
    def _failed_phones(self) -> dict[str, str]:
        """Phones the last message could not be sent to, with when; kept over a restart."""
        home = self._runtime.get(HOME_KEY)
        if not isinstance(home, dict):
            home = self._runtime[HOME_KEY] = {}
        failed = home.get("failed_phones")
        if not isinstance(failed, dict):
            failed = home["failed_phones"] = {}
        return failed

    def _note_phones(self, sent: list[str], failed: list[str], now: datetime) -> None:
        """Remember the phones a message could not be sent to, until one is."""
        record = self._failed_phones
        for service in sent:
            record.pop(service, None)
        for service in failed:
            record[service] = now.isoformat()

    def failed_phones(self, existing: Iterable[str], notify: dict[str, Any]) -> list[str]:
        """Return the phones that missed their last message, of those that exist.

        The dashboard and the settings name them, so a phone that keeps
        failing is noticed. None while the messages are off: no message, a
        test message neither, would show it works again. With chosen phones
        the panel leaves out the unticked ones as the settings stand, so a
        phone ticked again in the dialog is named again before saving.
        """
        if not notify.get("enabled"):
            return []
        present = set(existing)
        return sorted(service for service in self._failed_phones if service in present)

    async def async_setup(self) -> None:
        """Load what was remembered and start following the rooms."""
        self._runtime = self.store.get_air_runtime()
        home = self._runtime.get(HOME_KEY)
        if isinstance(home, dict):
            home["samples"] = kept_samples(home.get("samples"), dt_util.utcnow())
        self._unsubscribe = [
            async_dispatcher_connect(self.hass, SIGNAL_ROOMS_CHANGED, self._changed),
            async_dispatcher_connect(self.hass, SIGNAL_AIR_CHANGED, self._changed),
            self.hass.bus.async_listen(
                "mobile_app_notification_action", self._notification_action
            ),
            # Between saves up to ten minutes are kept in memory only.
            self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self._async_stopping),
        ]
        await self.async_refresh()
        # Keep following the rooms while every entity is disabled and the
        # panel is closed, so airings and learning are never missed.
        if self._remove_keepalive_listener is None:
            self._remove_keepalive_listener = self.async_add_listener(lambda: None)

    async def _async_stopping(self, _event: Event) -> None:
        if self._runtime:
            await self.store.async_set_air_runtime(self._runtime, immediate=True)

    @callback
    def _changed(self, *_: Any) -> None:
        self.hass.async_create_task(self.async_request_refresh())

    def _refresh_listener(self, entity_ids: set[str]) -> None:
        if entity_ids == self._tracked:
            return
        if self._remove_state_listener is not None:
            self._remove_state_listener()
            self._remove_state_listener = None
        self._tracked = entity_ids
        if entity_ids:
            self._remove_state_listener = async_track_state_change_event(
                self.hass, sorted(entity_ids), self._changed
            )

    def _hold_heating(self, heating: bool, choice: dict[str, Any], now: datetime) -> bool:
        """Keep a thermostat that heats on and off in the heating season.

        It stops between bursts on a mild day; without this the advice would
        switch between heating and not heating during one airing.
        """
        entity = str(choice.get("entity") or "")
        if choice.get("mode") != "entity" or not entity.startswith("climate."):
            return heating
        home = self._runtime.get(HOME_KEY)
        if not isinstance(home, dict):
            home = self._runtime[HOME_KEY] = {}
        current = self.hass.states.get(entity)
        mode = str(current.state).lower() if current is not None else ""
        if mode and mode not in _INVALID and mode not in _HEATING_MODES:
            # Switched off, or to cooling or drying: it cannot heat now, so
            # there is nothing to hold.
            home.pop("heating_seen", None)
            return heating
        if heating:
            home["heating_seen"] = now.isoformat()
            return True
        try:
            seen = datetime.fromisoformat(str(home.get("heating_seen")))
        except ValueError:
            return False
        return now - seen < timedelta(minutes=HEATING_HOLD_MINUTES)

    def _hold_outdoor(self, outdoor: dict[str, Any], now: datetime) -> None:
        """Let the last outdoor readings stand for a few minutes while one is missing.

        A weather entity that misses an update, or has no state yet while
        Home Assistant starts, does not take the outdoor air away at once: an
        airing that counts on it would ask to check the window for nothing.
        Kept over a restart.
        """
        home = self._runtime.get(HOME_KEY)
        if not isinstance(home, dict):
            home = self._runtime[HOME_KEY] = {}
        held = home.get("outdoor_held")
        if not isinstance(held, dict):
            held = home["outdoor_held"] = {}
        for key in ("temperature", "humidity", "wind_speed"):
            if outdoor.get(key) is not None:
                held[key] = {"value": outdoor[key], "at": now.isoformat()}
                continue
            seen = held.get(key)
            if not isinstance(seen, dict):
                continue
            value = _number(seen.get("value"))
            at = dt_util.parse_datetime(str(seen.get("at") or ""))
            if (
                value is not None
                and at is not None
                and timedelta(0) <= now - at <= timedelta(minutes=OUTDOOR_HOLD_MINUTES)
            ):
                outdoor[key] = value

    def _outdoor_mean(self, temperature: float | None, now: datetime) -> float | None:
        """Return the outdoor temperature averaged over about a day.

        Until there is a day of readings it is the plain average of the
        readings there are, each weighed by the minutes it stands for, so a
        first cold night reading does not count for a whole day.
        """
        home = self._runtime.get(HOME_KEY)
        if not isinstance(home, dict):
            home = self._runtime[HOME_KEY] = {}
        mean = _number(home.get("outdoor_mean"))
        # The minutes of readings in the average; an average kept from before
        # this was counted already covered a day.
        span = _number(home.get("outdoor_mean_span"))
        try:
            previous = datetime.fromisoformat(str(home.get("outdoor_mean_at")))
        except ValueError:
            previous = None
        # Through a short gap in the readings the day average holds; after a
        # long one it no longer says what the weather is like, so it is unknown
        # until readings come back, and then it starts again from them.
        stale = previous is None or now - previous > timedelta(minutes=OUTDOOR_MEAN_MAX_GAP_MINUTES)
        if temperature is None:
            return None if stale else mean
        if mean is None or stale:
            mean, span = temperature, 0.0
        else:
            minutes = max(0.0, (now - previous).total_seconds() / 60)
            if span is None:
                span = float(OUTDOOR_MEAN_MINUTES)
            if span < OUTDOOR_MEAN_MINUTES:
                if span + minutes > 0:
                    mean += (temperature - mean) * minutes / (span + minutes)
            else:
                mean += (temperature - mean) * (1 - math.exp(-minutes / OUTDOOR_MEAN_MINUTES))
            span = min(span + minutes, float(OUTDOOR_MEAN_MINUTES))
        # Full precision: a step of one minute moves a day long average by
        # less than a rounding step, so a rounded value would never change.
        home["outdoor_mean"] = mean
        home["outdoor_mean_at"] = now.isoformat()
        home["outdoor_mean_span"] = span
        return mean

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        settings = self.store.get_air_settings()
        rooms = [room for room in self.store.get_rooms() if room.get("id")]
        if not settings["enabled"] or not rooms:
            self._clear_turned_off(settings)
            self._refresh_listener(set())
            self.outdoor = {}
            # Nothing is planned while it is off.
            self._plans = {}
            self._plan_history = {}
            # The messages of the rooms are still taken off the phones, and
            # tried again on the next updates while it stays off.
            self._start_notifications({}, {}, settings, dt_util.utcnow())
            return {}

        self._clear_turned_off(settings)
        now = dt_util.utcnow()
        local = dt_util.as_local(now)
        local_date = local.date().isoformat()
        # When this day began: an airing found to have ended before it does
        # not count for today.
        day_start = local.replace(hour=0, minute=0, second=0, microsecond=0)
        outdoor = read_outdoor(self.hass, settings["outdoor"])
        outdoor["mean_temperature"] = self._outdoor_mean(outdoor["temperature"], now)
        self._hold_outdoor(outdoor, now)
        heating = is_heating(
            self.hass,
            settings["heating"],
            outdoor["mean_temperature"],
            outdoor["temperature"],
        )
        heating = self._hold_heating(heating, settings["heating"], now)
        self.outdoor = {**outdoor, "heating": heating}

        by_id = {str(room["id"]): room for room in rooms}
        routes = airing_routes(rooms, settings["rooms"])
        room_runtime = self.hass.data.get(DOMAIN, {}).get(ROOM_RUNTIME_COORDINATOR)
        snapshots = (getattr(room_runtime, "data", None) or {}) if room_runtime else {}

        def room_choice(room_id: str) -> dict[str, Any]:
            return settings["rooms"].get(room_id) or default_room_air_settings()

        windows = {
            room_id: room_contacts(self.hass, room_choice(room_id), room.get("haAreaId"))
            for room_id, room in by_id.items()
        }

        data: dict[str, dict[str, Any]] = {}
        tracked: set[str] = set()
        happened = False
        stepped: list[tuple[str, dict[str, Any], dict[str, Any], list[dict[str, Any]]]] = []
        # Rooms with a window first: a room aired through them waits while
        # they warm up after airing.
        position = {room_id: index for index, room_id in enumerate(by_id)}
        order = sorted(by_id.items(), key=lambda item: not getattr(routes.get(item[0]), "has_window", True))
        for room_id, room in order:
            if not room_choice(room_id)["enabled"]:
                continue
            route = routes[room_id]
            contacts = list(windows[room_id])
            if not route.has_window:
                for other_id in route.via:
                    contacts.extend(
                        entity_id
                        for entity_id in windows.get(other_id, [])
                        if entity_id not in contacts
                    )
            if route.missing:
                # Without a window or a room to air it through, a contact (on
                # a door, say) is no window to watch, finish or close: only
                # Mark as aired counts, also while that door is open.
                contacts = []
            tracked.update(contacts)

            snapshot = snapshots.get(room_id) or {}
            climate = snapshot.get("climate") or {}

            def measured(metric: str) -> float | None:
                entry = climate.get(metric) or {}
                return _number(entry.get("value")) if entry.get("available") else None

            def sensors(metric: str) -> list[str]:
                """The sensors the room's reading is the average of."""
                entry = climate.get(metric) or {}
                ids = entry.get("source_ids")
                return [str(item) for item in ids] if entry.get("available") and isinstance(ids, list) else []

            def reported(metric: str) -> float | None:
                """When the latest of those sensors last reported, in minutes."""
                used = set(sensors(metric))
                times = []
                for source in snapshot.get("sources") or []:
                    if not isinstance(source, dict) or str(source.get("source_id")) not in used:
                        continue
                    entity_id = ((source.get("climate") or {}).get(metric) or {}).get("entity_id")
                    reading = self.hass.states.get(entity_id) if entity_id else None
                    when = getattr(reading, "last_reported", None) or getattr(reading, "last_updated", None)
                    if isinstance(when, datetime):
                        times.append(when.timestamp() / 60)
                return max(times) if times else None

            presence = snapshot.get("presence") or {}
            occupied = presence.get("occupied")
            # Whether a sensor linked to the room measures CO2 or tells who
            # is in it, reporting or not. Not known until the rooms say. A
            # room that keeps its CO2 sensors separate never gets a CO2 of
            # its own from them.
            co2_source = climate.get("co2") or {}
            capable = co2_source.get("capable_sources")
            co2_sensor = (
                None if capable is None else capable > 0 and co2_source.get("strategy") != "separate"
            )
            presence_sensor = not all(key in presence for key in _PRESENCE_SOURCES) or any(
                presence[key] for key in _PRESENCE_SOURCES
            )
            airing_volume, opening, slowdown = airing_capacity(room_id, by_id, route)
            # The rooms this room is aired through that are still warming up.
            waits = (
                {}
                if route.has_window
                else {
                    other_id: until
                    for other_id in route.via
                    if (until := warming_until(self._runtime.get(other_id), now)) is not None
                }
            )
            state, result, events = step_room(
                self._runtime.get(room_id),
                now=now,
                local_date=local_date,
                day_start=day_start,
                temperature=measured("temperature"),
                humidity=measured("humidity"),
                co2=measured("co2"),
                occupied=occupied if isinstance(occupied, bool) else None,
                window_open=window_state(self.hass, contacts),
                outdoor=outdoor,
                heating=heating,
                limits=advice_limits(settings, room_id),
                samples=self._samples.setdefault(room_id, []),
                volume=room_volume(room),
                airing_volume=airing_volume,
                opening=opening,
                slowdown=slowdown,
                wait_until=max(waits.values()) if waits else None,
                plan=self._plans.get(room_id),
                earlier_plans=self._plan_history.get(room_id),
                sources={metric: sensors(metric) for metric in ("temperature", "humidity", "co2")},
                # Nor is a drop in the readings (a door opened) an airing there.
                detect=not route.missing,
                co2_sensor=co2_sensor,
                presence_sensor=presence_sensor,
                # A value that is still the one of an earlier report is no
                # new reading of an airing.
                co2_reported=reported("co2"),
                climate_reported=max(
                    (
                        when
                        for when in (reported("temperature"), reported("humidity"))
                        if when is not None
                    ),
                    default=None,
                ),
            )
            self._runtime[room_id] = state
            result.update(
                {
                    "room_id": room_id,
                    "room_name": str(room.get("name") or "Room"),
                    "window_entities": contacts,
                    # Its own contacts that are gone; a room aired through
                    # it shows them on the card of that room.
                    # None for a room without a way to air it: its contacts
                    # are not used, so a gone one holds nothing up.
                    "missing_contacts": (
                        gone := missing_contacts(self.hass, [] if route.missing else windows[room_id])
                    ),
                    # The name a disabled contact still has.
                    "missing_contact_names": contact_names(self.hass, gone),
                    "has_window": route.has_window,
                    "via": list(route.via),
                    "via_names": [
                        str(by_id[other_id].get("name") or "Room")
                        for other_id in route.via
                    ],
                    "route_source": route.source,
                    "route_missing": route.missing,
                    "route_windows": opening.count,
                    "route_doors": route.doors_away,
                    # Who the room waits for, so the advice can name them.
                    "warm_up_rooms": [
                        str(by_id[other_id].get("name") or "Room")
                        for other_id in waits
                    ]
                    if result.get("warm_up_via")
                    else [],
                }
            )
            data[room_id] = result
            stepped.append((room_id, result, state, events))
        # Back in the order of the floor plan.
        data = dict(sorted(data.items(), key=lambda item: position[item[0]]))
        stepped.sort(key=lambda entry: position[entry[0]])

        speakers = _share_windows(data, self._runtime)
        # The cards, Live Home and the entities show the plan of the one
        # message per window, and an airing that starts next follows it.
        _window_requests(data, now)
        # A request kept open while a room cools down is a plan as well.
        self._plans = {
            room_id: room["shared"]
            for room_id, room in data.items()
            if room.get("shared")
            and (room["shared"].get("minutes") is not None or room["shared"].get("cooling"))
        }
        for room_id in data:
            history = self._plan_history.setdefault(room_id, [])
            plan = self._plans.get(room_id)
            if not history or history[-1][1] != plan:
                history.append((now, plan))
            # Kept for an hour: much longer than an airing takes to be noticed.
            while len(history) > 1 and history[1][0] <= now - timedelta(hours=1):
                history.pop(0)
        # Which other rooms the actions on a card count for, by id and name.
        for room_id, room in data.items():
            others = [
                other
                for other in _action_rooms(data, self._runtime, room_id, now)
                if other != room_id
            ]
            room["action_room_ids"] = others
            room["action_rooms"] = [
                str((data.get(other) or {}).get("room_name") or "Room") for other in others
            ]
            # The other airings Window is closed on its card ends.
            closing = _closing_rooms(self.hass, data, self._runtime, room_id)
            room["closes_with_ids"] = closing
            room["closes_with"] = [
                str((data.get(other) or {}).get("room_name") or "Room") for other in closing
            ]
            # Paused, and the pause holds back a request: of this room, or of
            # a room paused together with it (the room whose window it needs).
            # `recommended_since` stays while a pause holds the request back.
            together = _paused_together(self._runtime, room_id, now)
            room["paused_request"] = together is not None and any(
                (data.get(other) or {}).get("recommended_since") for other in [room_id, *together]
            )
        for room_id, result, state, events in stepped:
            # Events tell what the room shows once the shared windows agree.
            for event in _shown_events(result, state, events):
                happened = True
                self._handle_event(event, result)

        for room_id in [
            key for key in self._runtime if key != HOME_KEY and key not in by_id
        ]:
            del self._runtime[room_id]
            self._plan_history.pop(room_id, None)
        # Its readings go with it, as do those stored for a room that was
        # removed while Home Assistant did not run.
        for room_id in [key for key in self._samples if key not in by_id]:
            del self._samples[room_id]
        self._refresh_listener(tracked)
        await self.store.async_set_air_runtime(self._runtime, immediate=happened)
        self._start_notifications(data, speakers, settings, now)
        return data

    def _start_notifications(
        self,
        data: dict[str, dict[str, Any]],
        speakers: dict[str, list[str]],
        settings: dict[str, Any],
        now: datetime,
    ) -> None:
        """Send the messages of this update without holding it up.

        A phone may take up to its time limit to answer; the advice, the
        events and the panel do not wait for that. While the messages of an
        earlier update are still on their way, nothing new starts: what is
        due then goes out on the next update, so nothing is sent twice.
        """
        # With notifications off nothing new is sent, but what is still to
        # take off the phones goes out (`_clear_turned_off`).
        enabled = settings["notify"]["enabled"]
        if not ((enabled and data) or self._clearing):
            return
        if isinstance(self._sending, asyncio.Task) and not self._sending.done():
            return
        self._sending = self.hass.async_create_task(
            self._send_notifications(
                data if enabled else {},
                speakers,
                settings,
                now,
                self._answered(data) if enabled else [],
            )
        )

    async def _send_notifications(
        self,
        data: dict[str, dict[str, Any]],
        speakers: dict[str, list[str]],
        settings: dict[str, Any],
        now: datetime,
        answered: list[str] | None = None,
    ) -> None:
        self._send_began = dt_util.utcnow()
        # Messages that no longer apply go first, so a new one is never
        # taken off right after it came.
        withdrawn, cleared = await asyncio.gather(
            self._withdraw(answered or []), self._clear_pending()
        )
        covered, also_for, plans = _window_requests(data, now)

        def with_also(room_id: str, room: dict[str, Any]) -> dict[str, Any]:
            """The message of a room, with the one plan of its request."""
            plan = plans.get(room_id)
            if plan is None:
                return {**room, "also_for": []}
            others = also_for.get(room_id, [])
            # Aired and Pause on this message count for these rooms as well:
            # the rooms that ask and the windows the request needs, the same
            # list the buttons act on. Said when the message does not name
            # every one of them already: a room that asks is named when the
            # message asks to keep its door open, a window room also when the
            # message asks to open a window there.
            with_it = _request_rooms(data, plan, room_id)
            asking = [other for other in plan["asked"] if other != room_id]
            named = set(others) | set(room.get("via") or [])
            unnamed = (set(asking) - set(others)) | (set(with_it) - set(asking) - named)
            own, minutes = room.get("minutes"), plan["minutes"]
            if minutes is None and not plan["cooling"]:
                # No room in the request has a time: this room keeps its own.
                minutes = own
            # The rooms of the request that are aired to cool down: an
            # airing without a time lasts until these are cool, so the
            # message names them and the temperature they go down to.
            cooling = [other for other in (room_id, *asking) if data[other].get("cool_to") is not None]
            return {
                **room,
                "minutes": minutes,
                "cool_to": data[cooling[0]]["cool_to"] if cooling else None,
                "cool_rooms": [str(data[other].get("room_name") or "Room") for other in cooling],
                # Longer than this room asked for: not a brief airing any more.
                "raised": own is not None and (minutes is None or minutes > own),
                # Shorter than a room at this window needs, to keep the warmth
                # in: the message says for which room.
                "cut_for": str(data[plan["limit_room"]].get("room_name") or "Room")
                if plan["cut"] and plan["limited_by"] == "temperature"
                else None,
                "also_for": [str(data[other].get("room_name") or "Room") for other in others],
                "asked_ids": with_it,
                "buttons_for": [str(data[other].get("room_name") or "Room") for other in with_it]
                if unnamed
                else [],
                # Every room behind it is aired to cool down (no time, no heating).
                "also_cooling": bool(others) and all(
                    data[other].get("minutes") is None and not data[other].get("heating")
                    for other in others
                ),
            }

        async def one(room_id: str, room: dict[str, Any]) -> bool:
            state = self._runtime.get(room_id)
            if not isinstance(state, dict):
                return False
            sent = (
                False
                if room_id in covered
                else await self._notify_recommendation(with_also(room_id, room), state, settings, now)
            )
            if sent:
                # The silent rooms this message spoke for heard it too: they
                # do not send their own right after, for example when this
                # room is paused from the phone.
                for other in also_for.get(room_id, []):
                    if other in covered:
                        self._remember(other, None, "recommend", now.isoformat())
                # "Aired" and "Pause" on this message count for every room
                # the request asks to air and the window it needs, as on the cards.
                others = _request_rooms(data, plans.get(room_id) or {}, room_id)
                for target in (state, self._runtime.get(room_id)):
                    if isinstance(target, dict):
                        target.setdefault("notified", {})["also_for"] = others
            if room_id in speakers:
                # Another room speaks for this window, when its message says
                # the same; otherwise this room says it itself.
                kind = _airing_kind(room)
                if kind is None or any(
                    _airing_kind(data.get(voice) or {}) == kind
                    for voice in speakers[room_id]
                ):
                    if kind is None:
                        # A guess it sent itself no longer applies.
                        self._withdraw_check(room, state.setdefault("notified", {}), settings)
                    return sent
            if not await self._notify_airing(room, state, settings, now):
                return sent
            # The rooms aired through this window heard it too, the same
            # message (a guess or the measured one).
            kind = _airing_kind(room)
            mark = _UNSURE if (_airing_message(room) or "").endswith(_UNSURE) else ""
            for other_id, voices in speakers.items():
                other = data.get(other_id) or {}
                started = (other.get("airing") or {}).get("started")
                if room_id in voices and started and _airing_kind(other) == kind:
                    self._remember(other_id, None, kind, f"{started}{mark}")
            return True

        results = await asyncio.gather(*(one(room_id, room) for room_id, room in data.items()))
        if any(results) or withdrawn or cleared:
            await self.store.async_set_air_runtime(self._runtime, immediate=True)

    def _answered(self, data: dict[str, dict[str, Any]]) -> list[str]:
        """The rooms whose message to air no room it asked for still asks for.

        For example when the CO2 went down slowly with a door open, so no
        airing was recognised. A message about an airing going on stays.
        """
        answered = []
        for room_id, state in self._runtime.items():
            notified = state.get("notified") if isinstance(state, dict) else None
            if not isinstance(notified, dict) or notified.get("showing") != "recommend":
                continue
            asked = [room_id, *(notified.get("also_for") or [])]
            if any((data.get(other) or {}).get("recommended") for other in asked):
                # Asked for again: the message on the phones applies again.
                notified.pop("withdraw", None)
                continue
            answered.append(room_id)
        return answered

    async def _withdraw(self, room_ids: list[str]) -> bool:
        """Take the messages of these rooms off the phones; True when anything changed.

        A phone that does not take it is tried again on the next updates,
        `NOTIFY_TRIES` times in all, as for sending. The cooldown stays: a
        new request soon after waits for it as usual. Every room at once, so
        a phone that is off holds up the next messages only once.
        """

        async def one(room_id: str) -> None:
            state = self._runtime.get(room_id) or {}
            notified = state.get("notified") or {}
            pending = notified.get("withdraw")
            if not (isinstance(pending, dict) and pending.get("of") == notified.get("recommend")):
                pending = None
            phones = list(pending["to"]) if pending else mobile_notify_services(self.hass)
            tries = (int(pending.get("tries") or 1) if pending else 0) + 1
            payload = {"message": "clear_notification", "data": {"tag": f"shs-air-{room_id}"}}
            sent = await asyncio.gather(*(self._send(service, payload) for service in phones))
            failed = [service for service, ok in zip(phones, sent) if not ok]
            # Also in a room state an update replaced meanwhile.
            for target in (state, self._runtime.get(room_id)):
                if not isinstance(target, dict) or not isinstance(target.get("notified"), dict):
                    continue
                if failed and tries < NOTIFY_TRIES:
                    target["notified"]["withdraw"] = {
                        "of": notified.get("recommend"), "to": failed, "tries": tries,
                    }
                else:
                    target["notified"].pop("withdraw", None)
                    target["notified"].pop("showing", None)

        await asyncio.gather(*(one(room_id) for room_id in room_ids))
        return bool(room_ids)

    async def _clear_pending(self) -> bool:
        """Take the messages asked off the phones (`_clear_notification`); True when any was due.

        A phone that does not take it is tried again on the next updates,
        `NOTIFY_TRIES` times in all, as for a withdrawal. A new message of
        the room drops what was still to clear (`_remember`).
        """
        due = dict(self._clearing)
        everyone = mobile_notify_services(self.hass)

        async def one(room_id: str, pending: dict[str, Any]) -> None:
            phones = everyone if pending.get("to") is None else list(pending["to"])
            payload = {"message": "clear_notification", "data": {"tag": f"shs-air-{room_id}"}}
            sent = await asyncio.gather(*(self._send(service, payload) for service in phones))
            if self._clearing.get(room_id) is not pending:
                # Asked again, or a new message came meanwhile.
                return
            failed = [service for service, ok in zip(phones, sent) if not ok]
            tries = int(pending.get("tries") or 0) + 1
            if failed and tries < NOTIFY_TRIES:
                self._clearing[room_id] = {"to": failed, "tries": tries, "at": pending.get("at")}
            else:
                self._clearing.pop(room_id, None)

        await asyncio.gather(*(one(room_id, pending) for room_id, pending in due.items()))
        return bool(due)

    def _remember(
        self, room_id: str, state: dict[str, Any] | None, kind: str, value: str
    ) -> None:
        """Note a message as sent, also in a room state an update replaced meanwhile."""
        if kind == "showing":
            pending = self._clearing.get(room_id)
            if pending is not None and self._asked_while_sending(pending):
                # Asked to take it off while this message was on its way (the
                # airing ended, or Pause was pressed): it goes with the next
                # update, so nothing new is showing.
                return
            # A new message on the phones: what was still to clear is gone.
            self._clearing.pop(room_id, None)
        for target in (state, self._runtime.get(room_id)):
            if isinstance(target, dict):
                notified = target.get("notified")
                if not isinstance(notified, dict):
                    notified = target["notified"] = {}
                notified[kind] = value

    def _asked_while_sending(self, pending: dict[str, Any]) -> bool:
        """Whether a clear was asked after the messages now on their way started out."""
        at = dt_util.parse_datetime(str(pending.get("at") or ""))
        return self._send_began is not None and at is not None and at > self._send_began

    def _handle_event(self, event: dict[str, Any], room: dict[str, Any]) -> None:
        kind = event["type"]
        payload = {"type": kind, **_shown_fields(room, room["room_name"], room["room_id"])}
        payload.update(_event_payload(event))
        self.hass.bus.async_fire(EVENT_AIR_ADVICE, payload)
        if kind in ("airing_started", "airing_finished"):
            # The request to open or close the window has been answered.
            self._clear_notification(room["room_id"], self.store.get_air_settings())

    async def _notify_recommendation(
        self,
        room: dict[str, Any],
        state: dict[str, Any],
        settings: dict[str, Any],
        now: datetime,
    ) -> bool:
        if not room["recommended"] or room.get("route_missing"):
            # A room without a way to air it gets no "open a window" message.
            return False
        notified = state.setdefault("notified", {})
        try:
            last = datetime.fromisoformat(str(notified.get("recommend")))
        except ValueError:
            last = None
        cooldown = timedelta(minutes=settings["notify"]["cooldown_minutes"])
        since = str(room.get("recommended_since") or "")
        # The request grew since the last message, for example a room behind
        # this window started to ask: the message says so now, cooldown or
        # not, and replaces the old one on the phone.
        grew = bool(set(room.get("asked_ids") or []) - set(notified.get("also_for") or []))
        if last is not None and now - last < cooldown and not grew:
            if self._missed(state, "recommend", since):
                # Sent, but not every phone took it: try those again, with
                # the buttons of the same message.
                await self._notify_each("recommend", room, state, settings, now, since, sent_at=last)
            return False
        if last is not None and self._missed(state, "recommend", since):
            # A reminder after the cooldown goes to every phone again.
            self._set_missed(room["room_id"], state, None)
        if not await self._notify_each("recommend", room, state, settings, now, since):
            return False
        self._remember(room["room_id"], state, "recommend", now.isoformat())
        # What the phones show now, until it is answered or taken off.
        self._remember(room["room_id"], state, "showing", "recommend")
        return True

    async def _notify_airing(
        self,
        room: dict[str, Any],
        state: dict[str, Any],
        settings: dict[str, Any],
        now: datetime,
    ) -> bool:
        """Say once per airing that it is enough or that the window should close.

        And once, while it goes on, that too little fresh air comes in
        through the window: the card says so from the moment the readings
        show it, the phones once it has for `WIDER_MESSAGE_MINUTES`.

        Tried again every update while it still applies, so a message held
        back by quiet hours or an empty house still arrives once it can.
        """
        kind = _airing_kind(room)
        message = _airing_message(room)
        notified = state.setdefault("notified", {})
        if kind is None or message is None:
            self._withdraw_check(room, notified, settings)
            return False
        sent = notified.get(kind)
        # Sent already, or a guess after the measured message of this airing:
        # nothing new for the phones.
        if sent == message or f"{sent}{_UNSURE}" == message:
            if sent == message and self._missed(state, kind, message):
                # Sent, but not every phone took it: try those again.
                await self._notify_each(kind, room, state, settings, now, message)
            if kind != "wider":
                self._withdraw_wider(room, notified, settings)
            return False
        if not await self._notify_each(kind, room, state, settings, now, message):
            if kind != "wider":
                # The room says something else now, and the phones do not
                # get that message (its box is off, or it waits for the
                # end of the quiet hours): the one to open the window
                # wider does not stay on them meanwhile.
                self._withdraw_wider(room, notified, settings)
            return False
        self._remember(room["room_id"], state, kind, message)
        if kind == "close":
            # Why, so the message comes off the phones if the advice takes
            # that reason back.
            self._remember(room["room_id"], state, "close_for", str(room.get("close_reason")))
        self._remember(room["room_id"], state, "showing", kind)
        return True

    def _withdraw_check(
        self, room: dict[str, Any], notified: dict[str, Any], settings: dict[str, Any]
    ) -> None:
        """Take a message about an airing off the phones once it no longer applies.

        A guess that the room is done: the readings are back and the room
        needs more air, so the airing goes on, and the measured message
        follows once it is done. Should the readings go again, the guess is
        sent again.

        A message to close as it was no longer cooler outside: it is clearly
        cooler again, or the window stays open for another room, so the card
        says the airing goes on. Should it say close again, so do the phones.

        A message to open the window wider: see `_withdraw_wider`.
        """
        started = (room.get("airing") or {}).get("started")
        if not started:
            return
        if (
            notified.get("enough") == f"{started}{_UNSURE}"
            and notified.get("showing") == "enough"
        ):
            self._clear_notification(room["room_id"], settings)
            notified["enough"] = f"{started}{_WITHDRAWN}"
        elif (
            notified.get("close") == str(started)
            and notified.get("showing") == "close"
            and notified.get("close_for") in _TAKEN_BACK
        ):
            self._clear_notification(room["room_id"], settings)
            notified["close"] = f"{started}{_WITHDRAWN}"
        else:
            self._withdraw_wider(room, notified, settings)

    def _withdraw_wider(
        self, room: dict[str, Any], notified: dict[str, Any], settings: dict[str, Any]
    ) -> None:
        """Take "open the window wider" off the phones once the room no longer says it.

        The card no longer says that too little fresh air comes in, as
        after the window was opened wider, or the room says something else
        that the phones got no new message for. It stays the one message
        of its kind for this airing.

        While the card does say it, a phone that has the message keeps
        it, also in the last minutes before the window closes for the
        warmth, when the message is no longer sent.
        """
        if notified.get("showing") == "wider" and not (
            room.get("state") == "airing" and (room.get("airing") or {}).get("open_wider")
        ):
            self._clear_notification(room["room_id"], settings)

    async def _notify_each(
        self,
        kind: str,
        room: dict[str, Any],
        state: dict[str, Any],
        settings: dict[str, Any],
        now: datetime,
        message_of: str,
        sent_at: datetime | None = None,
    ) -> bool:
        """Send a message to the phones; True once it is sent.

        It is sent once a phone has it: from then on the cooldown runs. A
        phone that did not take it is tried again on the next updates while
        the message still applies, `NOTIFY_TRIES` times in all; the phones
        that got it do not get it twice. When no phone takes it at all, it
        counts as sent after the last try, so a phone that keeps failing does
        not get a message every minute. `message_of` tells this message apart
        from an earlier one of its kind; `sent_at` is when it was first sent,
        for a phone it is tried again on.
        """
        missed = self._missed(state, kind, message_of)
        got: list[str] = list(missed.get("to") or []) if missed else []
        outcome = await self._deliver(kind, room, settings, now, skip=set(got), sent_at=sent_at)
        if outcome is None:
            return False
        if kind == "recommend":
            self._remember_request(room["room_id"], state, room.get("asked_ids") or [])
        accepted, failed = outcome
        got.extend(accepted)
        tries = (int(missed.get("tries") or 1) if missed else 0) + 1
        retry = bool(failed) and tries < NOTIFY_TRIES
        self._set_missed(
            room["room_id"],
            state,
            {"kind": kind, "of": message_of, "to": got, "tries": tries} if retry else None,
        )
        return bool(got) or not retry

    def _remember_request(self, room_id: str, state: dict[str, Any], others: list[str]) -> None:
        """Note the rooms the buttons of this message act for, kept over a restart.

        The newest `REQUESTS_KEPT` requests are kept, so a phone that missed
        a newer message still acts for the rooms the one it shows named.
        """
        key = _request_key(others)
        for target in (state, self._runtime.get(room_id)):
            if not isinstance(target, dict):
                continue
            notified = target.setdefault("notified", {})
            requests = notified.get("requests")
            if not isinstance(requests, dict):
                requests = notified["requests"] = {}
            requests.pop(key, None)
            requests[key] = [str(other) for other in others if other != room_id]
            while len(requests) > REQUESTS_KEPT:
                requests.pop(next(iter(requests)))

    @staticmethod
    def _missed(state: dict[str, Any], kind: str, message_of: str) -> dict[str, Any] | None:
        """The phones still to reach with this message, when there are any."""
        partly = (state.get("notified") or {}).get("partly")
        if isinstance(partly, dict) and partly.get("kind") == kind and partly.get("of") == message_of:
            return partly
        return None

    def _set_missed(
        self, room_id: str, state: dict[str, Any], missed: dict[str, Any] | None
    ) -> None:
        for target in (state, self._runtime.get(room_id)):
            if not isinstance(target, dict):
                continue
            notified = target.setdefault("notified", {})
            if missed is None:
                notified.pop("partly", None)
            else:
                notified["partly"] = missed

    async def _notify(
        self,
        kind: str,
        room: dict[str, Any],
        settings: dict[str, Any],
        now: datetime,
    ) -> bool:
        """Send one notification; False when no phone took it."""
        outcome = await self._deliver(kind, room, settings, now)
        return bool(outcome and outcome[0])

    async def _deliver(
        self,
        kind: str,
        room: dict[str, Any],
        settings: dict[str, Any],
        now: datetime,
        skip: set[str] | None = None,
        sent_at: datetime | None = None,
    ) -> tuple[list[str], list[str]] | None:
        """Send one notification to the phones not in `skip`.

        Returns the phones that took it and those that did not, or None when
        nothing is sent now: switched off, quiet hours, or no phone to send to.
        """
        notify = settings["notify"]
        if not notify["enabled"] or not notify.get(kind):
            return None
        local = dt_util.as_local(now)
        if in_quiet_hours(
            local.hour * 60 + local.minute, notify["quiet_start"], notify["quiet_end"]
        ) and not _just_opened(kind, room, now):
            return None
        every = notify_targets(self.hass, notify)
        if not every:
            return None
        targets = [service for service in every if service not in (skip or set())]
        if not targets:
            return [], []
        language = self.hass.config.language
        title, message = build_message(kind, room, language)
        details: dict[str, Any] = {
            "tag": f"shs-air-{room['room_id']}",
            "group": "shs-air",
            **_tap_target(room["room_id"]),
        }
        if kind == "recommend":
            done, snooze = action_titles(language)
            # The buttons name the request of this message: a copy a phone
            # still shows acts for the rooms it named, not for a later request.
            # They also carry when the message was sent: Aired on a copy
            # counts once, also after a newer message of the same rooms.
            request = (
                f"{ACTION_REQUEST}{_request_key(room.get('asked_ids') or [])}"
                f"{ACTION_SENT}{int((sent_at or now).timestamp())}"
            )
            details["actions"] = [
                {"action": f"{ACTION_DONE}{room['room_id']}{request}", "title": done},
                {"action": f"{ACTION_SNOOZE}{room['room_id']}{request}", "title": snooze},
            ]
        payload = {"title": title, "message": message, "data": details}
        sent = await asyncio.gather(
            *(self._send(service, payload) for service in targets)
        )
        accepted = [service for service, ok in zip(targets, sent) if ok]
        failed = [service for service, ok in zip(targets, sent) if not ok]
        self._note_phones(accepted, failed, now)
        return accepted, failed

    async def _send(self, service: str, payload: dict[str, Any]) -> bool:
        """Send to one phone; False when it failed or took too long."""
        try:
            async with asyncio.timeout(NOTIFY_TIMEOUT_SECONDS):
                await self.hass.services.async_call(
                    "notify", service, payload, blocking=True
                )
        except Exception as err:  # noqa: BLE001 - one phone must not stop the others
            LOGGER.debug("Air advice notification to %s failed: %s", service, err)
            return False
        return True

    async def async_test_notification(self, notify: dict[str, Any]) -> dict[str, Any]:
        """Send a test message to the phones the advice would use right now.

        Quiet hours do not apply: the user asked for it. A phone the last
        message could not be sent to gets it too, wherever its owner is, so
        the test shows whether it works again; an unticked one under chosen
        phones does not. When no phone would get a message, the answer says
        why instead.
        """
        targets = notify_targets(self.hass, notify)
        existing = set(mobile_notify_services(self.hass))
        chosen = notify.get("services") or []
        targets = [*targets, *(
            service
            for service in sorted(self._failed_phones)
            if service in existing
            and service not in targets
            and (notify.get("targets") != "services" or service in chosen)
        )]
        if not targets:
            if notify.get("targets") == "home" and mobile_notify_services(self.hass):
                reason = "nobody_home"
            else:
                reason = "no_phones"
            return {"sent": [], "failed": [], "reason": reason}
        title, message = test_message(self.hass.config.language)
        payload = {
            "title": title,
            "message": message,
            "data": {"tag": "shs-air-test", "group": "shs-air", **_tap_target()},
        }
        results = await asyncio.gather(
            *(self._send(service, payload) for service in targets)
        )
        sent = [service for service, ok in zip(targets, results) if ok]
        failed = [service for service, ok in zip(targets, results) if not ok]
        self._note_phones(sent, failed, dt_util.utcnow())
        return {"sent": sent, "failed": failed, "reason": None}

    def _clear_notification(self, room_id: str, settings: dict[str, Any]) -> None:
        """Take the message of a room off the phones.

        It goes out with the messages of this update, or of the refresh that
        follows a button, before any new one; a phone that misses it is tried
        again on the next updates (`_clear_pending`).
        """
        state = self._runtime.get(room_id)
        showing = False
        if isinstance(state, dict) and isinstance(state.get("notified"), dict):
            showing = bool(state["notified"].pop("showing", None))
            state["notified"].pop("withdraw", None)
            # Nor is it resent to the phones that missed it.
            state["notified"].pop("partly", None)
        # With notifications off only a message still on the phones is
        # taken off; a clear still to send keeps going.
        if settings["notify"]["enabled"] or showing:
            self._clearing[room_id] = {"to": None, "tries": 0, "at": dt_util.utcnow().isoformat()}

    @callback
    def _notification_action(self, event: Event) -> None:
        action = str(event.data.get("action") or "")
        if action.startswith(ACTION_DONE):
            rest, sent = _split_sent(action[len(ACTION_DONE):])
            room_id, request = _split_action(rest)
            # An old message of a room whose advice was turned off since acts
            # for no room, as its card would not.
            if self.has_advice(room_id):
                self.hass.async_create_task(self._mark_from_phone(room_id, request, sent))
        elif action.startswith(ACTION_SNOOZE):
            room_id, request = _split_action(_split_sent(action[len(ACTION_SNOOZE):])[0])
            # The pause is for everything the message asked, like Aired.
            if self.has_advice(room_id):
                self.hass.async_create_task(
                    self.async_snooze(self._spoken_for(room_id, request), 1.0, pressed=room_id)
                )

    def _spoken_for(self, room_id: str, request: str | None = None) -> list[str]:
        """The room and the rooms a message of it asked to air with it.

        `request` names the request of the message whose button was pressed:
        its buttons act for the rooms that message named, also when a newer
        request of the room names more. A request no longer remembered acts
        for the room alone. Without one (a message sent before its buttons
        named their request) the last request counts.
        """
        notified = (self._runtime.get(room_id) or {}).get("notified") or {}
        if request is None:
            others = notified.get("also_for") or []
        else:
            requests = notified.get("requests")
            others = requests.get(request) if isinstance(requests, dict) else None
            if not isinstance(others, list):
                others = []
        return [room_id, *(str(other) for other in others if other != room_id)]

    def _aired_since(self, room_id: str, sent: datetime | None) -> bool:
        """Whether a room was aired since a message was sent."""
        aired = (self._runtime.get(room_id) or {}).get("last_aired")
        try:
            return sent is not None and datetime.fromisoformat(str(aired)) >= sent
        except (TypeError, ValueError):
            return False

    def _last_message(self, room_id: str) -> datetime | None:
        """When the last message of a room to air it was sent."""
        sent = ((self._runtime.get(room_id) or {}).get("notified") or {}).get("recommend")
        try:
            return datetime.fromisoformat(str(sent))
        except (TypeError, ValueError):
            return None

    def has_advice(self, room_id: str) -> bool:
        """Whether the room has air advice: switched on, at home and for the room."""
        return bool(self._known_rooms([room_id]))

    def asked_with(self, room_id: str) -> list[str]:
        """The room and the rooms one request asks to air with it right now.

        Mark as aired and Pause reminders on a card then count for the whole
        request, as Aired and Pause on the phone do. A room paused together
        with others resumes together with them.
        """
        return _action_rooms(self.data or {}, self._runtime, room_id, dt_util.utcnow())

    async def _mark_from_phone(
        self, room_id: str, request: str | None = None, sent: datetime | None = None
    ) -> None:
        # The message also asked to keep the doors to these rooms open: they
        # were aired with it. A room aired since the message was sent (from
        # another phone, on its card, by an airing that ended by itself, or
        # before a newer message came) is not counted again: every copy of a
        # message counts once, also after a restart, as the button carries
        # when its message was sent. A button from before that goes by the
        # last message of the room. This runs before anything is awaited, so
        # a second phone pressing at the same moment finds the first one done.
        since = sent or self._last_message(room_id)
        rooms = [
            other
            for other in self._spoken_for(room_id, request)
            if not self._aired_since(other, since)
        ]
        if not rooms:
            return
        try:
            await self.async_mark_aired(rooms)
        except WindowStillOpen:
            # The window is still open: say so on the phones, the airing
            # is recorded automatically once it closes.
            settings = self.store.get_air_settings()
            if not settings["notify"]["enabled"]:
                return
            room = (self.data or {}).get(room_id) or {}
            title, message = still_open_message(
                self.hass.config.language, str(room.get("room_name") or "Room")
            )
            payload = {
                "title": title,
                "message": message,
                "data": {
                    "tag": f"shs-air-{room_id}",
                    "group": "shs-air",
                    **_tap_target(room_id),
                },
            }
            targets = notify_targets(self.hass, settings["notify"])
            results = await asyncio.gather(
                *(self._send(service, payload) for service in targets)
            )
            # A phone this answer could not be sent to is named with the
            # others that missed their last message.
            self._note_phones(
                [service for service, ok in zip(targets, results) if ok],
                [service for service, ok in zip(targets, results) if not ok],
                dt_util.utcnow(),
            )

    def _clear_turned_off(self, settings: dict[str, Any]) -> None:
        """Take messages off the phones that should not stay there.

        The message of a room whose advice was turned off, and with
        notifications switched off every message still showing, so no
        button acts on a request that is long gone.
        """
        known = set(self._known_rooms(None))
        for room_id in sorted(getattr(self, "_advised", set()) - known):
            self._clear_notification(room_id, settings)
        self._advised = known
        if settings["notify"]["enabled"]:
            return
        for room_id, state in list(self._runtime.items()):
            notified = state.get("notified") if isinstance(state, dict) else None
            if room_id != HOME_KEY and isinstance(notified, dict) and notified.get("showing"):
                self._clear_notification(room_id, settings)

    def _known_rooms(self, room_ids: list[str] | None) -> list[str]:
        """The rooms named that have air advice: switched on, at home and for the room."""
        settings = self.store.get_air_settings()
        if not settings["enabled"]:
            return []
        known = [
            str(room["id"])
            for room in self.store.get_rooms()
            if room.get("id")
            and (settings["rooms"].get(str(room["id"])) or default_room_air_settings())["enabled"]
        ]
        if room_ids is None:
            return known
        return [room_id for room_id in room_ids if room_id in known]

    async def async_mark_aired(self, room_ids: list[str]) -> list[str]:
        """Record that rooms were aired; finish an airing that is going on.

        Raises when a window contact still reports the only room named open:
        that airing is recorded automatically once the window closes.
        """
        now = dt_util.utcnow()
        local_date = dt_util.as_local(now).date().isoformat()
        done = self._known_rooms(room_ids)
        settings = self.store.get_air_settings()
        names = {
            str(room.get("id")): str(room.get("name") or "Room")
            for room in self.store.get_rooms()
        }
        still_open: list[str] = []
        fired: list[tuple[str, dict[str, Any]]] = []
        for room_id in done:
            state = normalise_room_state(self._runtime.get(room_id))
            session = state["session"]
            shown = (self.data or {}).get(room_id) or {}
            # Asked right now, not at the last update: a window opened a moment
            # ago has no airing yet, and would otherwise count twice.
            if window_state(self.hass, shown.get("window_entities") or []) is True:
                # The window is still open: this airing counts once it closes.
                still_open.append(room_id)
                continue
            self._clear_notification(room_id, settings)
            if session is not None:
                # An airing is going on: finish it instead of adding another.
                samples = self._samples.get(room_id) or []
                state, events = end_airing(
                    state,
                    now,
                    latest=samples[-1] if samples else None,
                    aired=True,
                    local_date=local_date,
                )
            else:
                state = mark_aired(state, now, local_date)
                events = [
                    {
                        "type": "airing_finished",
                        # Marked by hand: how long the window was open is not known.
                        "aired_minutes": 0,
                        "source": "manual",
                        "counted": True,
                        "learned": False,
                    }
                ]
            self._runtime[room_id] = state
            self._samples.pop(room_id, None)
            fired.extend((room_id, event) for event in events)
        marked = [room_id for room_id in done if room_id not in still_open]
        if marked:
            await self.store.async_set_air_runtime(self._runtime, immediate=True)
            await self.async_refresh()
            # The events carry the advice after the change, like every other.
            for room_id, event in fired:
                shown = (self.data or {}).get(room_id) or {}
                self.hass.bus.async_fire(
                    EVENT_AIR_ADVICE,
                    {**_shown_fields(shown, names[room_id], room_id), **_event_payload(event)},
                )
        if still_open and not marked:
            raise WindowStillOpen(
                translation_domain=DOMAIN,
                translation_key="window_still_open",
                translation_placeholders={"room": names.get(still_open[0], "Room")},
            )
        return marked

    async def async_end_airing(
        self,
        room_id: str,
        aired: bool,
        started: str | None = None,
        room_ids: list[str] | None = None,
    ) -> list[str]:
        """End a recognised airing by hand: closed just now, or no airing at all.

        `started` is when the airing on the card that was pressed began. When
        that airing ended and another one is going on by now, the button of
        the older card leaves the new one alone, as when no airing is left.
        No airing (`aired` False) is only for an airing recognised from the
        readings. With the window closed (`aired` True), the airings of the
        rooms that window airs end with it (`_closing_rooms`); with
        `room_ids`, only those the card named. Returns the rooms whose airing
        ended, this room first; none when no airing was left to end.

        Raises when a window contact of the room reports it open right now: a
        button pressed on an older card does not end an airing that a contact
        shows is going on. Raises AiringGoesOn for no airing when a window
        contact reported this one since the card was shown.
        """
        if room_id not in self._known_rooms([room_id]):
            return []
        session = (self._runtime.get(room_id) or {}).get("session")
        if started is not None and (not isinstance(session, dict) or session.get("started") != started):
            return []
        shown = (self.data or {}).get(room_id) or {}
        if window_state(self.hass, shown.get("window_entities") or []) is True:
            raise WindowStillOpen(
                translation_domain=DOMAIN,
                translation_key="window_still_open",
                translation_placeholders={"room": str(shown.get("room_name") or "Room")},
            )
        if not aired and isinstance(session, dict) and session.get("source") != "detected":
            # A window contact turned up during it and reported it open.
            raise AiringGoesOn("A window contact reported this airing")
        now = dt_util.utcnow()
        local_date = dt_util.as_local(now).date().isoformat()

        def close(target: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
            samples = self._samples.get(target) or []
            return end_airing(
                self._runtime.get(target),
                now,
                latest=samples[-1] if samples else None,
                aired=aired if target == room_id else True,
                local_date=local_date,
            )

        state, events = close(room_id)
        if not events:
            return []
        ended = [(room_id, state, events)]
        if aired:
            # The window that was closed airs these rooms too: they do not ask
            # afterwards to close it, or keep it open for this room.
            others = _closing_rooms(self.hass, self.data or {}, self._runtime, room_id)
            if room_ids is not None:
                named = set(room_ids)
                others = [other_id for other_id in others if other_id in named]
            for other_id in others:
                other_state, other_events = close(other_id)
                if other_events:
                    ended.append((other_id, other_state, other_events))
        settings = self.store.get_air_settings()
        for target, target_state, _events in ended:
            self._runtime[target] = target_state
            # The readings that started this airing must not start it again.
            self._samples.pop(target, None)
            self._clear_notification(target, settings)
        names = {
            str(item.get("id")): str(item.get("name") or "Room")
            for item in self.store.get_rooms()
        }
        await self.store.async_set_air_runtime(self._runtime, immediate=True)
        await self.async_refresh()
        # The events carry the advice after the change, like every other.
        for target, _state, target_events in ended:
            room = (self.data or {}).get(target) or {}
            for event in target_events:
                self.hass.bus.async_fire(
                    EVENT_AIR_ADVICE,
                    {
                        **_shown_fields(room, room.get("room_name") or names.get(target, "Room"), target),
                        **_event_payload(event),
                    },
                )
        return [target for target, _state, _events in ended]

    async def async_snooze(
        self, room_ids: list[str] | None, hours: float, *, pressed: str | None = None
    ) -> list[str]:
        """Keep the advice of rooms quiet for a while; zero hours ends that.

        With ``pressed``, the pause of that room's request: a room of it that
        was already paused on its own for longer keeps that pause, also the
        pressed room itself, and stays out of the group, so the request's
        Resume does not end it. A room whose pause is set leaves the group it
        was paused with before, so a Resume there no longer ends its pause.
        """
        now = dt_util.utcnow()
        until = (now + timedelta(hours=hours)).isoformat() if hours > 0 else None
        done = self._known_rooms(room_ids)
        settings = self.store.get_air_settings()
        longer: set[str] = set()
        if until is not None and pressed is not None:
            end = now + timedelta(hours=hours)
            for room_id in done:
                own = dt_util.parse_datetime(
                    str((self._runtime.get(room_id) or {}).get("snoozed_until") or "")
                )
                if own is not None and own > end:
                    longer.add(room_id)
        group = [room_id for room_id in done if room_id not in longer]
        for room_id in group:
            before = (self._runtime.get(room_id) or {}).get("paused_with") or []
            for partner in before:
                partner_state = self._runtime.get(partner)
                if partner not in group and isinstance(partner_state, dict):
                    partner_state["paused_with"] = [
                        other for other in partner_state.get("paused_with") or [] if other != room_id
                    ]
        for room_id in done:
            state = normalise_room_state(self._runtime.get(room_id))
            if room_id not in longer:
                state["snoozed_until"] = until
                # Paused together: Resume on any of them ends it for all.
                state["paused_with"] = [other for other in group if other != room_id] if until else []
            self._runtime[room_id] = state
            self._clear_notification(room_id, settings)
        if done:
            await self.store.async_set_air_runtime(self._runtime, immediate=True)
            await self.async_refresh()
        return done

    async def async_reset_learning(self, room_ids: list[str] | None) -> list[str]:
        """Forget what rooms learned about themselves.

        Also for a room whose advice is off: what it learned is kept for when
        it is switched on again. A room never followed has nothing to forget.
        """
        rooms = [str(room["id"]) for room in self.store.get_rooms() if room.get("id")]
        named = rooms if room_ids is None else [room_id for room_id in room_ids if room_id in rooms]
        done = [room_id for room_id in named if isinstance(self._runtime.get(room_id), dict)]
        for room_id in done:
            state = normalise_room_state(self._runtime.get(room_id))
            state["model"] = default_model()
            state["build_up"] = None
            self._runtime[room_id] = state
        if done:
            await self.store.async_set_air_runtime(self._runtime, immediate=True)
            await self.async_refresh()
        return done


def _shown_fields(room: dict[str, Any], name: str, room_id: str) -> dict[str, Any]:
    """Return the fields every event carries, from what the room shows."""
    return {
        "room_id": room_id,
        "room_name": name,
        "state": room.get("state"),
        "reason": room.get("reason") or room.get("airing_reason"),
        "minutes": room.get("minutes"),
        # The time of the one message for a shared window, when there is one.
        "shared_minutes": room.get("shared_minutes"),
    }


def _event_payload(event: dict[str, Any]) -> dict[str, Any]:
    """Return an event as it goes on the bus: `learned` says yes or no."""
    payload = dict(event)
    if "learned" in payload:
        seen = payload["learned"]
        payload["learned"] = isinstance(seen, dict) and (
            "tracer" in seen or "thermal_time_constant" in seen
        )
    return payload


def _airing_message(room: dict[str, Any]) -> str | None:
    """Which message about the airing of a room applies: its start, marked when it guesses.

    "Check the window" (the temperature of a room aired to cool down is
    unknown) and "Airing time is over" (a reading is missing, or the outdoor
    humidity) only guess that the room is done: the measured message of that
    airing may follow such a guess once, not the other way round.
    """
    airing = room.get("airing") or {}
    started = airing.get("started")
    if not started:
        return None
    if _AIRING_KIND.get(room.get("state")) == "enough" and (
        airing.get("cool_unknown") or airing.get("unmeasured") or airing.get("timed")
    ):
        return f"{started}{_UNSURE}"
    return str(started)


def _airing_kind(room: dict[str, Any]) -> str | None:
    """Return the message that belongs to an airing as the room shows it."""
    kind = _AIRING_KIND.get(str(room.get("state")))
    if kind is None and room.get("state") == "airing" and (room.get("airing") or {}).get("tell_wider"):
        # Still airing, and the card has said for a while that too little
        # fresh air comes in through the window.
        return "wider"
    return kind


def _just_opened(kind: str, room: dict[str, Any], now: datetime) -> bool:
    """Tell whether a message is about a window that was opened just now.

    One that says to close it, that is. A window that may be opened wider
    can wait for the morning: whoever sleeps beside it on the tilt is not
    woken for that.
    """
    if kind not in ("enough", "close"):
        return False
    try:
        started = datetime.fromisoformat(str((room.get("airing") or {}).get("started")))
    except ValueError:
        return False
    return now - started <= timedelta(minutes=QUIET_HOURS_WINDOW_MINUTES)


def _shown_events(
    room: dict[str, Any], state: dict[str, Any], events: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Return the events of a room as it is shown after sharing windows.

    A room held open for another one is not aired enough yet, and is not told
    to close: those events come once it is shown so. A room closed for
    another one gets its close event.
    """
    session = state.get("session") if isinstance(state, dict) else None
    shown = room["state"]
    # The rooms at the same window whose air is not fresh when the heating
    # season ends the airing, for a room that is fresh itself: with them a
    # close for `long` is no window that was left open either.
    behind = list((room.get("airing") or {}).get("unfinished_for") or [])
    kept: list[dict[str, Any]] = []
    for event in events:
        if event["type"] == "aired_enough" and shown != "aired_enough":
            if isinstance(session, dict):
                session["enough_sent" if event.get("measured", True) else "guess_sent"] = False
            continue
        if event["type"] == "close_window" and shown != "close_window":
            if isinstance(session, dict):
                session["close_sent"] = False
            continue
        if event["type"] == "close_window":
            event = {
                **event,
                "close_reason": room.get("close_reason"),
                "unfinished_for": behind,
            }
        kept.append(event)
    if shown == "close_window" and isinstance(session, dict) and not session.get("close_sent"):
        session["close_sent"] = True
        kept.append(
            {
                "type": "close_window",
                "close_reason": room.get("close_reason"),
                # Of this room itself, whichever room the window closes for.
                "unfinished": bool((room.get("airing") or {}).get("unfinished")),
                "unfinished_for": behind,
            }
        )
    return kept


def _paused_together(
    runtime: dict[str, Any], room_id: str, now: datetime
) -> list[str] | None:
    """The rooms paused together with a paused room that are still paused.

    Only rooms that still count this room as paused with them: a room that
    was paused again on its own, or aired, left the group. None while the
    room itself is not paused.
    """
    state = runtime.get(room_id) or {}
    paused = dt_util.parse_datetime(str(state.get("snoozed_until") or ""))
    if not paused or paused <= now:
        return None
    together = []
    for other in state.get("paused_with") or []:
        other_state = runtime.get(other) or {}
        if room_id not in (other_state.get("paused_with") or []):
            continue
        until = dt_util.parse_datetime(str(other_state.get("snoozed_until") or ""))
        if until and until > now:
            together.append(str(other))
    return together


def window_needed(room: dict[str, Any]) -> bool:
    """A room with a window that does not ask itself, while a request needs that window.

    Only rooms that are not paused ask in a request, so the request is on,
    whatever the pause of this room itself. A room that would ask itself but
    was paused on its own does not ask either: its pause does not hide the
    window the others need. The same test as on its card.
    """
    shared = room.get("shared") or {}
    if not (room.get("has_window") and not room.get("airing") and shared.get("rooms") and shared.get("asked")):
        return False
    state = room.get("state")
    if state in ("ok", "unknown", "keep_closed", "wait"):
        return True
    return state in ("air", "air_briefly") and bool(room.get("snoozed_until")) and not room.get("recommended")


def _closing_rooms(
    hass: HomeAssistant,
    data: dict[str, dict[str, Any]],
    runtime: dict[str, Any],
    room_id: str,
) -> list[str]:
    """The other airings Window is closed on a room's card ends.

    The window closed is the room's own, or, for a room without one, the
    window of the one room it is aired through. That room's airing ends
    too, and so do those of the rooms aired only through that window; not
    one whose own window contact reports open. None while the room itself
    is not airing, or is aired through more than one room.
    """
    shown = data.get(room_id) or {}
    if not isinstance((runtime.get(room_id) or {}).get("session"), dict):
        return []
    via = list(shown.get("via") or [])
    if shown.get("has_window"):
        window = room_id
    elif len(via) == 1 and via[0] in data:
        window = via[0]
    else:
        return []
    rooms = [] if window == room_id else [window]
    rooms += [
        other_id
        for other_id, other in data.items()
        if other_id not in (room_id, window)
        and not other.get("has_window")
        and list(other.get("via") or []) == [window]
    ]
    return [
        other_id
        for other_id in rooms
        if isinstance((runtime.get(other_id) or {}).get("session"), dict)
        and window_state(hass, (data.get(other_id) or {}).get("window_entities") or []) is not True
    ]


def _action_rooms(
    data: dict[str, dict[str, Any]],
    runtime: dict[str, Any],
    room_id: str,
    now: datetime,
) -> list[str]:
    """The rooms Mark as aired and Pause or Resume on a room's card count for.

    A room that asks for air, or whose window a request needs for the rooms
    aired through it: every room that request asks to air, and the rooms
    whose window it needs (that window is the one opened), also when this
    room was paused on its own. Else a paused room: the rooms paused together
    with it that are still paused. Otherwise the room alone.
    """
    shown = data.get(room_id) or {}
    shared = shown.get("shared") or {}
    needed = window_needed(shown)
    together = _paused_together(runtime, room_id, now)
    if together is not None and not needed:
        return [room_id, *together]
    if not shown.get("recommended") and not (shown.get("has_window") and shared.get("rooms")):
        return [room_id]
    return [room_id, *_request_rooms(data, shared, room_id)]


def _tap_target(room_id: str | None = None) -> dict[str, str]:
    """Return where a tap on a message leads: the panel, at the room's card.

    The iOS app reads `url` and the Android app `clickAction`; each leaves
    the other alone.
    """
    path = f"/{DOMAIN}"
    if room_id:
        path = f"{path}?air={quote(room_id, safe='')}"
    return {"url": path, "clickAction": path}


def _request_key(room_ids: Iterable[str]) -> str:
    """A short name for the rooms of a request: the same rooms, the same name."""
    return f"{zlib.crc32(','.join(sorted({str(room_id) for room_id in room_ids})).encode()):08x}"


def _split_sent(rest: str) -> tuple[str, datetime | None]:
    """The action of a button without the time its message was sent, and that time."""
    head, found, stamp = rest.rpartition(ACTION_SENT)
    if not found or not stamp.isdigit():
        return rest, None
    return head, dt_util.utc_from_timestamp(int(stamp))


def _split_action(rest: str) -> tuple[str, str | None]:
    """The room and the request named in the action of a button."""
    room_id, found, request = rest.rpartition(ACTION_REQUEST)
    return (room_id, request) if found else (rest, None)


def _request_rooms(
    data: dict[str, dict[str, Any]], plan: dict[str, Any], room_id: str
) -> list[str]:
    """The other rooms of a request: those it asks to air, then the rooms
    whose window it needs. Aired and Pause count for all of them."""
    asked = [str(other) for other in plan.get("asked") or [] if other != room_id]
    windows = [
        str(other)
        for other in plan.get("members") or []
        if other != room_id and other not in asked and window_needed(data.get(other) or {})
    ]
    return [*asked, *windows]


def _window_requests(
    data: dict[str, dict[str, Any]], now: datetime
) -> tuple[set[str], dict[str, list[str]], dict[str, dict[str, Any]]]:
    """One request for the rooms aired through the same windows.

    A room without a window that asks for air is linked to the rooms whose
    windows it is aired through. Rooms linked that way, also one step further
    (two rooms without a window aired through one room, or a hallway aired
    through two rooms), make one request:

    - One plan: the longest time an asking room needs, kept within the
      longest any room in it may be aired (`limit_minutes`, so no room's own
      limit closes the window early), or no time while a room cools down.
    - Every room with a window that asks sends its own message. A room
      without a window stays silent when the windows it needs are asked for
      already, and those messages ask to keep the door to it open too.
      Otherwise it sends its own message, naming the windows it needs.
    - Aired and Pause, on any message or card of the request, count for
      every room that asks in it.

    Returns the rooms that stay silent, for each room that speaks the rooms
    its message names, and the plan of every room in a request. Each of
    those rooms gets the plan as `shared`, and its time as `shared_minutes`:
    the cards, Live Home, the entities and the airing that starts follow it.
    """

    def asks(other_id: str) -> bool:
        other = data.get(other_id) or {}
        paused = dt_util.parse_datetime(str(other.get("snoozed_until") or ""))
        return bool(other.get("recommended")) and not (paused and paused > now)

    def via(room_id: str) -> list[str]:
        return [other for other in data[room_id].get("via") or [] if other in data]

    def name(room_id: str) -> str:
        return str(data[room_id].get("room_name") or "Room")

    # Rooms without a window that ask, linked to the rooms whose windows they need.
    behind = [
        room_id
        for room_id, room in data.items()
        if not room.get("has_window") and via(room_id) and asks(room_id)
    ]
    root = {room_id: room_id for room_id in data}

    def find(room_id: str) -> str:
        while root[room_id] != room_id:
            root[room_id] = root[root[room_id]]
            room_id = root[room_id]
        return room_id

    for room_id in behind:
        for other in via(room_id):
            root[find(other)] = find(room_id)
    linked: dict[str, list[str]] = {}
    for room_id in data:
        linked.setdefault(find(room_id), []).append(room_id)

    covered: set[str] = set()
    also_for: dict[str, list[str]] = {}
    plans: dict[str, dict[str, Any]] = {}
    for members in linked.values():
        if len(members) < 2:
            continue
        asking = [member for member in members if asks(member)]
        through = [member for member in members if member in behind]
        # Which windows a message asks to open already: those of the rooms
        # with a window that ask, then those a room without one names. The
        # rooms that need the most windows speak first, so a window is asked
        # for as few times as possible.
        opened = {member for member in asking if data[member].get("has_window")}
        speaking: list[str] = []
        for member in sorted(through, key=lambda item: -len(via(item))):
            if all(window in opened for window in via(member)):
                covered.add(member)
            else:
                speaking.append(member)
                opened.update(via(member))
        for speaker in [*sorted(opened & set(asking)), *speaking]:
            windows = {speaker} if data[speaker].get("has_window") else set(via(speaker))
            # The rooms aired through a window this message asks to open.
            named = [
                member
                for member in through
                if member != speaker
                and windows & set(via(member))
                and (data[speaker].get("has_window") or member in covered)
            ]
            also_for[speaker] = sorted(named, key=name)

        needs = [(member, data[member].get("minutes")) for member in asking]
        # A room that cools down has no time: it lasts while it is cooler outside.
        cooling = any(
            minutes is None and not data[member].get("heating") for member, minutes in needs
        )
        timed = [minutes for _, minutes in needs if minutes is not None]
        minutes = None if cooling or not timed else max(timed)
        limited_by = limit_room = None
        cut = False
        caps = [
            (data[member]["limit_minutes"], member)
            for member in members
            if data[member].get("limit_minutes") is not None
        ]
        if minutes is not None and caps:
            cap, origin = min(caps, key=lambda item: item[0])
            if cap <= minutes:
                # Longer would cool a room at these windows too far, or go
                # past the longest airing: the windows close then for every room.
                cut = cap < minutes
                minutes, limited_by, limit_room = cap, data[origin].get("limit_reason"), origin
        plan = {
            "minutes": minutes,
            "limited_by": limited_by,
            "limit_room": limit_room,
            # Shorter than an asking room needs.
            "cut": cut,
            "members": members,
            # The rooms this request asks to air: Aired and Pause count for them.
            "asked": asking,
            "cooling": cooling,
        }
        for member in members:
            plans[member] = plan
            # The rooms whose door to keep open too, as the message says: for
            # a room with a window those aired through it, for a room without
            # one the other rooms without a window aired through the same window.
            if data[member].get("has_window"):
                sharing = [other for other in through if member in via(other)]
            else:
                sharing = [
                    other
                    for other in through
                    if other != member and set(via(other)) & set(via(member))
                ]
            # Every one of them is aired to cool down: no time, no heating.
            rooms_cool = bool(sharing) and all(
                data[other].get("minutes") is None and not data[other].get("heating")
                for other in sharing
            )
            data[member]["shared"] = {
                "minutes": minutes,
                "limited_by": limited_by,
                # A limit of another room at the window, named on the card.
                "limit_room": name(limit_room) if limit_room not in (None, member) else None,
                # The same room by id, for the airing that starts.
                "limit_room_id": limit_room,
                "cut": cut,
                "rooms": [name(other) for other in sharing],
                "rooms_cool": rooms_cool,
                # The temperature they go down to, one for every room: the
                # card of this room says until when their doors stay open,
                # as the message does.
                "cool_to": data[sharing[0]].get("cool_to") if rooms_cool else None,
                "asked": list(asking),
                # Every room of the request, for the rooms whose window it needs.
                "members": list(members),
                "cooling": cooling,
            }
            data[member]["shared_minutes"] = minutes
    return covered, also_for, plans


def _follows(airing: dict[str, Any]) -> bool:
    """An airing nothing in its own room judges: no time, or the request's time."""
    return bool(airing.get("open_ended") or airing.get("borrowed"))


def _share_windows(
    data: dict[str, dict[str, Any]], runtime: dict[str, Any]
) -> dict[str, list[str]]:
    """Make rooms aired through the same window agree on it.

    A room with a window and a room aired through it both follow that window.
    When one of them says close because of a limit (heat, cooled, too long),
    that counts for every room at that window. Otherwise a room that is aired
    enough keeps the window open while a room aired through it still needs
    it. Returns, for each room without a window of its own, the rooms whose
    window it is aired through: they send the message, so a window is
    mentioned once and every room with a window speaks for its own.
    """
    airing = [
        room_id for room_id, room in data.items() if room.get("airing") is not None
    ]
    windows = {
        room_id: {room_id} if data[room_id].get("has_window") else set(data[room_id].get("via") or [])
        for room_id in airing
    }
    sharing = {
        room_id: [
            other for other in airing if other != room_id and windows[room_id] & windows[other]
        ]
        for room_id in airing
    }
    # Rooms linked through shared windows, also one step further: a hallway
    # aired through two rooms links both of them.
    linked: dict[str, set[str]] = {}
    for room_id in airing:
        if room_id in linked:
            continue
        group = {room_id}
        todo = [room_id]
        while todo:
            for other in sharing[todo.pop()]:
                if other not in group:
                    group.add(other)
                    todo.append(other)
        for member in group:
            linked[member] = group
    # Judge every room on what the rooms showed before any of them changed.
    before = {
        room_id: (data[room_id]["state"], data[room_id].get("close_reason"))
        for room_id in airing
    }

    def rank(room_id: str) -> int:
        reason = before[room_id][1]
        return _CLOSE_PRIORITY.index(reason) if reason in _CLOSE_PRIORITY else len(_CLOSE_PRIORITY)

    def cools(room_id: str, outdoor: float | None) -> bool:
        """Whether that room is warmer than it is outside."""
        temperature = data[room_id].get("temperature")
        # A window this heat closed opens again for a room that is clearly
        # warmer than it is outside, so a reading that wavers around the
        # outdoor one does not close and open it in turns.
        session = (runtime.get(room_id) or {}).get("session")
        closed = isinstance(session, dict) and session.get("group_close_reason") == "heat"
        return (
            temperature is not None
            and outdoor is not None
            and temperature > outdoor + (COOLER_HOLD_DEGREES if closed else 0.0)
        )

    def cooled_through(room_id: str) -> list[str]:
        """The rooms at the windows of a room behind them that those still cool.

        A room without a window of its own gets its air through the room at
        the window. While that room is warmer than it is outside and still
        airs for itself, the open window cools it, and the air that reaches
        the room behind it is no warmer for it: closing would only stop the
        room at the window.
        """
        outdoor = data[room_id].get("outdoor_temperature")
        # Only a room without a window has other rooms as its windows.
        return [
            other
            for other in sharing[room_id]
            if other in windows[room_id]
            and before[other][0] == "airing"
            and not _follows(data[other]["airing"])
            and cools(other, outdoor)
        ]

    # Worked out once, on how the rooms stood before this update.
    through = {room_id: cooled_through(room_id) for room_id in airing}
    # The rooms that make the heat a room closes for about that room alone:
    # the rooms at the window that it still cools. Without any, its heat
    # counts for the window.
    alone = {
        room_id: through[room_id] if before[room_id] == ("close_window", "heat") else []
        for room_id in airing
    }

    def own_window(room_id: str, other: str) -> bool:
        """Whether a room shares no window with that room and is warmer than it is outside."""
        return not windows[room_id] & windows[other] and cools(
            room_id, data[room_id].get("outdoor_temperature")
        )

    def spared(room_id: str, other: str) -> bool:
        """Whether the heat another room closes for leaves this room's window open.

        Rooms linked one step further, such as two rooms a hallway is aired
        through, each have a window of their own. The heat one of them closes
        for is about its window: closing the other one keeps no heat out of
        it, and stops a room that is still cooling down. The hallway between
        them goes on being aired through the window that stays open, also
        when the room at that window is done itself and only keeps it open
        for the hallway.
        """
        if before[other][1] != "heat":
            return False
        if data[room_id].get("has_window"):
            return own_window(room_id, other)
        return bool(through[room_id]) or any(
            member in before and data[member].get("has_window") and own_window(member, other)
            for member in windows[room_id]
        )

    # The rooms whose window is to close, for themselves or for another.
    closed: list[str] = []
    for room_id in airing:
        room = data[room_id]
        nearby = [room_id, *sorted(linked[room_id] - {room_id})]
        # A limit of the window closes it for every room at it; a room that
        # only cannot dry any further does not close it for the others.
        closing = [
            other
            for other in nearby
            if before[other][0] == "close_window"
            and before[other][1] in _WINDOW_LIMITS
            and not alone[other]
            and not spared(room_id, other)
        ]
        if closing:
            # The most pressing reason wins, from this room itself when it can.
            origin = min(closing, key=lambda other: (rank(other), other != room_id))
            reason = before[origin][1]
            # A time kept short for one room's warmth ends for that room,
            # whichever room reaches the end of the time first.
            source = origin
            owner = (data[origin].get("airing") or {}).get("limit_room")
            if reason == "limit" and owner in data:
                source = owner
            room["state"] = "close_window"
            room["close_reason"] = reason
            closed.append(room_id)
            if source != room_id:
                room["close_from"] = {
                    "room_name": data[source]["room_name"],
                    "cooled": (data[source].get("airing") or {}).get("cooled"),
                    # What kept that room's time short, and why it was brief.
                    "limited_by": (data[source].get("airing") or {}).get("limited_by"),
                    "brief": (data[source].get("airing") or {}).get("brief"),
                }
            if origin != room_id:
                session = (runtime.get(room_id) or {}).get("session")
                if isinstance(session, dict):
                    # So the room warms up afterwards as if it closed itself.
                    session["group_close_reason"] = reason
            if reason == "long" and not room["airing"].get("unfinished"):
                # The air here is fresh, that of a room at the same window
                # is not when the heating season ends the airing. This
                # room says which, as the one message of the window is its.
                behind = [
                    data[other]["room_name"]
                    for other in sharing[room_id]
                    if data[other]["airing"].get("unfinished")
                ]
                if behind:
                    room["airing"] = {**room["airing"], "unfinished_for": behind}
            continue
        session = (runtime.get(room_id) or {}).get("session")
        if isinstance(session, dict) and session.get("group_close_reason") == "heat":
            # The heat of another room closes this window no more.
            del session["group_close_reason"]
        # An airing nothing in its own room judges, such as one without
        # readings, does not keep the window open for the others.
        waiting = [
            other
            for other in sharing[room_id]
            if before[other][0] == "airing" and not _follows(data[other]["airing"])
        ]
        dried_out = before[room_id] == ("close_window", "humid")
        # As warm outside as in this room: it cools no more, and no heat
        # comes in for the others.
        stays_warm = before[room_id] == ("close_window", "not_cooler")
        # Warmer outside than in this room, which the rooms at the window
        # that it still cools do not let in.
        still_cools = alone[room_id]
        warmer_out = bool(still_cools)
        done_here = (
            before[room_id][0] == "aired_enough" or dried_out or stays_warm or warmer_out
        )
        if done_here and waiting:
            # The minutes of the rooms the window stays open for that end
            # with the window closing for the warmth, before their air is
            # fresh: the window closes then, whatever another room needs.
            closing = [
                data[other]["airing"]["remaining_minutes"]
                for other in waiting
                if data[other]["airing"].get("closes_first")
            ]
            # Done here, but the window is still doing its work elsewhere.
            room["state"] = "airing"
            room["close_reason"] = None
            room["airing"] = {
                **room["airing"],
                # Not fresh-and-done: this room cannot get any drier now,
                # or any cooler, or it is warmer outside than in here.
                "humid": dried_out,
                "not_cooler": stays_warm,
                "warmer_outside": warmer_out,
                # The rooms the window still cools, which is why it stays
                # open; another room behind it can wait for it as well.
                "still_cools": [data[other]["room_name"] for other in still_cools],
                "waiting_for": [data[other]["room_name"] for other in waiting],
                # Those of them that too little fresh air reaches while
                # somebody is in: no "a little longer" for them, and
                # opening this window wider is what helps, also while the
                # minutes count down to where it closes for the warmth.
                "waiting_unreachable": [
                    data[other]["room_name"]
                    for other in waiting
                    if data[other]["airing"].get("open_wider")
                ],
                "remaining_minutes": min(closing)
                if closing
                else max(
                    (
                        data[other]["airing"].get("remaining_minutes")
                        for other in waiting
                        if data[other]["airing"].get("remaining_minutes") is not None
                    ),
                    default=None,
                ),
                # The minutes are those until the window closes to keep the
                # warmth in, as the card of a room it stays open for says.
                "closes_first": bool(closing),
            }

    for room_id in closed:
        # The window closes for every room at it, also for one that had
        # minutes left or was still told to open it wider: what its airing
        # says is that of a room that closes by itself. Whether its own
        # air was fresh (`unfinished`) stays. After every room is looked
        # at, as a room that waits reads what the others said themselves.
        # Nor is there anything left to tell the phones about opening it.
        data[room_id]["airing"] = {**data[room_id]["airing"], **_CLOSED, "tell_wider": False}

    speakers: dict[str, list[str]] = {}
    for room_id in airing:
        if data[room_id].get("has_window"):
            continue
        voices = [other for other in sharing[room_id] if data[other].get("has_window")]
        if voices:
            speakers[room_id] = voices
    return speakers


def _room_ids_from_call(hass: HomeAssistant, call: ServiceCall) -> list[str] | None:
    """Return the rooms a service call names, or None when it names none."""
    room_ids: list[str] = []
    devices = dr.async_get(hass)
    for device_id in call.data.get("device_id") or []:
        device = devices.async_get(device_id)
        for domain, identifier in device.identifiers if device else ():
            if domain == DOMAIN and identifier.startswith(_ROOM_PREFIX):
                room_ids.append(identifier[len(_ROOM_PREFIX):])
    if call.data.get("room_id"):
        room_ids.append(str(call.data["room_id"]))
    if not room_ids and not call.data.get("device_id") and not call.data.get("room_id"):
        return None
    return list(dict.fromkeys(room_ids))


_TARGET = {
    vol.Optional("device_id"): vol.All(cv.ensure_list, [cv.string]),
    vol.Optional("room_id"): cv.string,
}


def _register_services(hass: HomeAssistant, coordinator: AirAdviceCoordinator) -> None:
    async def _mark_aired(call: ServiceCall) -> None:
        room_ids = _room_ids_from_call(hass, call)
        if not room_ids or not await coordinator.async_mark_aired(room_ids):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="no_air_room"
            )

    async def _snooze(call: ServiceCall) -> None:
        # Like Mark as aired: a call that reaches no room says so.
        if not await coordinator.async_snooze(
            _room_ids_from_call(hass, call), float(call.data["hours"])
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="no_air_room"
            )

    async def _reset(call: ServiceCall) -> None:
        if not await coordinator.async_reset_learning(_room_ids_from_call(hass, call)):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="nothing_learned"
            )

    hass.services.async_register(
        DOMAIN, SERVICE_MARK_AIRED, _mark_aired, schema=vol.Schema(_TARGET)
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_PAUSE,
        _snooze,
        schema=vol.Schema(
            {
                **_TARGET,
                vol.Optional("hours", default=1): vol.All(
                    vol.Coerce(float), vol.Range(min=0, max=24)
                ),
            }
        ),
    )
    # Forgetting what a room learned is a setting: only an administrator,
    # or an automation, may do that.
    async_register_admin_service(
        hass, DOMAIN, SERVICE_RESET_LEARNING, _reset, schema=vol.Schema(_TARGET)
    )


async def async_setup_air_runtime(hass: HomeAssistant, store: Any) -> AirAdviceCoordinator:
    """Create the air advice coordinator and its services once."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    existing = domain_data.get(AIR_ADVICE_COORDINATOR)
    if isinstance(existing, AirAdviceCoordinator):
        return existing
    coordinator = AirAdviceCoordinator(hass, store)
    domain_data[AIR_ADVICE_COORDINATOR] = coordinator
    await coordinator.async_setup()
    _register_services(hass, coordinator)
    return coordinator
