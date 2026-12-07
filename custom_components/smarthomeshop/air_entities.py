"""The air advice of every room as Home Assistant entities.

They hang on the same room device as the combined occupancy and climate
entities, and come and go with the rooms and with the air advice being
switched on or off. Switched off, they stay in the entity registry, so a
name, entity ID or sensor someone enabled is still there when it comes back.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.button import ButtonEntity
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .air_advice import STATES, routine_close
from .air_runtime import AIR_ADVICE_COORDINATOR, AirAdviceCoordinator, window_needed
from .const import DOMAIN, MANUFACTURER, SIGNAL_AIR_CHANGED, SIGNAL_ROOMS_CHANGED
from .room_entities import _remove_entity_from_registry, _remove_room_device_if_orphaned

GRAMS_PER_CUBIC_METRE = "g/m³"
# "unknown" is how Home Assistant itself shows a sensor without a value.
# "airing_time_over" is only shown here: the clock ended an airing whose
# sensors went quiet, so nobody knows the air is fresh.
# "window_needed": fine itself, but a request needs its window for the rooms
# aired through it. "time_to_close": the window closes as planned, at the
# time or limit of the airing, or once the outdoor air no longer dries the
# room. "paused": a request held back by paused reminders. "check_window":
# an airing to cool down whose temperature is not reported any more.
# "co2_fine" and "humidity_fine": nothing to do, but the room is judged on
# one of the two only. The air as a whole is called fine when both its CO2
# and its humidity are judged: a humidity is not judged without a
# temperature, and an estimate that stands still is no verdict on the CO2.
# Shown as states of their own, so the entity says what the panel says.
ADVICE_OPTIONS = [state for state in STATES if state != "unknown"] + [
    "airing_time_over",
    "cool_enough",
    "air_when_cooler",
    "window_needed",
    "time_to_close",
    "paused",
    "check_window",
    "co2_fine",
    "humidity_fine",
]
MOULD_OPTIONS = ["low", "raised", "high"]


def _air_when_cooler(advice: dict[str, Any]) -> bool:
    """To cool down while the outdoor temperature is unknown: a hint, no request."""
    return (
        advice.get("state") == "air"
        and advice.get("reason") == "cooling"
        and advice.get("outdoor_temperature") is None
        and advice.get("minutes") is None
    )


def _paused(advice: dict[str, Any]) -> bool:
    """Paused reminders hold back a request of this room, or of the rooms paused with it."""
    until = _timestamp(advice.get("snoozed_until"))
    if until is None or until <= dt_util.utcnow():
        return False
    state = advice.get("state")
    if state in ("air", "air_briefly"):
        # A hint for once it is cooler outside sends no reminders to pause.
        return not _air_when_cooler(advice)
    return bool(advice.get("paused_request")) and state in ("ok", "unknown", "keep_closed", "wait")


def _advice_state(advice: dict[str, Any]) -> str | None:
    if window_needed(advice):
        # As on its card: open the window here for the rooms behind it.
        return "window_needed"
    if _paused(advice):
        return "paused"
    state = advice.get("state")
    if state == "unknown":
        return None
    if state == "close_window" and routine_close(
        advice.get("close_reason"), advice.get("airing")
    ):
        # Closing as planned is routine; a room that cooled down too far,
        # or a window that was left open, is asked to close in so many
        # words.
        return "time_to_close"
    airing = advice.get("airing") or {}
    if state == "aired_enough" and airing.get("cool_unknown"):
        # Cooling, and nothing tells any more when the room is cool enough.
        return "check_window"
    if state == "aired_enough" and (airing.get("unmeasured") or airing.get("timed")):
        return "airing_time_over"
    if state == "aired_enough" and airing.get("cooling"):
        # An airing to cool the room, ended on its temperature.
        return "cool_enough"
    if state == "warming_up" and advice.get("warm_up_via"):
        # A room without a window waits while the room it is aired through
        # warms up: it is not warming up itself (`warm_up_rooms` says which).
        return "wait"
    if _air_when_cooler(advice):
        # Also while its reminders are paused.
        return "air_when_cooler"
    if state == "ok":
        # As on its card: the air as a whole is only called fine when both
        # are judged. An estimate that stands still is no verdict on the
        # CO2, and a humidity is not judged without a temperature.
        co2 = advice.get("co2") is not None and not advice.get("co2_standing")
        humidity = advice.get("humidity") is not None and advice.get("temperature") is not None
        if not co2:
            return "humidity_fine"
        if not humidity:
            return "co2_fine"
    shared = advice.get("shared") or {}
    own = advice.get("minutes")
    if (
        state == "air_briefly"
        and own is not None
        and (shared.get("minutes") is not None or shared.get("cooling"))
        and (shared.get("minutes") is None or shared["minutes"] > own)
    ):
        # The one request at a shared window airs this room longer, as the
        # card, Live Home and the message say: not a brief airing.
        return "air"
    return state


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


@dataclass(frozen=True)
class AirSensor:
    """One sensor of a room's air advice."""

    key: str
    value: Callable[[dict[str, Any]], Any]
    device_class: SensorDeviceClass | None = None
    unit: str | None = None
    state_class: SensorStateClass | None = SensorStateClass.MEASUREMENT
    options: list[str] | None = None
    attributes: tuple[str, ...] = ()
    diagnostic: bool = False
    enabled: bool = True
    # Kept while the room has no measurements, like the time it was last aired.
    lasting: bool = False
    # Also known while the room has no measurements of its own: the window a
    # request needs here, or an airing that follows the time of its request.
    shared: bool = False


