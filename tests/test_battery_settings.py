"""The settings the battery page saves must reach the planner unchanged."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import voluptuous as vol

from custom_components.smarthomeshop import websocket_api
from custom_components.smarthomeshop.battery_planner import (
    BATTERY_ACTIONS,
    available_battery_actions,
)
from custom_components.smarthomeshop.const import DOMAIN
from custom_components.smarthomeshop.websocket_api import (
    _BATTERY_SCHEMA,
    ws_get_battery_plan,
    ws_set_battery,
    ws_set_energy_sources,
)


def test_the_follow_settings_are_stored() -> None:
    saved = _BATTERY_SCHEMA(
        {
            "enabled": True,
            "execution_mode": "automatic",
            "control_kind": "number",
            "control_entity": "number.battery",
            "follow_house": True,
            "allow_grid_discharge": True,
            "self_use_option": None,
            "unknown": 1,
        }
    )
    assert "unknown" not in saved
    assert available_battery_actions(saved) == BATTERY_ACTIONS


def test_another_sensor_is_told_to_the_planner_right_away() -> None:
    stored = {}

    async def save(sources):
        stored.update(sources)
        return sources

    async def refresh():
        # The planner has to see the new sensor, not the old one.
        assert stored == {"solar_power": "sensor.solar"}

    planner = SimpleNamespace(async_request_refresh=AsyncMock(side_effect=refresh))
    store = SimpleNamespace(get_energy_sources=dict, async_set_energy_sources=save)
    hass = SimpleNamespace(data={DOMAIN: {"store": store, "battery_plan": planner}})
    connection = SimpleNamespace(
        user=SimpleNamespace(is_admin=True), send_result=Mock(), send_error=Mock()
    )
    message = {"id": 1, "config": {"solar_power": "sensor.solar"}}
    asyncio.run(ws_set_energy_sources.__wrapped__(hass, connection, message))
    planner.async_request_refresh.assert_awaited_once()
    connection.send_error.assert_not_called()


@pytest.mark.parametrize(
    ("key", "wrong", "right"),
    [
        # Filled in as kilowatts.
        ("charge_power", 5, 5000),
        ("max_discharge_power", 5, 100),
        ("charge_power", 200000, 100000),
        ("capacity_kwh", 0.1, 0.5),
        # Filled in as watt-hours.
        ("capacity_kwh", 10000, 500),
    ],
)
def test_numbers_that_cannot_be_right_are_refused(key, wrong, right) -> None:
    with pytest.raises(vol.Invalid):
        _BATTERY_SCHEMA({key: wrong})
    assert _BATTERY_SCHEMA({key: right}) == {key: right}
    assert _BATTERY_SCHEMA({key: None}) == {key: None}


def test_saving_the_settings_is_told_to_the_follower() -> None:
    stored = {}

    async def save(battery):
        stored.update(battery)
        return battery

    def saved(config):
        assert stored["control_invert"] is True
        assert config == stored

    follower = SimpleNamespace(settings_saved=Mock(side_effect=saved))
    store = SimpleNamespace(async_set_battery=save)
    hass = SimpleNamespace(data={DOMAIN: {"store": store, "battery_follower": follower}})
    connection = SimpleNamespace(
        user=SimpleNamespace(is_admin=True), send_result=Mock(), send_error=Mock()
    )
    message = {"id": 1, "config": {"control_invert": True}}
    asyncio.run(ws_set_battery.__wrapped__(hass, connection, message))
    follower.settings_saved.assert_called_once()
    connection.send_error.assert_not_called()


def test_the_page_gets_the_plan_with_what_is_known_of_the_home(monkeypatch) -> None:
    monkeypatch.setattr(websocket_api, "battery_sensor_finding", lambda _hass: "sensor")
    monkeypatch.setattr(
        websocket_api, "main_fuse", lambda _hass: {"amps": 25, "phases": 3}
    )
    planner = SimpleNamespace(data={"status": "ready"})
    follower = SimpleNamespace(snapshot=lambda: {"active": True})
    data = {DOMAIN: {"battery_plan": planner, "battery_follower": follower}}
    connection = SimpleNamespace(send_result=Mock())
    ws_get_battery_plan(SimpleNamespace(data=data), connection, {"id": 7})
    message, answer = connection.send_result.call_args.args
    assert message == 7
    assert answer["plan"]["status"] == "ready"
    assert answer["follow"] == {"active": True}
    assert answer["sensor_finding"] == "sensor"
    assert answer["main_fuse"] == {"amps": 25, "phases": 3}
