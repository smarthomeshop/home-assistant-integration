"""WebSocket commands of the room air advice, for the panel and Live Home."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .air_geometry import (
    airing_capacity,
    airing_routes,
    closed_routes,
    floor_area,
    room_neighbours,
    room_opening,
    room_volume,
    windows_open_by_plan,
)
from .air_runtime import (
    AIR_ADVICE_COORDINATOR,
    AirAdviceCoordinator,
    AiringGoesOn,
    WindowStillOpen,
    area_window_entities,
    find_weather_entity,
    mobile_notify_services,
    phone_names,
    phones_linked,
)
from .air_settings import (
    default_room_air_settings,
    normalise_air_settings,
    normalise_room_air_settings,
    too_many,
)
from .const import DOMAIN, LOGGER, SIGNAL_AIR_CHANGED

# Contacts a user may pick by hand for a room: a balcony door airs as well.
_PICKABLE_CONTACTS = ("window", "door", "opening", "garage_door")


def _coordinator(hass: HomeAssistant) -> AirAdviceCoordinator | None:
    coordinator = hass.data.get(DOMAIN, {}).get(AIR_ADVICE_COORDINATOR)
    return coordinator if isinstance(coordinator, AirAdviceCoordinator) else None


def _name(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    return str(state.attributes.get("friendly_name") or entity_id) if state else entity_id


def _contact_options(hass: HomeAssistant) -> list[dict[str, Any]]:
    registry = er.async_get(hass)
    options: list[dict[str, Any]] = []
    for state in hass.states.async_all("binary_sensor"):
        if state.attributes.get("device_class") not in _PICKABLE_CONTACTS:
            continue
        entry = registry.async_get(state.entity_id)
        if entry is not None and entry.platform == DOMAIN:
            continue
        options.append(
            {
                "entity_id": state.entity_id,
                "name": _name(hass, state.entity_id),
                "device_class": state.attributes.get("device_class"),
            }
        )
    return sorted(options, key=lambda option: option["name"].lower())


def air_overview(hass: HomeAssistant, admin: bool = True) -> dict[str, Any]:
    """Return the settings and the advice of every room in one answer.

    What can be chosen in the settings (phones, contacts, weather) is only
    for an administrator, who is the only one to open them.
    """
    store = hass.data[DOMAIN]["store"]
    coordinator = _coordinator(hass)
    settings = store.get_air_settings()
    advice = (coordinator.data or {}) if coordinator else {}
    stored_rooms = [room for room in store.get_rooms() if room.get("id")]
    routes = airing_routes(stored_rooms, settings["rooms"])
    neighbours = room_neighbours(stored_rooms)
    names = {str(room["id"]): str(room.get("name") or "Room") for room in stored_rooms}
    by_id = {str(room["id"]): room for room in stored_rooms}
    opens_by_plan = windows_open_by_plan(stored_rooms)

    rooms: list[dict[str, Any]] = []
    for room in stored_rooms:
        room_id = str(room["id"])
        route = routes[room_id]
        opening = room_opening(room)
        area = floor_area(room)
        volume = room_volume(room)
        _volume, route_opening, _slowdown = airing_capacity(room_id, by_id, route)
        rooms.append(
            {
                "room_id": room_id,
                "room_name": names[room_id],
                "settings": settings["rooms"].get(room_id) or default_room_air_settings(),
                "advice": advice.get(room_id),
                "plan": {
                    "area_m2": None if area is None else round(area, 1),
                    "volume_m3": None if volume is None else round(volume, 1),
                    "windows": opening.count,
                    # Every window drawn, fixed glazing included. With the
                    # opening and the doors below, the settings work out the
                    # route for choices that are not saved yet.
                    "windows_drawn": opening.drawn,
                    # Windows drawn, but all of them fixed glazing, while the
                    # room follows the floor plan for its window.
                    "fixed_only": opening.drawn > 0
                    and opening.count == 0
                    and str((settings["rooms"].get(room_id) or {}).get("window_mode") or "auto") == "auto",
                    "opening_area_m2": round(opening.area_m2, 2),
                    "has_window": route.has_window,
                    # Whether a window opens there when the room follows the
                    # plan: only such a room can air another one.
                    "auto_opens": opens_by_plan[room_id],
                    "via": list(route.via),
                    "via_names": [names[other] for other in route.via],
                    "route_source": route.source,
                    "route_missing": route.missing,
                    "route_windows": 0 if route.missing else route_opening.count,
                    "route_doors": route.doors_away,
                    # Rooms a door leads to: the likely ones to air through.
                    "door_neighbours": neighbours.get(room_id, []),
                    "area_contacts": area_window_entities(hass, room.get("haAreaId")) if admin else [],
                },
            }
        )

    return {
        "settings": {key: value for key, value in settings.items() if key != "rooms"},
        "rooms": rooms,
        "outdoor": dict(coordinator.outdoor) if coordinator else {},
        "available": bool(coordinator and coordinator.last_update_success),
        # Phones the last message could not be sent to, for the dashboard and
        # the settings.
        "failed_phones": coordinator.failed_phones(
            mobile_notify_services(hass), settings["notify"]
        )
        if coordinator and admin
        else [],
        "options": {
            "weather_entities": [
                {"entity_id": state.entity_id, "name": _name(hass, state.entity_id)}
                for state in hass.states.async_all("weather")
            ],
            "detected_weather_entity": find_weather_entity(hass),
            "notify_services": mobile_notify_services(hass),
            "phone_names": phone_names(hass),
            "phones_linked": phones_linked(hass),
            "contacts": _contact_options(hass),
        }
        if admin
        else {
            "weather_entities": [],
            "detected_weather_entity": None,
            "notify_services": [],
            "phone_names": {},
            "phones_linked": None,
            "contacts": [],
        },
    }


async def _apply(hass: HomeAssistant) -> None:
    """Let entities and the coordinator pick up changed settings."""
    async_dispatcher_send(hass, SIGNAL_AIR_CHANGED)
    coordinator = _coordinator(hass)
    if coordinator is not None:
        await coordinator.async_refresh()


@websocket_api.websocket_command({vol.Required("type"): "smarthomeshop/air"})
@callback
def ws_get_air(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Return the air advice of every room and its settings."""
    connection.send_result(msg["id"], air_overview(hass, connection.user.is_admin))