AIR_SENSORS: tuple[AirSensor, ...] = (
    AirSensor(
        "air_advice",
        _advice_state,
        device_class=SensorDeviceClass.ENUM,
        state_class=None,
        options=ADVICE_OPTIONS,
        attributes=(
            "reason", "effect", "blocked", "limited_by", "minutes", "humidity_after",
            "has_window", "via_names", "co2_estimated", "outdoor_humidity_assumed",
            "warm_up_minutes", "warm_up_rooms", "shared_minutes", "close_reason",
            "snoozed_until",
        ),
        shared=True,
    ),
    # The values below explain the advice. They are there for automations and
    # graphs, so they start switched off to keep the room device tidy.
    AirSensor("air_need", lambda advice: advice.get("need"), unit=PERCENTAGE,
              attributes=("scores", "reason"), enabled=False),
    AirSensor(
        "air_minutes",
        lambda advice: advice.get("minutes"),
        device_class=SensorDeviceClass.DURATION,
        unit=UnitOfTime.MINUTES,
        attributes=("limited_by", "shared_minutes"),
        enabled=False,
    ),
    AirSensor(
        "air_absolute_humidity",
        lambda advice: advice.get("absolute_humidity"),
        unit=GRAMS_PER_CUBIC_METRE,
        attributes=("outdoor_absolute_humidity", "effect"),
        enabled=False,
    ),
    AirSensor(
        "air_dew_point",
        lambda advice: advice.get("dew_point"),
        device_class=SensorDeviceClass.TEMPERATURE,
        unit=UnitOfTemperature.CELSIUS,
        enabled=False,
    ),
    AirSensor(
        "air_surface_humidity",
        lambda advice: advice.get("surface_humidity"),
        unit=PERCENTAGE,
        attributes=("surface_temperature", "mould_level"),
        enabled=False,
    ),
    AirSensor(
        "air_mould_risk",
        lambda advice: advice.get("mould_level"),
        device_class=SensorDeviceClass.ENUM,
        state_class=None,
        options=MOULD_OPTIONS,
        attributes=("surface_humidity_day", "surface_humidity", "surface_temperature"),
    ),
    AirSensor(
        "air_last_aired",
        lambda advice: _timestamp(advice.get("last_aired")),
        device_class=SensorDeviceClass.TIMESTAMP,
        state_class=None,
        lasting=True,
    ),
    AirSensor(
        "air_next_airing",
        lambda advice: _timestamp(advice.get("next_airing")),
        device_class=SensorDeviceClass.TIMESTAMP,
        state_class=None,
    ),
    AirSensor(
        "air_time_today",
        lambda advice: advice.get("minutes_today"),
        device_class=SensorDeviceClass.DURATION,
        unit=UnitOfTime.MINUTES,
        state_class=SensorStateClass.TOTAL_INCREASING,
        lasting=True,
        enabled=False,
    ),
    AirSensor(
        "air_count_today",
        lambda advice: advice.get("airings_today"),
        state_class=SensorStateClass.TOTAL_INCREASING,
        lasting=True,
        enabled=False,
    ),
    AirSensor(
        "air_exchange_time",
        lambda advice: advice.get("time_constant"),
        device_class=SensorDeviceClass.DURATION,
        unit=UnitOfTime.MINUTES,
        attributes=("learned", "model", "volume_m3", "opening_area_m2"),
        diagnostic=True,
    ),
    AirSensor(
        "air_outdoor_absolute_humidity",
        lambda advice: advice.get("outdoor_absolute_humidity"),
        unit=GRAMS_PER_CUBIC_METRE,
        diagnostic=True,
        enabled=False,
    ),
)


