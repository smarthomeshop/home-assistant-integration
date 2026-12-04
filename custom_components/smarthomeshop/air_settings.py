"""The settings of the room air advice, as they are stored."""

from __future__ import annotations

import re
from typing import Any

from .air_advice import AirSettings

# How well the outer walls keep the cold out, as the temperature factor of
# their weakest spot. The limit for new homes in the Netherlands is 0.65.
INSULATION_FACTORS = {
    "poor": 0.55,
    "average": 0.7,
    "good": 0.8,
    "new": 0.85,
}
HEATING_MODES = ("auto", "on", "off", "entity")
NOTIFY_TARGETS = ("home", "all", "services")
WINDOW_MODES = ("auto", "window", "none")
# Window contacts: from the Home Assistant area, chosen by hand, or none at all.
CONTACT_MODES = ("auto", "chosen", "none")

_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_ENTITY = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
_SERVICE = re.compile(r"^[a-z0-9_]+$")


def default_air_settings() -> dict[str, Any]:
    """Return the settings a home starts with."""
    return {
        "enabled": True,
        "outdoor": {
            "weather_entity": None,
            "temperature_entity": None,
            "humidity_entity": None,
        },
        "heating": {"mode": "auto", "below": 15.0, "entity": None},
        "humidity_target": 60.0,
        "insulation": "average",
        "max_temperature_drop": 2.0,
        "notify": {
            "enabled": False,
            "targets": "home",
            "services": [],
            "quiet_start": "22:00",
            "quiet_end": "07:00",
            "cooldown_minutes": 120,
            "recommend": True,
            "enough": True,
            "close": True,
        },
        "rooms": {},
    }


def default_room_air_settings() -> dict[str, Any]:
    """Return the settings a room starts with."""
    return {
        "enabled": True,
        "window_entities": [],
        "contact_mode": "auto",
        "window_mode": "auto",
        "via_room_ids": [],
        "humidity_target": None,
    }


def _number(value: Any, low: float, high: float, fallback: float | None) -> Any:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    if value != value:  # NaN
        return fallback
    return min(high, max(low, float(value)))


def _entity(value: Any) -> str | None:
    return value if isinstance(value, str) and _ENTITY.match(value) else None


def _entities(value: Any, limit: int = 12) -> list[str]:
    if not isinstance(value, list):
        return []
    found: list[str] = []
    for item in value:
        if _entity(item) and item not in found:
            found.append(item)
    return found[:limit]


def _time(value: Any, fallback: str) -> str:
    return value if isinstance(value, str) and _TIME.match(value) else fallback


def _choice(value: Any, options: tuple[str, ...] | dict[str, Any], fallback: str) -> str:
    return value if isinstance(value, str) and value in options else fallback


def normalise_room_air_settings(raw: Any) -> dict[str, Any]:
    """Return the stored settings of one room, complete and valid."""
    room = default_room_air_settings()
    if not isinstance(raw, dict):
        return room
    room["enabled"] = raw.get("enabled") is not False
    room["window_entities"] = _entities(raw.get("window_entities"))
    # Settings from before the choice existed: contacts that were ticked
    # meant chosen ones.
    room["contact_mode"] = _choice(
        raw.get("contact_mode"),
        CONTACT_MODES,
        "chosen" if room["window_entities"] else "auto",
    )
    room["window_mode"] = _choice(raw.get("window_mode"), WINDOW_MODES, "auto")
    via = raw.get("via_room_ids")
    room["via_room_ids"] = (
        [str(item) for item in via if isinstance(item, str) and item][:6]
        if isinstance(via, list)
        else []
    )
    room["humidity_target"] = _number(raw.get("humidity_target"), 40, 75, None)
    return room


def normalise_air_settings(raw: Any) -> dict[str, Any]:
    """Return stored settings with every value present and valid."""
    settings = default_air_settings()
    if not isinstance(raw, dict):
        return settings
    settings["enabled"] = raw.get("enabled") is not False

    outdoor = raw.get("outdoor") if isinstance(raw.get("outdoor"), dict) else {}
    for key in settings["outdoor"]:
        settings["outdoor"][key] = _entity(outdoor.get(key))

    heating = raw.get("heating") if isinstance(raw.get("heating"), dict) else {}
    settings["heating"] = {
        "mode": _choice(heating.get("mode"), HEATING_MODES, "auto"),
        "below": _number(heating.get("below"), 5, 25, 15.0),
        "entity": _entity(heating.get("entity")),
    }

    settings["humidity_target"] = _number(raw.get("humidity_target"), 40, 75, 60.0)
    settings["insulation"] = _choice(raw.get("insulation"), INSULATION_FACTORS, "average")
    settings["max_temperature_drop"] = _number(
        raw.get("max_temperature_drop"), 0.5, 6, 2.0
    )

    notify = raw.get("notify") if isinstance(raw.get("notify"), dict) else {}
    services = notify.get("services")
    settings["notify"] = {
        "enabled": notify.get("enabled") is True,
        "targets": _choice(notify.get("targets"), NOTIFY_TARGETS, "home"),
        "services": [
            item
            for item in (services if isinstance(services, list) else [])
            if isinstance(item, str) and _SERVICE.match(item)
        ][:12],
        "quiet_start": _time(notify.get("quiet_start"), "22:00"),
        "quiet_end": _time(notify.get("quiet_end"), "07:00"),
        "cooldown_minutes": int(_number(notify.get("cooldown_minutes"), 15, 720, 120)),
        "recommend": notify.get("recommend") is not False,
        "enough": notify.get("enough") is not False,
        "close": notify.get("close") is not False,
    }

    rooms = raw.get("rooms") if isinstance(raw.get("rooms"), dict) else {}
    settings["rooms"] = {
        str(room_id): normalise_room_air_settings(room)
        for room_id, room in rooms.items()
        if isinstance(room, dict)
    }
    return settings


def advice_limits(settings: dict[str, Any], room_id: str | None = None) -> AirSettings:
    """Return the limits the advice of one room works with."""
    target = settings["humidity_target"]
    room = settings["rooms"].get(room_id or "", {})
    if room.get("humidity_target") is not None:
        target = room["humidity_target"]
    return AirSettings(
        humidity_target=target,
        temperature_factor=INSULATION_FACTORS[settings["insulation"]],
        max_temperature_drop=settings["max_temperature_drop"],
    )


def in_quiet_hours(now_minutes: int, quiet_start: str, quiet_end: str) -> bool:
    """Tell whether a time of day, in minutes after midnight, is a quiet one."""
    start = _minutes(quiet_start)
    end = _minutes(quiet_end)
    if start == end:
        return False
    if start < end:
        return start <= now_minutes < end
    return now_minutes >= start or now_minutes < end


def _minutes(value: str) -> int:
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)