def _merged(current: Any, new: Any, base: Any) -> Any:
    """Return `new` where it differs from `base`, else what is stored now.

    `base` is what the save started from. A setting it left as it was keeps
    the value a save in the meantime gave it; nested settings are merged
    field by field, a list as a whole.
    """
    if isinstance(current, dict) and isinstance(new, dict) and isinstance(base, dict):
        merged = dict(current)
        for key, value in new.items():
            merged[key] = (
                _merged(current[key], value, base.get(key)) if key in current else value
            )
        return merged
    return current if new == base else new


_TOO_MANY = "More rooms, contacts or phones were chosen than can be kept."
_VIA_CLOSED = "A room ticked to air another room through has no window that opens."


class _ViaClosed(Exception):
    """A save would tick a room to air through that has no window that opens."""

    def __init__(self, pairs: set[tuple[str, str]]) -> None:
        super().__init__()
        # Each room with the room ticked for it, in a fixed order.
        self.pairs = sorted(pairs)


def _check_routes(
    store, before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]
) -> None:
    """Refuse a save that adds such a choice; ones the floor plan made stay shown."""
    rooms = [room for room in store.get_rooms() if room.get("id")]
    added = closed_routes(rooms, after) - closed_routes(rooms, before)
    if added:
        raise _ViaClosed(added)


async def _save_settings(
    store, connection, msg: dict[str, Any], change: Callable[[dict[str, Any]], dict[str, Any]]
) -> bool:
    """Store the changed settings, or answer save_failed and keep the ones that run.

    The change is made to the settings as the save before it left them.
    """
    try:
        await store.async_update_air_settings(change)
    except _ViaClosed as refused:
        # With the rooms it is about. The settings that sent it may not know
        # them: the room ticked there can have lost its window in a save
        # from another dialog in the meantime.
        answer = websocket_api.error_message(msg["id"], "via_closed", _VIA_CLOSED)
        answer["error"]["rooms"] = [
            {"room_id": room_id, "via_room_id": other} for room_id, other in refused.pairs
        ]
        connection.send_message(answer)
        return False
    except Exception:
        LOGGER.exception("Failed to save the air advice settings")
        connection.send_error(msg["id"], "save_failed", "The air advice settings could not be saved.")
        return False
    return True


