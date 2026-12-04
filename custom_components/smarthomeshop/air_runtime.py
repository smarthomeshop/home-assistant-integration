"""The room air advice inside Home Assistant.

Once a minute, and whenever a window opens or closes, every room is brought
up to date: what it measures comes from the combined room values, the weather
from a weather entity or outdoor sensors, the windows from the contacts in the
room's area. The outcome feeds the room entities, the panel and Live Home,
fires an event for automations and, when switched on, sends a notification to
the people who are at home.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import math
from typing import Any

import voluptuous as vol

from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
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

from .air_geometry import airing_capacity, airing_routes, room_volume
from .air_learning import default_model
from .air_messages import action_titles, build_message
from .air_room import end_airing, mark_aired, normalise_room_state, step_room
from .air_settings import advice_limits, default_room_air_settings, in_quiet_hours
from .const import DOMAIN, LOGGER, SIGNAL_AIR_CHANGED, SIGNAL_ROOMS_CHANGED
from .room_runtime import ROOM_RUNTIME_COORDINATOR

AIR_ADVICE_COORDINATOR = "air_advice"
EVENT_AIR_ADVICE = f"{DOMAIN}_air_advice"

SERVICE_MARK_AIRED = "mark_room_aired"
SERVICE_SNOOZE = "snooze_air_advice"
SERVICE_RESET_LEARNING = "reset_air_learning"

# The buttons on a notification come back as an action that names the room.
ACTION_DONE = "SHS_AIR_DONE_"
ACTION_SNOOZE = "SHS_AIR_SNOOZE_"

UPDATE_INTERVAL = timedelta(seconds=60)
# Walls follow the weather of about the last day.
OUTDOOR_MEAN_MINUTES = 24 * 60
# Where the runtime keeps what belongs to the home instead of one room.
HOME_KEY = "_home"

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
        if _number(state.attributes.get("temperature")) is None:
            continue
        if _number(state.attributes.get("humidity")) is not None:
            return state.entity_id
        fallback = fallback or state.entity_id
    return fallback


def read_outdoor(hass: HomeAssistant, outdoor: dict[str, Any]) -> dict[str, Any]:
    """Return the outdoor temperature, humidity and wind that are known.

    Own outdoor sensors win over the weather entity, which fills in whatever
    they do not measure.
    """
    result: dict[str, Any] = {
        "temperature": None,
        "humidity": None,
        "wind_speed": None,
        "weather_entity": None,
    }
    weather_id = outdoor.get("weather_entity") or find_weather_entity(hass)
    weather = hass.states.get(weather_id) if weather_id else None
    if weather is not None and str(weather.state).lower() not in _INVALID:
        attributes = weather.attributes
        result["weather_entity"] = weather_id
        result["temperature"] = _celsius(
            _number(attributes.get("temperature")), attributes.get("temperature_unit")
        )
        result["humidity"] = _number(attributes.get("humidity"))
        result["wind_speed"] = _metres_per_second(
            _number(attributes.get("wind_speed")), attributes.get("wind_speed_unit")
        )

    temperature, state = _state_number(hass, outdoor.get("temperature_entity"))
    if temperature is not None:
        result["temperature"] = _celsius(
            temperature, state.attributes.get("unit_of_measurement")
        )
    humidity, _state = _state_number(hass, outdoor.get("humidity_entity"))
    if humidity is not None:
        result["humidity"] = humidity
    if result["humidity"] is not None:
        result["humidity"] = min(100.0, max(0.0, result["humidity"]))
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
                if value == "heat":
                    return True
                if value in ("auto", "heat_cool"):
                    # The thermostat decides by itself: go by the weather.
                    return cold or reference is None
                return False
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
        self._samples: dict[str, list[dict[str, Any]]] = {}
        self._tracked: set[str] = set()
        self._remove_state_listener: Any = None
        self._remove_keepalive_listener: Any = None
        self._unsubscribe: list[Any] = []
        self.data = {}

    async def async_setup(self) -> None:
        """Load what was remembered and start following the rooms."""
        self._runtime = self.store.get_air_runtime()
        self._unsubscribe = [
            async_dispatcher_connect(self.hass, SIGNAL_ROOMS_CHANGED, self._changed),
            async_dispatcher_connect(self.hass, SIGNAL_AIR_CHANGED, self._changed),
            self.hass.bus.async_listen(
                "mobile_app_notification_action", self._notification_action
            ),
        ]
        await self.async_refresh()
        # Keep following the rooms while every entity is disabled and the
        # panel is closed, so airings and learning are never missed.
        if self._remove_keepalive_listener is None:
            self._remove_keepalive_listener = self.async_add_listener(lambda: None)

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

    def _outdoor_mean(self, temperature: float | None, now: datetime) -> float | None:
        """Return the outdoor temperature averaged over about a day."""
        home = self._runtime.get(HOME_KEY)
        if not isinstance(home, dict):
            home = self._runtime[HOME_KEY] = {}
        mean = _number(home.get("outdoor_mean"))
        if temperature is None:
            return mean
        try:
            previous = datetime.fromisoformat(str(home.get("outdoor_mean_at")))
        except ValueError:
            previous = None
        if mean is None or previous is None:
            mean = temperature
        else:
            minutes = max(0.0, (now - previous).total_seconds() / 60)
            mean += (temperature - mean) * (1 - math.exp(-minutes / OUTDOOR_MEAN_MINUTES))
        # Full precision: a step of one minute moves a day long average by
        # less than a rounding step, so a rounded value would never change.
        home["outdoor_mean"] = mean
        home["outdoor_mean_at"] = now.isoformat()
        return mean

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        settings = self.store.get_air_settings()
        rooms = [room for room in self.store.get_rooms() if room.get("id")]
        if not settings["enabled"] or not rooms:
            self._refresh_listener(set())
            self.outdoor = {}
            return {}

        now = dt_util.utcnow()
        local_date = dt_util.as_local(now).date().isoformat()
        outdoor = read_outdoor(self.hass, settings["outdoor"])
        outdoor["mean_temperature"] = self._outdoor_mean(outdoor["temperature"], now)
        heating = is_heating(
            self.hass,
            settings["heating"],
            outdoor["mean_temperature"],
            outdoor["temperature"],
        )
        self.outdoor = {**outdoor, "heating": heating}

        by_id = {str(room["id"]): room for room in rooms}
        routes = airing_routes(rooms, settings["rooms"])
        room_runtime = self.hass.data.get(DOMAIN, {}).get(ROOM_RUNTIME_COORDINATOR)
        snapshots = (getattr(room_runtime, "data", None) or {}) if room_runtime else {}

        def room_choice(room_id: str) -> dict[str, Any]:
            return settings["rooms"].get(room_id) or default_room_air_settings()

        windows = {
            room_id: room_choice(room_id)["window_entities"]
            or area_window_entities(self.hass, room.get("haAreaId"))
            for room_id, room in by_id.items()
        }

        data: dict[str, dict[str, Any]] = {}
        tracked: set[str] = set()
        happened = False
        for room_id, room in by_id.items():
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
            tracked.update(contacts)

            snapshot = snapshots.get(room_id) or {}
            climate = snapshot.get("climate") or {}

            def measured(metric: str) -> float | None:
                entry = climate.get(metric) or {}
                return _number(entry.get("value")) if entry.get("available") else None

            occupied = (snapshot.get("presence") or {}).get("occupied")
            airing_volume, opening, slowdown = airing_capacity(room_id, by_id, route)
            state, result, events = step_room(
                self._runtime.get(room_id),
                now=now,
                local_date=local_date,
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
            )
            self._runtime[room_id] = state
            result.update(
                {
                    "room_id": room_id,
                    "room_name": str(room.get("name") or "Room"),
                    "window_entities": contacts,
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
                }
            )
            data[room_id] = result
            for event in events:
                happened = True
                self._handle_event(event, result)
            if self._notify_recommendation(result, state, settings, now):
                happened = True
            if self._notify_airing(result, state, settings, now):
                happened = True

        for room_id in [
            key for key in self._runtime if key != HOME_KEY and key not in by_id
        ]:
            del self._runtime[room_id]
            self._samples.pop(room_id, None)
        self._refresh_listener(tracked)
        await self.store.async_set_air_runtime(self._runtime, immediate=happened)
        return data

    def _handle_event(self, event: dict[str, Any], room: dict[str, Any]) -> None:
        kind = event["type"]
        payload = {
            "type": kind,
            "room_id": room["room_id"],
            "room_name": room["room_name"],
            "state": room["state"],
            "reason": room.get("reason") or room.get("airing_reason"),
            "minutes": room.get("minutes"),
        }
        payload.update(
            {key: value for key, value in event.items() if key not in ("type", "learned")}
        )
        self.hass.bus.async_fire(EVENT_AIR_ADVICE, payload)
        if kind in ("airing_started", "airing_finished"):
            # The request to open or close the window has been answered.
            self._clear_notification(room["room_id"], self.store.get_air_settings())

    def _notify_recommendation(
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
        if last is not None and now - last < cooldown:
            return False
        if not self._notify("recommend", room, settings, now):
            return False
        notified["recommend"] = now.isoformat()
        return True

    def _notify_airing(
        self,
        room: dict[str, Any],
        state: dict[str, Any],
        settings: dict[str, Any],
        now: datetime,
    ) -> bool:
        """Say once per airing that it is enough or that the window should close.

        Tried again every update while it still applies, so a message held
        back by quiet hours or an empty house still arrives once it can.
        """
        kind = {"aired_enough": "enough", "close_window": "close"}.get(room["state"])
        started = (room.get("airing") or {}).get("started")
        if kind is None or not started:
            return False
        notified = state.setdefault("notified", {})
        if notified.get(kind) == started:
            return False
        if not self._notify(kind, room, settings, now):
            return False
        notified[kind] = started
        return True

    def _notify(
        self,
        kind: str,
        room: dict[str, Any],
        settings: dict[str, Any],
        now: datetime,
    ) -> bool:
        """Send one notification; False when nothing was sent."""
        notify = settings["notify"]
        if not notify["enabled"] or not notify.get(kind):
            return False
        local = dt_util.as_local(now)
        if in_quiet_hours(
            local.hour * 60 + local.minute, notify["quiet_start"], notify["quiet_end"]
        ):
            return False
        targets = notify_targets(self.hass, notify)
        if not targets:
            return False
        language = self.hass.config.language
        title, message = build_message(kind, room, language)
        details: dict[str, Any] = {
            "tag": f"shs-air-{room['room_id']}",
            "group": "shs-air",
        }
        if kind == "recommend":
            done, snooze = action_titles(language)
            details["actions"] = [
                {"action": f"{ACTION_DONE}{room['room_id']}", "title": done},
                {"action": f"{ACTION_SNOOZE}{room['room_id']}", "title": snooze},
            ]
        for service in targets:
            self.hass.async_create_task(
                self.hass.services.async_call(
                    "notify",
                    service,
                    {"title": title, "message": message, "data": details},
                    blocking=False,
                )
            )
        return True

    def _clear_notification(self, room_id: str, settings: dict[str, Any]) -> None:
        if not settings["notify"]["enabled"]:
            return
        for service in mobile_notify_services(self.hass):
            self.hass.async_create_task(
                self.hass.services.async_call(
                    "notify",
                    service,
                    {
                        "message": "clear_notification",
                        "data": {"tag": f"shs-air-{room_id}"},
                    },
                    blocking=False,
                )
            )

    @callback
    def _notification_action(self, event: Event) -> None:
        action = str(event.data.get("action") or "")
        if action.startswith(ACTION_DONE):
            self.hass.async_create_task(
                self.async_mark_aired([action[len(ACTION_DONE):]])
            )
        elif action.startswith(ACTION_SNOOZE):
            self.hass.async_create_task(
                self.async_snooze([action[len(ACTION_SNOOZE):]], 1.0)
            )

    def _known_rooms(self, room_ids: list[str] | None) -> list[str]:
        known = [str(room["id"]) for room in self.store.get_rooms() if room.get("id")]
        if room_ids is None:
            return known
        return [room_id for room_id in room_ids if room_id in known]

    async def async_mark_aired(self, room_ids: list[str]) -> list[str]:
        """Record that rooms were aired, for homes without window contacts."""
        now = dt_util.utcnow()
        local_date = dt_util.as_local(now).date().isoformat()
        done = self._known_rooms(room_ids)
        settings = self.store.get_air_settings()
        names = {
            str(room.get("id")): str(room.get("name") or "Room")
            for room in self.store.get_rooms()
        }
        for room_id in done:
            self._runtime[room_id] = mark_aired(self._runtime.get(room_id), now, local_date)
            self._samples.pop(room_id, None)
            self._clear_notification(room_id, settings)
            self.hass.bus.async_fire(
                EVENT_AIR_ADVICE,
                {
                    "type": "airing_finished",
                    "room_id": room_id,
                    "room_name": names[room_id],
                    "source": "manual",
                },
            )
        if done:
            await self.store.async_set_air_runtime(self._runtime, immediate=True)
            await self.async_refresh()
        return done

    async def async_end_airing(self, room_id: str, aired: bool) -> bool:
        """End a recognised airing by hand: closed just now, or no airing at all."""
        if room_id not in self._known_rooms([room_id]):
            return False
        samples = self._samples.get(room_id) or []
        state, events = end_airing(
            self._runtime.get(room_id),
            dt_util.utcnow(),
            latest=samples[-1] if samples else None,
            aired=aired,
        )
        if not events:
            return False
        self._runtime[room_id] = state
        # The readings that started this airing must not start it again.
        self._samples.pop(room_id, None)
        room = (self.data or {}).get(room_id) or {}
        names = {
            str(item.get("id")): str(item.get("name") or "Room")
            for item in self.store.get_rooms()
        }
        for event in events:
            self.hass.bus.async_fire(
                EVENT_AIR_ADVICE,
                {
                    "room_id": room_id,
                    "room_name": room.get("room_name") or names.get(room_id, "Room"),
                    **{key: value for key, value in event.items() if key != "learned"},
                },
            )
        self._clear_notification(room_id, self.store.get_air_settings())
        await self.store.async_set_air_runtime(self._runtime, immediate=True)
        await self.async_refresh()
        return True

    async def async_snooze(self, room_ids: list[str] | None, hours: float) -> list[str]:
        """Keep the advice of rooms quiet for a while; zero hours ends that."""
        until = (
            (dt_util.utcnow() + timedelta(hours=hours)).isoformat() if hours > 0 else None
        )
        done = self._known_rooms(room_ids)
        settings = self.store.get_air_settings()
        for room_id in done:
            state = normalise_room_state(self._runtime.get(room_id))
            state["snoozed_until"] = until
            self._runtime[room_id] = state
            self._clear_notification(room_id, settings)
        if done:
            await self.store.async_set_air_runtime(self._runtime, immediate=True)
            await self.async_refresh()
        return done

    async def async_reset_learning(self, room_ids: list[str] | None) -> list[str]:
        """Forget what rooms learned about themselves."""
        done = self._known_rooms(room_ids)
        for room_id in done:
            state = normalise_room_state(self._runtime.get(room_id))
            state["model"] = default_model()
            state["build_up"] = None
            self._runtime[room_id] = state
        if done:
            await self.store.async_set_air_runtime(self._runtime, immediate=True)
            await self.async_refresh()
        return done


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
            raise ServiceValidationError("Choose a SmartHomeShop room to mark as aired")

    async def _snooze(call: ServiceCall) -> None:
        await coordinator.async_snooze(
            _room_ids_from_call(hass, call), float(call.data["hours"])
        )

    async def _reset(call: ServiceCall) -> None:
        await coordinator.async_reset_learning(_room_ids_from_call(hass, call))

    hass.services.async_register(
        DOMAIN, SERVICE_MARK_AIRED, _mark_aired, schema=vol.Schema(_TARGET)
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SNOOZE,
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