class _AirEntity(CoordinatorEntity[AirAdviceCoordinator]):
    """What every air advice entity of a room shares."""

    _attr_has_entity_name = True
    # Entities that still mean something without current measurements.
    _lasting = False

    def __init__(
        self, coordinator: AirAdviceCoordinator, room: dict[str, Any], key: str
    ) -> None:
        super().__init__(coordinator)
        self._room = dict(room)
        self._room_id = str(room["id"])
        self._attr_unique_id = f"{DOMAIN}_room_{self._room_id}_{key}"
        self._attr_translation_key = key

    def update_room(self, room: dict[str, Any]) -> None:
        """Take over a rename without replacing the entity."""
        self._room = dict(room)
        if self.hass is not None:
            self.async_write_ha_state()

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, f"room:{self._room_id}")},
            name=str(self._room.get("name") or "Room"),
            manufacturer=MANUFACTURER,
            model="Multi-sensor room",
        )

    @property
    def _advice(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get(self._room_id, {})

    @property
    def available(self) -> bool:
        if not self.coordinator.last_update_success or not self._advice:
            return False
        return self._lasting or bool(self._advice.get("available"))


class SmartHomeShopAirSensor(_AirEntity, SensorEntity):
    """One value of a room's air advice."""

    # These change with every update and say little in the history.
    _unrecorded_attributes = frozenset({"model", "scores"})

    def __init__(
        self,
        coordinator: AirAdviceCoordinator,
        room: dict[str, Any],
        description: AirSensor,
    ) -> None:
        super().__init__(coordinator, room, description.key)
        self._description = description
        self._lasting = description.lasting
        self._attr_device_class = description.device_class
        self._attr_native_unit_of_measurement = description.unit
        self._attr_state_class = description.state_class
        self._attr_options = description.options
        self._attr_entity_registry_enabled_default = description.enabled
        if description.diagnostic:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self) -> bool:
        if super().available:
            return True
        advice = self._advice
        return bool(
            self._description.shared
            and self.coordinator.last_update_success
            and advice
            and (window_needed(advice) or advice.get("airing"))
        )

    @property
    def native_value(self) -> Any:
        return self._description.value(self._advice)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {key: self._advice.get(key) for key in self._description.attributes}


class SmartHomeShopAirRecommendedBinarySensor(_AirEntity, BinarySensorEntity):
    """On while the room asks to be aired and opening a window helps."""

    _unrecorded_attributes = frozenset({"need"})

    def __init__(self, coordinator: AirAdviceCoordinator, room: dict[str, Any]) -> None:
        super().__init__(coordinator, room, "air_recommended")

    @property
    def is_on(self) -> bool:
        return self._advice.get("recommended") is True

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        advice = self._advice
        return {
            key: advice.get(key)
            for key in (
                "state", "reason", "minutes", "need", "effect", "via_names",
                "recommended_since", "snoozed_until",
            )
        }


class SmartHomeShopAiringBinarySensor(_AirEntity, BinarySensorEntity):
    """On while the room is being aired."""

    _lasting = True

    def __init__(self, coordinator: AirAdviceCoordinator, room: dict[str, Any]) -> None:
        super().__init__(coordinator, room, "air_in_progress")

    @property
    def is_on(self) -> bool:
        return self._advice.get("airing") is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        airing = self._advice.get("airing") or {}
        return {
            "window_entities": self._advice.get("window_entities"),
            **{
                key: airing.get(key)
                for key in (
                    "source", "started", "elapsed_minutes", "planned_minutes",
                    "remaining_minutes", "replaced", "cooled",
                    # Past its planned time; then also whether the minutes
                    # are those until the window closes for the warmth,
                    # whether too little fresh air comes in for who is in
                    # the room (no minutes then), and whether opening the
                    # window wider would help, whatever the minutes are.
                    "extended", "closes_first", "unreachable", "open_wider",
                    # No minutes, and the readings show a window that ends
                    # the airing once nearly all of the air is replaced
                    # (95%): `replaced` then tells how far along it is.
                    "settles",
                    # Past the planned time and not fresh. It stays on once
                    # the window is to close: the heating season ended this
                    # airing, nobody forgot the window. For a room that is
                    # fresh itself, the rooms at its window that are not.
                    "unfinished", "unfinished_for",
                )
            },
        }