@websocket_api.websocket_command(
    {
        vol.Required("type"): "smarthomeshop/air/settings",
        vol.Required("settings"): dict,
        vol.Optional("rooms"): {str: dict},
        # The settings as the dialog loaded them: only what differs from
        # them is changed, so a save from another dialog in the meantime
        # keeps its changes.
        vol.Optional("base"): {
            vol.Optional("settings"): dict,
            vol.Optional("rooms"): {str: dict},
        },
    }
)
@websocket_api.async_response
async def ws_set_air_settings(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Save the settings of the home and, in the same go, of changed rooms.

    Everything is checked before anything is stored, so a save either keeps
    every change or none. Rooms that are not named keep their settings.
    """
    if not connection.user.is_admin:
        connection.send_error(msg["id"], "unauthorized", "Administrator required")
        return
    store = hass.data[DOMAIN]["store"]
    changed = msg.get("rooms") or {}
    if any(store.get_room(room_id) is None for room_id in changed):
        connection.send_error(msg["id"], "not_found", "Room not found")
        return
    if too_many(msg["settings"], changed):
        connection.send_error(msg["id"], "too_many", _TOO_MANY)
        return

    base = msg.get("base")

    def change(current: dict[str, Any]) -> dict[str, Any]:
        rooms = dict(current["rooms"])
        base_rooms = (base or {}).get("rooms") or {}
        for room_id, room_settings in changed.items():
            if room_id in base_rooms:
                room_settings = _merged(
                    rooms.get(room_id) or default_room_air_settings(),
                    room_settings,
                    base_rooms[room_id],
                )
            rooms[room_id] = normalise_room_air_settings(room_settings)
        home = msg["settings"]
        if base is not None and "settings" in base:
            home = _merged(
                {key: value for key, value in current.items() if key != "rooms"},
                home,
                base["settings"],
            )
        _check_routes(store, current["rooms"], rooms)
        return {**home, "rooms": rooms}

    if not await _save_settings(store, connection, msg, change):
        return
    await _apply(hass)
    connection.send_result(msg["id"], air_overview(hass, connection.user.is_admin))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "smarthomeshop/air/room",
        vol.Required("room_id"): str,
        vol.Required("settings"): dict,
    }
)
@websocket_api.async_response
async def ws_set_air_room(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Save the air advice settings of one room."""
    if not connection.user.is_admin:
        connection.send_error(msg["id"], "unauthorized", "Administrator required")
        return
    store = hass.data[DOMAIN]["store"]
    if store.get_room(msg["room_id"]) is None:
        connection.send_error(msg["id"], "not_found", "Room not found")
        return
    if too_many(rooms={msg["room_id"]: msg["settings"]}):
        connection.send_error(msg["id"], "too_many", _TOO_MANY)
        return

    def change(current: dict[str, Any]) -> dict[str, Any]:
        rooms = {**current["rooms"], msg["room_id"]: normalise_room_air_settings(msg["settings"])}
        _check_routes(store, current["rooms"], rooms)
        return {**current, "rooms": rooms}

    if not await _save_settings(store, connection, msg, change):
        return
    await _apply(hass)
    connection.send_result(msg["id"], air_overview(hass, connection.user.is_admin))


def _card_rooms(coordinator: AirAdviceCoordinator, msg: dict[str, Any]) -> list[str]:
    """The rooms a button on a card acts for: the request now, as far as the card named it.

    A room that joined the request after the card was drawn (or was paused
    with it on another screen) is left alone: the card did not say so. A room
    that left it since is not acted for either.
    """
    rooms = coordinator.asked_with(msg["room_id"])
    if "room_ids" not in msg:
        return rooms
    named = {msg["room_id"], *msg["room_ids"]}
    return [room_id for room_id in rooms if room_id in named]


@websocket_api.websocket_command(
    {
        vol.Required("type"): "smarthomeshop/air/mark_aired",
        vol.Required("room_id"): str,
        # The other rooms the card said its buttons count for.
        vol.Optional("room_ids"): [str],
    }
)
@websocket_api.async_response
async def ws_mark_aired(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Record that a room was aired."""
    coordinator = _coordinator(hass)
    if coordinator is None:
        connection.send_error(msg["id"], "not_ready", "Air advice is not running")
        return
    if not coordinator.has_advice(msg["room_id"]):
        # Its advice was turned off in the meantime: the rooms it was paused
        # or asked with are not recorded in its name.
        connection.send_error(msg["id"], "not_found", "Room not found")
        return
    try:
        # For every room the request asked to air with it.
        done = await coordinator.async_mark_aired(_card_rooms(coordinator, msg))
    except WindowStillOpen:
        # The window is still open: that airing is recorded automatically once it closes.
        connection.send_error(msg["id"], "window_open", "The window is still open")
        return
    if not done:
        connection.send_error(msg["id"], "not_found", "Room not found")
        return
    # The rooms that were recorded: one with its window still open is not.
    connection.send_result(msg["id"], {**air_overview(hass, connection.user.is_admin), "changed": done})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "smarthomeshop/air/end_airing",
        vol.Required("room_id"): str,
        vol.Optional("aired", default=True): bool,
        # When the airing on the card began: another airing is left alone.
        vol.Optional("started"): str,
        # The other rooms the card said Window is closed counts for.
        vol.Optional("room_ids"): [str],
    }
)
@websocket_api.async_response
async def ws_end_airing(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """End a recognised airing: the window is closed, or there was no airing."""
    coordinator = _coordinator(hass)
    if coordinator is None:
        connection.send_error(msg["id"], "not_ready", "Air advice is not running")
        return
    try:
        ended = await coordinator.async_end_airing(
            msg["room_id"], msg["aired"], msg.get("started"), msg.get("room_ids")
        )
    except WindowStillOpen:
        # A window contact reports it open right now: the airing goes on.
        connection.send_error(msg["id"], "window_open", "The window is still open")
        return
    except AiringGoesOn:
        # A window contact reported this airing since the card was shown.
        connection.send_error(msg["id"], "airing_goes_on", "A window contact reported this airing")
        return
    if not ended:
        connection.send_error(msg["id"], "not_found", "No airing in this room")
        return
    # The rooms whose airing ended: also those aired through the same window.
    connection.send_result(msg["id"], {**air_overview(hass, connection.user.is_admin), "changed": ended})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "smarthomeshop/air/snooze",
        vol.Optional("room_id"): str,
        vol.Optional("hours", default=1): vol.All(
            vol.Coerce(float), vol.Range(min=0, max=24)
        ),
        # For this room alone, not for the request it is in: the own
        # reminders of a room whose window a request needs.
        vol.Optional("alone", default=False): bool,
        # The other rooms the card said its buttons count for.
        vol.Optional("room_ids"): [str],
    }
)
@websocket_api.async_response
async def ws_snooze_air(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Keep the advice quiet for a while; zero hours ends the pause."""
    coordinator = _coordinator(hass)
    if coordinator is None:
        connection.send_error(msg["id"], "not_ready", "Air advice is not running")
        return
    if msg.get("room_id") and not coordinator.has_advice(msg["room_id"]):
        connection.send_error(msg["id"], "not_found", "No room with air advice to pause")
        return
    # A pause is for every room the request asked to air with it.
    room_ids = (
        ([msg["room_id"]] if msg.get("alone") else _card_rooms(coordinator, msg))
        if msg.get("room_id")
        else None
    )
    done = await coordinator.async_snooze(room_ids, msg["hours"], pressed=msg.get("room_id"))
    if not done:
        connection.send_error(msg["id"], "not_found", "No room with air advice to pause")
        return
    connection.send_result(msg["id"], {**air_overview(hass, connection.user.is_admin), "changed": done})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "smarthomeshop/air/reset_learning",
        vol.Optional("room_id"): str,
    }
)
@websocket_api.async_response
async def ws_reset_air_learning(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Forget what rooms learned about themselves."""
    if not connection.user.is_admin:
        connection.send_error(msg["id"], "unauthorized", "Administrator required")
        return
    coordinator = _coordinator(hass)
    if coordinator is None:
        connection.send_error(msg["id"], "not_ready", "Air advice is not running")
        return
    done = await coordinator.async_reset_learning([msg["room_id"]] if msg.get("room_id") else None)
    if msg.get("room_id") and not done:
        # Never followed: there is nothing to forget.
        connection.send_error(msg["id"], "not_found", "Nothing learned for this room yet")
        return
    connection.send_result(msg["id"], air_overview(hass, connection.user.is_admin))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "smarthomeshop/air/test_notify",
        vol.Optional("notify"): dict,
    }
)
@websocket_api.async_response
async def ws_test_notify(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Send a test message with the notification settings on screen."""
    if not connection.user.is_admin:
        connection.send_error(msg["id"], "unauthorized", "Administrator required")
        return
    coordinator = _coordinator(hass)
    if coordinator is None:
        connection.send_error(msg["id"], "not_ready", "Air advice is not running")
        return
    store = hass.data[DOMAIN]["store"]
    notify = store.get_air_settings()["notify"]
    if isinstance(msg.get("notify"), dict):
        # Settings not saved yet are checked the same way as when saving.
        notify = normalise_air_settings({"notify": msg["notify"]})["notify"]
    connection.send_result(msg["id"], await coordinator.async_test_notification(notify))


@callback
def async_register_air_websocket(hass: HomeAssistant) -> None:
    """Register the air advice commands."""
    for command in (
        ws_get_air,
        ws_set_air_settings,
        ws_set_air_room,
        ws_mark_aired,
        ws_end_airing,
        ws_snooze_air,
        ws_reset_air_learning,
        ws_test_notify,
    ):
        websocket_api.async_register_command(hass, command)
