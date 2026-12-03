"""Button platform for SmartHomeShop.io integration."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .air_entities import setup_air_entities
from .room_entities import claim_room_host
from .sensor import adopt_account_entities


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up SmartHomeShop buttons."""
    entities: list[ButtonEntity] = []

    # Room entities live on one config entry; see the sensor platform.
    if claim_room_host(hass, config_entry):
        setup_air_entities(hass, config_entry, async_add_entities, entities, "button")
        adopt_account_entities(hass, config_entry, "button", entities)

    async_add_entities(entities)