class SmartHomeShopMarkAiredButton(_AirEntity, ButtonEntity):
    """Say that the room was aired, for rooms without a window contact."""

    _lasting = True

    def __init__(self, coordinator: AirAdviceCoordinator, room: dict[str, Any]) -> None:
        super().__init__(coordinator, room, "air_mark_aired")

    async def async_press(self) -> None:
        # For every room the request asks to air with it, as on the card.
        await self.coordinator.async_mark_aired(self.coordinator.asked_with(self._room_id))


def _build_sensors(
    coordinator: AirAdviceCoordinator, room: dict[str, Any]
) -> dict[str, Entity]:
    return {
        description.key: SmartHomeShopAirSensor(coordinator, room, description)
        for description in AIR_SENSORS
    }


def _build_binary_sensors(
    coordinator: AirAdviceCoordinator, room: dict[str, Any]
) -> dict[str, Entity]:
    return {
        "air_recommended": SmartHomeShopAirRecommendedBinarySensor(coordinator, room),
        "air_in_progress": SmartHomeShopAiringBinarySensor(coordinator, room),
    }


def _build_buttons(
    coordinator: AirAdviceCoordinator, room: dict[str, Any]
) -> dict[str, Entity]:
    return {"air_mark_aired": SmartHomeShopMarkAiredButton(coordinator, room)}


_BUILDERS: dict[str, Callable[[AirAdviceCoordinator, dict[str, Any]], dict[str, Entity]]] = {
    "sensor": _build_sensors,
    "binary_sensor": _build_binary_sensors,
    "button": _build_buttons,
}
# The entities each platform gives a room, to clear a deleted room's entities
# that were kept while its advice was off.
_KEYS: dict[str, tuple[str, ...]] = {
    "sensor": tuple(description.key for description in AIR_SENSORS),
    "binary_sensor": ("air_recommended", "air_in_progress"),
    "button": ("air_mark_aired",),
}


def _room_ids(store: Any) -> set[str]:
    return {str(room["id"]) for room in store.get_rooms() if room.get("id")}


def air_rooms(store: Any) -> dict[str, dict[str, Any]]:
    """Return the rooms that get air advice entities."""
    settings = store.get_air_settings()
    if not settings["enabled"]:
        return {}
    return {
        str(room["id"]): room
        for room in store.get_rooms()
        if room.get("id")
        and settings["rooms"].get(str(room["id"]), {}).get("enabled", True)
    }


@callback
def setup_air_entities(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    initial_entities: list[Any],
    platform: str,
) -> None:
    """Add the air advice entities of one platform and keep them in step."""
    coordinator = hass.data.get(DOMAIN, {}).get(AIR_ADVICE_COORDINATOR)
    store = hass.data.get(DOMAIN, {}).get("store")
    if not isinstance(coordinator, AirAdviceCoordinator) or store is None:
        return
    build = _BUILDERS[platform]
    known: dict[tuple[str, str], Entity] = {}
    present = _room_ids(store)

    @callback
    def _sync() -> None:
        nonlocal present
        rooms = air_rooms(store)
        existing = _room_ids(store)
        new: list[Entity] = []
        for room_id, room in rooms.items():
            if any(key[0] == room_id for key in known):
                for key, entity in known.items():
                    if key[0] == room_id:
                        entity.update_room(room)  # type: ignore[attr-defined]
                continue
            for name, entity in build(coordinator, room).items():
                known[(room_id, name)] = entity
                new.append(entity)
        if new:
            async_add_entities(new)
        for key in list(known):
            if key[0] in rooms:
                continue
            entity = known.pop(key)
            if entity.hass is None:
                # Never added (switched off in its entity settings): nothing
                # to remove here; for a deleted room its entry goes below.
                continue
            if key[0] in existing:
                # The advice is off for this room or the home: the entity goes,
                # its registry entry stays (shown as unavailable).
                hass.async_create_task(entity.async_remove())
                continue
            hass.async_create_task(entity.async_remove(force_remove=True))
        for room_id in present - existing:
            # A deleted room: its entities go for good, also the ones kept
            # while its advice was off.
            for name in _KEYS[platform]:
                _remove_entity_from_registry(hass, platform, f"{DOMAIN}_room_{room_id}_{name}")
            _remove_room_device_if_orphaned(hass, room_id)
        present = existing

    for room_id, room in air_rooms(store).items():
        for name, entity in build(coordinator, room).items():
            known[(room_id, name)] = entity
            initial_entities.append(entity)
    for signal in (SIGNAL_ROOMS_CHANGED, SIGNAL_AIR_CHANGED):
        config_entry.async_on_unload(async_dispatcher_connect(hass, signal, _sync))
