"""Tests for the opt-in Smart Energy lifecycle."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from homeassistant.const import EVENT_HOMEASSISTANT_STOP

from custom_components.smarthomeshop import energy_runtime
from custom_components.smarthomeshop.const import (
    CONF_PRODUCT_TYPE,
    DOMAIN,
    PRODUCT_P1METERKIT,
    PRODUCT_ULTIMATESENSOR,
    PRODUCT_WATERP1METERKIT,
)
from custom_components.smarthomeshop.energy_runtime import (
    async_enable_energy_for_first_p1,
    async_ensure_energy_preference,
    energy_runtime_enabled,
    remove_account_energy_registry_entries,
)


class _Store:
    def __init__(self, *, sources=None, account=None, battery=None, schedules=None):
        self.sources = dict(sources or {})
        self.account = dict(account or {})
        self.battery = dict(battery or {})
        self.schedules = list(schedules or [])

    def get_energy_sources(self):
        return dict(self.sources)

    async def async_set_energy_sources(self, sources):
        self.sources = dict(sources)
        return dict(self.sources)

    def get_account(self):
        return dict(self.account)

    def get_battery(self):
        return dict(self.battery)

    def get_schedules(self):
        return list(self.schedules)


def _hass(store, product_type):
    entry = SimpleNamespace(data={CONF_PRODUCT_TYPE: product_type})
    config_entries = SimpleNamespace(
        async_entries=lambda domain: [entry] if domain == DOMAIN else []
    )
    return SimpleNamespace(
        data={DOMAIN: {"store": store}},
        config_entries=config_entries,
    )


class _LegacyDeviceRegistry:
    """Device registry before HA 2026.8, with only the single-device lookup."""

    def __init__(self, devices):
        self.devices = {device.id: device for device in devices}
        self.removed = []

    def _matching(self, identifiers):
        return [
            device
            for device in self.devices.values()
            if identifiers and identifiers & device.identifiers
        ]

    def async_get_device(self, identifiers=None, connections=None):
        matches = self._matching(identifiers)
        return matches[0] if matches else None

    def async_remove_device(self, device_id):
        self.removed.append(device_id)
        del self.devices[device_id]


class _DeviceRegistry(_LegacyDeviceRegistry):
    """Device registry since HA 2026.8, where identifiers are per config entry."""

    def async_get_devices(
        self, *, identifiers=None, connections=None, config_entry_id=None
    ):
        return self._matching(identifiers)

    def async_get_device(self, identifiers=None, connections=None):
        raise AssertionError("deprecated async_get_device() was used on HA 2026.9")


class _EntityRegistry:
    def __init__(self, entities):
        self.entities = {entity.entity_id: entity for entity in entities}

    def async_remove(self, entity_id):
        del self.entities[entity_id]


def _device(device_id, *identifiers):
    return SimpleNamespace(id=device_id, identifiers=set(identifiers))


def _entity(entity_id, platform, unique_id):
    return SimpleNamespace(entity_id=entity_id, platform=platform, unique_id=unique_id)


def _install_registries(monkeypatch, device_registry, entities=()):
    entity_registry = _EntityRegistry(entities)
    monkeypatch.setattr(energy_runtime.dr, "async_get", lambda _hass: device_registry)
    monkeypatch.setattr(energy_runtime.er, "async_get", lambda _hass: entity_registry)
    return entity_registry


def test_sensor_only_installation_defaults_energy_to_disabled() -> None:
    store = _Store()
    hass = _hass(store, PRODUCT_ULTIMATESENSOR)

    assert asyncio.run(async_ensure_energy_preference(hass)) is False
    assert store.sources["energy_dashboard_enabled"] is False
    assert energy_runtime_enabled(hass) is False


def test_existing_p1_installation_keeps_energy_enabled() -> None:
    store = _Store()
    hass = _hass(store, PRODUCT_P1METERKIT)

    assert asyncio.run(async_ensure_energy_preference(hass)) is True
    assert store.sources["energy_dashboard_enabled"] is True


def test_existing_account_connection_keeps_energy_enabled() -> None:
    store = _Store(account={"api_key": "secret"})
    hass = _hass(store, PRODUCT_ULTIMATESENSOR)

    assert asyncio.run(async_ensure_energy_preference(hass)) is True


def test_explicit_disabled_preference_is_never_overridden() -> None:
    store = _Store(
        sources={"energy_dashboard_enabled": False},
        account={"api_key": "secret"},
    )
    hass = _hass(store, PRODUCT_P1METERKIT)

    assert asyncio.run(async_ensure_energy_preference(hass)) is False


def test_first_p1_kit_turns_energy_on_for_a_sensor_only_setup(monkeypatch) -> None:
    scheduled = []
    monkeypatch.setattr(
        energy_runtime,
        "async_schedule_energy_reconfigure",
        lambda hass, enabled: scheduled.append(enabled),
    )
    store = _Store(sources={"energy_dashboard_enabled": False})
    hass = _hass(store, PRODUCT_ULTIMATESENSOR)

    asyncio.run(async_enable_energy_for_first_p1(hass, PRODUCT_WATERP1METERKIT))

    assert store.sources["energy_dashboard_enabled"] is True
    assert scheduled == [True]


def test_adding_a_sensor_leaves_energy_disabled(monkeypatch) -> None:
    scheduled = []
    monkeypatch.setattr(
        energy_runtime,
        "async_schedule_energy_reconfigure",
        lambda hass, enabled: scheduled.append(enabled),
    )
    store = _Store(sources={"energy_dashboard_enabled": False})
    hass = _hass(store, PRODUCT_ULTIMATESENSOR)

    asyncio.run(async_enable_energy_for_first_p1(hass, PRODUCT_ULTIMATESENSOR))

    assert store.sources["energy_dashboard_enabled"] is False
    assert scheduled == []


def test_second_p1_kit_keeps_a_disabled_preference(monkeypatch) -> None:
    scheduled = []
    monkeypatch.setattr(
        energy_runtime,
        "async_schedule_energy_reconfigure",
        lambda hass, enabled: scheduled.append(enabled),
    )
    store = _Store(sources={"energy_dashboard_enabled": False})
    hass = _hass(store, PRODUCT_P1METERKIT)

    asyncio.run(async_enable_energy_for_first_p1(hass, PRODUCT_WATERP1METERKIT))

    assert store.sources["energy_dashboard_enabled"] is False
    assert scheduled == []


def test_disabling_energy_removes_account_devices_of_every_config_entry(
    monkeypatch,
) -> None:
    device_registry = _DeviceRegistry(
        [
            _device("prices", (DOMAIN, "energy_prices")),
            _device("prices-split", (DOMAIN, "energy_prices")),
            _device("planner", (DOMAIN, "battery_planner")),
            _device("p1meterkit", ("esphome", "p1meterkit-1a2b3c")),
        ]
    )
    entity_registry = _install_registries(
        monkeypatch,
        device_registry,
        [
            _entity("sensor.energy_price", DOMAIN, f"{DOMAIN}_price_current"),
            _entity("sensor.battery_plan", DOMAIN, f"{DOMAIN}_battery_plan"),
            _entity("sensor.power", DOMAIN, "p1meterkit-1a2b3c_power"),
            _entity("sensor.other_price", "other", f"{DOMAIN}_price_current"),
        ],
    )

    remove_account_energy_registry_entries(SimpleNamespace())

    assert device_registry.removed == ["prices", "prices-split", "planner"]
    assert list(device_registry.devices) == ["p1meterkit"]
    assert list(entity_registry.entities) == ["sensor.power", "sensor.other_price"]


def test_disabling_energy_removes_account_devices_before_ha_2026_8(
    monkeypatch,
) -> None:
    device_registry = _LegacyDeviceRegistry(
        [
            _device("prices", (DOMAIN, "energy_prices")),
            _device("p1meterkit", ("esphome", "p1meterkit-1a2b3c")),
        ]
    )
    _install_registries(monkeypatch, device_registry)

    remove_account_energy_registry_entries(SimpleNamespace())

    assert device_registry.removed == ["prices"]
    assert list(device_registry.devices) == ["p1meterkit"]


def test_home_assistant_stop_event_releases_owned_ev_chargers(monkeypatch) -> None:
    from custom_components.smarthomeshop import (
        battery_control,
        battery_coordinator,
        battery_follow,
        ev_coordinator,
        price_coordinator,
        savings_tracker,
        smart_load_coordinator,
        solar_forecast,
    )

    class Coordinator:
        def __init__(self):
            self.data = {}
            self.async_shutdown = AsyncMock()

        async def async_refresh(self):
            return None

        async def async_request_refresh(self):
            return None

        def async_add_listener(self, _callback):
            return lambda: None

    prices = Coordinator()
    solar = Coordinator()
    battery = Coordinator()
    smart_ev = Coordinator()
    smart_loads = Coordinator()
    monkeypatch.setattr(price_coordinator, "PriceCoordinator", lambda _hass: prices)
    monkeypatch.setattr(
        solar_forecast, "SolarForecastCoordinator", lambda _hass, _prices: solar
    )
    monkeypatch.setattr(
        battery_coordinator, "BatteryPlanCoordinator", lambda _hass, _prices: battery
    )
    monkeypatch.setattr(
        ev_coordinator, "SmartEVCoordinator", lambda _hass, _prices: smart_ev
    )
    monkeypatch.setattr(
        smart_load_coordinator,
        "SmartLoadCoordinator",
        lambda _hass, _prices: smart_loads,
    )
    monkeypatch.setattr(savings_tracker, "async_setup_savings", lambda *_args: None)
    monkeypatch.setattr(
        battery_control, "async_register_battery_services", AsyncMock()
    )

    listeners = []
    bus = SimpleNamespace(
        async_listen_once=lambda event, callback: (
            listeners.append((event, callback)) or (lambda: None)
        )
    )
    store = _Store(sources={"energy_dashboard_enabled": True})
    hass = _hass(store, PRODUCT_ULTIMATESENSOR)
    hass.bus = bus
    hass.async_create_task = lambda coro, *_args: asyncio.create_task(coro)

    registered = {"apply_battery_recommendation"}
    hass.services = SimpleNamespace(
        has_service=lambda _domain, service: service in registered,
        async_remove=lambda _domain, service: registered.discard(service),
    )
    follower = battery_follow.battery_follower(hass)

    async def rest() -> None:
        # Nothing may start the battery again after this.
        assert not registered

    follower.async_shutdown = AsyncMock(side_effect=rest)

    async def scenario():
        await energy_runtime.async_setup_energy_runtime(hass)
        assert listeners[0][0] == EVENT_HOMEASSISTANT_STOP
        await listeners[0][1](SimpleNamespace())
        await asyncio.sleep(0)
        follower.async_shutdown.assert_not_awaited()
        for event, callback in listeners[1:]:
            assert event == EVENT_HOMEASSISTANT_STOP
            await callback(SimpleNamespace())

    asyncio.run(scenario())

    smart_ev.async_shutdown.assert_awaited_once()
    follower.async_shutdown.assert_awaited_once()


def test_turning_energy_off_leaves_no_battery_charging() -> None:
    store = _Store(sources={"energy_dashboard_enabled": True})
    store.get_battery = lambda: {
        "enabled": True,
        "execution_mode": "automatic",
        "control_kind": "switch",
        "control_entity": "switch.grid_charge",
    }
    hass = _hass(store, PRODUCT_ULTIMATESENSOR)
    calls = []
    registered = {"apply_battery_recommendation"}

    async def call(domain, service, data, blocking=False):
        # Nothing may start the battery again after this.
        assert not registered
        calls.append((domain, service, data["entity_id"]))

    hass.services = SimpleNamespace(
        async_call=call,
        has_service=lambda _domain, service: service in registered,
        async_remove=lambda _domain, service: registered.discard(service),
    )
    hass.states = SimpleNamespace(
        get={"switch.grid_charge": SimpleNamespace(state="on", attributes={})}.get
    )

    watch = hass.data[DOMAIN]["battery_watch"] = Mock()

    asyncio.run(energy_runtime.async_stop_energy_runtime(hass))

    watch.stop.assert_called_once_with()
    assert calls == [("switch", "turn_off", "switch.grid_charge")]
    assert "battery_follower" not in hass.data[DOMAIN]
