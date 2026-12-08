"""Tests for the air advice inside Home Assistant."""

from __future__ import annotations

import asyncio
import inspect
import json
import math
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from homeassistant.core import CoreState, State
from homeassistant.exceptions import HomeAssistantError

from custom_components.smarthomeshop import air_entities, air_room, air_runtime
from custom_components.smarthomeshop.air_advice import Conditions, airing_progress
from custom_components.smarthomeshop.air_messages import build_message
from custom_components.smarthomeshop.air_physics import co2_after_presence
from custom_components.smarthomeshop.air_runtime import (
    ACTION_DONE,
    ACTION_SNOOZE,
    EVENT_AIR_ADVICE,
    HOME_KEY,
    AirAdviceCoordinator,
    area_window_entities,
    contact_names,
    find_weather_entity,
    is_heating,
    missing_contacts,
    mobile_notify_services,
    notify_targets,
    phone_names,
    read_outdoor,
    room_contacts,
    window_needed,
    window_state,
)
from custom_components.smarthomeshop.air_settings import normalise_air_settings
from custom_components.smarthomeshop.const import DOMAIN
from custom_components.smarthomeshop.room_runtime import ROOM_RUNTIME_COORDINATOR


class _States:
    def __init__(self, states=()):
        self._states = {state.entity_id: state for state in states}

    def get(self, entity_id):
        return self._states.get(entity_id)

    def set(self, state):
        self._states[state.entity_id] = state

    def async_all(self, domain=None):
        return [
            state
            for state in self._states.values()
            if domain is None or state.entity_id.startswith(f"{domain}.")
        ]


class _Done:
    """What a service call returns: something to await that is done at once."""

    def __await__(self):
        return iter(())


def _hass(states=(), services=(), language="en", entries=None):
    services = set(services)
    calls: list[tuple] = []
    events: list[tuple] = []
    hass = SimpleNamespace(
        state=CoreState.running,
        states=_States(states),
        data={DOMAIN: {}},
        config=SimpleNamespace(language=language),
        config_entries=SimpleNamespace(async_get_entry=(entries or {}).get),
        calls=calls,
        events=events,
        # Phones that do not take a message.
        failing=set(),
    )

    def call(domain, service, data, blocking=False):
        if service in hass.failing:
            raise RuntimeError("phone not reachable")
        calls.append((domain, service, data))
        return _Done()

    hass.services = SimpleNamespace(
        async_services=lambda: {"notify": dict.fromkeys(services)},
        has_service=lambda domain, service: domain == "notify" and service in services,
        async_call=call,
    )
    hass.bus = SimpleNamespace(
        async_fire=lambda event_type, data: events.append((event_type, data))
    )
    hass.async_create_task = lambda task, name=None: task
    return hass


def _weather(entity_id="weather.home", state="cloudy", **attributes):
    return State(entity_id, state, {"temperature": 6.0, "humidity": 82, **attributes})


# Outdoor weather


def test_the_weather_entity_with_humidity_is_preferred():
    hass = _hass(
        [
            State("weather.broken", "unavailable", {"temperature": 4}),
            State("weather.no_numbers", "sunny", {}),
            State("weather.dry", "sunny", {"temperature": 9}),
            _weather("weather.complete"),
        ]
    )
    assert find_weather_entity(hass) == "weather.complete"
    assert find_weather_entity(_hass([State("weather.dry", "sunny", {"temperature": 9})])) == "weather.dry"
    assert find_weather_entity(_hass()) is None
    # One with a fault is passed over for one that works.
    hass = _hass(
        [
            State("weather.broken", "cloudy", {"temperature": -300, "humidity": 150}),
            State("weather.fine", "cloudy", {"temperature": 7, "humidity": 80}),
        ]
    )
    assert find_weather_entity(hass) == "weather.fine"
    # A usable temperature with a faulty humidity only when nothing better is there.
    hass = _hass(
        [
            State("weather.wet", "cloudy", {"temperature": 7, "humidity": 150}),
            State("weather.dry", "cloudy", {"temperature": 8, "humidity": 70}),
        ]
    )
    assert find_weather_entity(hass) == "weather.dry"
    assert find_weather_entity(_hass([State("weather.wet", "cloudy", {"temperature": 7, "humidity": 150})])) == "weather.wet"


def test_the_outdoor_values_come_from_the_weather_entity():
    hass = _hass([_weather(wind_speed=18, wind_speed_unit="km/h", temperature_unit="°C")])
    outdoor = read_outdoor(hass, {})
    assert outdoor["weather_entity"] == "weather.home"
    assert outdoor["temperature"] == 6.0
    assert outdoor["humidity"] == 82
    assert outdoor["wind_speed"] == pytest.approx(5.0)


def test_other_units_are_converted():
    hass = _hass(
        [_weather(temperature=50, temperature_unit="°F", wind_speed=10, wind_speed_unit="m/s")]
    )
    outdoor = read_outdoor(hass, {"weather_entity": "weather.home"})
    assert outdoor["temperature"] == pytest.approx(10.0)
    assert outdoor["wind_speed"] == 10


def test_an_unknown_wind_unit_only_costs_the_wind():
    outdoor = read_outdoor(_hass([_weather(wind_speed=3, wind_speed_unit="bft")]), {})
    assert outdoor["wind_speed"] is None
    assert outdoor["temperature"] == 6.0


def test_own_outdoor_sensors_win_over_the_weather():
    hass = _hass(
        [
            _weather(),
            State("sensor.garden_temperature", "41", {"unit_of_measurement": "°F"}),
            State("sensor.garden_humidity", "100.4"),
        ]
    )
    outdoor = read_outdoor(
        hass,
        {
            "temperature_entity": "sensor.garden_temperature",
            "humidity_entity": "sensor.garden_humidity",
        },
    )
    assert outdoor["temperature"] == pytest.approx(5.0)
    # Rounded to just over 100%: saturated air.
    assert outdoor["humidity"] == 100.0


def test_an_outdoor_reading_the_air_cannot_have_is_no_reading():
    # Own sensors that fail: the weather fills in.
    hass = _hass(
        [
            _weather(),
            State("sensor.garden_temperature", "-273.15", {"unit_of_measurement": "°C"}),
            State("sensor.garden_humidity", "-1"),
        ]
    )
    sensors = {
        "temperature_entity": "sensor.garden_temperature",
        "humidity_entity": "sensor.garden_humidity",
    }
    outdoor = read_outdoor(hass, sensors)
    assert outdoor["temperature"] == 6.0
    assert outdoor["humidity"] == 82
    # A weather service with a fault: no value, not one made to fit. Found
    # automatically it is not used at all; chosen, it is, without values.
    hass = _hass([_weather(temperature=-300, humidity=150, wind_speed=900, wind_speed_unit="m/s")])
    assert read_outdoor(hass, {}) == {
        "temperature": None,
        "humidity": None,
        "wind_speed": None,
        "weather_entity": None,
    }
    assert read_outdoor(hass, {"weather_entity": "weather.home"}) == {
        "temperature": None,
        "humidity": None,
        "wind_speed": None,
        "weather_entity": "weather.home",
    }
    # Both wrong: unknown, as without any source.
    hass = _hass(
        [
            _weather(temperature=-300, humidity=150),
            State("sensor.garden_temperature", "0", {"unit_of_measurement": "K"}),
            State("sensor.garden_humidity", "0"),
        ]
    )
    outdoor = read_outdoor(hass, sensors)
    assert outdoor["temperature"] is None
    assert outdoor["humidity"] is None


def test_a_sensor_without_a_value_leaves_the_weather_in_place():
    hass = _hass([_weather(), State("sensor.garden_temperature", "unavailable")])
    outdoor = read_outdoor(hass, {"temperature_entity": "sensor.garden_temperature"})
    assert outdoor["temperature"] == 6.0


def test_without_any_source_nothing_is_known():
    assert read_outdoor(_hass([State("weather.home", "unavailable", {})]), {}) == {
        "temperature": None,
        "humidity": None,
        "wind_speed": None,
        "weather_entity": None,
    }


# Heating season


def test_the_heating_season_follows_the_average_outdoor_temperature():
    hass = _hass()
    auto = {"mode": "auto", "below": 15.0, "entity": None}
    assert is_heating(hass, auto, 9.0, 18.0) is True
    assert is_heating(hass, auto, 18.0, 9.0) is False
    assert is_heating(hass, auto, None, 9.0) is True
    assert is_heating(hass, auto, None, None) is False


def test_the_heating_season_can_be_set_by_hand():
    hass = _hass()
    assert is_heating(hass, {"mode": "on"}, 25.0, 25.0) is True
    assert is_heating(hass, {"mode": "off"}, -5.0, -5.0) is False


@pytest.mark.parametrize(
    ("state", "mean", "expected"),
    [("heat", 8.0, True), ("heat", 22.0, False), ("off", 2.0, False), ("cool", 2.0, False), ("auto", 8.0, True), ("heat_cool", 20.0, False)],
)
def test_a_thermostat_tells_whether_the_home_is_heated(state, mean, expected):
    hass = _hass([State("climate.living", state)])
    heating = {"mode": "entity", "entity": "climate.living", "below": 15.0}
    assert is_heating(hass, heating, mean, mean) is expected


def test_a_thermostat_left_on_heat_counts_only_while_it_heats():
    # Many thermostats stay in heat mode all summer.
    heating = {"mode": "entity", "entity": "climate.living", "below": 15.0}
    idle = _hass([State("climate.living", "heat", {"hvac_action": "idle"})])
    assert is_heating(idle, heating, 21.0, 24.0) is False
    burning = _hass([State("climate.living", "heat", {"hvac_action": "heating"})])
    assert is_heating(burning, heating, 16.0, 12.0) is True


def test_a_switch_or_helper_can_mark_the_heating_season():
    heating = {"mode": "entity", "entity": "input_boolean.winter", "below": 15.0}
    assert is_heating(_hass([State("input_boolean.winter", "on")]), heating, 22.0, 22.0) is True
    assert is_heating(_hass([State("input_boolean.winter", "off")]), heating, 2.0, 2.0) is False


def test_a_missing_heating_entity_falls_back_to_the_weather():
    heating = {"mode": "entity", "entity": "climate.gone", "below": 15.0}
    assert is_heating(_hass(), heating, 5.0, 5.0) is True
    assert is_heating(_hass([State("climate.gone", "unavailable")]), heating, 20.0, 20.0) is False


# Windows


def test_one_open_window_is_enough():
    hass = _hass(
        [
            State("binary_sensor.left", "off"),
            State("binary_sensor.right", "on"),
            State("binary_sensor.asleep", "unavailable"),
        ]
    )
    assert window_state(hass, ["binary_sensor.left", "binary_sensor.right"]) is True
    assert window_state(hass, ["binary_sensor.right", "binary_sensor.asleep"]) is True
    assert window_state(hass, ["binary_sensor.left"]) is False
    # A contact that went quiet may hide an open window: closed is not certain.
    assert window_state(hass, ["binary_sensor.left", "binary_sensor.asleep"]) is None
    assert window_state(hass, ["binary_sensor.left", "binary_sensor.gone"]) is None
    assert window_state(hass, ["binary_sensor.asleep", "binary_sensor.gone"]) is None
    assert window_state(hass, []) is None


def test_contacts_home_assistant_no_longer_has_are_named(monkeypatch):
    hass = _hass([State("binary_sensor.left", "off"), State("binary_sensor.asleep", "unavailable")])
    registry = {
        "binary_sensor.starting": SimpleNamespace(disabled_by=None),
        "binary_sensor.off": SimpleNamespace(disabled_by="user"),
    }
    monkeypatch.setattr(air_runtime.er, "async_get", lambda _hass: SimpleNamespace(async_get=registry.get))
    # Offline, or known but not started yet, is not gone: no state and no
    # entry is, and so is a disabled one.
    contacts = ["binary_sensor.left", "binary_sensor.asleep", "binary_sensor.starting", "binary_sensor.off", "binary_sensor.gone"]
    assert missing_contacts(hass, contacts) == ["binary_sensor.off", "binary_sensor.gone"]
    assert missing_contacts(hass, ["binary_sensor.left"]) == []
    # While Home Assistant starts, a contact may not have its state yet.
    hass.state = CoreState.starting
    assert missing_contacts(hass, contacts) == []


def test_a_disabled_contact_is_named_as_home_assistant_names_it(monkeypatch):
    hass = _hass()
    registry = {
        "binary_sensor.renamed": SimpleNamespace(name="Old window", original_name="Window", has_entity_name=True, device_id="d1"),
        "binary_sensor.device": SimpleNamespace(name=None, original_name="Window", has_entity_name=True, device_id="d1"),
        "binary_sensor.plain": SimpleNamespace(name=None, original_name="Hall window", has_entity_name=False, device_id=None),
    }
    devices = {"d1": SimpleNamespace(name="Bedroom sensor", name_by_user=None)}
    monkeypatch.setattr(air_runtime.er, "async_get", lambda _hass: SimpleNamespace(async_get=registry.get))
    monkeypatch.setattr(air_runtime.dr, "async_get", lambda _hass: SimpleNamespace(async_get=devices.get))
    # A removed one has no name left: the card shows its ID.
    contacts = ["binary_sensor.renamed", "binary_sensor.device", "binary_sensor.plain", "binary_sensor.removed"]
    assert contact_names(hass, contacts) == {
        "binary_sensor.renamed": "Old window",
        "binary_sensor.device": "Bedroom sensor Window",
        "binary_sensor.plain": "Hall window",
    }


def test_the_phones_a_message_could_not_be_sent_to_are_named_until_one_is(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone", "mobile_app_tablet"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    settings = normalise_air_settings({"notify": _NOTIFY})
    room = {
        "room_id": "bedroom", "room_name": "Bedroom", "state": "aired_enough",
        "airing": {"started": "2026-01-10T11:50:00+00:00"},
    }
    coordinator.hass.failing = {"mobile_app_tablet"}
    day = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    asyncio.run(coordinator._notify_airing(room, {}, settings, day))
    phones = ["mobile_app_phone", "mobile_app_tablet"]
    notify = settings["notify"]
    assert coordinator.failed_phones(phones, notify) == ["mobile_app_tablet"]
    # Kept with the home, so over a restart; a phone that is gone is not named.
    assert coordinator._runtime["_home"]["failed_phones"] == {"mobile_app_tablet": day.isoformat()}
    assert coordinator.failed_phones(["mobile_app_phone"], notify) == []
    # With the messages off no message goes to it, so it is not named. An
    # unticked phone is left out by the panel, as the dialog stands, so
    # ticking it again there names it again before saving.
    assert coordinator.failed_phones(phones, {**notify, "enabled": False}) == []
    chosen = {**notify, "targets": "services", "services": ["mobile_app_phone"]}
    assert coordinator.failed_phones(phones, chosen) == ["mobile_app_tablet"]
    # Once a message reaches it, a test message too, it is no longer named.
    coordinator.hass.failing = set()
    asyncio.run(coordinator.async_test_notification({"targets": "all"}))
    assert coordinator.failed_phones(phones, notify) == []


def test_a_chosen_weather_entity_that_is_gone_falls_back(monkeypatch):
    hass = _hass([_weather()])
    registry = {"weather.later": SimpleNamespace(disabled_by=None)}
    monkeypatch.setattr(air_runtime.er, "async_get", lambda _hass: SimpleNamespace(async_get=registry.get))
    # Removed: the weather entity found automatically fills in.
    outdoor = read_outdoor(hass, {"weather_entity": "weather.old"})
    assert outdoor["weather_entity"] == "weather.home"
    assert outdoor["temperature"] == 6.0
    # Known but without a state yet: it is waited for, not replaced.
    assert read_outdoor(hass, {"weather_entity": "weather.later"})["weather_entity"] is None


def test_window_contacts_are_found_in_the_area_of_the_room(monkeypatch):
    def entry(entity_id, device_class="window", area_id=None, domain="binary_sensor", disabled=None, original=None):
        return SimpleNamespace(
            entity_id=entity_id,
            domain=domain,
            device_class=device_class,
            original_device_class=original,
            area_id=area_id,
            disabled_by=disabled,
        )

    in_area = [entry("binary_sensor.window_b", area_id="bedroom")]
    on_device = [
        entry("binary_sensor.window_a"),
        entry("binary_sensor.window_b", area_id="bedroom"),
        entry("binary_sensor.moved", area_id="attic"),
        entry("binary_sensor.door", device_class="door"),
        entry("binary_sensor.original", device_class=None, original="window"),
        entry("binary_sensor.off", disabled="user"),
        entry("sensor.window_battery", domain="sensor"),
    ]
    monkeypatch.setattr(air_runtime.er, "async_get", lambda hass: "entities")
    monkeypatch.setattr(air_runtime.dr, "async_get", lambda hass: "devices")
    monkeypatch.setattr(air_runtime.er, "async_entries_for_area", lambda registry, area: in_area)
    monkeypatch.setattr(
        air_runtime.dr, "async_entries_for_area", lambda registry, area: [SimpleNamespace(id="d1")]
    )
    monkeypatch.setattr(air_runtime.er, "async_entries_for_device", lambda registry, device: on_device)

    assert area_window_entities(_hass(), "bedroom") == [
        "binary_sensor.original",
        "binary_sensor.window_a",
        "binary_sensor.window_b",
    ]
    assert area_window_entities(_hass(), None) == []


def test_a_room_follows_the_contacts_its_settings_name(monkeypatch):
    monkeypatch.setattr(
        air_runtime, "area_window_entities", lambda _hass, area_id: [f"binary_sensor.{area_id}"]
    )
    ticked = {"window_entities": ["binary_sensor.picked"]}
    assert room_contacts(None, {**ticked, "contact_mode": "auto"}, "bedroom") == ["binary_sensor.bedroom"]
    assert room_contacts(None, {**ticked, "contact_mode": "chosen"}, "bedroom") == ["binary_sensor.picked"]
    # No contacts: the airing is recognised from the measurements alone.
    assert room_contacts(None, {**ticked, "contact_mode": "none"}, "bedroom") == []


# Who gets a notification


def _people(monkeypatch, hass, people):
    """Link persons to phones: {person: (state, [device names])}."""
    trackers = {}
    entries = {}
    for person, (state, phones) in people.items():
        ids = []
        for phone in phones:
            tracker = f"device_tracker.{phone}"
            ids.append(tracker)
            trackers[tracker] = SimpleNamespace(platform="mobile_app", config_entry_id=phone)
            entries[phone] = SimpleNamespace(data={"device_name": phone.replace("_", " ").title()})
        hass.states.set(State(f"person.{person}", state, {"device_trackers": ids}))
    trackers["device_tracker.router"] = SimpleNamespace(platform="nmap", config_entry_id="x")
    hass.config_entries = SimpleNamespace(async_get_entry=entries.get)
    monkeypatch.setattr(
        air_runtime.er, "async_get", lambda _hass: SimpleNamespace(async_get=trackers.get)
    )


def test_only_the_phones_of_people_at_home_get_a_message(monkeypatch):
    hass = _hass(services=["mobile_app_anna_phone", "mobile_app_ben_phone", "mobile_app_tablet", "persistent_notification"])
    _people(
        monkeypatch,
        hass,
        {"anna": ("home", ["anna_phone"]), "ben": ("not_home", ["ben_phone"])},
    )
    assert mobile_notify_services(hass) == [
        "mobile_app_anna_phone",
        "mobile_app_ben_phone",
        "mobile_app_tablet",
    ]
    assert notify_targets(hass, {"targets": "home"}) == ["mobile_app_anna_phone"]
    assert notify_targets(hass, {"targets": "all"}) == mobile_notify_services(hass)


def test_nobody_at_home_means_no_message(monkeypatch):
    hass = _hass(services=["mobile_app_anna_phone"])
    _people(monkeypatch, hass, {"anna": ("not_home", ["anna_phone"])})
    assert notify_targets(hass, {"targets": "home"}) == []


def test_without_linked_phones_every_phone_is_told(monkeypatch):
    hass = _hass(services=["mobile_app_tablet"])
    _people(monkeypatch, hass, {"anna": ("home", [])})
    assert notify_targets(hass, {"targets": "home"}) == ["mobile_app_tablet"]


def test_chosen_phones_that_no_longer_exist_are_skipped():
    hass = _hass(services=["mobile_app_tablet"])
    notify = {"targets": "services", "services": ["mobile_app_tablet", "mobile_app_sold"]}
    assert notify_targets(hass, notify) == ["mobile_app_tablet"]


# The coordinator


def _square(size=4000):
    half = size / 2
    return [
        {"x1": -half, "y1": -half, "x2": half, "y2": -half},
        {"x1": half, "y1": -half, "x2": half, "y2": half},
        {"x1": half, "y1": half, "x2": -half, "y2": half},
        {"x1": -half, "y1": half, "x2": -half, "y2": -half},
    ]


_WINDOW = {"id": "w", "wallIndex": 0, "position": 0.5, "width": 1200, "height": 1000}
_DOOR_RIGHT = {"id": "d", "wallIndex": 1, "position": 0.5, "width": 900}


def _room(room_id, x=0, *, windows=None, doors=None, **extra):
    return {
        "id": room_id,
        "name": room_id.title(),
        "walls": _square(),
        "windows": windows or [],
        "doors": doors or [],
        "house": {"x": x, "y": 0, "rotationDeg": 0, "floor": 0, "visible": True},
        **extra,
    }


def _snapshot(temperature=21.0, humidity=50.0, co2=600.0, occupied=False):
    return {
        "climate": {
            "temperature": {"value": temperature, "available": temperature is not None},
            "humidity": {"value": humidity, "available": humidity is not None},
            "co2": {"value": co2, "available": co2 is not None},
        },
        "presence": {"occupied": occupied},
    }


class _Store:
    def __init__(self, rooms, settings=None):
        self.rooms = rooms
        self.settings = settings or {}
        self.saved: list[tuple[dict, bool]] = []

    def get_rooms(self):
        return self.rooms

    def get_air_settings(self):
        return normalise_air_settings(self.settings)

    def get_air_runtime(self):
        return {}

    async def async_set_air_runtime(self, runtime, *, immediate=False):
        self.saved.append((runtime, immediate))


_NOTIFY = {
    "enabled": True,
    "targets": "all",
    # Equal times switch the quiet hours off, whatever time the test runs at.
    "quiet_start": "00:00",
    "quiet_end": "00:00",
}


def _coordinator(monkeypatch, rooms, settings=None, snapshots=None, states=(), services=()):
    hass = _hass([_weather(), *states], services)
    hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR] = SimpleNamespace(data=snapshots or {})
    coordinator = object.__new__(AirAdviceCoordinator)
    coordinator.hass = hass
    coordinator.store = _Store(rooms, settings)
    coordinator.outdoor = {}
    coordinator._runtime = {}
    coordinator._tracked = set()
    coordinator._remove_state_listener = None
    coordinator._sending = None
    coordinator._send_began = None
    coordinator._plans = {}
    coordinator._plan_history = {}
    coordinator.tracked_calls = []
    monkeypatch.setattr(air_runtime, "area_window_entities", lambda _hass, area_id: [])
    monkeypatch.setattr(
        air_runtime,
        "async_track_state_change_event",
        lambda _hass, entity_ids, _action: coordinator.tracked_calls.append(entity_ids)
        or (lambda: coordinator.tracked_calls.append("removed")),
    )

    async def refresh():
        coordinator.data = await coordinator._async_update_data()
        await _sent(coordinator)

    coordinator.async_refresh = refresh
    return coordinator


async def _sent(coordinator):
    """Let the messages an update started in the background go out."""
    sending, coordinator._sending = coordinator._sending, None
    if inspect.isawaitable(sending):
        await sending


def _update(coordinator):
    async def run():
        data = await coordinator._async_update_data()
        await _sent(coordinator)
        return data

    coordinator.data = asyncio.run(run())
    return coordinator.data


def test_an_outdoor_reading_that_goes_missing_stands_for_ten_minutes(monkeypatch):
    coordinator = _coordinator(monkeypatch, [])
    now = datetime(2026, 7, 10, 20, 0, tzinfo=UTC)

    def held(minutes, **reading):
        outdoor = {"temperature": None, "humidity": None, "wind_speed": None, "weather_entity": None, **reading}
        coordinator._hold_outdoor(outdoor, now + timedelta(minutes=minutes))
        return outdoor["temperature"], outdoor["humidity"], outdoor["wind_speed"]

    # Nothing was ever read: nothing stands in.
    assert held(0) == (None, None, None)
    assert held(1, temperature=21.5, humidity=60.0, wind_speed=2.0) == (21.5, 60.0, 2.0)
    # The weather misses its updates: the last readings stand, up to ten
    # minutes after they were read.
    assert held(6) == (21.5, 60.0, 2.0)
    assert held(11) == (21.5, 60.0, 2.0)
    assert held(11.1) == (None, None, None)
    # Each reading keeps its own time: an own sensor that still reports does
    # not make the humidity of the weather stand any longer.
    assert held(12, temperature=22.0, humidity=58.0, wind_speed=1.0) == (22.0, 58.0, 1.0)
    assert held(20, temperature=22.5) == (22.5, 58.0, 1.0)
    assert held(23, temperature=23.0) == (23.0, None, None)
    # It is kept with the rest of the runtime, so also over a restart.
    kept = coordinator._runtime[air_runtime.HOME_KEY]["outdoor_held"]["temperature"]
    assert kept == {"value": 23.0, "at": (now + timedelta(minutes=23)).isoformat()}
    restarted = _coordinator(monkeypatch, [])
    restarted._runtime = {air_runtime.HOME_KEY: {"outdoor_held": {"temperature": kept}}}
    outdoor = {"temperature": None, "humidity": None, "wind_speed": None}
    restarted._hold_outdoor(outdoor, now + timedelta(minutes=30))
    assert outdoor["temperature"] == 23.0
    # A reading kept from after now (the clock was set back) or one that is
    # no number is not used.
    restarted._hold_outdoor(outdoor := {"temperature": None}, now + timedelta(minutes=20))
    assert outdoor["temperature"] is None
    restarted._runtime[air_runtime.HOME_KEY]["outdoor_held"] = {"temperature": {"value": "warm", "at": now.isoformat()}}
    restarted._hold_outdoor(outdoor := {"temperature": None}, now)
    assert outdoor["temperature"] is None


def test_a_failing_outdoor_sensor_does_not_reach_the_advice(monkeypatch):
    """From the outdoor sensors to the advice: the weather fills in."""
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        settings={
            "outdoor": {
                "temperature_entity": "sensor.garden_temperature",
                "humidity_entity": "sensor.garden_humidity",
            }
        },
        snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True)},
        states=[
            State("sensor.garden_temperature", "-273.15", {"unit_of_measurement": "°C"}),
            State("sensor.garden_humidity", "-1"),
        ],
    )
    room = _update(coordinator)["bedroom"]
    assert room["state"] == "air"
    assert room["minutes"] >= 3
    assert coordinator.outdoor["temperature"] == 6.0
    assert coordinator.outdoor["humidity"] == 82
    assert coordinator._runtime[HOME_KEY]["outdoor_mean"] == 6.0


def test_a_stuffy_room_gets_the_advice_to_air(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True)},
    )
    data = _update(coordinator)
    room = data["bedroom"]
    assert room["room_name"] == "Bedroom"
    assert room["state"] == "air"
    assert room["recommended"] is True
    assert room["reason"] == "co2"
    assert room["minutes"] >= 3
    assert room["has_window"] is True
    assert room["via"] == []
    assert coordinator.outdoor["temperature"] == 6.0
    assert coordinator.outdoor["mean_temperature"] == 6.0
    assert coordinator.outdoor["heating"] is True
    assert coordinator._runtime[HOME_KEY]["outdoor_mean"] == 6.0
    assert coordinator.store.saved


def test_measurements_that_are_not_available_are_left_out(monkeypatch):
    snapshot = _snapshot(co2=1500.0)
    snapshot["climate"]["co2"]["available"] = False
    coordinator = _coordinator(
        monkeypatch, [_room("bedroom", windows=[_WINDOW])], snapshots={"bedroom": snapshot}
    )
    room = _update(coordinator)["bedroom"]
    assert room["co2"] is None or room["co2_estimated"] is True
    assert room["state"] != "air"


def test_a_home_with_the_advice_switched_off_does_nothing(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        settings={"enabled": False},
        snapshots={"bedroom": _snapshot(co2=1500.0)},
    )
    coordinator.outdoor = {"temperature": 3.0}
    assert _update(coordinator) == {}
    assert coordinator.outdoor == {}
    assert coordinator.store.saved == []


def test_a_room_that_is_switched_off_is_skipped(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW]), _room("office", 9000, windows=[_WINDOW])],
        settings={"rooms": {"office": {"enabled": False}}},
        snapshots={"bedroom": _snapshot(), "office": _snapshot()},
    )
    assert list(_update(coordinator)) == ["bedroom"]


def test_a_room_without_a_window_watches_the_window_next_door(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [
            _room("bathroom", 0, doors=[_DOOR_RIGHT]),
            _room("bedroom", 4100, windows=[_WINDOW]),
        ],
        settings={"rooms": {"bedroom": {"window_entities": ["binary_sensor.bedroom_window"]}}},
        snapshots={"bathroom": _snapshot(humidity=62.0), "bedroom": _snapshot()},
        states=[State("binary_sensor.bedroom_window", "off")],
    )
    data = _update(coordinator)
    bathroom = data["bathroom"]
    assert bathroom["has_window"] is False
    assert bathroom["via"] == ["bedroom"]
    assert bathroom["via_names"] == ["Bedroom"]
    assert bathroom["window_entities"] == ["binary_sensor.bedroom_window"]
    assert bathroom["route_source"] == "plan"
    assert coordinator.tracked_calls == [["binary_sensor.bedroom_window"]]

    # Nothing changed: the same contacts are not subscribed to again.
    _update(coordinator)
    assert coordinator.tracked_calls == [["binary_sensor.bedroom_window"]]


def test_an_open_window_starts_an_airing_and_tells_automations(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        settings={"rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}}},
        snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True)},
        states=[State("binary_sensor.window", "off")],
    )
    _update(coordinator)
    coordinator.hass.states.set(State("binary_sensor.window", "on"))
    data = _update(coordinator)
    assert data["bedroom"]["state"] == "airing"
    assert data["bedroom"]["airing"]["source"] == "window"
    started = [data for kind, data in coordinator.hass.events if data["type"] == "airing_started"]
    assert len(started) == 1
    assert started[0]["room_id"] == "bedroom"
    assert started[0]["room_name"] == "Bedroom"
    assert all(kind == EVENT_AIR_ADVICE for kind, _data in coordinator.hass.events)
    # What just happened is written to disk right away.
    assert coordinator.store.saved[-1][1] is True


def test_what_a_removed_room_remembered_is_dropped(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW]), _room("office", 9000, windows=[_WINDOW])],
        snapshots={"bedroom": _snapshot(), "office": _snapshot()},
    )
    _update(coordinator)
    assert {"bedroom", "office", HOME_KEY} <= set(coordinator._runtime)
    coordinator.store.rooms = coordinator.store.rooms[:1]
    _update(coordinator)
    assert "office" not in coordinator._runtime
    assert "office" not in coordinator._samples
    assert HOME_KEY in coordinator._runtime


def test_the_outdoor_average_moves_slowly(monkeypatch):
    coordinator = _coordinator(monkeypatch, [])
    start = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    assert coordinator._outdoor_mean(None, start) is None
    # An average from before the minutes were counted covers a day already.
    coordinator._runtime[HOME_KEY] = {"outdoor_mean": 10.0, "outdoor_mean_at": start.isoformat()}
    assert coordinator._outdoor_mean(10.0, start) == 10.0
    hour_later = coordinator._outdoor_mean(0.0, start.replace(hour=13))
    assert 9.0 < hour_later < 10.0
    # Without a new reading the average stays what it was.
    assert coordinator._outdoor_mean(None, start.replace(hour=14)) == pytest.approx(hour_later, abs=0.01)


def test_the_outdoor_average_follows_updates_every_minute(monkeypatch):
    coordinator = _coordinator(monkeypatch, [])
    start = datetime(2026, 1, 10, 0, 0, tzinfo=UTC)
    coordinator._runtime[HOME_KEY] = {
        "outdoor_mean": 14.0,
        "outdoor_mean_at": start.isoformat(),
        "outdoor_mean_span": 24 * 60,
    }
    for minute in range(1, 6 * 60 + 1):
        mean = coordinator._outdoor_mean(18.0, start + timedelta(minutes=minute))
    # A minute moves the average by less than 0.01 degree. Rounded each time,
    # it would have stayed at 14 and kept a heating season that is over.
    assert mean > 14.5


def test_the_air_state_is_written_at_once_or_every_few_minutes(monkeypatch):
    from unittest.mock import AsyncMock

    from custom_components.smarthomeshop import storage as storage_module

    store = storage_module.SmartHomeShopStore.__new__(storage_module.SmartHomeShopStore)
    store._data = {}
    store.async_save = AsyncMock()
    clock = [1000.0]
    monkeypatch.setattr(storage_module, "time", SimpleNamespace(monotonic=lambda: clock[0]))

    asyncio.run(store.async_set_air_runtime({"step": 1}))
    assert store.async_save.await_count == 1
    # A minute later nothing happened that must be kept at once: held back,
    # and no delayed save that every update would push further away.
    clock[0] += 60
    asyncio.run(store.async_set_air_runtime({"step": 2}))
    assert store.async_save.await_count == 1
    assert store.get_air_runtime() == {"step": 2}
    # An airing that started or ended is written straight away.
    asyncio.run(store.async_set_air_runtime({"step": 3}, immediate=True))
    assert store.async_save.await_count == 2
    # Otherwise it is written once the interval has passed.
    clock[0] += storage_module.AIR_RUNTIME_SAVE_SECONDS
    asyncio.run(store.async_set_air_runtime({"step": 4}))
    assert store.async_save.await_count == 3


# Notifications


def test_a_recommendation_is_sent_once_per_cooldown(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        settings={"notify": _NOTIFY},
        snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True)},
        services=["mobile_app_phone", "mobile_app_tablet"],
    )
    _update(coordinator)
    calls = coordinator.hass.calls
    assert [(domain, service) for domain, service, _data in calls] == [
        ("notify", "mobile_app_phone"),
        ("notify", "mobile_app_tablet"),
    ]
    payload = calls[0][2]
    assert payload["title"] == "Bedroom: time to air"
    assert payload["message"].startswith("CO2 is 1500 ppm. Open a window for")
    assert payload["data"]["tag"] == "shs-air-bedroom"
    # A tap on the message opens the panel at the card of the room: `url`
    # for the iOS app, `clickAction` for the Android app.
    assert payload["data"]["url"] == "/smarthomeshop?air=bedroom"
    assert payload["data"]["clickAction"] == "/smarthomeshop?air=bedroom"
    # The buttons name the room, the request of this message and when it
    # was sent.
    request = air_runtime._request_key([])
    sent = int(datetime.fromisoformat(coordinator._runtime["bedroom"]["notified"]["recommend"]).timestamp())
    assert payload["data"]["actions"] == [
        {"action": f"{ACTION_DONE}bedroom~{request}~t{sent}", "title": "Aired"},
        {"action": f"{ACTION_SNOOZE}bedroom~{request}~t{sent}", "title": "Pause 1 hour"},
    ]
    assert coordinator.store.saved[-1][1] is True

    _update(coordinator)
    assert len(calls) == 2


def test_notifications_follow_the_language_of_home_assistant(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("slaapkamer", windows=[_WINDOW])],
        settings={"notify": _NOTIFY},
        snapshots={"slaapkamer": _snapshot(co2=1500.0, occupied=True)},
        services=["mobile_app_phone"],
    )
    coordinator.hass.config.language = "nl"
    _update(coordinator)
    payload = coordinator.hass.calls[0][2]
    assert payload["title"] == "Slaapkamer: tijd om te luchten"
    assert payload["data"]["actions"][0]["title"] == "Gelucht"


def test_airing_messages_wait_for_the_quiet_hours_and_come_once(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    settings = normalise_air_settings(
        {"notify": {"enabled": True, "targets": "all", "quiet_start": "22:00", "quiet_end": "07:00"}}
    )
    room = {
        "room_id": "bedroom", "room_name": "Bedroom", "state": "close_window",
        "close_reason": "cooled", "airing": {"started": "2026-01-10T22:10:00+00:00", "cooled": 2.1},
    }
    state: dict = {}
    night = datetime(2026, 1, 10, 23, 30, tzinfo=UTC)
    morning = datetime(2026, 1, 11, 7, 5, tzinfo=UTC)

    def send(now):
        return asyncio.run(coordinator._notify_airing(room, state, settings, now))

    # Held back at night, not forgotten: it goes out once the quiet hours end.
    assert send(night) is False
    assert coordinator.hass.calls == []
    assert send(morning) is True
    assert send(morning) is False
    assert len(coordinator.hass.calls) == 1
    assert coordinator.hass.calls[0][2]["title"] == "Bedroom: close the window"
    # The next airing gets its own message.
    room["airing"] = {"started": "2026-01-11T08:00:00+00:00", "cooled": 2.0}
    assert send(morning) is True


def test_the_real_message_follows_check_the_window_once(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    settings = normalise_air_settings({"notify": _NOTIFY})
    started = "2026-01-10T11:30:00+00:00"
    room = {
        "room_id": "bedroom", "room_name": "Bedroom", "state": "aired_enough", "temperature": None,
        "airing": {"started": started, "cooling": True, "cool_unknown": True},
    }
    state: dict = {}
    coordinator._runtime["bedroom"] = state
    day = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)

    def send():
        return asyncio.run(coordinator._notify_airing(room, state, settings, day))

    def titles():
        return [call[2]["title"] for call in coordinator.hass.calls if call[2].get("title")]

    # The temperature is gone and the air is fresh: "Check the window".
    assert send() is True
    assert titles() == ["Bedroom: check the window"]
    assert send() is False
    # The temperature is back and the room is not cool yet: the check no
    # longer applies and is taken off the phones; the airing goes on.
    room.update(state="airing", temperature=22.4, airing={"started": started, "cooling": True})
    assert send() is False
    assert "bedroom" in coordinator._clearing
    assert "showing" not in state["notified"]
    assert send() is False
    # Now it is cool enough: the real message of the same airing follows.
    room.update(state="aired_enough", temperature=20.1)
    assert send() is True
    assert titles()[-1] == "Bedroom: cool enough"
    assert state["notified"]["enough"] == started
    # The temperature goes again: no second check after the real message.
    room.update(temperature=None, airing={"started": started, "cooling": True, "cool_unknown": True})
    assert send() is False
    assert len(titles()) == 2


def test_check_the_window_for_a_lost_outdoor_temperature_is_taken_back(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    settings = normalise_air_settings({"notify": _NOTIFY})
    started = "2026-07-10T19:30:00+00:00"
    blind = {"started": started, "cooling": True, "cool_unknown": True, "outdoor_unknown": True}
    room = {
        "room_id": "bedroom", "room_name": "Bedroom", "state": "aired_enough", "temperature": 27.0,
        "airing": blind,
    }
    state: dict = {}
    coordinator._runtime["bedroom"] = state
    evening = datetime(2026, 7, 10, 20, 0, tzinfo=UTC)

    def send():
        return asyncio.run(coordinator._notify_airing(room, state, settings, evening))

    def said():
        return [
            (call[2]["title"], call[2]["message"])
            for call in coordinator.hass.calls
            if call[2].get("title")
        ]

    # The outdoor temperature is gone and the room is still warm.
    assert send() is True
    assert said() == [
        (
            "Bedroom: check the window",
            "The outdoor temperature is unknown. Close the window once the air coming in no longer feels cooler.",
        )
    ]
    assert send() is False
    # It is back and still cooler outside: the check is taken off the
    # phones and the airing goes on.
    room.update(state="airing", airing={"started": started, "cooling": True})
    assert send() is False
    assert "bedroom" in coordinator._clearing
    assert "showing" not in state["notified"]
    # Gone once more: the check is sent again.
    room.update(state="aired_enough", airing=blind)
    assert send() is True
    assert len(said()) == 2
    # Back, and as warm outside as inside: the window closes for this room.
    room.update(state="close_window", close_reason="not_cooler", airing={"started": started, "cooling": True})
    assert send() is True
    assert said()[-1] == (
        "Bedroom: close the window",
        "It is no longer cooler outside than inside. Close the window before the heat comes in.",
    )


def test_a_close_for_the_heat_is_taken_off_the_phones_when_the_advice_takes_it_back(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    settings = normalise_air_settings({"notify": _NOTIFY})
    started = "2026-07-10T19:30:00+00:00"
    airing = {"started": started, "cooling": True}
    evening = datetime(2026, 7, 10, 20, 0, tzinfo=UTC)

    def sends(reason):
        """The titles sent while the room closes for a reason, then airs on, then closes again."""
        coordinator.hass.calls.clear()
        coordinator._clearing.clear()
        room = {
            "room_id": "bedroom", "room_name": "Bedroom", "temperature": 27.0,
            "state": "close_window", "close_reason": reason, "airing": dict(airing),
        }
        state: dict = {}
        coordinator._runtime["bedroom"] = state

        def send():
            return asyncio.run(coordinator._notify_airing(room, state, settings, evening))

        assert send() is True
        assert send() is False
        # The advice takes it back: the card says the airing goes on.
        room.update(state="airing", close_reason=None)
        assert send() is False
        cleared = "bedroom" in coordinator._clearing
        assert cleared == ("showing" not in state["notified"])
        # And says close again later.
        room.update(state="close_window", close_reason=reason)
        again = send()
        titles = [call[2]["title"] for call in coordinator.hass.calls if call[2].get("title")]
        return cleared, again, titles

    # No longer cooler outside, or warmer: it was clearly cooler again, so
    # the message came off the phones and is sent again.
    for reason in ("not_cooler", "heat"):
        assert sends(reason) == (True, True, ["Bedroom: close the window"] * 2)
    # Any other reason to close is said once per airing and stays.
    assert sends("cooled") == (False, False, ["Bedroom: close the window"])


def test_the_measured_message_follows_airing_time_is_over(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    settings = normalise_air_settings({"notify": _NOTIFY})
    started = "2026-01-10T11:30:00+00:00"
    room = {
        "room_id": "bedroom", "room_name": "Bedroom", "state": "aired_enough", "co2": None,
        "airing": {"started": started, "unmeasured": True},
    }
    state: dict = {}
    coordinator._runtime["bedroom"] = state
    day = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)

    def send():
        return asyncio.run(coordinator._notify_airing(room, state, settings, day))

    def titles():
        return [call[2]["title"] for call in coordinator.hass.calls if call[2].get("title")]

    # The CO2 sensor went quiet and the planned time is up: the clock ends it.
    assert send() is True
    assert titles() == ["Bedroom: airing time is over"]
    assert send() is False
    # The sensor is back and the air is not fresh yet: that guess is taken
    # off the phones, and the airing goes on.
    room.update(state="airing", co2=1150.0, airing={"started": started})
    assert send() is False
    assert "bedroom" in coordinator._clearing
    assert "showing" not in state["notified"]
    # It goes quiet again with the time still up: the guess comes back once.
    room.update(state="aired_enough", co2=None, airing={"started": started, "unmeasured": True})
    assert send() is True
    assert send() is False
    assert titles() == ["Bedroom: airing time is over", "Bedroom: airing time is over"]
    # Back again, and then fresh as measured: the measured message follows,
    # once, and no guess after it.
    room.update(state="airing", co2=1100.0, airing={"started": started})
    assert send() is False
    room.update(state="aired_enough", co2=640.0, airing={"started": started})
    assert send() is True
    assert titles()[-1] == "Bedroom: aired enough"
    assert send() is False
    room.update(co2=None, airing={"started": started, "timed": True})
    assert send() is False
    assert len(titles()) == 3


def test_a_room_behind_takes_its_own_guess_back(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    now = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    started = (now - timedelta(minutes=6)).isoformat()
    data = {
        # No readings in the bedroom: its airing cannot say when it is done.
        "bedroom": {
            **_windowed("bedroom", "Bedroom", None, None, asks=False),
            "state": "airing", "airing": {"started": started, "open_ended": True},
        },
        "bathroom": {
            **_windowless("bathroom", "Bathroom", None, None),
            "recommended": False, "state": "aired_enough", "airing": {"started": started, "unmeasured": True},
        },
    }
    coordinator._runtime = {room_id: {} for room_id in data}
    settings = normalise_air_settings({"notify": _NOTIFY})
    asyncio.run(coordinator._send_notifications(data, {"bathroom": ["bedroom"]}, settings, now))
    assert [call[2]["title"] for call in coordinator.hass.calls] == ["Bathroom: airing time is over"]
    # Its CO2 is back and not fresh yet: the bathroom takes that message back
    # itself, although the bedroom speaks for the window.
    data["bathroom"].update({"state": "airing", "co2": 1100.0, "airing": {"started": started}})
    asyncio.run(coordinator._send_notifications(data, {"bathroom": ["bedroom"]}, settings, now))
    assert "bathroom" in coordinator._clearing
    assert coordinator._runtime["bathroom"]["notified"]["enough"] == f"{started}~withdrawn"


def test_a_window_opened_just_now_is_mentioned_in_the_quiet_hours(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    notify = {"enabled": True, "targets": "all", "quiet_start": "22:00", "quiet_end": "07:00"}
    settings = normalise_air_settings({"notify": notify})
    room = {
        "room_id": "bedroom", "room_name": "Bedroom", "state": "close_window",
        "close_reason": "limit", "airing": {"started": "2026-01-10T22:40:00+00:00"},
    }
    # Somebody opened it twenty minutes ago: they are still up.
    night = datetime(2026, 1, 10, 23, 0, tzinfo=UTC)
    assert asyncio.run(coordinator._notify_airing(room, {}, settings, night)) is True
    # A request to air never wakes anybody.
    assert _notify(coordinator, "recommend", notify, night) is False


def test_a_message_no_phone_took_is_tried_again(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone", "mobile_app_tablet"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    settings = normalise_air_settings({"notify": _NOTIFY})
    room = {
        "room_id": "bedroom", "room_name": "Bedroom", "state": "aired_enough",
        "airing": {"started": "2026-01-10T11:50:00+00:00"},
    }
    state: dict = {}
    day = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    coordinator.hass.failing = {"mobile_app_phone", "mobile_app_tablet"}
    assert asyncio.run(coordinator._notify_airing(room, state, settings, day)) is False
    assert "enough" not in state.get("notified", {})
    # The phone takes it, the tablet does not: the message is sent, and only
    # the tablet is tried again.
    coordinator.hass.failing = {"mobile_app_tablet"}
    assert asyncio.run(coordinator._notify_airing(room, state, settings, day)) is True
    assert state["notified"]["enough"] == "2026-01-10T11:50:00+00:00"
    assert [call[1] for call in coordinator.hass.calls] == ["mobile_app_phone"]
    coordinator.hass.failing = set()
    assert asyncio.run(coordinator._notify_airing(room, state, settings, day)) is False
    assert [call[1] for call in coordinator.hass.calls] == ["mobile_app_phone", "mobile_app_tablet"]
    assert "partly" not in state["notified"]
    # Done: nothing more goes out for this airing.
    assert asyncio.run(coordinator._notify_airing(room, state, settings, day)) is False
    assert len(coordinator.hass.calls) == 2


def _count_tries(monkeypatch, coordinator):
    tried = []
    send = coordinator._send

    async def counted(service, payload):
        tried.append(service)
        return await send(service, payload)

    monkeypatch.setattr(coordinator, "_send", counted)
    return tried


def test_a_phone_that_keeps_failing_is_tried_three_times_and_the_others_keep_their_reminders(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone", "mobile_app_tablet"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    settings = normalise_air_settings({"notify": {**_NOTIFY, "cooldown_minutes": 60}})
    room = {
        "room_id": "bedroom", "room_name": "Bedroom", "state": "air", "reason": "co2",
        "co2": 1500.0, "minutes": 6, "recommended": True,
        "recommended_since": "2026-01-10T11:58:00+00:00",
    }
    state: dict = {}
    coordinator.hass.failing = {"mobile_app_tablet"}
    start = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    tried = _count_tries(monkeypatch, coordinator)

    def update(minutes):
        when = start + timedelta(minutes=minutes)
        return asyncio.run(coordinator._notify_recommendation(room, state, settings, when))

    # Sent once the phone has it: the cooldown starts.
    assert update(0) is True
    assert state["notified"]["recommend"] == start.isoformat()
    # The tablet is tried on the next two updates, then left alone; the
    # phone does not get it twice.
    for minute in range(1, 6):
        assert update(minute) is False
    assert sorted(tried) == ["mobile_app_phone"] + ["mobile_app_tablet"] * 3
    assert "partly" not in state["notified"]
    # After the cooldown the phone gets the next reminder.
    assert update(61) is True
    assert [call[1] for call in coordinator.hass.calls] == ["mobile_app_phone", "mobile_app_phone"]


def test_a_request_that_grows_goes_to_every_phone_again(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone", "mobile_app_tablet"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    settings = normalise_air_settings({"notify": {**_NOTIFY, "cooldown_minutes": 60}})
    room = {
        "room_id": "bedroom", "room_name": "Bedroom", "state": "air", "reason": "co2",
        "co2": 1500.0, "minutes": 6, "recommended": True,
        "recommended_since": "2026-01-10T11:58:00+00:00", "asked_ids": [],
    }
    state: dict = {}
    coordinator.hass.failing = {"mobile_app_tablet"}
    start = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    tried = _count_tries(monkeypatch, coordinator)

    def update(minutes):
        when = start + timedelta(minutes=minutes)
        return asyncio.run(coordinator._notify_recommendation(room, state, settings, when))

    assert update(0) is True
    assert tried == ["mobile_app_phone", "mobile_app_tablet"]
    state["notified"]["also_for"] = []
    # Before the tablet is reached, the bathroom behind the window starts to
    # ask: the new message goes to both, the phone that had the old one too.
    room["asked_ids"] = ["bathroom"]
    coordinator.hass.failing = set()
    assert update(1) is True
    assert tried[2:] == ["mobile_app_phone", "mobile_app_tablet"]
    assert "partly" not in state["notified"]


def test_a_message_no_phone_takes_is_given_up_after_three_tries(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    settings = normalise_air_settings({"notify": _NOTIFY})
    room = {
        "room_id": "bedroom", "room_name": "Bedroom", "state": "aired_enough",
        "airing": {"started": "2026-01-10T11:50:00+00:00"},
    }
    state: dict = {}
    coordinator.hass.failing = {"mobile_app_phone"}
    day = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    tried = _count_tries(monkeypatch, coordinator)
    results = [asyncio.run(coordinator._notify_airing(room, state, settings, day)) for _ in range(5)]
    # Tried three times; the third counts it as sent, so no message every minute.
    assert results == [False, False, True, False, False]
    assert tried == ["mobile_app_phone"] * 3


def test_a_room_without_a_way_to_air_it_gets_no_request_to_open_a_window(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("cellar"), _room("living", 9000, windows=[_WINDOW])],
        settings={"notify": _NOTIFY, "rooms": {"cellar": {"window_mode": "none"}}},
        snapshots={"cellar": _snapshot(co2=1600.0, occupied=True), "living": _snapshot()},
        services=["mobile_app_phone"],
    )
    data = _update(coordinator)
    assert data["cellar"]["route_missing"] is True
    assert data["cellar"]["recommended"] is True
    assert coordinator.hass.calls == []


def test_a_room_without_a_way_to_air_it_is_not_told_to_close_a_window(monkeypatch):
    """A door opened in a stuffy room without a window: no airing, no message.

    Nor when a contact on that door, ticked for the room, reports it open.
    """
    clock = [datetime(2026, 1, 10, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    # A second contact ticked for it is gone from Home Assistant.
    monkeypatch.setattr(air_runtime.er, "async_get", lambda _hass: SimpleNamespace(async_get={}.get))
    snapshots = {"cellar": _snapshot(co2=1600.0, occupied=True), "living": _snapshot()}
    coordinator = _coordinator(
        monkeypatch,
        [_room("cellar"), _room("living", 9000, windows=[_WINDOW])],
        settings={
            "notify": _NOTIFY,
            "rooms": {"cellar": {"window_mode": "none", "window_entities": ["binary_sensor.cellar_door", "binary_sensor.old_door"]}},
        },
        snapshots=snapshots,
        states=[State("binary_sensor.cellar_door", "on")],
        services=["mobile_app_phone"],
    )
    for co2 in (1600.0, 1600.0, 1600.0, 1350.0, 1100.0, 900.0, 700.0, 600.0, 600.0):
        snapshots["cellar"] = _snapshot(co2=co2, occupied=True)
        clock[0] += timedelta(minutes=1)
        data = _update(coordinator)
    assert data["cellar"]["route_missing"] is True
    assert data["cellar"]["airing"] is None
    assert coordinator._runtime["cellar"]["session"] is None
    assert coordinator.hass.calls == []
    # Its door contact is no window to wait for: Mark as aired counts, also
    # with that door still open, as the card and its settings say. Nor does
    # its card name the gone one as holding anything up.
    assert data["cellar"]["window_entities"] == []
    assert data["cellar"]["missing_contacts"] == []
    assert asyncio.run(coordinator.async_mark_aired(["cellar"])) == ["cellar"]
    assert coordinator._runtime["cellar"]["airings_today"] == 1


def test_an_airing_can_be_ended_from_the_panel(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        snapshots={"bedroom": _snapshot(co2=900.0, occupied=True)},
    )
    _update(coordinator)
    started = (air_runtime.dt_util.utcnow() - timedelta(minutes=6)).isoformat()
    session = {"started": started, "source": "detected", "start": {"co2": 1400.0}, "time_constant": 4.0}
    coordinator._runtime["bedroom"]["session"] = dict(session)
    assert asyncio.run(coordinator.async_end_airing("bedroom", True)) == ["bedroom"]
    assert coordinator._runtime["bedroom"]["session"] is None
    assert coordinator._runtime["bedroom"]["airings_today"] == 1
    finished = [data for _kind, data in coordinator.hass.events if data["type"] == "airing_finished"]
    assert finished[-1]["room_name"] == "Bedroom"
    assert finished[-1]["source"] == "manual"
    assert finished[-1]["counted"] is True
    # The window was open for those six minutes.
    assert finished[-1]["aired_minutes"] == 6
    # On the bus `learned` only says whether anything was learned.
    assert isinstance(finished[-1]["learned"], bool)

    coordinator._runtime["bedroom"]["session"] = dict(session)
    assert asyncio.run(coordinator.async_end_airing("bedroom", False)) == ["bedroom"]
    assert coordinator._runtime["bedroom"]["airings_today"] == 1
    # No airing going on, or no such room: nothing to end.
    assert asyncio.run(coordinator.async_end_airing("bedroom", True)) == []
    assert asyncio.run(coordinator.async_end_airing("gone", True)) == []


def test_an_older_card_leaves_a_newer_airing_alone(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        snapshots={"bedroom": _snapshot(co2=900.0, occupied=True)},
    )
    _update(coordinator)
    now = air_runtime.dt_util.utcnow()
    shown = (now - timedelta(minutes=40)).isoformat()
    newer = {"started": (now - timedelta(minutes=5)).isoformat(), "source": "detected", "start": {"co2": 1400.0}, "time_constant": 4.0}
    coordinator._runtime["bedroom"]["session"] = dict(newer)
    # A card still showing the airing that began 40 minutes ago: neither
    # button touches the airing going on now.
    assert asyncio.run(coordinator.async_end_airing("bedroom", False, shown)) == []
    assert asyncio.run(coordinator.async_end_airing("bedroom", True, shown)) == []
    assert coordinator._runtime["bedroom"]["session"] == newer
    assert coordinator._runtime["bedroom"].get("detect_after") is None
    assert coordinator._runtime["bedroom"]["airings_today"] == 0
    assert not [data for _kind, data in coordinator.hass.events if data["type"] == "airing_finished"]
    # After a restart the card of the airing going on still ends it.
    coordinator._runtime = json.loads(json.dumps(coordinator._runtime))
    assert asyncio.run(coordinator.async_end_airing("bedroom", False, newer["started"])) == ["bedroom"]
    assert coordinator._runtime["bedroom"]["session"] is None
    assert coordinator._runtime["bedroom"]["airings_today"] == 0
    # With no airing left, an older card ends nothing either.
    assert asyncio.run(coordinator.async_end_airing("bedroom", True, newer["started"])) == []


def test_i_did_not_air_is_only_for_an_airing_the_readings_noticed(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        snapshots={"bedroom": _snapshot(co2=900.0, occupied=True)},
    )
    _update(coordinator)
    now = air_runtime.dt_util.utcnow()
    reported = {"started": (now - timedelta(minutes=8)).isoformat(), "source": "window", "start": {"co2": 1400.0}, "time_constant": 4.0}
    coordinator._runtime["bedroom"]["session"] = dict(reported)
    # A window contact reported this airing and has gone quiet since: "I did
    # not air" from a card shown before, a script or an older panel leaves it
    # alone, and says why.
    with pytest.raises(air_runtime.AiringGoesOn):
        asyncio.run(coordinator.async_end_airing("bedroom", False, reported["started"]))
    with pytest.raises(air_runtime.AiringGoesOn):
        asyncio.run(coordinator.async_end_airing("bedroom", False))
    assert coordinator._runtime["bedroom"]["session"] == reported
    assert coordinator._runtime["bedroom"].get("detect_after") is None
    assert not [data for _kind, data in coordinator.hass.events if data["type"] == "airing_finished"]
    # "Window is closed" still ends it, and it counts.
    assert asyncio.run(coordinator.async_end_airing("bedroom", True, reported["started"])) == ["bedroom"]
    assert coordinator._runtime["bedroom"]["session"] is None
    assert coordinator._runtime["bedroom"]["airings_today"] == 1


def test_i_did_not_air_says_the_window_is_open_while_a_contact_reports_it(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        settings={"rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}}},
        snapshots={"bedroom": _snapshot(co2=900.0, occupied=True)},
        states=[State("binary_sensor.window", "on")],
    )
    _update(coordinator)
    session = coordinator._runtime["bedroom"]["session"]
    assert session["source"] == "window"
    # The card still showed it as recognised from the readings: the contact
    # that reports it open now answers first.
    with pytest.raises(air_runtime.WindowStillOpen):
        asyncio.run(coordinator.async_end_airing("bedroom", False, session["started"]))
    assert coordinator._runtime["bedroom"]["session"] == session


def test_window_is_closed_also_ends_the_airing_of_a_room_aired_through_it(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 900.0, 900.0)
    _update(coordinator)
    assert coordinator.data["bathroom"]["via"] == ["bedroom"]
    now = air_runtime.dt_util.utcnow()
    started = (now - timedelta(minutes=9)).isoformat()

    def airing():
        for room_id in ("bedroom", "bathroom"):
            coordinator._runtime[room_id]["session"] = {"started": started, "source": "detected", "start": {"co2": 1400.0}, "time_constant": 4.0}
            # Too few readings yet to tell from them that the airing ended.
            coordinator._samples.pop(room_id, None)

    # "I did not air" on the bedroom says nothing about the bathroom.
    airing()
    assert asyncio.run(coordinator.async_end_airing("bedroom", False, started)) == ["bedroom"]
    assert coordinator._runtime["bedroom"]["session"] is None
    assert coordinator._runtime["bathroom"]["session"] is not None
    # "Window is closed" on the bedroom closes the window the bathroom is
    # aired through: its airing ends and counts too, so it does not ask
    # afterwards to close that window.
    coordinator.hass.events.clear()
    airing()
    assert asyncio.run(coordinator.async_end_airing("bedroom", True, started)) == ["bedroom", "bathroom"]
    assert coordinator._runtime["bedroom"]["session"] is None
    assert coordinator._runtime["bathroom"]["session"] is None
    assert coordinator._runtime["bathroom"]["airings_today"] == 1
    finished = sorted(data["room_id"] for _kind, data in coordinator.hass.events if data["type"] == "airing_finished")
    assert finished == ["bathroom", "bedroom"]


def test_window_is_closed_on_the_room_behind_also_ends_the_airing_of_the_window_room(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 900.0, 900.0)
    _update(coordinator)
    now = air_runtime.dt_util.utcnow()
    started = (now - timedelta(minutes=9)).isoformat()

    def airing():
        for room_id in ("bedroom", "bathroom"):
            coordinator._runtime[room_id]["session"] = {"started": started, "source": "detected", "start": {"co2": 1400.0}, "time_constant": 4.0}
            # Too few readings yet to tell from them that the airing ended.
            coordinator._samples.pop(room_id, None)

    # Each card names the other airing its Window is closed ends.
    airing()
    _update(coordinator)
    assert coordinator.data["bedroom"]["closes_with_ids"] == ["bathroom"]
    assert coordinator.data["bathroom"]["closes_with_ids"] == ["bedroom"]
    assert coordinator.data["bathroom"]["closes_with"] == ["Bedroom"]
    # Pressed on the bathroom, aired only through the bedroom's window: that
    # window was closed, so the bedroom's airing ends as well.
    airing()
    assert asyncio.run(coordinator.async_end_airing("bathroom", True, started)) == ["bathroom", "bedroom"]
    assert coordinator._runtime["bedroom"]["session"] is None
    assert coordinator.data["bathroom"]["closes_with_ids"] == []
    # A card that named no other room ends its own airing alone.
    airing()
    assert asyncio.run(coordinator.async_end_airing("bathroom", True, started, [])) == ["bathroom"]
    assert coordinator._runtime["bedroom"]["session"] is not None


def test_an_older_card_does_not_end_an_airing_a_contact_shows_open(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        settings={"rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}}},
        snapshots={"bedroom": _snapshot(co2=900.0, occupied=True)},
        states=[State("binary_sensor.window", "on")],
    )
    _update(coordinator)
    assert coordinator._runtime["bedroom"]["session"] is not None
    # "Window is closed" from a card shown while the contact was quiet.
    with pytest.raises(HomeAssistantError):
        asyncio.run(coordinator.async_end_airing("bedroom", True))
    assert coordinator._runtime["bedroom"]["session"] is not None
    assert coordinator._runtime["bedroom"]["airings_today"] == 0


def test_forgetting_what_rooms_learned_is_for_administrators(monkeypatch):
    public: list = []
    admin: list = []
    hass = SimpleNamespace(
        services=SimpleNamespace(async_register=lambda _domain, name, *_args, **_kw: public.append(name))
    )
    monkeypatch.setattr(
        air_runtime,
        "async_register_admin_service",
        lambda _hass, _domain, name, *_args, **_kw: admin.append(name),
    )
    air_runtime._register_services(hass, None)
    assert admin == [air_runtime.SERVICE_RESET_LEARNING]
    assert sorted(public) == sorted([air_runtime.SERVICE_MARK_AIRED, air_runtime.SERVICE_PAUSE])


def test_pause_and_reset_say_so_when_they_reach_no_room(monkeypatch):
    handlers = {}
    hass = SimpleNamespace(
        services=SimpleNamespace(async_register=lambda _domain, name, handler, **_kw: handlers.__setitem__(name, handler))
    )
    monkeypatch.setattr(
        air_runtime,
        "async_register_admin_service",
        lambda _hass, _domain, name, handler, **_kw: handlers.__setitem__(name, handler),
    )

    async def nothing(*_args):
        return []

    coordinator = SimpleNamespace(async_snooze=nothing, async_reset_learning=nothing, async_mark_aired=nothing)
    air_runtime._register_services(hass, coordinator)
    monkeypatch.setattr(air_runtime, "_room_ids_from_call", lambda _hass, _call: ["gone"])
    call = SimpleNamespace(data={"room_id": "gone", "hours": 1.0})
    for name in (air_runtime.SERVICE_MARK_AIRED, air_runtime.SERVICE_PAUSE, air_runtime.SERVICE_RESET_LEARNING):
        with pytest.raises(HomeAssistantError):
            asyncio.run(handlers[name](call))


def _notify(coordinator, kind, notify, now, **room):
    settings = normalise_air_settings({"notify": notify})
    advice = {"room_id": "bedroom", "room_name": "Bedroom", "state": "air", "reason": "co2", "co2": 1500.0, "minutes": 6, **room}
    return asyncio.run(coordinator._notify(kind, advice, settings, now))


def test_nothing_is_sent_in_the_quiet_hours(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    notify = {"enabled": True, "targets": "all", "quiet_start": "22:00", "quiet_end": "07:00"}
    night = datetime(2026, 1, 10, 23, 30, tzinfo=UTC)
    day = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    assert _notify(coordinator, "recommend", notify, night) is False
    assert coordinator.hass.calls == []
    assert _notify(coordinator, "recommend", notify, day) is True
    assert len(coordinator.hass.calls) == 1


def test_each_kind_of_message_can_be_switched_off(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
    day = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    assert _notify(coordinator, "enough", {**_NOTIFY, "enough": False}, day) is False
    assert _notify(coordinator, "close", {**_NOTIFY, "enabled": False}, day) is False
    assert coordinator.hass.calls == []
    assert _notify(coordinator, "enough", _NOTIFY, day) is True
    payload = coordinator.hass.calls[0][2]
    assert payload["title"] == "Bedroom: aired enough"
    # Only the request to air carries the Done and Snooze buttons.
    assert "actions" not in payload["data"]


def test_without_a_phone_nothing_is_sent(monkeypatch):
    coordinator = _coordinator(monkeypatch, [])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    day = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    assert _notify(coordinator, "recommend", _NOTIFY, day) is False


def test_the_buttons_of_a_notification_do_their_work(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True)},
    )
    _update(coordinator)

    tasks: list = []
    coordinator.hass.async_create_task = tasks.append

    coordinator._notification_action(
        SimpleNamespace(data={"action": f"{ACTION_SNOOZE}bedroom"})
    )
    asyncio.run(tasks.pop())
    assert coordinator._runtime["bedroom"]["snoozed_until"] is not None
    assert coordinator.data["bedroom"]["snoozed_until"] is not None

    coordinator._notification_action(
        SimpleNamespace(data={"action": f"{ACTION_DONE}bedroom"})
    )
    asyncio.run(tasks.pop())
    assert coordinator._runtime["bedroom"]["last_aired"] is not None
    # The refreshes after the buttons send nothing new.
    for task in tasks:
        if inspect.iscoroutine(task):
            task.close()
    finished = [data for _kind, data in coordinator.hass.events if data["type"] == "airing_finished"]
    assert finished == [
        {
            "type": "airing_finished",
            "room_id": "bedroom",
            "room_name": "Bedroom",
            # What the room shows after the change, as on every other event:
            # the sensors still ask for air.
            "state": "air",
            "reason": "co2",
            "minutes": coordinator.data["bedroom"]["minutes"],
            # No window shared with another room.
            "shared_minutes": None,
            # Marked by hand: how long the window was open is not known.
            "aired_minutes": 0,
            "source": "manual",
            "counted": True,
            "learned": False,
        }
    ]
    assert coordinator.data["bedroom"]["minutes"] > 0

    # A button of another app is none of our business.
    coordinator._notification_action(SimpleNamespace(data={"action": "OTHER"}))
    assert tasks == []


def test_snoozing_and_forgetting_only_touch_known_rooms(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW]), _room("office", 9000, windows=[_WINDOW])],
        snapshots={"bedroom": _snapshot(), "office": _snapshot()},
    )
    _update(coordinator)
    assert asyncio.run(coordinator.async_snooze(["bedroom", "gone"], 2)) == ["bedroom"]
    assert coordinator._runtime["bedroom"]["snoozed_until"] is not None
    assert coordinator._runtime["office"]["snoozed_until"] is None

    # No room named: every room; zero hours ends the pause.
    assert asyncio.run(coordinator.async_snooze(None, 0)) == ["bedroom", "office"]
    assert coordinator._runtime["bedroom"]["snoozed_until"] is None

    coordinator._runtime["office"]["model"]["exchange_factor"] = 2.4
    coordinator._runtime["office"]["model"]["exchange_samples"] = 5
    assert asyncio.run(coordinator.async_reset_learning(["office"])) == ["office"]
    assert coordinator._runtime["office"]["model"]["exchange_samples"] == 0
    assert asyncio.run(coordinator.async_mark_aired(["gone"])) == []


def _shared(state_bedroom, state_bathroom, **bedroom):
    started = "2026-01-10T12:00:00+00:00"
    data = {
        "bedroom": {
            "room_id": "bedroom", "room_name": "Bedroom", "has_window": True, "via": [],
            "state": state_bedroom, "close_reason": None,
            "airing": {"started": started, "remaining_minutes": 0}, **bedroom,
        },
        "bathroom": {
            "room_id": "bathroom", "room_name": "Bathroom", "has_window": False, "via": ["bedroom"],
            "state": state_bathroom, "close_reason": None,
            "airing": {"started": started, "remaining_minutes": 4},
        },
        "study": {
            "room_id": "study", "room_name": "Study", "has_window": True, "via": [],
            "state": "aired_enough", "close_reason": None,
            "airing": {"started": started, "remaining_minutes": 0},
        },
    }
    runtime = {"bedroom": {}, "bathroom": {}, "study": {}}
    return data, runtime


def test_a_room_keeps_the_window_open_while_a_room_aired_through_it_needs_it():
    data, runtime = _shared("aired_enough", "airing")
    silent = air_runtime._share_windows(data, runtime)
    assert data["bedroom"]["state"] == "airing"
    assert data["bedroom"]["airing"]["waiting_for"] == ["Bathroom"]
    assert data["bedroom"]["airing"]["remaining_minutes"] == 4
    # Another window is not involved.
    assert data["study"]["state"] == "aired_enough"
    # The window is mentioned once, by the room it belongs to.
    assert silent == {"bathroom": ["bedroom"]}


def test_the_room_at_the_window_knows_which_room_behind_it_the_window_does_not_get_fresh():
    """Two rooms are aired through the bedroom; in one of them somebody keeps the CO2 up."""
    data, runtime = _shared("aired_enough", "airing")
    # The bathroom is past its time and its card says that the window does
    # not get its air fresh with somebody in: it has no minutes to count.
    data["bathroom"]["airing"] = {
        **data["bathroom"]["airing"], "remaining_minutes": None, "extended": True,
        "unreachable": True, "open_wider": True,
    }
    # The landing behind the bedroom needs six more minutes.
    data["landing"] = {
        "room_id": "landing", "room_name": "Landing", "has_window": False, "via": ["bedroom"],
        "state": "airing", "close_reason": None,
        "airing": {"started": "2026-01-10T12:00:00+00:00", "remaining_minutes": 6, "extended": True, "unreachable": False},
    }
    runtime["landing"] = {}
    air_runtime._share_windows(data, runtime)
    held = data["bedroom"]["airing"]
    # The bedroom keeps its window open for both, and knows for which of
    # them that is not "a little longer": its card says so.
    assert data["bedroom"]["state"] == "airing"
    assert held["waiting_for"] == ["Bathroom", "Landing"]
    assert held["waiting_unreachable"] == ["Bathroom"]
    assert (held["remaining_minutes"], held["closes_first"]) == (6, False)
    # The rooms behind it say what they said.
    assert (data["bathroom"]["state"], data["bathroom"]["airing"]["unreachable"]) == ("airing", True)
    assert "waiting_unreachable" not in data["bathroom"]["airing"]
    # The bathroom gets there after all, with minutes again.
    data, runtime = _shared("aired_enough", "airing")
    data["bathroom"]["airing"] = {
        **data["bathroom"]["airing"], "extended": True, "unreachable": False, "open_wider": False,
    }
    air_runtime._share_windows(data, runtime)
    assert data["bedroom"]["airing"]["waiting_for"] == ["Bathroom"]
    assert data["bedroom"]["airing"]["waiting_unreachable"] == []
    assert (data["bedroom"]["airing"]["remaining_minutes"], data["bedroom"]["airing"]["closes_first"]) == (4, False)
    # The heating is on: the card of the bathroom counts down the nine
    # minutes until the window closes for the warmth, and still says that
    # opening it wider is what helps. The bedroom is the room that can do
    # that, so it knows: for whom, and that its minutes are those until
    # the window closes. The landing has twelve planned minutes left, which
    # the window does not stay open for.
    data, runtime = _shared("aired_enough", "airing")
    data["bathroom"]["airing"] = {
        **data["bathroom"]["airing"], "remaining_minutes": 9, "extended": True,
        "unreachable": False, "open_wider": True, "closes_first": True,
    }
    data["landing"] = {
        "room_id": "landing", "room_name": "Landing", "has_window": False, "via": ["bedroom"],
        "state": "airing", "close_reason": None,
        "airing": {"started": "2026-01-10T12:00:00+00:00", "remaining_minutes": 12, "extended": False},
    }
    runtime["landing"] = {}
    air_runtime._share_windows(data, runtime)
    held = data["bedroom"]["airing"]
    assert held["waiting_for"] == ["Bathroom", "Landing"]
    assert held["waiting_unreachable"] == ["Bathroom"]
    assert (held["remaining_minutes"], held["closes_first"]) == (9, True)
    # Two rooms that the window closes before: the one that comes first.
    data["bedroom"]["state"] = "aired_enough"
    data["landing"]["airing"] = {
        **data["landing"]["airing"], "remaining_minutes": 5, "extended": True, "closes_first": True,
    }
    air_runtime._share_windows(data, runtime)
    held = data["bedroom"]["airing"]
    assert (held["remaining_minutes"], held["closes_first"]) == (5, True)
    assert held["waiting_unreachable"] == ["Bathroom"]
    # A window that closes first for a room whose window lets enough
    # through: the countdown without anything to open wider.
    data, runtime = _shared("aired_enough", "airing")
    data["bathroom"]["airing"] = {
        **data["bathroom"]["airing"], "remaining_minutes": 9, "extended": True,
        "unreachable": False, "open_wider": False, "closes_first": True,
    }
    air_runtime._share_windows(data, runtime)
    held = data["bedroom"]["airing"]
    assert (held["waiting_unreachable"], held["remaining_minutes"], held["closes_first"]) == ([], 9, True)
    # A bedroom that still airs for itself waits for nobody.
    data, runtime = _shared("airing", "airing")
    data["bathroom"]["airing"] = {**data["bathroom"]["airing"], "remaining_minutes": None, "unreachable": True}
    air_runtime._share_windows(data, runtime)
    assert "waiting_for" not in data["bedroom"]["airing"]
    assert "waiting_unreachable" not in data["bedroom"]["airing"]
    assert "closes_first" not in data["bedroom"]["airing"]


def test_a_room_without_readings_does_not_hold_a_shared_window_open():
    data, runtime = _shared("aired_enough", "airing")
    # The bathroom has no readings and no planned time: nothing says when it
    # is done, so the bedroom does not wait for it.
    data["bathroom"]["airing"] = {**data["bathroom"]["airing"], "remaining_minutes": None, "open_ended": True}
    air_runtime._share_windows(data, runtime)
    assert data["bedroom"]["state"] == "aired_enough"
    assert "waiting_for" not in data["bedroom"]["airing"]
    # It keeps its own honest state.
    assert data["bathroom"]["state"] == "airing"


def test_a_limit_in_one_room_closes_the_shared_window_for_all():
    data, runtime = _shared("close_window", "airing", close_reason="limit")
    runtime["bathroom"]["session"] = {"started": "2026-01-10T12:00:00+00:00"}
    silent = air_runtime._share_windows(data, runtime)
    assert data["bathroom"]["state"] == "close_window"
    assert data["bathroom"]["close_reason"] == "limit"
    # The message names the room the limit is about.
    assert data["bathroom"]["close_from"] == {"room_name": "Bedroom", "cooled": None, "limited_by": None, "brief": None}
    assert "close_from" not in data["bedroom"]
    # It warms up afterwards as if it had closed by itself.
    assert runtime["bathroom"]["session"]["group_close_reason"] == "limit"
    # Nothing is marked as sent before a phone took the message.
    assert silent == {"bathroom": ["bedroom"]}
    assert "notified" not in runtime["bathroom"]


def test_a_window_that_closes_for_another_room_says_of_the_airing_what_a_room_that_closes_itself_says():
    # What a room says of its airing once its window is to close: none of
    # its minutes are left, and nothing that is only said of an airing
    # that goes on. In the heating season for a time that was kept short
    # and for an airing at twice its time, and on a warm day for outdoor
    # air that got warmer than the room.
    start = Conditions(temperature=20, humidity=55, co2=1500, outdoor_temperature=17, heating=True)
    stuffy = Conditions(temperature=20, humidity=54, co2=1400, outdoor_temperature=17, heating=True)
    someone = {"people": 1.0, "present": 1.0, "volume": 40.0}
    summer = Conditions(temperature=25, humidity=55, co2=1500, outdoor_temperature=22)
    warmer = Conditions(temperature=25, humidity=55, co2=1300, outdoor_temperature=27)
    closes = [
        airing_progress(30, 30, start, stuffy, time_constant=60, targets={"co2": 650}, limited_by="maximum", **someone),
        airing_progress(60, 30, start, stuffy, time_constant=20, targets={"co2": 650}, **someone),
        airing_progress(2, None, summer, warmer, time_constant=4),
    ]
    assert [(step["state"], step["close_reason"]) for step in closes] == [
        ("close_window", "limit"), ("close_window", "long"), ("close_window", "heat"),
    ]
    assert air_runtime._CLOSED == {
        "remaining_minutes": 0, "extended": False, "closes_first": False,
        "unreachable": False, "open_wider": False, "settles": False,
    }
    for step in closes:
        assert {key: step[key] for key in air_runtime._CLOSED} == air_runtime._CLOSED, step["close_reason"]
    # The same airing a minute before the window closes for the warmth
    # says all of it the other way: that is what a room at the window of
    # another room may still be saying when that one closes.
    counting = airing_progress(59, 30, start, stuffy, time_constant=20, targets={"co2": 650}, **someone)
    assert {key: counting[key] for key in air_runtime._CLOSED} == {
        "remaining_minutes": 1, "extended": True, "closes_first": True,
        "unreachable": False, "open_wider": True, "settles": False,
    }
    # The bathroom is aired through the bedroom, and the bedroom reaches
    # the limit of its time. The airing of the bathroom was going on: it
    # counted down to where the window closes for the warmth, it had no
    # minutes and the bar, or it was still within its planned time.
    kept = {
        "started": "2026-01-10T12:00:00+00:00", "source": "contact", "planned_minutes": 12,
        "elapsed_minutes": 20.0, "replaced": 0.61, "replaced_from": "co2", "cooled": 0.4, "unfinished": True,
    }
    going = (
        {"remaining_minutes": 4, "extended": True, "closes_first": True,
         "unreachable": False, "open_wider": True, "settles": False},
        {"remaining_minutes": None, "extended": True, "closes_first": False,
         "unreachable": True, "open_wider": True, "settles": True, "tell_wider": True},
        {"remaining_minutes": 7, "extended": False, "closes_first": False,
         "unreachable": False, "open_wider": False, "settles": False},
    )
    for said in going:
        data, runtime = _shared("close_window", "airing", close_reason="limit")
        data["bathroom"]["airing"] = {**kept, **said}
        air_runtime._share_windows(data, runtime)
        assert (data["bathroom"]["state"], data["bathroom"]["close_reason"]) == ("close_window", "limit")
        # As if it closed by itself, and what it knows of its own airing
        # stays, also whether its air was fresh. Nothing is left to tell
        # the phones about opening the window wider.
        assert data["bathroom"]["airing"] == {**kept, **air_runtime._CLOSED, "tell_wider": False}, said
        # The Airing sensor passes that on.
        entity = object.__new__(air_entities.SmartHomeShopAiringBinarySensor)
        entity._room_id = "bathroom"
        entity.coordinator = SimpleNamespace(data=data)
        attributes = entity.extra_state_attributes
        assert {key: attributes[key] for key in air_runtime._CLOSED} == air_runtime._CLOSED, said
        assert (attributes["unfinished"], attributes["planned_minutes"], attributes["replaced"]) == (True, 12, 0.61)
        # The room that closes for itself says the same.
        assert data["bedroom"]["airing"] == {"started": kept["started"], **air_runtime._CLOSED, "tell_wider": False}
        # Another window is not involved.
        assert data["study"]["airing"] == {"started": kept["started"], "remaining_minutes": 0}
    # A window that stays open for a room behind it leaves what that room
    # says as it is, and takes its minutes from it.
    data, runtime = _shared("aired_enough", "airing")
    data["bathroom"]["airing"] = {**kept, **going[0]}
    air_runtime._share_windows(data, runtime)
    assert data["bathroom"]["airing"] == {**kept, **going[0]}
    assert (data["bedroom"]["airing"]["remaining_minutes"], data["bedroom"]["airing"]["closes_first"]) == (4, True)


def test_a_time_kept_short_for_the_window_room_closes_for_that_room():
    # The bedroom set the end of the one request and is fresh already; the
    # bathroom reaches that end first. The message is about the bedroom.
    data, runtime = _shared("aired_enough", "close_window")
    data["bathroom"]["close_reason"] = "limit"
    data["bathroom"]["airing"]["limit_room"] = "bedroom"
    air_runtime._share_windows(data, runtime)
    assert (data["bedroom"]["state"], data["bedroom"]["close_reason"]) == ("close_window", "limit")
    # The bedroom closes for itself: no other room named.
    assert "close_from" not in data["bedroom"]
    assert data["bathroom"]["close_from"] == {"room_name": "Bedroom", "cooled": None, "limited_by": None, "brief": None}


def test_the_most_pressing_reason_closes_a_shared_window():
    data, runtime = _shared("close_window", "close_window", close_reason="long")
    data["bathroom"]["close_reason"] = "cooled"
    data["bathroom"]["airing"]["cooled"] = 2.04
    air_runtime._share_windows(data, runtime)
    # Cooled weighs more than open for long: both rooms say the room cooled,
    # and the bedroom names the bathroom that did.
    assert data["bedroom"]["close_reason"] == "cooled"
    assert data["bedroom"]["close_from"] == {"room_name": "Bathroom", "cooled": 2.04, "limited_by": None, "brief": None}
    assert data["bathroom"]["close_reason"] == "cooled"
    assert "close_from" not in data["bathroom"]


def test_a_room_aired_through_two_windows_hears_from_both():
    started = "2026-01-10T12:00:00+00:00"
    data = {
        "bedroom": {
            "room_id": "bedroom", "room_name": "Bedroom", "has_window": True, "via": [],
            "state": "airing", "airing": {"started": started, "remaining_minutes": 3},
        },
        "study": {
            "room_id": "study", "room_name": "Study", "has_window": True, "via": [],
            "state": "airing", "airing": {"started": started, "remaining_minutes": 5},
        },
        "hallway": {
            "room_id": "hallway", "room_name": "Hallway", "has_window": False,
            "via": ["bedroom", "study"], "state": "airing",
            "airing": {"started": started, "remaining_minutes": 6},
        },
    }
    speakers = air_runtime._share_windows(data, {"bedroom": {}, "study": {}, "hallway": {}})
    # Each room with a window speaks for its own: neither is silenced.
    assert speakers == {"hallway": ["bedroom", "study"]}


def test_a_held_room_keeps_what_its_own_airing_knows():
    data, runtime = _shared("aired_enough", "airing")
    data["bedroom"]["airing"]["unmeasured"] = True
    air_runtime._share_windows(data, runtime)
    assert data["bedroom"]["state"] == "airing"
    # Its own sensor went quiet: the panel must not call the air here fresh.
    assert data["bedroom"]["airing"]["unmeasured"] is True
    assert data["bedroom"]["airing"]["waiting_for"] == ["Bathroom"]


def test_events_follow_what_a_room_shows_after_sharing():
    held = {"room_id": "bedroom", "state": "airing", "close_reason": None}
    state = {"session": {"enough_sent": True, "close_sent": False}}
    # Held open for another room: not aired enough yet, that comes later.
    assert air_runtime._shown_events(held, state, [{"type": "aired_enough"}]) == []
    assert state["session"]["enough_sent"] is False
    # A guess held back the same way comes later as a guess.
    state = {"session": {"enough_sent": False, "guess_sent": True, "close_sent": False}}
    assert air_runtime._shown_events(held, state, [{"type": "aired_enough", "measured": False}]) == []
    assert state["session"]["guess_sent"] is False

    closed = {"room_id": "bathroom", "state": "close_window", "close_reason": "limit"}
    state = {"session": {"enough_sent": False, "close_sent": False}}
    # Closed for another room: it gets its own close event, once.
    assert air_runtime._shown_events(closed, state, []) == [
        {"type": "close_window", "close_reason": "limit", "unfinished": False, "unfinished_for": []}
    ]
    assert air_runtime._shown_events(closed, state, []) == []
    # Whether its own air was fresh goes with it, whichever room the
    # window closes for, and so do the other rooms at the window whose air
    # is not: an automation tells the end of an airing from a window that
    # was left open by the event alone.
    state = {"session": {"enough_sent": False, "close_sent": False}}
    behind = {**closed, "airing": {"unfinished": True, "unfinished_for": ["Hall"]}}
    assert air_runtime._shown_events(behind, state, []) == [
        {"type": "close_window", "close_reason": "limit", "unfinished": True, "unfinished_for": ["Hall"]}
    ]

    # Its own close event carries the reason the group chose, and what it
    # said of its own air.
    state = {"session": {"enough_sent": False, "close_sent": True}}
    events = [{"type": "close_window", "close_reason": "long", "unfinished": True}]
    assert air_runtime._shown_events(closed, state, events) == [
        {"type": "close_window", "close_reason": "limit", "unfinished": True, "unfinished_for": []}
    ]
    # A room that is fresh itself and closes for the heating season names
    # the rooms at its window that are not, on its own event as well.
    fresh = {
        "room_id": "bedroom", "state": "close_window", "close_reason": "long",
        "airing": {"unfinished": False, "unfinished_for": ["Bathroom", "Landing"]},
    }
    events = [{"type": "close_window", "close_reason": "long", "unfinished": False}]
    assert air_runtime._shown_events(fresh, state, events) == [
        {"type": "close_window", "close_reason": "long", "unfinished": False, "unfinished_for": ["Bathroom", "Landing"]}
    ]
    # The list on the event is its own: changing it does not change the room.
    sent = air_runtime._shown_events(fresh, state, events)[0]["unfinished_for"]
    sent.append("Closet")
    assert fresh["airing"]["unfinished_for"] == ["Bathroom", "Landing"]
    # A list that is not there, or empty, is an empty one.
    for airing in (None, {}, {"unfinished_for": None}, {"unfinished_for": []}):
        alone = {**fresh, "airing": airing}
        assert air_runtime._shown_events(alone, state, events)[0]["unfinished_for"] == [], airing


def test_a_fresh_room_names_the_rooms_at_its_window_the_heating_season_ends_the_airing_for():
    # The bathroom is aired through the bedroom. The heating season ends the
    # airing before the air of the bathroom is fresh; that of the bedroom is.
    data, runtime = _shared("aired_enough", "close_window")
    data["bathroom"]["close_reason"] = "long"
    data["bathroom"]["airing"] = {**data["bathroom"]["airing"], "remaining_minutes": None, "unfinished": True}
    data["bedroom"]["airing"]["unfinished"] = False
    air_runtime._share_windows(data, runtime)
    for room_id in ("bedroom", "bathroom"):
        assert (data[room_id]["state"], data[room_id]["close_reason"]) == ("close_window", "long")
    # One message goes out for the window, that of the bedroom. It says
    # which room is not fresh yet, and its own air stays what it was.
    assert data["bedroom"]["airing"]["unfinished_for"] == ["Bathroom"]
    assert data["bedroom"]["airing"]["unfinished"] is False
    assert "unfinished_for" not in data["bathroom"]["airing"]
    assert build_message("close", data["bedroom"], "en") == (
        "Bedroom: time to close the window",
        "The air in Bathroom is not fresh yet, but close the window now to keep the warmth in. Air again a little later.",
    )
    # The Advice sensor of both says time to close: this went as planned.
    assert [air_entities._advice_state(data[room_id]) for room_id in ("bedroom", "bathroom")] == ["time_to_close"] * 2
    # The window of the study is another one.
    assert "unfinished_for" not in data["study"]["airing"]
    # Two rooms behind the window that are not fresh, and one that is.
    data, runtime = _shared("aired_enough", "close_window")
    data["bathroom"]["close_reason"] = "long"
    data["bathroom"]["airing"]["unfinished"] = True
    for room_id, name, unfinished in (("landing", "Landing", True), ("closet", "Closet", False)):
        data[room_id] = {
            "room_id": room_id, "room_name": name, "has_window": False, "via": ["bedroom"],
            "state": "close_window" if unfinished else "aired_enough", "close_reason": "long" if unfinished else None,
            "airing": {"started": "2026-01-10T12:00:00+00:00", "remaining_minutes": None, "unfinished": unfinished},
        }
        runtime[room_id] = {}
    air_runtime._share_windows(data, runtime)
    assert data["bedroom"]["airing"]["unfinished_for"] == ["Bathroom", "Landing"]
    # The closet is fresh as well, and names them too: its card is about
    # the same window.
    assert (data["closet"]["state"], data["closet"]["close_reason"]) == ("close_window", "long")
    assert data["closet"]["airing"]["unfinished_for"] == ["Bathroom", "Landing"]
    # A room that is not fresh itself says that of itself.
    assert "unfinished_for" not in data["bathroom"]["airing"]
    assert "unfinished_for" not in data["landing"]["airing"]
    # Every room at the window is fresh: a window that was left open.
    data, runtime = _shared("close_window", "aired_enough", close_reason="long")
    air_runtime._share_windows(data, runtime)
    assert (data["bathroom"]["state"], data["bathroom"]["close_reason"]) == ("close_window", "long")
    for room_id in ("bedroom", "bathroom"):
        assert "unfinished_for" not in data[room_id]["airing"], room_id
    assert build_message("close", {**data["bedroom"], "airing": {**data["bedroom"]["airing"], "elapsed_minutes": 52.0}}, "en") == (
        "Bedroom: close the window",
        "Aired for 52 minutes. Close the window to keep the warmth in.",
    )
    # Another reason to close has its own sentence, which names what it
    # closes for: nothing is added to it.
    for reason in ("limit", "cooled", "heat"):
        data, runtime = _shared("aired_enough", "close_window")
        data["bathroom"]["close_reason"] = reason
        data["bathroom"]["airing"]["unfinished"] = True
        air_runtime._share_windows(data, runtime)
        assert data["bedroom"]["close_reason"] == reason
        assert "unfinished_for" not in data["bedroom"]["airing"], reason


def test_the_message_of_a_shared_window_says_which_room_is_not_fresh_when_the_heating_season_ends_the_airing(monkeypatch):
    """Bedroom and bathroom ask together on a mild day with the heating on; the bathroom is aired through the bedroom."""
    clock = [datetime(2026, 1, 10, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)

    def home(language):
        coordinator = _coordinator(
            monkeypatch,
            [_room("bathroom", 0, doors=[_DOOR_RIGHT]), _room("bedroom", 4100, windows=[_WINDOW])],
            settings={
                "notify": _NOTIFY,
                "heating": {"mode": "on"},
                "rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}},
            },
            snapshots={
                "bathroom": _snapshot(co2=1500.0, occupied=True),
                "bedroom": _snapshot(co2=1500.0, occupied=True),
            },
            states=[State("binary_sensor.window", "off")],
            services=["mobile_app_phone"],
        )
        coordinator.hass.config.language = language
        coordinator.hass.states.set(_weather(temperature=15.0, humidity=60))
        return coordinator

    def aired(language="en"):
        """The steps of the airing: what the rooms show, and what the phone gets."""
        clock[0] = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
        coordinator = home(language)
        snapshots = coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data
        asked = _update(coordinator)
        clock[0] += timedelta(minutes=1)
        coordinator.hass.states.set(State("binary_sensor.window", "on"))
        _update(coordinator)
        coordinator.hass.calls.clear()
        bedroom = bathroom = 1500.0
        steps = []
        for _minute in range(52):
            clock[0] += timedelta(minutes=1)
            # The bedroom window takes under seven minutes for its air; the
            # bathroom behind it gets a sixth of that.
            bedroom = co2_after_presence(bedroom, 1.0, 40.0, 1, 9.0)
            bathroom = co2_after_presence(bathroom, 1.0, 40.0, 1, 1.5)
            snapshots["bedroom"] = _snapshot(co2=bedroom, occupied=True)
            snapshots["bathroom"] = _snapshot(co2=bathroom, occupied=True)
            steps.append(_update(coordinator))
        said = [(call[2]["title"], call[2]["message"]) for call in coordinator.hass.calls if call[2].get("title")]
        return coordinator, asked, steps, said, (bedroom, bathroom)

    coordinator, asked, steps, said, (bedroom, bathroom) = aired()
    # One request for the window, at the time of the room that needs the
    # longest: 26 minutes, which no limit kept short.
    assert [(asked[room_id]["minutes"], asked[room_id]["shared"]["minutes"]) for room_id in ("bedroom", "bathroom")] == [
        (9, 26), (26, 26),
    ]
    assert steps[0]["bedroom"]["airing"]["planned_minutes"] == steps[0]["bathroom"]["airing"]["planned_minutes"] == 26
    assert steps[0]["bathroom"]["airing"]["limited_by"] is None

    def shown(step, room_id):
        room = steps[step - 1][room_id]
        airing = room["airing"]
        return room["state"], room["close_reason"], airing["remaining_minutes"], airing["closes_first"]

    # The bedroom is fresh after eleven minutes and keeps its window open
    # for the bathroom. That is not fresh when the planned time is up, and
    # with the heating on its card counts down to twice that time.
    assert steps[10]["bedroom"]["airing"]["waiting_for"] == ["Bathroom"]
    assert [shown(step, "bathroom") for step in (25, 26, 51)] == [
        ("airing", None, 1, False), ("airing", None, 26, True), ("airing", None, 1, True),
    ]
    # The card of the bedroom counts down with it: its window is the one
    # that closes.
    assert [shown(step, "bedroom") for step in (25, 26, 51)] == [
        ("airing", None, 1, False), ("airing", None, 26, True), ("airing", None, 1, True),
    ]
    assert steps[50]["bathroom"]["airing"]["unfinished"] is True
    assert steps[50]["bedroom"]["airing"]["unfinished"] is False
    # Too little fresh air reaches the bathroom with somebody in it, which
    # its card says with those minutes. The bedroom is where the window
    # is: its card knows whom opening it wider would help, from the moment
    # the bathroom says so.
    assert steps[50]["bathroom"]["airing"]["open_wider"] is True
    assert [steps[step - 1]["bathroom"]["airing"]["open_wider"] for step in (25, 26)] == [False, True]
    assert [steps[step - 1]["bedroom"]["airing"]["waiting_unreachable"] for step in (25, 26, 51)] == [
        [], ["Bathroom"], ["Bathroom"],
    ]
    # Minute 52: the window closes for the warmth, for both rooms.
    assert [shown(52, room_id)[:2] for room_id in ("bedroom", "bathroom")] == [("close_window", "long")] * 2
    assert (round(bedroom), round(bathroom)) == (473, 945)
    last = steps[51]
    assert last["bathroom"]["airing"]["unfinished"] is True
    assert (last["bedroom"]["airing"]["unfinished"], last["bedroom"]["airing"]["unfinished_for"]) == (False, ["Bathroom"])
    assert "unfinished_for" not in last["bathroom"]["airing"]
    # Two messages in the whole airing. The card of the bathroom has said
    # for ten minutes on end that too little fresh air comes in, at minute
    # 36: its phones hear which window to open wider, and when it closes.
    # They would until five minutes are left, at minute 47, and not in
    # the minutes after it.
    assert [steps[step - 1]["bathroom"]["airing"]["tell_wider"] for step in (35, 36, 47, 48, 51, 52)] == [
        False, True, True, False, False, False,
    ]
    assert [steps[step - 1]["bedroom"]["airing"]["tell_wider"] for step in (35, 36, 51, 52)] == [False] * 4
    # Then the room the window is in says that it is time to close. Its
    # own air is fresh, so it says which room is not and is to be aired
    # again.
    assert said == [
        (
            "Bathroom: open the window in Bedroom wider",
            "The air is not fresh yet, and too little comes in from outside. Open the window in Bedroom wider"
            " if you can. In about 16 minutes it is time to close, to keep the warmth in.",
        ),
        (
            "Bedroom: time to close the window",
            "The air in Bathroom is not fresh yet, but close the window now to keep the warmth in. Air again a little later.",
        ),
    ]
    # The Advice sensor of both rooms says time to close, and each close
    # event says whether the air of that room was fresh.
    assert [air_entities._advice_state(last[room_id]) for room_id in ("bedroom", "bathroom")] == ["time_to_close"] * 2
    # That of the bedroom names the room at its window that is not.
    closed = [
        (event["room_id"], event["close_reason"], event["unfinished"], event["unfinished_for"])
        for kind, event in coordinator.hass.events
        if kind == "smarthomeshop_air_advice" and event["type"] == "close_window"
    ]
    assert sorted(closed) == [("bathroom", "long", True, []), ("bedroom", "long", False, ["Bathroom"])]
    # The same airing in the other languages of the messages.
    assert {language: aired(language)[3] for language in ("nl", "de", "fr", "es")} == {
        "nl": [(
            "Bathroom: zet het raam in Bedroom verder open",
            "De lucht is nog niet fris en er komt te weinig lucht van buiten binnen. Zet het raam in Bedroom verder open"
            " als dat kan. Over ongeveer 16 minuten is het tijd om dicht te doen, om de warmte binnen te houden.",
        ), (
            "Bedroom: tijd om het raam dicht te doen",
            "De lucht in Bathroom is nog niet fris, maar doe het raam nu dicht om de warmte binnen te houden. Lucht straks nog een keer.",
        )],
        "de": [(
            "Bathroom: das Fenster in Bedroom weiter öffnen",
            "Die Luft ist noch nicht frisch, und von draußen kommt zu wenig herein. Öffnen Sie das Fenster in Bedroom weiter,"
            " wenn das geht. In etwa 16 Minuten ist es Zeit zu schließen, damit die Wärme drin bleibt.",
        ), (
            "Bedroom: Zeit, das Fenster zu schließen",
            "Die Luft in Bathroom ist noch nicht frisch, aber schließen Sie das Fenster jetzt, damit die Wärme drin bleibt. Lüften Sie etwas später noch einmal.",
        )],
        "fr": [(
            "Bathroom : ouvrez davantage la fenêtre dans Bedroom",
            "L'air n'est pas encore frais, et il en entre trop peu de l'extérieur. Ouvrez davantage la fenêtre dans Bedroom"
            " si vous le pouvez. Dans environ 16 minutes, il sera temps de fermer pour garder la chaleur.",
        ), (
            "Bedroom : il est temps de fermer la fenêtre",
            "L'air dans Bathroom n'est pas encore frais, mais fermez la fenêtre maintenant pour garder la chaleur. Aérez de nouveau un peu plus tard.",
        )],
        "es": [(
            "Bathroom: abre más la ventana en Bedroom",
            "El aire aún no está fresco y entra demasiado poco del exterior. Abre más la ventana en Bedroom"
            " si puedes. En aproximadamente 16 minutos será hora de cerrar para conservar el calor.",
        ), (
            "Bedroom: hora de cerrar la ventana",
            "El aire en Bathroom aún no está fresco, pero cierra la ventana ahora para conservar el calor. Vuelve a ventilar un poco más tarde.",
        )],
    }


def test_a_room_that_was_done_stays_done_while_its_window_stays_open_for_another_room(monkeypatch):
    """The bedroom is fresh within minutes; its window stays open for the bathroom behind it."""
    clock = [datetime(2026, 7, 10, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    coordinator = _coordinator(
        monkeypatch,
        [_room("bathroom", 0, doors=[_DOOR_RIGHT]), _room("bedroom", 4100, windows=[_WINDOW])],
        settings={
            "notify": _NOTIFY,
            "heating": {"mode": "off"},
            "rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}},
        },
        snapshots={
            "bathroom": _snapshot(co2=1500.0, occupied=True),
            "bedroom": _snapshot(co2=1500.0, occupied=True),
        },
        states=[State("binary_sensor.window", "off")],
        services=["mobile_app_phone"],
    )
    coordinator.hass.states.set(_weather(temperature=15.0, humidity=60))
    snapshots = coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data
    _update(coordinator)
    clock[0] += timedelta(minutes=1)
    coordinator.hass.states.set(State("binary_sensor.window", "on"))
    _update(coordinator)
    coordinator.hass.calls.clear()
    levels = {"bedroom": 1500.0, "bathroom": 1500.0}

    def step(bedroom=None):
        """A minute on: what the bedroom shows, whom it waits for, and whether it was done itself."""
        clock[0] += timedelta(minutes=1)
        # The bedroom window takes under seven minutes for its air; the
        # bathroom behind it gets a sixth of that.
        levels["bedroom"] = co2_after_presence(levels["bedroom"], 1.0, 40.0, 1, 9.0) if bedroom is None else bedroom
        levels["bathroom"] = co2_after_presence(levels["bathroom"], 1.0, 40.0, 1, 1.5)
        for room_id, co2 in levels.items():
            snapshots[room_id] = _snapshot(co2=co2, occupied=True)
        room = _update(coordinator)["bedroom"]
        session = coordinator._runtime["bedroom"]["session"]
        return room["state"], room["airing"].get("waiting_for"), session["done"], session["enough_sent"]

    # After eleven minutes the bedroom is at the 700 that ends its airing.
    # The window stays open for the bathroom, and the bedroom is shown as
    # still airing: that it is aired enough is not sent yet, and the room
    # does not keep that it was. That it was done itself, it keeps.
    shown = [step() for _minute in range(11)]
    assert shown[9] == ("airing", None, False, False)
    assert shown[10] == ("airing", ["Bathroom"], True, False)
    assert (round(levels["bedroom"]), round(levels["bathroom"])) == (670, 1316)
    # Its CO2 comes back up a little, as somebody breathes near the
    # sensor. The bedroom stays done: its card goes on saying that the
    # window is open for the bathroom, and counts down with that room.
    for reading in (730.0, 790.0, 850.0, 850.0, 850.0):
        assert step(reading) == ("airing", ["Bathroom"], True, False), reading
    # At the fourth reading in a row above the range where the air is
    # fine, the bedroom is aired for itself again.
    assert step(850.0) == ("airing", None, True, False)
    # And done again at the first reading in that range.
    assert step(760.0) == ("airing", ["Bathroom"], True, False)
    assert [call[2].get("title") for call in coordinator.hass.calls if call[2].get("title")] == []


def test_the_phones_hear_once_that_a_window_lets_too_little_air_in(monkeypatch):
    """One person in the bedroom, behind a window that does not get the CO2 down with them in."""
    clock = [datetime(2026, 5, 10, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    noon = datetime(2026, 5, 10, 12, 0, tzinfo=UTC)

    def aired(
        notify=_NOTIFY, paces=((999, 1.0),), minutes=60, start=noon, language="en", outdoor=15.0,
        unreachable=(), **settings
    ):
        """The steps of the airing: what the room shows, and what the phone gets at which minute.

        At the minutes in `unreachable` the phone does not take a message.
        """
        clock[0] = start
        coordinator = _coordinator(
            monkeypatch,
            [_room("bedroom", windows=[_WINDOW])],
            settings={
                "notify": notify,
                "rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}},
                **settings,
            },
            snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True)},
            states=[State("binary_sensor.window", "off")],
            services=["mobile_app_phone"],
        )
        coordinator.hass.config.language = language
        coordinator.hass.states.set(_weather(temperature=outdoor, humidity=60))
        snapshots = coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data
        _update(coordinator)
        clock[0] += timedelta(minutes=1)
        coordinator.hass.states.set(State("binary_sensor.window", "on"))
        _update(coordinator)
        coordinator.hass.calls.clear()
        co2, steps, sent = 1500.0, [], []
        for minute in range(1, minutes + 1):
            clock[0] += timedelta(minutes=1)
            # The air of the room is replaced this many times an hour.
            pace = next(pace for last, pace in paces if minute <= last)
            co2 = co2_after_presence(co2, 1.0, 40.0, 1, pace)
            snapshots["bedroom"] = _snapshot(co2=co2, occupied=True)
            coordinator.hass.failing = {"mobile_app_phone"} if minute in unreachable else set()
            before = len(coordinator.hass.calls)
            steps.append(_update(coordinator)["bedroom"])
            sent += [
                (minute, call[2].get("title") or call[2]["message"]) for call in coordinator.hass.calls[before:]
            ]
        return coordinator, steps, sent

    def said(steps, key):
        """The minutes at which the airing says `key`."""
        return [minute for minute, room in enumerate(steps, start=1) if (room["airing"] or {}).get(key)]

    # On the tilt, an hour for the air of the room. Nine minutes were
    # planned. From their end the card says that too little fresh air
    # comes in, and after ten minutes of that the phone hears it: once,
    # however long the airing goes on.
    coordinator, steps, sent = aired()
    assert steps[0]["airing"]["planned_minutes"] == 9
    assert said(steps, "open_wider") == list(range(9, 61))
    assert said(steps, "tell_wider") == list(range(19, 61))
    assert sent == [(19, "Bedroom: open the window wider")]
    assert [call[2] for call in coordinator.hass.calls] == [
        {
            "title": "Bedroom: open the window wider",
            "message": "With somebody in the room, too little fresh air is coming in. Open the window wider"
            " if you can. If not, just keep airing.",
            "data": {
                "tag": "shs-air-bedroom", "group": "shs-air",
                "url": "/smarthomeshop?air=bedroom", "clickAction": "/smarthomeshop?air=bedroom",
            },
        }
    ]
    notified = coordinator._runtime["bedroom"]["notified"]
    assert (notified["wider"], notified["showing"]) == ("2026-05-10T12:01:00+00:00", "wider")
    # It is no event of its own: the room said that it started, and has
    # nothing new to say until it is done.
    assert [event["type"] for kind, event in coordinator.hass.events if kind == "smarthomeshop_air_advice"] == [
        "airing_recommended", "airing_started",
    ]
    assert aired(language="nl")[2] == [(19, "Bedroom: zet het raam verder open")]
    # It has a box of its own under "Send a message for", and goes by the
    # one of all messages.
    assert aired(notify={**_NOTIFY, "wider": False})[2] == []
    assert aired(notify={**_NOTIFY, "enabled": False})[2] == []
    assert aired(notify={**_NOTIFY, "recommend": False, "enough": False, "close": False})[2] == sent

    # The window is opened wide at minute 30. Seven minutes later the card
    # has minutes again and no longer says that too little air comes in:
    # the message goes off the phone, and "Aired enough" follows when the
    # airing is done.
    coordinator, steps, sent = aired(paces=((30, 1.0), (999, 6.0)), minutes=50)
    assert said(steps, "open_wider") == list(range(9, 37))
    assert sent == [
        (19, "Bedroom: open the window wider"), (38, "clear_notification"), (44, "Bedroom: aired enough"),
    ]
    # Put back on the tilt after six minutes, the card says it again and
    # the ten minutes start anew. The phone heard it for this airing: it
    # is not told a second time.
    coordinator, steps, sent = aired(paces=((30, 1.0), (36, 6.0), (999, 1.0)), minutes=75)
    again = [minute for minute in said(steps, "open_wider") if minute > 37]
    assert again and said(steps, "tell_wider") == [*range(19, 37), *range(again[0] + 10, 76)]
    assert sent == [(19, "Bedroom: open the window wider"), (38, "clear_notification")]
    assert "showing" not in coordinator._runtime["bedroom"]["notified"]

    # In the quiet hours it waits for the morning, also when the window
    # was opened a moment ago: whoever sleeps beside a window on the tilt
    # is not woken for it. A message to close that window would be sent.
    quiet = {"enabled": True, "targets": "all", "quiet_start": "22:00", "quiet_end": "07:00"}
    assert aired(notify=quiet, start=datetime(2026, 5, 10, 23, 0, tzinfo=UTC))[2] == []
    # The window opens at 06:31. The card has said it for ten minutes at
    # 06:50, and the phone hears it at 07:00.
    early = datetime(2026, 5, 10, 6, 30, tzinfo=UTC)
    assert aired(notify=quiet, start=early)[2] == [(29, "Bedroom: open the window wider")]
    opened = {"started": "2026-05-10T23:01:00+00:00"}
    night = datetime(2026, 5, 10, 23, 20, tzinfo=UTC)
    assert air_runtime._just_opened("wider", {"airing": opened}, night) is False
    assert air_runtime._just_opened("enough", {"airing": opened}, night) is True

    # With the heating on, the window closes at twice the planned time to
    # keep the warmth in. On a day of 17 degrees eleven minutes are
    # planned. From their end the card says that too little fresh air
    # comes in, and counts down to the close. It has said so for ten
    # minutes when one minute is left: the phone is not told to open a
    # window wider that it is told to close a minute later, and gets the
    # one message.
    assert air_room.WIDER_MESSAGE_LEFT_MINUTES == 5
    winter = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    coordinator, steps, sent = aired(outdoor=17.0, minutes=24, start=winter, heating={"mode": "on"})
    assert steps[0]["airing"]["planned_minutes"] == 11
    assert said(steps, "open_wider") == list(range(11, 22))
    assert [(room["airing"]["remaining_minutes"], room["airing"]["closes_first"]) for room in steps[19:21]] == [
        (2, True), (1, True),
    ]
    assert said(steps, "tell_wider") == []
    assert sent == [(22, "Bedroom: time to close the window")]
    # The same with fourteen minutes planned, where four are left.
    coordinator, steps, sent = aired(outdoor=19.0, minutes=30, start=winter, heating={"mode": "on"})
    assert steps[0]["airing"]["planned_minutes"] == 14
    assert steps[23]["airing"]["remaining_minutes"] == 4
    assert said(steps, "tell_wider") == []
    assert sent == [(28, "Bedroom: time to close the window")]
    # With fifteen planned, five minutes are left: the phone hears it,
    # with when the window closes. A minute later four are left, and it
    # would not be sent any more. The phone that has it keeps it through
    # those minutes: nothing takes it off until the message to close
    # takes its place.
    coordinator, steps, sent = aired(outdoor=19.5, minutes=32, start=winter, heating={"mode": "on"})
    assert steps[0]["airing"]["planned_minutes"] == 15
    assert steps[24]["airing"]["remaining_minutes"] == 5
    assert said(steps, "open_wider") == list(range(15, 30))
    assert said(steps, "tell_wider") == [25]
    assert sent == [(25, "Bedroom: open the window wider"), (30, "Bedroom: time to close the window")]
    assert "In about 5 minutes it is time to close" in next(
        call[2]["message"] for call in coordinator.hass.calls if call[2].get("title", "").endswith("wider")
    )
    # A phone that could not be reached at that minute is not tried again
    # in the four that are left.
    coordinator, steps, sent = aired(
        outdoor=19.5, minutes=32, start=winter, heating={"mode": "on"}, unreachable={25},
    )
    assert sent == [(30, "Bedroom: time to close the window")]
    # Nor does a message that had to wait come in them. In the quiet
    # hours until 07:00 the one of this airing waits. With the window
    # opened at 06:31 they end at its 29th minute, one before it closes:
    # the phone gets the one message, to close. Opened at 06:35, they end
    # with five minutes left: the phone hears both.
    for opened, hears in (
        ((6, 30), [(30, "Bedroom: time to close the window")]),
        ((6, 32), [(30, "Bedroom: time to close the window")]),
        ((6, 34), [(25, "Bedroom: open the window wider"), (30, "Bedroom: time to close the window")]),
    ):
        morning = datetime(2026, 1, 10, *opened, tzinfo=UTC)
        coordinator, steps, sent = aired(
            notify=quiet, outdoor=19.5, minutes=32, start=morning, heating={"mode": "on"},
        )
        assert said(steps, "tell_wider") == [25], opened
        assert sent == hears, opened


def test_the_readings_of_the_last_minutes_come_back_as_they_were_stored():
    now = datetime(2026, 5, 10, 12, 0, tzinfo=UTC)
    minute = now.timestamp() / 60

    def sample(at, **read):
        return {
            "minute": at, "co2": None, "co2_reported": None, "climate_reported": None,
            "absolute_humidity": None, "temperature": None, "humidity": None, **read,
        }

    steps = [
        sample(minute - 2, co2=800.0, temperature=20.5, humidity=50.0, absolute_humidity=8.9),
        sample(minute - 1),
        sample(minute, co2=790, co2_reported=minute - 0.5, climate_reported=minute - 0.5),
    ]
    assert air_runtime.kept_samples({"bedroom": steps}, now) == {"bedroom": steps}
    # As they come back from the file: read again, and nothing more than
    # a step holds.
    stored = json.loads(json.dumps({"bedroom": [{**step, "more": 1} for step in steps]}))
    assert air_runtime.kept_samples(stored, now) == {"bedroom": steps}
    # A room whose steps cannot be read as that starts without them, as
    # every room did before they were stored. The others keep theirs.
    for broken in (
        None, "steps", {"minute": minute}, [1], ["step"],
        [{"co2": 800.0}],
        [sample("12:00")], [sample(None)], [sample(True)], [sample(math.nan)], [sample(math.inf)],
        # Not in the order they were taken, or twice the same one.
        [sample(minute - 1), sample(minute - 2)],
        [sample(minute - 1), sample(minute - 1)],
        # Later than now: the clock was set back since.
        [sample(minute - 1), sample(minute + 1)],
        # Something else than a number or nothing for what was read.
        [sample(minute, co2="800")], [sample(minute, humidity=True)], [sample(minute, temperature=math.nan)],
        [sample(minute, co2_reported="12:00")], [sample(minute, absolute_humidity=[8.9])],
        [*steps, "step"],
    ):
        assert air_runtime.kept_samples({"bedroom": broken, "office": steps}, now) == {"office": steps}, broken
    for nothing in (None, "samples", [], [steps], 5):
        assert air_runtime.kept_samples(nothing, now) == {}, nothing


def test_an_airing_goes_on_over_a_restart_of_home_assistant_as_without_one(monkeypatch):
    """One person in the bedroom with the window open, and Home Assistant restarts."""
    clock = [datetime(2026, 5, 10, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    monkeypatch.setattr(air_runtime, "async_dispatcher_connect", lambda *_: lambda: None)
    noon = datetime(2026, 5, 10, 12, 0, tzinfo=UTC)

    def home(window):
        coordinator = _coordinator(
            monkeypatch,
            [_room("bedroom", windows=[_WINDOW])],
            settings={"notify": _NOTIFY, "rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}}},
            snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True)},
            states=[State("binary_sensor.window", window)],
            services=["mobile_app_phone"],
        )
        coordinator.hass.states.set(_weather(temperature=15.0, humidity=60))
        return coordinator

    def aired(pace, minutes, closed, back=None, down=0, written=None, unread=False, offsets=None):
        """Replay an airing that starts at 1500 ppm, a minute at a time.

        The air of the room is replaced `pace` times an hour, and the
        window closes at the minute `closed`. `offsets` is what the
        sensor read off at a minute, in ppm. At the minute `back` Home
        Assistant is up again, after `down` minutes at which it did not
        run. It reads what it wrote when it stopped; with `written`,
        what it had written at that minute, as after it crashed; with
        `unread`, that with readings it cannot read.

        Returns the last coordinator, the card of every minute (None for
        one at which Home Assistant did not run), what the phone got and
        the events.
        """
        clock[0] = noon
        coordinator = home("off")
        _update(coordinator)
        clock[0] += timedelta(minutes=1)
        coordinator.hass.states.set(State("binary_sensor.window", "on"))
        _update(coordinator)
        coordinator.hass.calls.clear()
        co2, cards, sent, events, disk = 1500.0, [], [], [], None
        for minute in range(1, minutes + 1):
            clock[0] += timedelta(minutes=1)
            co2 = co2_after_presence(co2, 1.0, 40.0, 1, pace)
            reading = _snapshot(co2=co2 + (offsets or {}).get(minute, 0.0), occupied=True)
            if back is not None and back - down <= minute < back:
                if minute == back - down and written is None:
                    asyncio.run(coordinator._async_stopping(None))
                    runtime, at_once = coordinator.store.saved[-1]
                    assert at_once is True
                    disk = json.dumps(runtime)
                cards.append(None)
                continue
            before = 0
            if minute == back:
                if down == 0 and written is None:
                    asyncio.run(coordinator._async_stopping(None))
                    runtime, at_once = coordinator.store.saved[-1]
                    assert at_once is True
                    disk = json.dumps(runtime)
                stored = json.loads(disk)
                if unread:
                    stored[HOME_KEY]["samples"]["bedroom"][-3]["minute"] = "12:43"
                events += coordinator.hass.events
                coordinator = home("on")
                coordinator.store.get_air_runtime = lambda: stored
                coordinator.hass.bus.async_listen = lambda *_: lambda: None
                coordinator._remove_keepalive_listener = None
                coordinator.async_add_listener = lambda *_: lambda: None
                coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data["bedroom"] = reading
                # Its first update is the step of this minute.
                asyncio.run(coordinator.async_setup())
                room = coordinator.data["bedroom"]
            else:
                if minute == closed:
                    coordinator.hass.states.set(State("binary_sensor.window", "off"))
                coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data["bedroom"] = reading
                before = len(coordinator.hass.calls)
                room = _update(coordinator)["bedroom"]
            if minute == written:
                disk = json.dumps(coordinator.store.saved[-1][0])
            airing = room["airing"] or {}
            cards.append(
                (room["state"], *(airing.get(key) for key in ("remaining_minutes", "open_wider", "settles")))
            )
            sent += [
                (minute, call[2].get("title") or call[2]["message"]) for call in coordinator.hass.calls[before:]
            ]
        events += coordinator.hass.events
        return coordinator, cards, sent, [event for kind, event in events if kind == "smarthomeshop_air_advice"]

    def turned(cards):
        """The minutes at which the card says something else, less its minutes."""
        changes, last = [], None
        for minute, card in enumerate(cards, start=1):
            says = card and (card[0], card[1] is not None, *card[2:])
            if card and says != last:
                changes.append((minute, card[0]))
                last = says
        return changes

    # A window that takes half an hour for the air of the room. Nine
    # minutes were planned, and with the one person in the airing is
    # done at minute 89. The window closes at minute 95.
    coordinator, plain, told, happened = aired(2.0, 100, 95)
    assert turned(plain) == [(1, "airing"), (89, "aired_enough"), (95, "ok")]
    assert plain[44] == ("airing", 45, False, False)
    assert told == [(89, "Bedroom: aired enough"), (95, "clear_notification")]
    assert [event["type"] for event in happened] == [
        "airing_recommended", "airing_started", "aired_enough", "airing_finished",
    ]
    # The readings of the last twenty minutes are part of what the room
    # keeps, and are written with it.
    kept = coordinator._runtime[HOME_KEY]["samples"]["bedroom"]
    assert coordinator.store.saved[-1][0][HOME_KEY]["samples"]["bedroom"] is kept
    assert len(kept) == 21
    assert kept[-1]["minute"] - kept[0]["minute"] == 20
    assert sorted(kept[-1]) == [
        "absolute_humidity", "climate_reported", "co2", "co2_reported", "humidity", "minute", "temperature",
    ]

    # Home Assistant restarts and is back at minute 45. It wrote what the
    # room kept when it stopped, the readings with it, and the room holds
    # the next ones against them as it would have. A dip in a draught or
    # a breath at the sensor right then is told as at any other minute:
    # the card says at every minute what it says without the restart,
    # the phone gets the one message at the same minute, and the events
    # are the same.
    off = (
        {}, {45: -150.0}, {46: -150.0}, {45: 60.0}, {46: 60.0},
        {45: -150.0, 46: -150.0, 47: -150.0}, {45: 130.0, 46: 130.0, 47: 130.0},
    )
    for offsets in off:
        coordinator, cards, sent, events = aired(2.0, 100, 95, back=45, offsets=offsets)
        assert (cards, sent, events) == (plain, told, happened), offsets
    # The room has them again from its first step.
    coordinator, cards, sent, events = aired(2.0, 45, 95, back=45)
    kept = coordinator._runtime[HOME_KEY]["samples"]["bedroom"]
    assert (len(kept), kept[-1]["minute"] - kept[0]["minute"]) == (21, 20)

    # Readings it cannot read are none, and the room starts without them.
    # Between two writes they are in memory only, for up to ten minutes:
    # after a crash it has those of seven minutes before, or of three.
    # And it may be down for a while: three minutes here. In each case
    # there is a break in what the room read, and for five minutes from
    # there the card says nothing new on a reading: the airing does not
    # end, the card does not stop counting, and it goes on to the minute
    # it was counting to. All of it is as without the restart again.
    for how in ({"unread": True}, {"written": 38}, {"written": 42}, {"down": 3}, {"down": 3, "unread": True}):
        for offsets in off:
            coordinator, cards, sent, events = aired(2.0, 100, 95, back=45, offsets=offsets, **how)
            there = [(card, was) for card, was in zip(cards, plain) if card is not None]
            assert [card for card, was in there] == [was for card, was in there], (how, offsets)
            assert len(there) == 100 - how.get("down", 0)
            assert (sent, events) == (told, happened), (how, offsets)

    # What the room learns from the airing is the same as well. Behind a
    # window that takes twenty minutes the airing is done at minute 41
    # and the window closes at 47: one airing learned from.
    coordinator, plain, told, happened = aired(3.0, 50, 47)
    assert turned(plain) == [(1, "airing"), (41, "aired_enough"), (47, "ok")]
    learned = coordinator._runtime["bedroom"]["model"]
    assert (learned["exchange_samples"], learned["exchange_factor"]) == (1, 3.553)
    assert happened[-1]["type"] == "airing_finished" and happened[-1]["learned"] is True
    for how in ({}, {"unread": True}, {"written": 29}, {"down": 3}):
        for offsets in ({}, {35: -150.0}, {36: 130.0}):
            coordinator, cards, sent, events = aired(3.0, 50, 47, back=35, offsets=offsets, **how)
            assert coordinator._runtime["bedroom"]["model"] == learned, (how, offsets)
            assert (sent, events) == (told, happened), (how, offsets)
            assert turned(cards) == turned(plain), (how, offsets)


def test_the_message_to_open_the_window_wider_goes_when_the_room_says_something_else(monkeypatch):
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    started = "2026-01-10T11:30:00+00:00"
    day = datetime(2026, 1, 10, 13, 0, tzinfo=UTC)
    night = datetime(2026, 1, 10, 23, 30, tzinfo=UTC)
    wider = {"state": "airing", "airing": {"started": started, "open_wider": True, "tell_wider": True}}
    close = {"state": "close_window", "close_reason": "cooled", "airing": {"started": started, "cooled": 2.1}}
    enough = {"state": "aired_enough", "co2": 690.0, "airing": {"started": started}}

    def told(notify, *steps):
        """What the phone gets as the room says one thing after another, and what is left on it."""
        coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
        settings = normalise_air_settings({"notify": notify})
        state: dict = {}
        coordinator._runtime["bedroom"] = state
        sent = [
            asyncio.run(
                coordinator._notify_airing(
                    {"room_id": "bedroom", "room_name": "Bedroom", **room}, state, settings, now
                )
            )
            for room, now in steps
        ]
        titles = [call[2]["title"] for call in coordinator.hass.calls if call[2].get("title")]
        return sent, titles, state["notified"].get("showing"), "bedroom" in coordinator._clearing

    # The phone has the message and the card goes on saying it: it stays.
    assert told(_NOTIFY, (wider, day), (wider, day)) == (
        [True, False], ["Bedroom: open the window wider"], "wider", False,
    )
    # The room says to close the window: that message takes its place.
    assert told(_NOTIFY, (wider, day), (close, day)) == (
        [True, True], ["Bedroom: open the window wider", "Bedroom: close the window"], "close", False,
    )
    # With the box of "Close the window" off the phone gets no such
    # message. The one to open the window wider does not stay on it while
    # the card says to close: it is taken off.
    assert told({**_NOTIFY, "close": False}, (wider, day), (close, day)) == (
        [True, False], ["Bedroom: open the window wider"], None, True,
    )
    # The same when that message waits for the end of the quiet hours.
    quiet = {"enabled": True, "targets": "all", "quiet_start": "22:00", "quiet_end": "07:00"}
    assert told(quiet, (wider, day), (close, night)) == (
        [True, False], ["Bedroom: open the window wider"], None, True,
    )
    # An airing that was done, was aired again and is done once more: the
    # phone heard that it is aired enough and does not hear it twice, and
    # the message to open the window wider goes.
    assert told(_NOTIFY, (enough, day), (wider, day), (enough, day)) == (
        [True, True, False], ["Bedroom: aired enough", "Bedroom: open the window wider"], None, True,
    )
    # Another message on the phone is left alone by all of this.
    assert told({**_NOTIFY, "close": False}, (enough, day), (close, day)) == (
        [True, False], ["Bedroom: aired enough"], "enough", False,
    )


def test_the_room_is_told_when_its_co2_sensor_last_reported(monkeypatch):
    clock = [datetime(2026, 5, 10, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)

    def snapshot(co2, sources=("desk",)):
        """A room whose CO2 is that of the sensors named in `sources`."""
        room = _snapshot(co2=co2, occupied=True)
        room["climate"]["co2"]["source_ids"] = list(sources)
        room["sources"] = [
            {"source_id": "desk", "climate": {"co2": {"entity_id": "sensor.desk_co2", "value": co2}}},
            {"source_id": "shelf", "climate": {"co2": {"entity_id": "sensor.shelf_co2", "value": co2}}},
            {"source_id": "door", "climate": {"temperature": {"entity_id": "sensor.door_temperature"}}},
        ]
        return room

    def reading(entity_id, value, reported):
        state = State(entity_id, str(value))
        state.last_reported = reported
        return state

    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        snapshots={"bedroom": snapshot(900.0)},
    )
    snapshots = coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data
    at = datetime(2026, 5, 10, 11, 58, 30, tzinfo=UTC)
    coordinator.hass.states.set(reading("sensor.desk_co2", 900, at))
    coordinator.hass.states.set(reading("sensor.shelf_co2", 880, at + timedelta(minutes=1)))
    _update(coordinator)
    kept = coordinator._samples["bedroom"]
    # In minutes, of the sensor the reading of the room is taken from.
    assert kept[-1]["co2_reported"] == at.timestamp() / 60
    # A step later the sensor has not reported again: the room reads the
    # same value with the same time, which is no new reading of an airing.
    clock[0] += timedelta(minutes=1)
    _update(coordinator)
    assert [sample["co2_reported"] for sample in kept[-2:]] == [at.timestamp() / 60] * 2
    # With both sensors behind the reading it is the later of the two.
    clock[0] += timedelta(minutes=1)
    snapshots["bedroom"] = snapshot(890.0, sources=("desk", "shelf"))
    _update(coordinator)
    assert kept[-1]["co2_reported"] == (at + timedelta(minutes=1)).timestamp() / 60
    # A state that does not say when it was reported says when it was
    # last updated.
    clock[0] += timedelta(minutes=1)
    snapshots["bedroom"] = snapshot(890.0)
    updated = State("sensor.desk_co2", "890")
    coordinator.hass.states.set(updated)
    _update(coordinator)
    assert kept[-1]["co2_reported"] == updated.last_updated.timestamp() / 60
    # Nothing says when where the room does not say which sensors it
    # reads, or where their states are gone: every step is a reading.
    for room in (_snapshot(co2=880.0, occupied=True), snapshot(880.0, sources=("attic",))):
        clock[0] += timedelta(minutes=1)
        snapshots["bedroom"] = room
        _update(coordinator)
        assert kept[-1]["co2_reported"] is None


def test_an_airing_without_a_contact_is_followed_on_what_the_co2_sensor_reported(monkeypatch):
    """A bedroom without a sensor on its window, whose CO2 sensor reports once in a few minutes."""

    def aired(every):
        clock = [datetime(2026, 1, 10, 12, 0, tzinfo=UTC)]
        monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
        monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)

        def snapshot(co2):
            room = _snapshot(co2=co2, occupied=True)
            room["climate"]["co2"]["source_ids"] = ["desk"]
            room["sources"] = [
                {"source_id": "desk", "climate": {"co2": {"entity_id": "sensor.desk_co2", "value": co2}}},
            ]
            return room

        snapshots = {"bedroom": snapshot(1400.0)}
        coordinator = _coordinator(
            monkeypatch,
            [_room("bedroom", windows=[_WINDOW])],
            settings={"notify": _NOTIFY},
            snapshots=snapshots,
            services=["mobile_app_phone"],
        )
        # The room is at 1400 ppm with somebody in it. Its window is open
        # from minute 6 to minute 22, which replaces the air six times an
        # hour. Home Assistant has the state of the sensor from its last
        # report, and the room reads that value every minute.
        co2, held, says, events = 1400.0, None, {}, []
        for minute in range(1, 48):
            clock[0] += timedelta(minutes=1)
            co2 = co2_after_presence(co2, 1.0, 40.0, 1, 6.0 if 6 < minute <= 22 else 0.3)
            if minute % every == 0 or held is None:
                held = float(round(co2))
                state = State("sensor.desk_co2", str(held))
                state.last_reported = clock[0]
                coordinator.hass.states.set(state)
            snapshots["bedroom"] = snapshot(held)
            seen = len(coordinator.hass.events)
            says[minute] = _update(coordinator)["bedroom"]["state"]
            events += [(minute, data["type"]) for _kind, data in coordinator.hass.events[seen:]]
        (finished,) = [data for _kind, data in coordinator.hass.events if data["type"] == "airing_finished"]
        room = coordinator.data["bedroom"]
        # One airing, noticed once and ended once, with nothing in between
        # but what the card of an airing says.
        assert [kind for _minute, kind in events] == [
            "airing_recommended", "airing_started", "close_window", "airing_finished",
        ], every
        started, ended = events[1][0], events[3][0]
        assert {says[minute] for minute in range(started, ended)} <= {"airing", "aired_enough", "close_window"}, every
        assert (room["airings_today"], room["minutes_today"]) == (1, finished["aired_minutes"]), every
        assert [call[2]["title"] for call in coordinator.hass.calls if call[2].get("title")] == [
            "Bedroom: time to air", "Bedroom: time to close the window",
        ], every
        return started, finished["aired_minutes"], finished["counted"], bool(finished["learned"]), room["model"]

    # A sensor that reports every minute: noticed at minute 8, fifteen
    # minutes of airing, and learned from.
    started, minutes, counted, learned, model = aired(1)
    assert (started, minutes, counted, learned, model["exchange_samples"]) == (8, 15, True, True, 1)
    # Every two minutes: as good as the same.
    started, minutes, counted, learned, model = aired(2)
    assert (started, minutes, counted, learned, model["exchange_samples"]) == (8, 14, True, True, 1)
    # Every five minutes: noticed at the report of minute 10. The four
    # minutes after each report, in which the room reads the same value
    # again, end nothing. It counts, and nothing is learned from an airing
    # that began and ended somewhere between two reports.
    started, minutes, counted, learned, model = aired(5)
    assert (started, minutes, counted, learned) == (10, 15, True, False)
    assert (model["exchange_samples"], model["exchange_factor"]) == (0, 1.0)
    # Every ten minutes: the same, with ten minutes that are sure.
    started, minutes, counted, learned, model = aired(10)
    assert (started, minutes, counted, learned) == (10, 10, True, False)
    assert (model["exchange_samples"], model["exchange_factor"]) == (0, 1.0)


def test_the_room_is_told_when_its_temperature_and_humidity_were_last_reported(monkeypatch):
    clock = [datetime(2026, 5, 10, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)

    def snapshot(humidity=("desk",)):
        room = _snapshot(occupied=True)
        room["climate"]["temperature"]["source_ids"] = ["desk"]
        room["climate"]["humidity"]["source_ids"] = list(humidity)
        room["sources"] = [
            {
                "source_id": "desk",
                "climate": {
                    "temperature": {"entity_id": "sensor.desk_temperature"},
                    "humidity": {"entity_id": "sensor.desk_humidity"},
                },
            },
        ]
        return room

    def reading(entity_id, value, reported):
        state = State(entity_id, str(value))
        state.last_reported = reported
        return state

    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        snapshots={"bedroom": snapshot()},
    )
    snapshots = coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data
    at = datetime(2026, 5, 10, 11, 57, 30, tzinfo=UTC)
    coordinator.hass.states.set(reading("sensor.desk_temperature", 21.0, at + timedelta(minutes=1)))
    coordinator.hass.states.set(reading("sensor.desk_humidity", 50.0, at))
    _update(coordinator)
    kept = coordinator._samples["bedroom"]
    # One time for the two, in minutes: a sensor that reported either has
    # read both. The later of them.
    assert kept[-1]["climate_reported"] == (at + timedelta(minutes=1)).timestamp() / 60
    clock[0] += timedelta(minutes=1)
    coordinator.hass.states.set(reading("sensor.desk_humidity", 49.0, at + timedelta(minutes=2)))
    _update(coordinator)
    assert kept[-1]["climate_reported"] == (at + timedelta(minutes=2)).timestamp() / 60
    # Of the temperature alone where nothing says which sensor the
    # humidity is read from, and of neither where the room does not say.
    clock[0] += timedelta(minutes=1)
    snapshots["bedroom"] = snapshot(humidity=())
    _update(coordinator)
    assert kept[-1]["climate_reported"] == (at + timedelta(minutes=1)).timestamp() / 60
    clock[0] += timedelta(minutes=1)
    snapshots["bedroom"] = _snapshot(occupied=True)
    _update(coordinator)
    assert kept[-1]["climate_reported"] is None
    # The time of the CO2 is kept apart from it.
    assert kept[-1]["co2_reported"] is None


def test_a_thermostat_between_bursts_still_counts_as_heating(monkeypatch):
    coordinator = _coordinator(monkeypatch, [_room("bedroom", windows=[_WINDOW])])
    choice = {"mode": "entity", "entity": "climate.living"}
    now = air_runtime.dt_util.utcnow()
    assert coordinator._hold_heating(False, choice, now) is False
    assert coordinator._hold_heating(True, choice, now) is True
    # Idle for a while on a mild day: still the heating season.
    assert coordinator._hold_heating(False, choice, now + timedelta(minutes=40)) is True
    # Not heated for hours: the season is over.
    assert coordinator._hold_heating(False, choice, now + timedelta(hours=3)) is False
    # Other choices are taken as they are.
    assert coordinator._hold_heating(False, {"mode": "auto"}, now + timedelta(minutes=1)) is False


def test_a_preheating_thermostat_counts_as_heating():
    hass = _hass(
        [State("climate.living", "heat", {"hvac_action": "preheating"})]
    )
    heating = {"mode": "entity", "entity": "climate.living", "below": 15.0}
    assert air_runtime.is_heating(hass, heating, 18.0, 18.0) is True


def test_messages_of_an_earlier_update_are_not_sent_twice(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        settings={"notify": _NOTIFY},
        snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True)},
        services=["mobile_app_phone"],
    )

    async def run():
        # A phone of the last update still has not answered.
        busy = asyncio.get_running_loop().create_task(asyncio.sleep(1))
        coordinator._sending = busy
        await coordinator._async_update_data()
        started = coordinator._sending
        busy.cancel()
        return started is busy

    assert asyncio.run(run()) is True
    assert coordinator.hass.calls == []
    # Once that is done, the message that is still due goes out.
    _update(coordinator)
    assert [service for _domain, service, _data in coordinator.hass.calls] == ["mobile_app_phone"]


def test_a_test_message_goes_to_the_phones_and_says_which_failed(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        services=["mobile_app_phone", "mobile_app_tablet"],
    )
    coordinator.hass.failing.add("mobile_app_tablet")
    outcome = asyncio.run(coordinator.async_test_notification({"targets": "all"}))
    assert outcome == {"sent": ["mobile_app_phone"], "failed": ["mobile_app_tablet"], "reason": None}
    payload = coordinator.hass.calls[0][2]
    assert payload["title"] == "SmartHomeShop: test message"
    assert payload["data"]["tag"] == "shs-air-test"
    # A tap on the test message opens the panel, so that can be tried too.
    assert payload["data"]["url"] == payload["data"]["clickAction"] == "/smarthomeshop"

    # Nobody at home: the phone that missed the last message still gets the
    # test, wherever it is, so it shows whether that phone works again.
    monkeypatch.setattr(air_runtime, "notify_services_at_home", lambda _hass: ([], True))
    outcome = asyncio.run(coordinator.async_test_notification({"targets": "home"}))
    assert outcome == {"sent": [], "failed": ["mobile_app_tablet"], "reason": None}
    coordinator.hass.failing.clear()
    outcome = asyncio.run(coordinator.async_test_notification({"targets": "home"}))
    assert outcome == {"sent": ["mobile_app_tablet"], "failed": [], "reason": None}
    # Once it works, nothing is sent while nobody is home, and the answer says why.
    outcome = asyncio.run(coordinator.async_test_notification({"targets": "home"}))
    assert outcome == {"sent": [], "failed": [], "reason": "nobody_home"}
    # Unticked under chosen phones, it is not sent the test.
    coordinator.hass.failing.add("mobile_app_tablet")
    asyncio.run(coordinator.async_test_notification({"targets": "all"}))
    chosen = {"targets": "services", "services": ["mobile_app_phone"]}
    assert asyncio.run(coordinator.async_test_notification(chosen))["sent"] == ["mobile_app_phone"]
    outcome = asyncio.run(coordinator.async_test_notification({"targets": "services", "services": []}))
    assert outcome["reason"] == "no_phones"


def test_mark_as_aired_during_an_airing_counts_it_once(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        snapshots={"bedroom": _snapshot(co2=900.0, occupied=True)},
    )
    _update(coordinator)
    started = (air_runtime.dt_util.utcnow() - timedelta(minutes=6)).isoformat()
    coordinator._runtime["bedroom"]["session"] = {
        "started": started, "source": "detected", "start": {"co2": 1400.0}, "time_constant": 4.0,
    }
    assert asyncio.run(coordinator.async_mark_aired(["bedroom"])) == ["bedroom"]
    assert coordinator._runtime["bedroom"]["session"] is None
    assert coordinator._runtime["bedroom"]["airings_today"] == 1
    finished = [data for _kind, data in coordinator.hass.events if data["type"] == "airing_finished"]
    assert len(finished) == 1
    assert finished[0]["counted"] is True
    # It is that airing that is finished by hand: with its own minutes, and
    # the room learns from it. Only with no airing going on is the time
    # unknown.
    assert finished[0]["source"] == "manual"
    assert finished[0]["aired_minutes"] == 6
    assert finished[0]["learned"] is True


def test_mark_as_aired_while_the_window_is_open_waits_for_it_to_close(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        settings={"rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}}},
        snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True)},
        states=[State("binary_sensor.window", "on")],
    )
    _update(coordinator)
    assert coordinator.data["bedroom"]["state"] == "airing"
    with pytest.raises(HomeAssistantError) as raised:
        asyncio.run(coordinator.async_mark_aired(["bedroom"]))
    # The user hears why nothing changed.
    assert raised.value.translation_key == "window_still_open"
    assert raised.value.translation_placeholders == {"room": "Bedroom"}
    assert coordinator._runtime["bedroom"]["session"] is not None
    assert coordinator._runtime["bedroom"]["airings_today"] == 0


def test_a_thermostat_that_heats_counts_in_every_mode():
    heating = {"mode": "entity", "entity": "climate.living", "below": 15.0}
    for mode in ("heat", "auto", "heat_cool"):
        burning = _hass([State("climate.living", mode, {"hvac_action": "heating"})])
        # A mild day by the weather, but the boiler is on.
        assert is_heating(burning, heating, 18.0, 18.0) is True
        idle = _hass([State("climate.living", mode, {"hvac_action": "idle"})])
        assert is_heating(idle, heating, 18.0, 18.0) is False


def test_a_thermostat_switched_off_ends_the_heating_season_at_once(monkeypatch):
    coordinator = _coordinator(
        monkeypatch, [_room("bedroom", windows=[_WINDOW])], states=[State("climate.living", "heat")]
    )
    choice = {"mode": "entity", "entity": "climate.living"}
    now = air_runtime.dt_util.utcnow()
    assert coordinator._hold_heating(True, choice, now) is True
    coordinator.hass.states.set(State("climate.living", "off"))
    assert coordinator._hold_heating(False, choice, now + timedelta(minutes=10)) is False
    # Back on and idle: no old heating is held either.
    coordinator.hass.states.set(State("climate.living", "heat"))
    assert coordinator._hold_heating(False, choice, now + timedelta(minutes=20)) is False
    # A heat pump switched to cooling or drying cannot heat either.
    for mode in ("cool", "dry", "fan_only"):
        coordinator.hass.states.set(State("climate.living", "heat"))
        assert coordinator._hold_heating(True, choice, now + timedelta(minutes=30)) is True
        coordinator.hass.states.set(State("climate.living", mode))
        assert coordinator._hold_heating(False, choice, now + timedelta(minutes=31)) is False, mode
    # A thermostat that is unavailable for a moment does not end the season.
    coordinator.hass.states.set(State("climate.living", "heat"))
    assert coordinator._hold_heating(True, choice, now + timedelta(minutes=40)) is True
    coordinator.hass.states.set(State("climate.living", "unavailable"))
    assert coordinator._hold_heating(False, choice, now + timedelta(minutes=41)) is True


def _behind_the_bedroom(monkeypatch, bathroom_co2, bedroom_co2, **settings):
    return _coordinator(
        monkeypatch,
        [_room("bathroom", 0, doors=[_DOOR_RIGHT]), _room("bedroom", 4100, windows=[_WINDOW])],
        settings={"notify": _NOTIFY, **settings},
        snapshots={
            "bathroom": _snapshot(co2=bathroom_co2, occupied=True),
            "bedroom": _snapshot(co2=bedroom_co2, occupied=True),
        },
        services=["mobile_app_phone"],
    )


def test_one_window_gets_one_request_to_air(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 1500.0)
    data = _update(coordinator)
    assert data["bathroom"]["recommended"] is True
    assert data["bedroom"]["recommended"] is True
    titles = [call[2]["title"] for call in coordinator.hass.calls]
    # The bedroom asks to open its window; the bathroom behind it adds nothing.
    assert titles == ["Bedroom: time to air"]
    # But that one message asks to keep the bathroom door open as well.
    assert coordinator.hass.calls[0][2]["message"].endswith(
        "Keep the door to Bathroom open too, so it is aired as well."
    )
    # On the cards, Mark as aired and Pause reminders count for both rooms too.
    assert coordinator.asked_with("bedroom") == ["bedroom", "bathroom"]
    assert coordinator.asked_with("bathroom") == ["bathroom", "bedroom"]
    # "Pause 1 hour" on that message pauses both rooms.
    tasks: list = []
    coordinator.hass.async_create_task = tasks.append
    coordinator._notification_action(SimpleNamespace(data={"action": f"{ACTION_SNOOZE}bedroom"}))
    asyncio.run(tasks.pop())
    assert coordinator._runtime["bedroom"]["snoozed_until"] is not None
    assert coordinator._runtime["bathroom"]["snoozed_until"] is not None
    # The refresh after the pause sends nothing while paused.
    for task in tasks:
        if inspect.iscoroutine(task):
            task.close()
    coordinator.hass.async_create_task = lambda task, name=None: task
    # "Aired" on that message records the airing of both rooms.
    asyncio.run(coordinator._mark_from_phone("bedroom"))
    assert coordinator._runtime["bedroom"]["airings_today"] == 1
    assert coordinator._runtime["bathroom"]["airings_today"] == 1


def test_a_room_behind_a_fresh_room_still_asks_for_air(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 600.0)
    data = _update(coordinator)
    titles = [call[2]["title"] for call in coordinator.hass.calls]
    assert titles == ["Bathroom: time to air"]
    # The bedroom does not ask, but its window is the one the bathroom needs:
    # Mark as aired on the bathroom counts for the bedroom too.
    assert coordinator.asked_with("bathroom") == ["bathroom", "bedroom"]
    # And Mark as aired on the bedroom counts for the bathroom, as the card says.
    assert coordinator.asked_with("bedroom") == ["bedroom", "bathroom"]
    assert data["bedroom"]["action_room_ids"] == ["bathroom"]
    assert data["bedroom"]["action_rooms"] == ["Bathroom"]


def test_a_room_asking_on_its_own_stays_within_the_limit_of_the_room_with_the_window(monkeypatch):
    # Heating on: the bathroom needs long, the bedroom whose window it needs
    # may only be aired a few minutes before it cools too far.
    coordinator = _behind_the_bedroom(monkeypatch, 2400.0, 600.0)
    data = _update(coordinator)
    bathroom, bedroom = data["bathroom"], data["bedroom"]
    assert bedroom["recommended"] is False
    assert bathroom["minutes"] > bedroom["limit_minutes"]
    assert bedroom["limit_reason"] == "temperature"
    shared = bedroom["limit_minutes"]
    [message] = [call[2]["message"] for call in coordinator.hass.calls]
    assert f"for only {shared} minutes and keep the door open: longer would cool Bedroom too far." in message
    assert bathroom["shared"]["minutes"] == bathroom["shared_minutes"] == shared
    assert bathroom["shared"]["limit_room"] == "Bedroom"
    # The bedroom's window is opened for it: its airing follows the same plan.
    assert bedroom["shared"]["minutes"] == shared
    assert coordinator._plans["bedroom"]["minutes"] == coordinator._plans["bathroom"]["minutes"] == shared


def test_an_airing_at_a_shared_window_follows_the_time_of_its_one_message(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bathroom", 0, doors=[_DOOR_RIGHT]), _room("bedroom", 4100, windows=[_WINDOW])],
        settings={"notify": _NOTIFY, "rooms": {"bedroom": {"window_entities": ["binary_sensor.bedroom_window"]}}},
        snapshots={
            "bathroom": _snapshot(co2=2400.0, occupied=True),
            "bedroom": _snapshot(co2=1300.0, occupied=True),
        },
        states=[State("binary_sensor.bedroom_window", "off")],
        services=["mobile_app_phone"],
    )
    data = _update(coordinator)
    shared = data["bedroom"]["shared"]["minutes"]
    # The bathroom needs longer than the bedroom may be aired while heating.
    assert data["bathroom"]["minutes"] > shared
    assert f"for only {shared} minutes" in coordinator.hass.calls[0][2]["message"]
    coordinator.hass.states.set(State("binary_sensor.bedroom_window", "on"))
    data = _update(coordinator)
    # Both airings plan the time of the message, and close for the same limit,
    # that of the bedroom.
    for room_id in ("bedroom", "bathroom"):
        assert data[room_id]["airing"]["planned_minutes"] == shared
        assert coordinator._runtime[room_id]["session"]["limited_by"] == "temperature"
        assert data[room_id]["airing"]["limit_room"] == "bedroom"
    # Not asking any more: no plan for the next airing.
    assert coordinator._plans == {}


def test_rooms_without_air_advice_are_not_marked_paused_or_reset(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW]), _room("attic", 4100, windows=[_WINDOW])],
        settings={"rooms": {"attic": {"enabled": False}}},
        snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True), "attic": _snapshot()},
    )
    _update(coordinator)
    assert asyncio.run(coordinator.async_mark_aired(["attic"])) == []
    assert asyncio.run(coordinator.async_snooze(["attic", "bedroom"], 1.0)) == ["bedroom"]
    assert asyncio.run(coordinator.async_reset_learning(["attic"])) == []
    assert coordinator._known_rooms(None) == ["bedroom"]
    # With the air advice switched off at home, no room has it.
    coordinator.store.settings = {**coordinator.store.settings, "enabled": False}
    assert coordinator._known_rooms(None) == []


def test_a_room_that_cannot_dry_further_does_not_close_a_shared_window():
    data, runtime = _shared("airing", "close_window")
    data["bathroom"]["close_reason"] = "humid"
    air_runtime._share_windows(data, runtime)
    # The bedroom still needs fresh air: the window stays open for it.
    assert data["bedroom"]["state"] == "airing"
    assert "close_from" not in data["bedroom"]
    # The bathroom waits for it instead of asking to close the window.
    assert data["bathroom"]["state"] == "airing"
    assert data["bathroom"]["close_reason"] is None
    assert data["bathroom"]["airing"]["waiting_for"] == ["Bedroom"]
    # Once the bedroom is done too, each says so by itself.
    data, runtime = _shared("aired_enough", "close_window")
    data["bathroom"]["close_reason"] = "humid"
    air_runtime._share_windows(data, runtime)
    assert data["bedroom"]["state"] == "aired_enough"
    assert (data["bathroom"]["state"], data["bathroom"]["close_reason"]) == ("close_window", "humid")


def test_a_hallway_aired_through_two_rooms_closes_both_windows_together():
    started = "2026-01-10T12:00:00+00:00"
    data = {
        "bedroom": {
            "room_id": "bedroom", "room_name": "Bedroom", "has_window": True, "via": [],
            "state": "close_window", "close_reason": "cooled",
            "airing": {"started": started, "cooled": 2.1},
        },
        "study": {
            "room_id": "study", "room_name": "Study", "has_window": True, "via": [],
            "state": "airing", "close_reason": None, "airing": {"started": started, "remaining_minutes": 4},
        },
        "hallway": {
            "room_id": "hallway", "room_name": "Hallway", "has_window": False,
            "via": ["bedroom", "study"], "state": "airing", "close_reason": None,
            "airing": {"started": started, "remaining_minutes": 6},
        },
    }
    air_runtime._share_windows(data, {"bedroom": {}, "study": {}, "hallway": {}})
    # The hallway closes both windows, so the study cannot say keep going.
    assert data["hallway"]["state"] == "close_window"
    assert data["study"]["state"] == "close_window"
    assert data["study"]["close_from"] == {"room_name": "Bedroom", "cooled": 2.1, "limited_by": None, "brief": None}
    # Neither has minutes left, one window further as well.
    for room_id in ("bedroom", "study", "hallway"):
        assert data[room_id]["close_reason"] == "cooled"
        assert {key: data[room_id]["airing"][key] for key in air_runtime._CLOSED} == air_runtime._CLOSED, room_id
    assert data["bedroom"]["airing"]["cooled"] == 2.1


def _landing(
    landing=("airing", None, 28.0),
    study=("close_window", "heat"),
    bedroom=29.0,
    bedroom_state=("airing", None),
):
    """A landing without a window, aired through a bedroom and a study, at 27 degrees outside."""
    started = "2026-07-10T15:00:00+00:00"
    data = {
        "bedroom": {
            "room_id": "bedroom", "room_name": "Bedroom", "has_window": True, "via": [],
            "state": bedroom_state[0], "close_reason": bedroom_state[1],
            "temperature": bedroom, "outdoor_temperature": 27.0,
            "airing": {"started": started, "remaining_minutes": None},
        },
        "study": {
            "room_id": "study", "room_name": "Study", "has_window": True, "via": [],
            "state": study[0], "close_reason": study[1],
            "temperature": 26.0, "outdoor_temperature": 27.0,
            "airing": {"started": started, "remaining_minutes": 0} if study[0] != "ok" else None,
        },
        "landing": {
            "room_id": "landing", "room_name": "Landing", "has_window": False,
            "via": ["bedroom", "study"], "state": landing[0], "close_reason": landing[1],
            "temperature": landing[2], "outdoor_temperature": 27.0,
            "airing": {"started": started, "remaining_minutes": None},
        },
    }
    return data, {"bedroom": {}, "study": {}, "landing": {}}


def _said(data):
    return {
        room_id: (room["state"], room["close_reason"], room.get("close_from"))
        for room_id, room in data.items()
    }


def test_the_heat_of_one_room_leaves_the_window_open_that_still_cools_another():
    # The study is cooler than it is outside and closes for the heat. The
    # bedroom, linked to it through the landing, is still cooling down.
    data, runtime = _landing()
    air_runtime._share_windows(data, runtime)
    assert _said(data) == {
        # Closing its window keeps no heat out of the study.
        "bedroom": ("airing", None, None),
        "study": ("close_window", "heat", None),
        # Still aired through the bedroom's window.
        "landing": ("airing", None, None),
    }
    assert "group_close_reason" not in runtime["bedroom"]
    kept = {room_id: dict(data[room_id]) for room_id in ("bedroom", "landing")}
    # The study's window is shut: nothing changes for the other two.
    data, runtime = _landing(study=("ok", None))
    air_runtime._share_windows(data, runtime)
    assert {room_id: data[room_id] for room_id in kept} == kept

    # A landing that is itself cooler than it is outside waits for the room
    # that its window still cools, with the study's window open or shut.
    for study in (("close_window", "heat"), ("ok", None)):
        data, runtime = _landing(landing=("close_window", "heat", 26.2), study=study)
        air_runtime._share_windows(data, runtime)
        assert _said(data)["bedroom"] == ("airing", None, None)
        assert _said(data)["landing"] == ("airing", None, None)
        held = data["landing"]["airing"]
        assert (held["warmer_outside"], held["still_cools"]) == (True, ["Bedroom"])
        assert held["waiting_for"] == ["Bedroom"]


def test_a_hallway_goes_on_through_a_window_that_stays_open_only_for_it():
    # The bedroom is fresh itself and warmer than it is outside; the landing
    # still needs air; the study closes for the heat.
    done = ("aired_enough", None)
    data, runtime = _landing(bedroom_state=done)
    air_runtime._share_windows(data, runtime)
    assert _said(data) == {
        # Kept open for the landing, as a room that is done is.
        "bedroom": ("airing", None, None),
        "study": ("close_window", "heat", None),
        # Not closed for the study's heat while that window stays open: the
        # two cards agree about it.
        "landing": ("airing", None, None),
    }
    assert data["bedroom"]["airing"]["waiting_for"] == ["Landing"]
    kept = {room_id: dict(data[room_id]) for room_id in ("bedroom", "landing")}
    # The study's window is shut: nothing changes for the other two.
    data, runtime = _landing(bedroom_state=done, study=("ok", None))
    air_runtime._share_windows(data, runtime)
    assert {room_id: data[room_id] for room_id in kept} == kept

    # The same for a bedroom that will not get any cooler but is still a
    # little warmer than it is outside.
    data, runtime = _landing(bedroom_state=("close_window", "not_cooler"), bedroom=27.3)
    air_runtime._share_windows(data, runtime)
    assert _said(data)["bedroom"] == ("airing", None, None)
    assert data["bedroom"]["airing"]["not_cooler"] is True
    assert _said(data)["landing"] == ("airing", None, None)

    # A bedroom that is not warmer than it is outside lets the heat in as
    # well: its window closes with the study's, and the landing with them.
    data, runtime = _landing(bedroom_state=done, bedroom=26.8)
    air_runtime._share_windows(data, runtime)
    closed_for = {"room_name": "Study", "cooled": None, "limited_by": None, "brief": None}
    assert _said(data) == {
        "bedroom": ("close_window", "heat", closed_for),
        "study": ("close_window", "heat", None),
        "landing": ("close_window", "heat", closed_for),
    }
    # The landing's own heat is about both windows: a bedroom that is done
    # closes for it, however warm it is.
    data, runtime = _landing(landing=("close_window", "heat", 26.2), bedroom_state=done, study=("ok", None))
    air_runtime._share_windows(data, runtime)
    assert (data["bedroom"]["state"], data["bedroom"]["close_reason"]) == ("close_window", "heat")
    assert data["bedroom"]["close_from"]["room_name"] == "Landing"
    assert (data["landing"]["state"], data["landing"]["close_reason"]) == ("close_window", "heat")


def test_the_heat_of_one_room_still_closes_a_linked_window_that_cools_nothing():
    # The bedroom airs for fresh air and is as warm as it is outside: heat
    # comes in there too, so the windows close together as before.
    data, runtime = _landing(bedroom=27.0)
    runtime["bedroom"]["session"] = session = {}
    air_runtime._share_windows(data, runtime)
    closed_for = {"room_name": "Study", "cooled": None, "limited_by": None, "brief": None}
    assert _said(data) == {
        "bedroom": ("close_window", "heat", closed_for),
        "study": ("close_window", "heat", None),
        "landing": ("close_window", "heat", closed_for),
    }
    assert session == {"group_close_reason": "heat"}
    # Closed for that heat, it opens again for a clearly warmer bedroom only.
    for temperature, state in ((27.4, "close_window"), (27.6, "airing"), (27.2, "airing")):
        data, runtime = _landing(bedroom=temperature)
        runtime["bedroom"]["session"] = session
        air_runtime._share_windows(data, runtime)
        assert data["bedroom"]["state"] == state, temperature
    assert session == {}
    # The heat of a room behind the window itself is about that window: it
    # closes it for a room at it that is done, however warm that room is.
    data, runtime = _shared("aired_enough", "close_window", temperature=29.0, outdoor_temperature=26.5)
    data["bathroom"].update({"close_reason": "heat", "temperature": 25.0, "outdoor_temperature": 26.5})
    air_runtime._share_windows(data, runtime)
    assert (data["bedroom"]["state"], data["bedroom"]["close_reason"]) == ("close_window", "heat")
    assert data["bedroom"]["close_from"]["room_name"] == "Bathroom"
    # Another limit of the study, such as a room that cooled too far in
    # winter, closes both windows whatever the bedroom's temperature.
    data, runtime = _landing(study=("close_window", "cooled"))
    air_runtime._share_windows(data, runtime)
    assert [state for state, _reason, _from in _said(data).values()] == ["close_window"] * 3


def test_mark_as_aired_asks_the_window_right_now(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        settings={"rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}}},
        snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True)},
        states=[State("binary_sensor.window", "off")],
    )
    _update(coordinator)
    assert coordinator.data["bedroom"]["airing"] is None
    # Opened a moment ago: the next update has not seen it yet.
    coordinator.hass.states.set(State("binary_sensor.window", "on"))
    with pytest.raises(HomeAssistantError):
        asyncio.run(coordinator.async_mark_aired(["bedroom"]))
    assert coordinator._runtime["bedroom"]["airings_today"] == 0
    assert coordinator._runtime["bedroom"]["last_aired"] is None


def test_mark_as_aired_for_more_rooms_returns_only_what_it_recorded(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW]), _room("office", 9000, windows=[_WINDOW])],
        settings={"rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}}},
        snapshots={"bedroom": _snapshot(), "office": _snapshot()},
        states=[State("binary_sensor.window", "on")],
    )
    _update(coordinator)
    assert asyncio.run(coordinator.async_mark_aired(["bedroom", "office"])) == ["office"]
    assert coordinator._runtime["bedroom"]["airings_today"] == 0
    assert coordinator._runtime["office"]["airings_today"] == 1


def test_aired_from_a_phone_with_the_window_open_says_why_nothing_changed(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        settings={"notify": _NOTIFY, "rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}}},
        snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True)},
        states=[State("binary_sensor.window", "on")],
        services=["mobile_app_phone"],
    )
    _update(coordinator)
    coordinator.hass.calls.clear()
    asyncio.run(coordinator._mark_from_phone("bedroom"))
    assert [call[2]["title"] for call in coordinator.hass.calls] == ["Bedroom: the window is still open"]
    payload = coordinator.hass.calls[0][2]
    assert payload["message"] == "This airing is recorded automatically once the window is closed."
    # It replaces the message the button was on, and a tap opens the card too.
    assert payload["data"]["tag"] == "shs-air-bedroom"
    assert payload["data"]["url"] == payload["data"]["clickAction"] == "/smarthomeshop?air=bedroom"
    assert coordinator.failed_phones(["mobile_app_phone"], _NOTIFY) == []

    # A phone this answer could not be sent to is named, as after any message.
    coordinator.hass.failing.add("mobile_app_phone")
    asyncio.run(coordinator._mark_from_phone("bedroom"))
    assert coordinator.failed_phones(["mobile_app_phone"], _NOTIFY) == ["mobile_app_phone"]
    # And no longer once the next one arrives.
    coordinator.hass.failing.clear()
    asyncio.run(coordinator._mark_from_phone("bedroom"))
    assert coordinator.failed_phones(["mobile_app_phone"], _NOTIFY) == []


def test_a_tap_on_a_message_leads_to_the_card_of_its_room():
    """The path of the panel with the room, whatever its id holds."""
    assert air_runtime._tap_target() == {"url": "/smarthomeshop", "clickAction": "/smarthomeshop"}
    assert air_runtime._tap_target("room 1&x=/y") == {
        "url": "/smarthomeshop?air=room%201%26x%3D%2Fy",
        "clickAction": "/smarthomeshop?air=room%201%26x%3D%2Fy",
    }


def test_aired_on_every_copy_of_a_message_counts_once(monkeypatch):
    """Two phones, a copy pressed again later, and a restart: one airing."""
    clock = [datetime(2026, 1, 10, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)

    def coordinator_():
        return _coordinator(
            monkeypatch,
            [_room("bedroom", windows=[_WINDOW])],
            settings={"notify": _NOTIFY},
            snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True)},
            services=["mobile_app_phone", "mobile_app_tablet"],
        )

    coordinator = coordinator_()
    _update(coordinator)
    actions = [call[2]["data"]["actions"][0]["action"] for call in coordinator.hass.calls]
    assert len(actions) == 2 and actions[0] == actions[1]
    rest, sent = air_runtime._split_sent(actions[0][len(ACTION_DONE):])
    room_id, request = air_runtime._split_action(rest)
    assert room_id == "bedroom" and request and sent == clock[0]
    clock[0] += timedelta(minutes=20)
    # Both phones press Aired on their copy at the same moment.
    pressed: list = []
    coordinator.hass.async_create_task = pressed.append
    for action in actions:
        coordinator._notification_action(SimpleNamespace(data={"action": action}))
    both, pressed[:] = list(pressed), []

    async def run():
        await asyncio.gather(*both)

    asyncio.run(run())
    for task in pressed:
        if inspect.iscoroutine(task):
            task.close()

    def finished(target):
        return [data for _kind, data in target.hass.events if data["type"] == "airing_finished"]

    assert coordinator._runtime["bedroom"]["airings_today"] == 1
    assert len(finished(coordinator)) == 1
    # A copy still showing, pressed later: nothing more.
    clock[0] += timedelta(minutes=5)
    asyncio.run(coordinator._mark_from_phone(room_id, request, sent))
    assert coordinator._runtime["bedroom"]["airings_today"] == 1
    assert len(finished(coordinator)) == 1
    # Nor after a restart, from what was kept.
    restarted = coordinator_()
    restarted._runtime = json.loads(json.dumps(coordinator._runtime))
    _update(restarted)
    asyncio.run(restarted._mark_from_phone(room_id, request, sent))
    assert restarted._runtime["bedroom"]["airings_today"] == 1
    assert finished(restarted) == []


def test_a_message_about_an_airing_noticed_from_the_readings_says_so(monkeypatch):
    """No window contact: the phone message says how the airing was noticed, like the card."""
    clock = [datetime(2026, 1, 10, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    snapshots = {"bedroom": _snapshot(co2=1500.0, occupied=True)}
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        settings={"notify": _NOTIFY},
        snapshots=snapshots,
        services=["mobile_app_phone"],
    )
    for _ in range(4):
        clock[0] += timedelta(minutes=1)
        _update(coordinator)
    # A window opens, or a door to a fresher room: CO2 falls.
    for minute in range(1, 25):
        clock[0] += timedelta(minutes=1)
        snapshots["bedroom"] = _snapshot(co2=420 + (1500 - 420) * math.exp(-(minute - 0.5) / 4), occupied=True)
        _update(coordinator)
        if coordinator.data["bedroom"]["state"] == "aired_enough":
            break
    assert coordinator.data["bedroom"]["airing"]["source"] == "detected"
    texts = [call[2]["message"] for call in coordinator.hass.calls if call[2].get("title") == "Bedroom: aired enough"]
    assert len(texts) == 1
    assert texts[0].endswith(
        'This airing was recognised from the measurements, not from a window contact. '
        'No window open? Tap this message and choose "I did not air" on the room\'s card.'
    )
    # A tap on it opens the panel at the card of that room.
    sent = next(call[2] for call in coordinator.hass.calls if call[2].get("title") == "Bedroom: aired enough")
    assert sent["data"]["url"] == sent["data"]["clickAction"] == "/smarthomeshop?air=bedroom"


def test_a_routine_airing_without_a_co2_reading_says_its_time_is_over(monkeypatch):
    """Comfortable air and no CO2 sensor: nothing measured the airing, and nothing says it did."""
    clock = [datetime(2026, 1, 10, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        settings={"notify": _NOTIFY, "rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}}},
        snapshots={"bedroom": _snapshot(co2=None, occupied=None)},
        states=[State("binary_sensor.window", "off")],
        services=["mobile_app_phone"],
    )
    _update(coordinator)
    assert coordinator.data["bedroom"]["state"] == "ok"
    # The window opens with nothing asked: the routine time, nothing to reach.
    coordinator.hass.states.set(State("binary_sensor.window", "on"))
    for _ in range(40):
        clock[0] += timedelta(minutes=1)
        _update(coordinator)
        if coordinator.data["bedroom"]["state"] == "aired_enough":
            break
    advice = coordinator.data["bedroom"]
    assert advice["state"] == "aired_enough"
    # What the card, the Live Home note and the Air advice sensor read.
    assert advice["airing"]["timed"] is True
    titles = [call[2]["title"] for call in coordinator.hass.calls if call[2].get("title")]
    assert titles == ["Bedroom: airing time is over"]
    message = next(call[2]["message"] for call in coordinator.hass.calls if call[2].get("title"))
    assert message == "The planned airing time is over. You can close the window."
    events = [data for name, data in coordinator.hass.events if data.get("type") == "aired_enough"]
    assert [event["measured"] for event in events] == [False]


def test_an_estimate_stands_for_a_sensor_that_can_come_back_and_not_for_one_taken_away(monkeypatch):
    """The room step hears from the room's snapshot which sensors the room still has."""
    clock = [datetime(2026, 1, 10, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)

    def snapshot(occupied, *, capable, sources, co2=None):
        result = _snapshot(co2=co2, occupied=occupied)
        result["climate"]["co2"]["capable_sources"] = capable
        result["presence"].update(
            positive_sources=sources if occupied else [],
            negative_sources=[],
            unknown_sources=sources if occupied is None else [],
        )
        return result

    def estimate(last, first=None, **kwargs):
        snapshots = {"bedroom": first or snapshot(True, capable=0, sources=["binary_sensor.presence"])}
        coordinator = _coordinator(monkeypatch, [_room("bedroom")], snapshots=snapshots)
        for _ in range(60):
            clock[0] += timedelta(minutes=1)
            _update(coordinator)
        assert coordinator.data["bedroom"]["co2"] > 450
        assert coordinator.data["bedroom"]["co2_standing"] is False
        snapshots["bedroom"] = last(**kwargs) if kwargs else last()
        # Who was last seen in the room counts for ten more minutes.
        for _ in range(12):
            clock[0] += timedelta(minutes=1)
            _update(coordinator)
        built = coordinator.data["bedroom"]["co2"]
        for _ in range(30):
            clock[0] += timedelta(minutes=1)
            _update(coordinator)
        return built, coordinator.data["bedroom"]

    # The presence sensor is quiet and still linked: what was estimated stands.
    built, room = estimate(snapshot, occupied=None, capable=0, sources=["binary_sensor.presence"])
    assert built > 450
    assert (room["co2"], room["co2_standing"]) == (built, True)
    assert room["co2_sensor_silent"] is False
    # A CO2 sensor that is linked and quiet keeps it just the same. This one
    # never gave a reading, so nothing says a sensor is behind it: it is not
    # what the room is told is quiet.
    built, room = estimate(snapshot, occupied=None, capable=1, sources=[])
    assert (room["co2"], room["co2_standing"]) == (built, True)
    assert (room["co2_sensor_silent"], room["co2_last_reading"]) == (False, False)
    # One that did report before is: the room is told that this sensor is
    # what is quiet.
    measured = snapshot(True, capable=1, sources=["binary_sensor.presence"], co2=900.0)
    built, room = estimate(snapshot, first=measured, occupied=None, capable=1, sources=[])
    assert (built, room["co2"], room["co2_standing"]) == (900, 900, True)
    assert (room["co2_sensor_silent"], room["co2_last_reading"]) == (True, True)

    # CO2 sensors kept separate give the room no CO2 of its own, however
    # many are linked: that is no CO2 sensor to wait for.
    def kept_separate(sources):
        result = snapshot(None, capable=2, sources=sources)
        result["climate"]["co2"]["strategy"] = "separate"
        return result

    _built, room = estimate(kept_separate, sources=[])
    assert (room["co2"], room["co2_standing"]) == (None, False)
    assert room["state"] == "ok"
    # With a presence sensor still linked the estimate stands for that
    # one, and no CO2 sensor is called quiet.
    built, room = estimate(kept_separate, sources=["binary_sensor.presence"])
    assert (room["co2"], room["co2_standing"], room["co2_sensor_silent"]) == (built, True, False)
    # Nothing linked to the room measures CO2 or tells who is in it: nothing can bring it back.
    _built, room = estimate(snapshot, occupied=None, capable=0, sources=[])
    assert (room["co2"], room["co2_standing"]) == (None, False)
    assert room["state"] == "ok"
    # A snapshot that does not say which sensors there are takes nothing
    # away, and calls no sensor quiet.
    built, room = estimate(lambda: _snapshot(co2=None, occupied=None))
    assert (room["co2"], room["co2_standing"], room["co2_sensor_silent"]) == (built, True, False)

    # Nor does one that is silent about one kind of sensor and counts none of the other.
    def silent_about(kind):
        result = snapshot(None, capable=0, sources=[])
        if kind == "co2":
            del result["climate"]["co2"]["capable_sources"]
        else:
            for key in ("positive_sources", "negative_sources", "unknown_sources"):
                del result["presence"][key]
        return result

    for kind in ("co2", "presence"):
        built, room = estimate(silent_about, kind=kind)
        assert (room["co2"], room["co2_standing"]) == (built, True), kind


def test_an_airing_lost_in_a_gap_over_midnight_is_not_counted_for_the_new_day(monkeypatch):
    """Home Assistant stops with a window open and is back after midnight, the window closed."""
    clock = [datetime(2026, 1, 10, 23, 30, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        settings={"rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}}},
        snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True)},
        states=[State("binary_sensor.window", "off")],
    )
    _update(coordinator)
    coordinator.hass.states.set(State("binary_sensor.window", "on"))
    for _ in range(5):
        clock[0] += timedelta(minutes=1)
        _update(coordinator)
    assert coordinator._runtime["bedroom"]["session"] is not None
    last_seen = clock[0]
    clock[0] = datetime(2026, 1, 11, 0, 20, tzinfo=UTC)
    coordinator.hass.states.set(State("binary_sensor.window", "off"))
    _update(coordinator)
    state = coordinator._runtime["bedroom"]
    # It counts where it was last seen, which was yesterday: today has none.
    assert state["session"] is None
    assert state["last_aired"] == last_seen.isoformat()
    assert state["today"] == "2026-01-11"
    assert state["airings_today"] == 0
    assert state["minutes_today"] == 0


def test_aired_after_the_airing_counted_by_itself_adds_nothing(monkeypatch):
    """The window closed and the airing counted; Aired on the message after that does not add one."""
    clock = [datetime(2026, 1, 10, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW])],
        settings={"notify": _NOTIFY, "rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}}},
        snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True)},
        states=[State("binary_sensor.window", "off")],
        services=["mobile_app_phone"],
    )
    _update(coordinator)
    action = coordinator.hass.calls[0][2]["data"]["actions"][0]["action"]
    rest, sent = air_runtime._split_sent(action[len(ACTION_DONE):])
    room_id, request = air_runtime._split_action(rest)
    assert room_id == "bedroom"
    clock[0] += timedelta(minutes=1)
    coordinator.hass.states.set(State("binary_sensor.window", "on"))
    _update(coordinator)
    for _ in range(12):
        clock[0] += timedelta(minutes=1)
        _update(coordinator)
    coordinator.hass.states.set(State("binary_sensor.window", "off"))
    _update(coordinator)
    assert coordinator._runtime["bedroom"]["session"] is None
    assert coordinator._runtime["bedroom"]["airings_today"] == 1
    events = len(coordinator.hass.events)
    # The copy still on the phone, pressed after that.
    clock[0] += timedelta(minutes=2)
    asyncio.run(coordinator._mark_from_phone(room_id, request, sent))
    assert coordinator._runtime["bedroom"]["airings_today"] == 1
    assert len(coordinator.hass.events) == events


def test_an_older_message_pressed_after_a_newer_one_adds_nothing(monkeypatch):
    """A counted, B sent for the same rooms, A pressed on a phone that missed B."""
    clock = [datetime(2026, 1, 10, 9, 0, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)

    def coordinator_():
        return _coordinator(
            monkeypatch,
            [_room("bedroom", windows=[_WINDOW])],
            settings={"notify": _NOTIFY},
            snapshots={"bedroom": _snapshot(co2=1500.0, occupied=True)},
            services=["mobile_app_phone"],
        )

    def aired_action(target):
        return target.hass.calls[-1][2]["data"]["actions"][0]["action"]

    coordinator = coordinator_()
    _update(coordinator)
    first = aired_action(coordinator)
    clock[0] += timedelta(minutes=10)
    asyncio.run(coordinator.async_mark_aired(["bedroom"]))
    assert coordinator._runtime["bedroom"]["airings_today"] == 1
    # The room asks again after the cooldown: message B, the same rooms.
    clock[0] += timedelta(hours=3)
    _update(coordinator)
    second = aired_action(coordinator)
    assert second != first
    assert air_runtime._split_action(air_runtime._split_sent(second[len(ACTION_DONE):])[0]) == (
        air_runtime._split_action(air_runtime._split_sent(first[len(ACTION_DONE):])[0])
    )

    def press(target, action):
        tasks: list = []
        target.hass.async_create_task = tasks.append
        target._notification_action(SimpleNamespace(data={"action": action}))
        for task in tasks:
            asyncio.run(task)

    clock[0] += timedelta(minutes=5)
    # A, pressed now, was answered before B came: nothing more.
    press(coordinator, first)
    assert coordinator._runtime["bedroom"]["airings_today"] == 1
    # B was not answered yet: it counts, once.
    press(coordinator, second)
    assert coordinator._runtime["bedroom"]["airings_today"] == 2
    press(coordinator, second)
    press(coordinator, first)
    assert coordinator._runtime["bedroom"]["airings_today"] == 2
    # Nor after a restart: the buttons carry when their message was sent.
    restarted = coordinator_()
    restarted._runtime = json.loads(json.dumps(coordinator._runtime))
    press(restarted, first)
    press(restarted, second)
    assert restarted._runtime["bedroom"]["airings_today"] == 2


def test_an_older_message_counts_only_the_rooms_not_aired_since_it(monkeypatch):
    """Its rooms differ from the newer message: each goes by when the old one was sent."""
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW]), _room("bathroom", 9000)],
        snapshots={"bedroom": _snapshot(), "bathroom": _snapshot()},
    )
    sent = datetime(2026, 1, 10, 9, 0, tzinfo=UTC)
    older = air_runtime._request_key(["bedroom", "bathroom"])
    newer = air_runtime._request_key(["bedroom", "bathroom", "hall"])
    coordinator._runtime = {
        "bedroom": {
            "last_aired": (sent + timedelta(minutes=10)).isoformat(),
            "notified": {
                "recommend": (sent + timedelta(hours=3)).isoformat(),
                "requests": {older: ["bathroom"], newer: ["bathroom", "hall"]},
            },
        },
        "bathroom": {"last_aired": (sent - timedelta(hours=1)).isoformat()},
        "hall": {"last_aired": None},
    }
    marked: list = []

    async def mark(rooms):
        marked.append(rooms)
        return rooms

    coordinator.async_mark_aired = mark
    # The bedroom was aired since the older message, the bathroom was not,
    # and the hall was never named by it.
    asyncio.run(coordinator._mark_from_phone("bedroom", older, sent))
    assert marked == [["bathroom"]]
    # A button from before buttons carried their time goes by the last message.
    asyncio.run(coordinator._mark_from_phone("bedroom", older))
    assert marked == [["bathroom"], ["bedroom", "bathroom"]]
    assert air_runtime._split_sent("bedroom~1a2b3c4d~t1768035600") == ("bedroom~1a2b3c4d", sent)
    assert air_runtime._split_sent("bedroom~1a2b3c4d") == ("bedroom~1a2b3c4d", None)


def test_phones_are_named_as_in_the_app():
    entries = [
        SimpleNamespace(data={"device_name": "Pixel 8"}),
        SimpleNamespace(data={"device_name": "iPad van Anna"}),
        SimpleNamespace(data={}),
    ]
    hass = SimpleNamespace(config_entries=SimpleNamespace(async_entries=lambda domain: entries if domain == "mobile_app" else []))
    assert phone_names(hass) == {"mobile_app_pixel_8": "Pixel 8", "mobile_app_ipad_van_anna": "iPad van Anna"}


def test_a_room_held_open_after_drying_says_so_and_gets_no_close_event():
    data, runtime = _shared("airing", "close_window")
    data["bathroom"]["close_reason"] = "humid"
    runtime["bathroom"]["session"] = {"started": "2026-01-10T12:00:00+00:00", "close_sent": True}
    air_runtime._share_windows(data, runtime)
    # Not fresh and done: as dry as it gets, held for the bedroom.
    assert data["bathroom"]["airing"]["humid"] is True
    # The close it would have had is not sent while it is held open.
    events = [{"type": "close_window", "close_reason": "humid"}]
    assert air_runtime._shown_events(data["bathroom"], runtime["bathroom"], events) == []
    assert runtime["bathroom"]["session"]["close_sent"] is False
    # A room held open for being done is not called humid.
    data, runtime = _shared("aired_enough", "airing")
    air_runtime._share_windows(data, runtime)
    assert data["bedroom"]["airing"]["humid"] is False


def test_one_request_for_two_rooms_asks_for_the_longer_time_and_counts_for_both(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 2400.0, 1300.0, heating={"mode": "off"})
    data = _update(coordinator)
    assert data["bathroom"]["recommended"] is True
    assert data["bedroom"]["recommended"] is True
    longest = max(data["bathroom"]["minutes"], data["bedroom"]["minutes"])
    assert data["bathroom"]["minutes"] > data["bedroom"]["minutes"]
    titles = [call[2]["title"] for call in coordinator.hass.calls]
    assert titles == ["Bedroom: time to air"]
    # The window stays open until the bathroom has had enough too.
    assert f"{longest} minutes" in coordinator.hass.calls[0][2]["message"]
    # The bathroom heard it: it does not send its own right after.
    assert coordinator._runtime["bathroom"]["notified"]["recommend"]


def test_while_heating_one_request_stays_within_the_limit_of_every_room_at_the_window(monkeypatch):
    # Cold outside, heating on: the window stays open for the bathroom, but
    # no longer than the bedroom may be aired without cooling too far.
    coordinator = _behind_the_bedroom(monkeypatch, 2400.0, 1300.0)
    data = _update(coordinator)
    bedroom, bathroom = data["bedroom"], data["bathroom"]
    assert coordinator.outdoor["heating"] is True
    assert bedroom["limited_by"] is None
    shared = min(
        max(bedroom["minutes"], bathroom["minutes"]),
        bedroom["limit_minutes"],
        bathroom["limit_minutes"],
    )
    assert bedroom["minutes"] < shared < bathroom["minutes"]
    message = coordinator.hass.calls[0][2]["message"]
    assert f"for only {shared} minutes: longer would cool the room too far." in message
    assert "Keep the door to Bathroom open too" in message
    # Both cards say the same time as the message, and why.
    assert bedroom["shared"]["minutes"] == bathroom["shared"]["minutes"] == shared
    assert bedroom["shared_minutes"] == bathroom["shared_minutes"] == shared
    assert bedroom["shared"]["limit_room"] is None
    assert bathroom["shared"]["limit_room"] == "Bedroom"
    assert bedroom["shared"]["rooms"] == ["Bathroom"]
    # The bathroom's headline names the window already: no other door.
    assert bathroom["shared"]["rooms"] == []
    # Without heating the window stays open for as long as the bathroom needs.
    coordinator = _behind_the_bedroom(monkeypatch, 2400.0, 1300.0, heating={"mode": "off"})
    data = _update(coordinator)
    assert data["bedroom"]["shared"]["minutes"] == data["bathroom"]["minutes"]
    assert data["bedroom"]["shared"]["limited_by"] is None


def _one_request(monkeypatch, bedroom, bathroom):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    coordinator._runtime = {"bedroom": {}, "bathroom": {}}
    data = {
        "bedroom": {
            "room_id": "bedroom", "room_name": "Bedroom", "has_window": True, "via": [],
            "recommended": True, "state": "air", "reason": "co2", "co2": 1300.0,
            "minutes": 5, "limited_by": None, "heating": False, **bedroom,
        },
        "bathroom": {
            "room_id": "bathroom", "room_name": "Bathroom", "has_window": False,
            "via": ["bedroom"], "via_names": ["Bedroom"], "recommended": True,
            "state": "air", "reason": "co2", "co2": 2400.0, "minutes": 7, **bathroom,
        },
    }
    settings = normalise_air_settings({"notify": _NOTIFY})
    now = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    asyncio.run(coordinator._send_notifications(data, {}, settings, now))
    return [call[2]["message"] for call in coordinator.hass.calls]


def test_while_heating_a_room_behind_without_a_time_keeps_the_time_of_the_window_room(monkeypatch):
    # No time for the room behind it while heating: the window room's time
    # stands, and the message does not speak of cooling down.
    [message] = _one_request(monkeypatch, {"heating": True}, {"minutes": None, "heating": True})
    assert "about 5 minutes" in message
    assert "cool" not in message


def test_a_window_room_in_the_plan_of_a_hallway_says_the_time_of_that_plan(monkeypatch):
    # The hall is aired through the bedroom and the kitchen; the kitchen does
    # not ask, so the hall asks on its own and the bedroom sends its own
    # message, with the same time as the hall and naming it, as its card does.
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    coordinator._runtime = {"bedroom": {}, "kitchen": {}, "hall": {}}
    window = {"has_window": True, "via": [], "state": "air", "reason": "co2", "limited_by": None, "heating": False}
    data = {
        "bedroom": {**window, "room_id": "bedroom", "room_name": "Bedroom", "recommended": True, "co2": 1300.0, "minutes": 5},
        "kitchen": {**window, "room_id": "kitchen", "room_name": "Kitchen", "recommended": False, "state": "ok", "co2": 600.0, "minutes": 4},
        "hall": {
            "room_id": "hall", "room_name": "Hall", "has_window": False, "via": ["bedroom", "kitchen"],
            "via_names": ["Bedroom", "Kitchen"], "recommended": True, "state": "air", "reason": "co2",
            "co2": 2000.0, "minutes": 12, "limited_by": None, "heating": False,
        },
    }
    settings = normalise_air_settings({"notify": _NOTIFY})
    now = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    asyncio.run(coordinator._send_notifications(data, {}, settings, now))
    messages = {call[2]["title"]: call[2]["message"] for call in coordinator.hass.calls}
    assert "about 12 minutes" in messages["Bedroom: time to air"]
    assert "about 12 minutes" in messages["Hall: time to air"]
    # Each card names only the rooms at its own window.
    assert data["bedroom"]["shared"]["rooms"] == ["Hall"]
    assert data["kitchen"]["shared"]["rooms"] == ["Hall"]
    # The hall's own message names no other door: no other room is aired
    # through its windows.
    assert data["hall"]["shared"]["rooms"] == []
    # The buttons count for the kitchen too, whose window the hall needs, and
    # the message says so: it does not name the kitchen otherwise.
    assert messages["Bedroom: time to air"].endswith(
        "Keep the door to Hall open too, so it is aired as well. "
        'The buttons "Aired" and "Pause 1 hour" also count for Hall and Kitchen.'
    )
    assert messages["Hall: time to air"].endswith(
        'The buttons "Aired" and "Pause 1 hour" also count for Bedroom and Kitchen.'
    )
    # One request: the buttons count for both rooms that ask, wherever pressed.
    for room_id in data:
        assert data[room_id]["shared"]["asked"] == ["bedroom", "hall"]
    # And for the kitchen, whose window the hall needs as well.
    assert coordinator._spoken_for("bedroom") == ["bedroom", "hall", "kitchen"]
    assert coordinator._spoken_for("hall") == ["hall", "bedroom", "kitchen"]


def _windowless(room_id, name, co2, minutes, via=("bedroom",)):
    return {
        "room_id": room_id, "room_name": name, "has_window": False, "via": list(via),
        "via_names": [item.title() for item in via], "recommended": True, "state": "air",
        "reason": "co2", "co2": co2, "minutes": minutes, "limited_by": None, "heating": False,
    }


def _windowed(room_id, name, co2, minutes, asks):
    return {
        "room_id": room_id, "room_name": name, "has_window": True, "via": [],
        "recommended": asks, "state": "air" if asks else "ok", "reason": "co2" if asks else None,
        "co2": co2, "minutes": minutes, "limited_by": None, "heating": False,
    }


def _requests(monkeypatch, data):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    coordinator._runtime = {room_id: {} for room_id in data}
    settings = normalise_air_settings({"notify": _NOTIFY})
    now = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    asyncio.run(coordinator._send_notifications(data, {}, settings, now))
    messages = {call[2]["title"]: call[2]["message"] for call in coordinator.hass.calls}
    return coordinator, messages, now


def test_two_rooms_without_a_window_aired_through_one_room_make_one_request(monkeypatch):
    # The bathroom and the toilet are both aired through the bedroom, which is
    # fresh itself: one message for its window, with one time.
    data = {
        "bedroom": _windowed("bedroom", "Bedroom", 600.0, 4, asks=False),
        "bathroom": _windowless("bathroom", "Bathroom", 1500.0, 9),
        "toilet": _windowless("toilet", "Toilet", 1400.0, 6),
    }
    coordinator, messages, now = _requests(monkeypatch, data)
    assert list(messages) == ["Bathroom: time to air"]
    message = messages["Bathroom: time to air"]
    assert "for about 9 minutes" in message
    assert message.endswith("Keep the door to Toilet open too, so it is aired as well.")
    for room_id in data:
        assert data[room_id]["shared"]["minutes"] == data[room_id]["shared_minutes"] == 9
        assert data[room_id]["shared"]["asked"] == ["bathroom", "toilet"]
    # Each card says which other door to keep open, as the message does.
    assert data["bathroom"]["shared"]["rooms"] == ["Toilet"]
    assert data["toilet"]["shared"]["rooms"] == ["Bathroom"]
    assert data["bedroom"]["shared"]["rooms"] == ["Bathroom", "Toilet"]
    # Aired and Pause on that message count for both rooms, and for the
    # bedroom whose window it opens.
    assert coordinator._spoken_for("bathroom") == ["bathroom", "toilet", "bedroom"]
    # The toilet heard it too: it does not send its own right after.
    assert coordinator._runtime["toilet"]["notified"]["recommend"] == now.isoformat()


def test_a_room_that_needs_two_windows_speaks_for_a_room_that_needs_one_of_them(monkeypatch):
    # The hall needs the windows of the bedroom and the study; the bathroom
    # only the bedroom's. Neither room with a window asks.
    data = {
        "bedroom": _windowed("bedroom", "Bedroom", 600.0, 4, asks=False),
        "study": _windowed("study", "Study", 600.0, 5, asks=False),
        "bathroom": _windowless("bathroom", "Bathroom", 1500.0, 8),
        "hall": _windowless("hall", "Hall", 1400.0, 11, via=("bedroom", "study")),
    }
    coordinator, messages, _now = _requests(monkeypatch, data)
    # The hall's message opens both windows: the bathroom is aired with it.
    assert list(messages) == ["Hall: time to air"]
    assert "Open a window in Bedroom and Study for about 11 minutes" in messages["Hall: time to air"]
    assert messages["Hall: time to air"].endswith("Keep the door to Bathroom open too, so it is aired as well.")
    assert {room["shared"]["minutes"] for room in data.values()} == {11}
    assert coordinator._spoken_for("hall") == ["hall", "bathroom", "bedroom", "study"]


def test_a_hallway_between_two_asking_rooms_joins_their_one_request(monkeypatch):
    # The hall is aired through the living room and the kitchen, and all
    # three ask: each window gets its message, both with the one time.
    data = {
        "living": _windowed("living", "Living room", 1300.0, 5, asks=True),
        "kitchen": _windowed("kitchen", "Kitchen", 1300.0, 7, asks=True),
        "hall": _windowless("hall", "Hall", 1500.0, 10, via=("living", "kitchen")),
    }
    coordinator, messages, _now = _requests(monkeypatch, data)
    assert sorted(messages) == ["Kitchen: time to air", "Living room: time to air"]
    for message in messages.values():
        assert "for about 10 minutes" in message
        assert "Keep the door to Hall open too, so it is aired as well." in message
    # Aired and Pause also count for the other window room, which the message
    # does not name otherwise: it says so.
    assert messages["Kitchen: time to air"].endswith('The buttons "Aired" and "Pause 1 hour" also count for Living room and Hall.')
    assert messages["Living room: time to air"].endswith('The buttons "Aired" and "Pause 1 hour" also count for Kitchen and Hall.')
    for room_id in data:
        assert data[room_id]["shared"]["asked"] == ["living", "kitchen", "hall"]
    assert coordinator._spoken_for("kitchen") == ["kitchen", "living", "hall"]


def test_resume_on_either_room_ends_a_pause_made_for_both(monkeypatch):
    for pressed, other, name in (("bedroom", "bathroom", "Bathroom"), ("bathroom", "bedroom", "Bedroom")):
        coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 1500.0)
        _update(coordinator)
        asyncio.run(coordinator.async_snooze(coordinator.asked_with("bedroom"), 2.0))
        assert coordinator._runtime["bedroom"]["snoozed_until"] is not None
        assert coordinator._runtime["bathroom"]["snoozed_until"] is not None
        # Paused, neither asks; Resume on either still knows the other, and
        # its card says so.
        assert coordinator.asked_with(pressed) == [pressed, other]
        assert coordinator.data[pressed]["action_rooms"] == [name]
        asyncio.run(coordinator.async_snooze(coordinator.asked_with(pressed), 0))
        assert coordinator._runtime["bedroom"]["snoozed_until"] is None
        assert coordinator._runtime["bathroom"]["snoozed_until"] is None
        assert coordinator._runtime[other]["paused_with"] == []


def test_a_pause_on_the_window_room_pauses_the_request_it_holds(monkeypatch):
    # The bedroom is fine itself; the bathroom behind it asks.
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 600.0)
    data = _update(coordinator)
    assert data["bedroom"]["recommended"] is False
    assert data["bedroom"]["shared"]["asked"] == ["bathroom"]
    assert coordinator.asked_with("bedroom") == ["bedroom", "bathroom"]
    asyncio.run(coordinator.async_snooze(coordinator.asked_with("bedroom"), 2.0))
    data = _update(coordinator)
    # Paused, nobody asks, so there is no request to share any more; the
    # bedroom's card still knows its pause holds the bathroom's request.
    assert not data["bedroom"].get("shared")
    assert data["bedroom"]["paused_request"] is True
    assert data["bathroom"]["paused_request"] is True
    assert data["bedroom"]["action_rooms"] == ["Bathroom"]
    # Once the bathroom is fresh, the pause holds nothing back.
    coordinator = _behind_the_bedroom(monkeypatch, 600.0, 600.0)
    _update(coordinator)
    asyncio.run(coordinator.async_snooze(["bedroom", "bathroom"], 2.0))
    data = _update(coordinator)
    assert data["bedroom"]["paused_request"] is False
    assert data["bathroom"]["paused_request"] is False


def test_a_window_room_paused_on_its_own_is_still_needed_by_a_request(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 600.0, 600.0)
    _update(coordinator)
    asyncio.run(coordinator.async_snooze(["bedroom"], 2.0))
    # The bathroom asks later, and is not paused: its message asks to open
    # the bedroom window.
    coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data["bathroom"] = _snapshot(co2=1500.0, occupied=True)
    data = _update(coordinator)
    assert [call[2]["title"] for call in coordinator.hass.calls if "title" in call[2]] == ["Bathroom: time to air"]
    assert data["bedroom"]["shared"]["asked"] == ["bathroom"]
    assert data["bedroom"]["paused_request"] is False
    # So the bedroom's card and its Mark as aired button count for that
    # request, not for the bedroom's own pause.
    assert coordinator.asked_with("bedroom") == ["bedroom", "bathroom"]
    assert data["bedroom"]["action_rooms"] == ["Bathroom"]


def test_every_card_and_message_of_a_request_counts_for_the_window_it_needs(monkeypatch):
    # The bedroom is fine itself; the bathroom behind it asks for its window.
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 600.0)
    data = _update(coordinator)
    # Mark as aired or Pause on the bathroom's card counts for the bedroom,
    # whose window is the one opened.
    assert coordinator.asked_with("bathroom") == ["bathroom", "bedroom"]
    assert data["bathroom"]["action_rooms"] == ["Bedroom"]
    # So do Aired and Pause 1 hour on the bathroom's message.
    assert coordinator._spoken_for("bathroom") == ["bathroom", "bedroom"]
    asyncio.run(coordinator.async_snooze(coordinator._spoken_for("bathroom"), 1.0))
    data = _update(coordinator)
    # The whole request is paused, on both cards.
    assert data["bedroom"]["paused_request"] is True
    assert data["bathroom"]["paused_request"] is True
    assert coordinator.asked_with("bathroom") == ["bathroom", "bedroom"]


def test_a_new_outdoor_average_is_the_plain_average_until_a_day_of_readings():
    coordinator = object.__new__(air_runtime.AirAdviceCoordinator)
    coordinator._runtime = {}
    start = datetime(2026, 1, 10, 0, 0, tzinfo=UTC)
    coordinator._outdoor_mean(9.0, start)

    def readings(temperature, first, last):
        for step in range(first, last + 1):
            mean = coordinator._outdoor_mean(temperature, start + timedelta(minutes=10 * step))
        return mean

    # One reading of a cold night, then six hours of 20 degrees: the night
    # reading does not count for a whole day, so it is not heating weather.
    assert readings(20.0, 1, 36) == pytest.approx(20.0)
    # Half a day of 20 degrees and half a day of 10: their plain average.
    readings(20.0, 37, 72)
    assert readings(10.0, 73, 144) == pytest.approx(15.0, abs=0.01)
    # From a day of readings on, it moves like a day long average.
    assert 14.0 < coordinator._outdoor_mean(0.0, start + timedelta(hours=25)) < 15.0


def test_the_outdoor_day_average_expires_after_a_long_gap_in_the_readings():
    coordinator = object.__new__(air_runtime.AirAdviceCoordinator)
    coordinator._runtime = {}
    start = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    assert coordinator._outdoor_mean(10.0, start) == 10.0
    # A short gap: the average holds.
    assert coordinator._outdoor_mean(None, start + timedelta(hours=11)) == 10.0
    # A long one: unknown, as without outdoor readings at all.
    assert coordinator._outdoor_mean(None, start + timedelta(hours=13)) is None
    # Readings back: it starts again from them, not from the old weather.
    assert coordinator._outdoor_mean(2.0, start + timedelta(hours=40)) == 2.0


def test_a_request_pause_keeps_a_longer_own_pause_of_the_window_room(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 600.0, 1500.0)
    _update(coordinator)
    asyncio.run(coordinator.async_snooze(["bedroom"], 8.0))
    own = coordinator._runtime["bedroom"]["snoozed_until"]
    coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data["bathroom"] = _snapshot(co2=1500.0, occupied=True)
    _update(coordinator)
    assert coordinator.asked_with("bathroom") == ["bathroom", "bedroom"]
    # Pause 1 hour on the bathroom, on its card or its message: the bedroom
    # keeps its own 8 hours and stays out of the request's group, so the
    # bathroom's Resume does not end it either.
    asyncio.run(coordinator.async_snooze(coordinator.asked_with("bathroom"), 1.0, pressed="bathroom"))
    assert coordinator._runtime["bedroom"]["snoozed_until"] == own
    assert coordinator._runtime["bedroom"]["paused_with"] == []
    assert coordinator._runtime["bathroom"]["paused_with"] == []
    asyncio.run(coordinator.async_snooze(["bathroom"], 0.0, pressed="bathroom"))
    assert coordinator._runtime["bedroom"]["snoozed_until"] == own
    # A shorter pause of its own is made as long as the request's.
    asyncio.run(coordinator.async_snooze(["bedroom"], 0.5))
    asyncio.run(coordinator.async_snooze(["bathroom", "bedroom"], 1.0, pressed="bathroom"))
    assert coordinator._runtime["bedroom"]["snoozed_until"] == coordinator._runtime["bathroom"]["snoozed_until"]
    assert coordinator._runtime["bedroom"]["paused_with"] == ["bathroom"]


def test_a_message_to_air_is_taken_off_the_phone_once_no_room_it_asked_for_asks(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 1500.0)
    _update(coordinator)
    assert [call[2]["title"] for call in coordinator.hass.calls] == ["Bedroom: time to air"]
    snapshots = coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data

    def cleared():
        return [
            call[2]["data"]["tag"]
            for call in coordinator.hass.calls
            if call[2].get("message") == "clear_notification"
        ]

    # The bedroom is fine again without a recognised airing, but the bathroom
    # behind it still asks: the message also asked for the bathroom, it stays.
    coordinator.hass.calls.clear()
    snapshots["bedroom"] = _snapshot(co2=600.0, occupied=True)
    data = _update(coordinator)
    assert data["bedroom"]["recommended"] is False
    assert data["bathroom"]["recommended"] is True
    assert cleared() == []
    # Now the bathroom is fine too (its door was opened to air it): the
    # bedroom's message is taken off the phone, once.
    snapshots["bathroom"] = _snapshot(co2=600.0, occupied=True)
    data = _update(coordinator)
    assert data["bathroom"]["recommended"] is False
    assert data["bedroom"]["state"] == "ok"
    assert cleared().count("shs-air-bedroom") == 1
    assert "showing" not in coordinator._runtime["bedroom"]["notified"]
    # The cooldown of the message is kept.
    assert coordinator._runtime["bedroom"]["notified"]["recommend"]
    _update(coordinator)
    assert cleared().count("shs-air-bedroom") == 1


def test_a_phone_that_misses_the_withdrawal_is_tried_again(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 1500.0)
    _update(coordinator)
    snapshots = coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data

    def cleared():
        return [
            call[2]["data"]["tag"]
            for call in coordinator.hass.calls
            if call[2].get("message") == "clear_notification"
        ]

    snapshots["bedroom"] = _snapshot(co2=600.0, occupied=True)
    snapshots["bathroom"] = _snapshot(co2=600.0, occupied=True)
    coordinator.hass.failing = {"mobile_app_phone"}
    _update(coordinator)
    notified = coordinator._runtime["bedroom"]["notified"]
    # The phone did not take it: still to be withdrawn.
    assert cleared() == []
    assert notified["showing"] == "recommend"
    assert notified["withdraw"]["to"] == ["mobile_app_phone"]
    # The phone is back on the next update.
    coordinator.hass.failing = set()
    _update(coordinator)
    assert cleared() == ["shs-air-bedroom"]
    notified = coordinator._runtime["bedroom"]["notified"]
    assert "showing" not in notified
    assert "withdraw" not in notified
    _update(coordinator)
    assert cleared() == ["shs-air-bedroom"]


def test_a_phone_that_keeps_missing_the_withdrawal_is_tried_three_times(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 1500.0)
    _update(coordinator)
    snapshots = coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data
    snapshots["bedroom"] = _snapshot(co2=600.0, occupied=True)
    snapshots["bathroom"] = _snapshot(co2=600.0, occupied=True)
    coordinator.hass.failing = {"mobile_app_phone"}
    for tries in (1, 2):
        _update(coordinator)
        assert coordinator._runtime["bedroom"]["notified"]["withdraw"]["tries"] == tries
    # The third try is the last: nothing is left to withdraw after it.
    _update(coordinator)
    notified = coordinator._runtime["bedroom"]["notified"]
    assert "withdraw" not in notified
    assert "showing" not in notified


def test_a_phone_that_misses_taking_a_message_off_is_tried_again(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 1500.0)
    _update(coordinator)

    def cleared():
        return sorted(
            call[2]["data"]["tag"]
            for call in coordinator.hass.calls
            if call[2].get("message") == "clear_notification"
        )

    # Paused from a card while the phone is off: the messages stay to clear.
    coordinator.hass.failing = {"mobile_app_phone"}
    asyncio.run(coordinator.async_snooze(["bedroom", "bathroom"], 1.0))
    assert cleared() == []
    assert coordinator._clearing["bedroom"]["to"] == ["mobile_app_phone"]
    assert coordinator._clearing["bedroom"]["tries"] == 1
    # Kept with the rest of the runtime, so a restart does not lose it.
    saved, _immediate = coordinator.store.saved[-1]
    assert saved["_home"]["clearing"]["bedroom"]["to"] == ["mobile_app_phone"]
    # Back on the next update: taken off, once.
    coordinator.hass.failing = set()
    _update(coordinator)
    assert cleared() == ["shs-air-bathroom", "shs-air-bedroom"]
    assert coordinator._clearing == {}
    _update(coordinator)
    assert cleared() == ["shs-air-bathroom", "shs-air-bedroom"]


def test_a_phone_that_keeps_missing_a_clear_is_tried_three_times(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 1500.0)
    _update(coordinator)
    coordinator.hass.failing = {"mobile_app_phone"}
    coordinator._clear_notification("bedroom", coordinator.store.get_air_settings())
    for tries in (1, 2):
        _update(coordinator)
        assert coordinator._clearing["bedroom"]["tries"] == tries
    _update(coordinator)
    assert "bedroom" not in coordinator._clearing
    # A new message of the room, sent after the clear was asked, drops a
    # clear still to send: it would take the new message off.
    coordinator._clear_notification("bedroom", coordinator.store.get_air_settings())
    coordinator._send_began = datetime.now(UTC) + timedelta(seconds=1)
    coordinator._remember("bedroom", None, "showing", "recommend")
    assert "bedroom" not in coordinator._clearing
    # With notifications off a clear is queued only for a message still showing.
    off = {**coordinator.store.get_air_settings(), "notify": {"enabled": False}}
    coordinator._clear_notification("bedroom", off)
    assert "bedroom" in coordinator._clearing
    coordinator._clearing.clear()
    coordinator._clear_notification("bedroom", off)
    assert coordinator._clearing == {}
    # Something in the saved queue that is not a clear is left out.
    coordinator._runtime[HOME_KEY]["clearing"] = {"bedroom": "broken", "bathroom": {"to": None}}
    assert coordinator._clearing == {"bathroom": {"to": None}}


def test_a_clear_asked_while_a_message_was_on_its_way_still_goes(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 1500.0)
    _update(coordinator)
    settings = coordinator.store.get_air_settings()
    # A message started out before the airing ended: when it arrives, the
    # clear asked meanwhile stays, and the message does not count as showing.
    coordinator._send_began = datetime(2000, 1, 1, tzinfo=UTC)
    coordinator._clear_notification("bedroom", settings)
    coordinator._remember("bedroom", None, "showing", "enough")
    assert "bedroom" in coordinator._clearing
    assert "showing" not in coordinator._runtime["bedroom"]["notified"]
    # A clear asked before the message started out is dropped by it.
    coordinator._send_began = datetime(2999, 1, 1, tzinfo=UTC)
    coordinator._remember("bedroom", None, "showing", "enough")
    assert "bedroom" not in coordinator._clearing
    assert coordinator._runtime["bedroom"]["notified"]["showing"] == "enough"


def test_turning_the_advice_off_takes_its_messages_off_the_phones(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 1500.0)
    _update(coordinator)
    assert [call[2]["title"] for call in coordinator.hass.calls] == ["Bedroom: time to air"]

    def cleared():
        return sorted(
            call[2]["data"]["tag"]
            for call in coordinator.hass.calls
            if call[2].get("message") == "clear_notification"
        )

    coordinator.hass.calls.clear()
    coordinator.hass.failing = {"mobile_app_phone"}
    coordinator.store.settings = {**coordinator.store.settings, "enabled": False}
    assert _update(coordinator) == {}
    assert cleared() == []
    assert coordinator._clearing["bedroom"]["tries"] == 1
    # Still off, and the phone is back: taken off then, once.
    coordinator.hass.failing = set()
    _update(coordinator)
    assert "shs-air-bedroom" in cleared()
    assert coordinator._clearing == {}
    _update(coordinator)
    assert cleared().count("shs-air-bedroom") == 1


def test_switching_notifications_off_takes_their_messages_off_the_phones(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 1500.0)
    _update(coordinator)
    assert [call[2]["title"] for call in coordinator.hass.calls] == ["Bedroom: time to air"]

    def cleared():
        return sorted(
            call[2]["data"]["tag"]
            for call in coordinator.hass.calls
            if call[2].get("message") == "clear_notification"
        )

    coordinator.hass.calls.clear()
    coordinator.hass.failing = {"mobile_app_phone"}
    coordinator.store.settings = {**coordinator.store.settings, "notify": {**_NOTIFY, "enabled": False}}
    _update(coordinator)
    assert cleared() == []
    assert coordinator._clearing["bedroom"]["tries"] == 1
    # The phone is back: the message is taken off, once, and nothing new goes out.
    coordinator.hass.failing = set()
    _update(coordinator)
    _update(coordinator)
    assert cleared() == ["shs-air-bedroom"]
    assert [call for call in coordinator.hass.calls if call[2].get("title")] == []
    # Nothing shows any more: an airing that starts asks nothing of the phones.
    coordinator._clear_notification("bedroom", coordinator.store.get_air_settings())
    assert coordinator._clearing == {}
    # A message taken off is not resent to a phone that missed it either.
    coordinator._runtime["bedroom"]["notified"]["partly"] = {"kind": "recommend", "missed": ["mobile_app_phone"]}
    coordinator._clear_notification("bedroom", coordinator.store.get_air_settings())
    assert "partly" not in coordinator._runtime["bedroom"]["notified"]


def test_an_older_copy_of_a_message_acts_for_the_rooms_it_named(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bathroom", 0, doors=[_DOOR_RIGHT]), _room("bedroom", 4100, windows=[_WINDOW])],
        settings={"notify": _NOTIFY},
        snapshots={
            "bathroom": _snapshot(co2=600.0, occupied=True),
            "bedroom": _snapshot(co2=1500.0, occupied=True),
        },
        services=["mobile_app_phone", "mobile_app_tablet"],
    )
    _update(coordinator)

    def buttons(service):
        sent = [
            data for _domain, name, data in coordinator.hass.calls
            if name == service and "actions" in data.get("data", {})
        ]
        return [button["action"] for button in sent[-1]["data"]["actions"]]

    old_done, old_pause = buttons("mobile_app_tablet")
    # The bathroom behind the window starts to ask: the new message names it.
    # The phone takes it; the tablet is off and still shows the first one.
    coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data["bathroom"] = _snapshot(co2=1500.0, occupied=True)
    coordinator.hass.failing = {"mobile_app_tablet"}
    _update(coordinator)
    new_done, new_pause = buttons("mobile_app_phone")
    assert new_pause != old_pause and new_done != old_done
    # Home Assistant restarts: what the buttons act for was saved.
    coordinator._runtime = json.loads(json.dumps(coordinator.store.saved[-1][0]))
    tasks: list = []
    coordinator.hass.async_create_task = tasks.append
    # Pause on the old copy pauses the bedroom it asked for, not the bathroom.
    coordinator._notification_action(SimpleNamespace(data={"action": old_pause}))
    asyncio.run(tasks.pop())
    assert coordinator._runtime["bedroom"]["snoozed_until"] is not None
    assert coordinator._runtime["bathroom"]["snoozed_until"] is None
    # Pause on the new message pauses both rooms it named.
    coordinator._notification_action(SimpleNamespace(data={"action": new_pause}))
    asyncio.run(tasks.pop())
    assert coordinator._runtime["bathroom"]["snoozed_until"] is not None
    for task in tasks:
        if inspect.iscoroutine(task):
            task.close()
    # A request never sent, or no longer remembered, acts for the room alone;
    # a button from before buttons named their request for the last request.
    assert coordinator._spoken_for("bedroom", air_runtime._request_key(["attic"])) == ["bedroom"]
    assert coordinator._spoken_for("bedroom") == ["bedroom", "bathroom"]
    # The newest eight requests are kept: a ninth drops the oldest.
    oldest = air_runtime._request_key(["bedroom", "room0"])
    for number in range(air_runtime.REQUESTS_KEPT + 1):
        coordinator._remember_request("bedroom", {}, ["bedroom", f"room{number}"])
    requests = coordinator._runtime["bedroom"]["notified"]["requests"]
    assert len(requests) == air_runtime.REQUESTS_KEPT
    assert coordinator._spoken_for("bedroom", oldest) == ["bedroom"]
    assert coordinator._spoken_for("bedroom", air_runtime._request_key(["bedroom", "room1"])) == ["bedroom", "room1"]
    assert air_runtime._split_action("bedroom~1a2b3c4d") == ("bedroom", "1a2b3c4d")
    assert air_runtime._split_action("bedroom") == ("bedroom", None)


def test_a_request_pause_pressed_on_the_window_room_keeps_its_longer_own_pause(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 600.0, 1500.0)
    _update(coordinator)
    asyncio.run(coordinator.async_snooze(["bedroom"], 8.0))
    own = coordinator._runtime["bedroom"]["snoozed_until"]
    coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data["bathroom"] = _snapshot(co2=1500.0, occupied=True)
    _update(coordinator)
    assert coordinator.asked_with("bedroom") == ["bedroom", "bathroom"]
    # Pause 1 hour on the bedroom's own card, the window the bathroom needs:
    # the same rule as on the bathroom's card, the bedroom keeps its 8 hours.
    asyncio.run(coordinator.async_snooze(coordinator.asked_with("bedroom"), 1.0, pressed="bedroom"))
    assert coordinator._runtime["bedroom"]["snoozed_until"] == own
    assert coordinator._runtime["bathroom"]["snoozed_until"] < own
    assert coordinator._runtime["bedroom"]["paused_with"] == []
    assert coordinator._runtime["bathroom"]["paused_with"] == []


@pytest.mark.parametrize("alone, resumed", [("bathroom", "bedroom"), ("bedroom", "bathroom")])
def test_a_room_paused_again_on_its_own_leaves_its_pause_group(monkeypatch, alone, resumed):
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 1500.0)
    _update(coordinator)
    asyncio.run(coordinator.async_snooze(["bedroom", "bathroom"], 1.0))
    assert coordinator._runtime[resumed]["paused_with"] == [alone]
    # A service call later pauses one of them on its own for 8 hours.
    asyncio.run(coordinator.async_snooze([alone], 8.0))
    own = coordinator._runtime[alone]["snoozed_until"]
    _update(coordinator)
    # Resume on the other room no longer ends that pause.
    assert coordinator.asked_with(resumed) == [resumed]
    asyncio.run(coordinator.async_snooze(coordinator.asked_with(resumed), 0.0, pressed=resumed))
    assert coordinator._runtime[alone]["snoozed_until"] == own
    assert coordinator._runtime[resumed]["snoozed_until"] is None


def test_a_room_aired_and_paused_again_is_no_longer_resumed_with_its_old_group(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 1500.0)
    _update(coordinator)
    asyncio.run(coordinator.async_snooze(["bedroom", "bathroom"], 1.0))
    # The bathroom is aired, which ends its pause, then paused on its own.
    asyncio.run(coordinator.async_mark_aired(["bathroom"]))
    asyncio.run(coordinator.async_snooze(["bathroom"], 8.0))
    own = coordinator._runtime["bathroom"]["snoozed_until"]
    _update(coordinator)
    # The bedroom still lists the bathroom, the bathroom no longer the bedroom.
    assert coordinator._runtime["bedroom"]["paused_with"] == ["bathroom"]
    assert coordinator.asked_with("bedroom") == ["bedroom"]
    asyncio.run(coordinator.async_snooze(coordinator.asked_with("bedroom"), 0.0, pressed="bedroom"))
    assert coordinator._runtime["bathroom"]["snoozed_until"] == own


def test_a_message_of_a_room_whose_advice_was_turned_off_acts_for_no_room(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 1500.0)
    _update(coordinator)
    assert coordinator._spoken_for("bedroom") == ["bedroom", "bathroom"]
    coordinator.hass.calls.clear()
    # The bedroom's advice is turned off: its message is taken off the phone.
    coordinator.store.settings = {**coordinator.store.settings, "rooms": {"bedroom": {"enabled": False}}}
    _update(coordinator)
    cleared = [call[2]["data"]["tag"] for call in coordinator.hass.calls if call[2].get("message") == "clear_notification"]
    assert cleared == ["shs-air-bedroom"]
    # Its buttons, pressed on an old copy, do nothing, also not for the bathroom.
    tasks: list = []
    coordinator.hass.async_create_task = tasks.append
    coordinator._notification_action(SimpleNamespace(data={"action": f"{ACTION_SNOOZE}bedroom"}))
    coordinator._notification_action(SimpleNamespace(data={"action": f"{ACTION_DONE}bedroom"}))
    assert tasks == []
    assert coordinator._runtime["bathroom"]["snoozed_until"] is None


def test_a_window_room_that_asks_itself_and_was_paused_alone_is_still_needed(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 600.0, 1500.0)
    _update(coordinator)
    asyncio.run(coordinator.async_snooze(["bedroom"], 2.0))
    # The bathroom asks later, and is not paused.
    coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data["bathroom"] = _snapshot(co2=1500.0, occupied=True)
    data = _update(coordinator)
    assert data["bedroom"]["state"] in ("air", "air_briefly")
    assert data["bedroom"]["recommended"] is False
    assert data["bedroom"]["shared"]["asked"] == ["bathroom"]
    # Its own pause does not hide the window the bathroom needs.
    assert window_needed(data["bedroom"]) is True
    assert coordinator.asked_with("bedroom") == ["bedroom", "bathroom"]
    # Not paused, it asks itself: no window needed, it opens it anyway.
    asyncio.run(coordinator.async_snooze(["bedroom"], 0.0))
    data = _update(coordinator)
    assert window_needed(data["bedroom"]) is False


def test_a_room_paused_on_its_own_resumes_on_its_own(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 1500.0)
    _update(coordinator)
    asyncio.run(coordinator.async_snooze(["bathroom"], 2.0))
    assert coordinator.asked_with("bathroom") == ["bathroom"]
    assert coordinator.data["bathroom"]["action_rooms"] == []


def test_a_room_behind_the_window_with_the_shorter_limit_keeps_the_one_request_short(monkeypatch):
    # The bathroom would cool too far after 4 minutes: the window closes then
    # for every room, so the message says 4 and why.
    [message] = _one_request(monkeypatch, {}, {"minutes": 12, "limit_minutes": 4, "limit_reason": "temperature"})
    assert "for only 4 minutes: longer would cool Bathroom too far." in message


def test_a_window_room_whose_time_is_kept_short_keeps_it_in_the_one_request(monkeypatch):
    # Kept short to keep the warmth in: the window closes then for its sake.
    [message] = _one_request(
        monkeypatch,
        {"heating": True, "limited_by": "temperature", "state": "air_briefly", "limit_minutes": 5, "limit_reason": "temperature"},
        {"minutes": 12},
    )
    assert "for only 5 minutes: longer would cool the room too far." in message
    # Not kept short, no heating: as long as the room that needs it longest.
    [message] = _one_request(monkeypatch, {}, {"minutes": 12})
    assert "about 12 minutes" in message


def test_a_brief_airing_raised_for_the_room_behind_is_no_brief_airing_any_more(monkeypatch):
    # The bedroom is dry and would air briefly; the bathroom needs longer.
    [message] = _one_request(monkeypatch, {"state": "air_briefly", "limited_by": "dry_air"}, {"minutes": 12})
    assert "already dry" not in message
    assert "about 12 minutes" in message
    # On its own the brief airing keeps its reason.
    [message] = _one_request(monkeypatch, {"state": "air_briefly", "limited_by": "dry_air"}, {"minutes": 3})
    assert "already dry" in message


def test_a_stuffy_room_that_is_warm_as_well_is_told_both_ends_of_its_airing(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", 0, windows=[_WINDOW])],
        settings={"notify": _NOTIFY, "heating": {"mode": "off"}},
        snapshots={"bedroom": _snapshot(temperature=28.0, co2=1700.0, occupied=True)},
        services=["mobile_app_phone"],
    )
    data = _update(coordinator)
    # The CO2 is what the room asks for, and it cools down as well: no time.
    room = data["bedroom"]
    assert (room["reason"], room["minutes"], room["cool_to"]) == ("co2", None, 24.0)
    # How warm it is goes next to the CO2, with the outdoor air: that is
    # what the airing ends on.
    assert coordinator.hass.calls[0][2]["message"] == (
        "CO2 is 1700 ppm. It is 28.0 °C inside and 6.0 °C outside. "
        "Open a window for as long as it stays cooler outside, until the room is down to 24 °C."
    )


def test_cooling_a_room_behind_the_window_lasts_while_it_is_cooler_outside(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bathroom", 0, doors=[_DOOR_RIGHT]), _room("bedroom", 4100, windows=[_WINDOW])],
        settings={"notify": _NOTIFY, "heating": {"mode": "off"}},
        snapshots={
            "bathroom": _snapshot(temperature=28.0, co2=700.0, occupied=True),
            "bedroom": _snapshot(co2=1500.0, occupied=True),
        },
        services=["mobile_app_phone"],
    )
    data = _update(coordinator)
    assert data["bathroom"]["recommended"] is True and data["bathroom"]["minutes"] is None
    assert data["bedroom"]["minutes"] is not None
    message = coordinator.hass.calls[0][2]["message"]
    # Not the bedroom's few minutes: the bathroom cools for as long as it can.
    assert "for as long as it stays cooler outside" in message
    assert "minutes" not in message
    # Until when, with the room that cools down by name: the message comes
    # from the bedroom, which asks for its CO2. It is not the bedroom that
    # is warm, so its own temperature is not in it.
    assert "for as long as it stays cooler outside, until it is down to 24 °C in Bathroom. " in message
    assert message.startswith("CO2 is 1500 ppm. Open a window ")
    assert "inside" not in message
    assert message.endswith("Keep the door to Bathroom open too, so it cools down as well.")
    # The cards say the same: no time, for as long as it is cooler outside.
    for room_id in ("bedroom", "bathroom"):
        assert data[room_id]["shared"]["minutes"] is None
        assert data[room_id]["shared"]["cooling"] is True
        assert data[room_id]["shared_minutes"] is None
    # The card of the bedroom asks to keep the door open so the bathroom cools.
    assert data["bedroom"]["shared"]["rooms_cool"] is True
    assert data["bathroom"]["shared"]["rooms_cool"] is False
    # Until when its door stays open, as the message says: what the bathroom
    # goes down to. The bathroom has no room behind it to say that of.
    assert data["bedroom"]["shared"]["cool_to"] == 24.0
    assert data["bathroom"]["shared"]["cool_to"] is None
    # An airing that starts follows that request: no time, and no brief
    # airing of the bedroom cuts it off.
    assert set(coordinator._plans) == {"bedroom", "bathroom"}
    assert all(plan["minutes"] is None and plan["cooling"] for plan in coordinator._plans.values())


def test_a_window_room_knows_what_the_rooms_behind_it_cool_down_to(monkeypatch):
    """While every room behind the window cools down: one aired for its air has a time."""
    door_left = {"id": "e", "wallIndex": 3, "position": 0.5, "width": 900}
    rooms = [
        _room("bathroom", 0, doors=[_DOOR_RIGHT]),
        _room("bedroom", 4100, windows=[_WINDOW]),
        _room("closet", 8200, doors=[door_left]),
    ]

    def shared(closet):
        coordinator = _coordinator(
            monkeypatch,
            rooms,
            settings={"notify": _NOTIFY, "heating": {"mode": "off"}},
            snapshots={
                "bathroom": _snapshot(temperature=28.0, co2=700.0, occupied=True),
                # Fine itself: its window is needed for the rooms behind it.
                "bedroom": _snapshot(co2=700.0),
                "closet": closet,
            },
            services=["mobile_app_phone"],
        )
        data = _update(coordinator)
        assert data["bedroom"]["recommended"] is False
        return data["bedroom"]["shared"]

    both = shared(_snapshot(temperature=27.0, co2=700.0, occupied=True))
    assert (both["rooms"], both["rooms_cool"], both["cool_to"]) == (["Bathroom", "Closet"], True, 24.0)
    # The closet asks for its CO2: the doors stay open for a time, and no
    # temperature says until when.
    mixed = shared(_snapshot(co2=1500.0, occupied=True))
    assert (mixed["rooms"], mixed["rooms_cool"], mixed["cool_to"]) == (["Bathroom", "Closet"], False, None)


def test_a_room_without_a_time_while_the_heating_is_on_is_not_said_to_cool_down():
    """An airing to cool down is one outside the heating season: no time alone does not make it one."""
    now = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)

    def shared(heating):
        data = {
            "bedroom": {
                "room_name": "Bedroom",
                "has_window": True,
                "recommended": False,
                "minutes": 5,
                "heating": heating,
            },
            "bathroom": {
                "room_name": "Bathroom",
                "has_window": False,
                "via": ["bedroom"],
                "recommended": True,
                "minutes": None,
                "heating": heating,
                "cool_to": None if heating else 24.0,
            },
        }
        air_runtime._window_requests(data, now)
        return data["bedroom"]["shared"]

    summer = shared(False)
    assert (summer["rooms"], summer["rooms_cool"], summer["cool_to"]) == (["Bathroom"], True, 24.0)
    heated = shared(True)
    assert (heated["rooms"], heated["rooms_cool"], heated["cool_to"]) == (["Bathroom"], False, None)


def test_a_shared_window_closes_once_it_is_no_longer_cooler_outside(monkeypatch):
    """The bathroom cools through the bedroom window; the bedroom airs for its CO2."""
    clock = [datetime(2026, 7, 10, 20, 0, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    coordinator = _coordinator(
        monkeypatch,
        [_room("bathroom", 0, doors=[_DOOR_RIGHT]), _room("bedroom", 4100, windows=[_WINDOW])],
        settings={
            "notify": _NOTIFY,
            "heating": {"mode": "off"},
            "rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}},
        },
        snapshots={
            "bathroom": _snapshot(temperature=28.03, co2=700.0, occupied=True),
            "bedroom": _snapshot(co2=1500.0, occupied=True),
        },
        states=[State("binary_sensor.window", "off")],
        services=["mobile_app_phone"],
    )
    coordinator.hass.states.set(_weather(temperature=20.0, humidity=60))
    _update(coordinator)
    clock[0] += timedelta(minutes=1)
    coordinator.hass.states.set(State("binary_sensor.window", "on"))
    data = _update(coordinator)
    assert data["bathroom"]["airing"]["cooling"] is True
    assert data["bedroom"]["airing"]["cooling"] is False
    coordinator.hass.calls.clear()
    # A little cooler outside than in the bathroom: its airing goes on.
    clock[0] += timedelta(minutes=2)
    coordinator.hass.states.set(_weather(temperature=27.8, humidity=60))
    data = _update(coordinator)
    assert data["bathroom"]["state"] == "airing"
    assert coordinator.hass.calls == []
    # About as warm outside as in the bathroom, a few tenths more by the
    # readings: the window cools it no more. No heat to speak of comes in,
    # so the bedroom keeps the fresh air it still needs, and the bathroom
    # says who the window stays open for.
    clock[0] += timedelta(minutes=1)
    coordinator.hass.states.set(_weather(temperature=28.3, humidity=60))
    data = _update(coordinator)
    assert (data["bathroom"]["state"], data["bathroom"]["close_reason"]) == ("airing", None)
    assert data["bathroom"]["airing"]["not_cooler"] is True
    assert data["bathroom"]["airing"]["waiting_for"] == ["Bedroom"]
    assert (data["bedroom"]["state"], data["bedroom"].get("close_from")) == ("airing", None)
    assert coordinator.hass.calls == []
    # Clearly warmer outside than in the bathroom: now the heat comes in, and
    # that closes the window for the bedroom too. Its message names the room
    # the heat is about.
    clock[0] += timedelta(minutes=1)
    coordinator.hass.states.set(_weather(temperature=28.6, humidity=60))
    data = _update(coordinator)
    for room_id in ("bathroom", "bedroom"):
        assert (data[room_id]["state"], data[room_id]["close_reason"]) == ("close_window", "heat")
    assert data["bedroom"]["close_from"]["room_name"] == "Bathroom"
    assert "close_from" not in data["bathroom"]
    said = [(call[2]["title"], call[2]["message"]) for call in coordinator.hass.calls if call[2].get("title")]
    assert said == [
        (
            "Bedroom: close the window",
            "It is warmer outside than in Bathroom now. Close the window to keep the heat out.",
        )
    ]
    # A reading that wavers just under the bathroom's temperature changes
    # nothing and sends nothing.
    clock[0] += timedelta(minutes=1)
    coordinator.hass.states.set(_weather(temperature=27.7, humidity=60))
    data = _update(coordinator)
    assert data["bathroom"]["state"] == "close_window"
    assert data["bedroom"]["state"] == "close_window"
    assert len([call for call in coordinator.hass.calls if call[2].get("title")]) == 1
    # Clearly cooler again: both air on, and the message comes off the phones.
    clock[0] += timedelta(minutes=1)
    coordinator.hass.states.set(_weather(temperature=26.0, humidity=60))
    data = _update(coordinator)
    assert data["bathroom"]["state"] == "airing"
    assert data["bedroom"]["state"] == "airing"
    assert "showing" not in coordinator._runtime["bedroom"]["notified"]
    # It goes out with the next update, as every message taken back.
    clock[0] += timedelta(minutes=1)
    _update(coordinator)
    cleared = [call[2] for call in coordinator.hass.calls if call[2].get("message") == "clear_notification"]
    assert cleared == [{"message": "clear_notification", "data": {"tag": "shs-air-bedroom"}}]
    # Warmer once more: said again.
    clock[0] += timedelta(minutes=1)
    coordinator.hass.states.set(_weather(temperature=28.6, humidity=60))
    data = _update(coordinator)
    assert data["bedroom"]["state"] == "close_window"
    assert len([call for call in coordinator.hass.calls if call[2].get("title")]) == 2


def _cooling_bedroom_with_a_bathroom_behind_it(monkeypatch, clock, bedroom, bathroom, outdoor):
    """The bedroom cools through its window; the bathroom behind it airs for its CO2."""
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    coordinator = _coordinator(
        monkeypatch,
        [_room("bathroom", 0, doors=[_DOOR_RIGHT]), _room("bedroom", 4100, windows=[_WINDOW])],
        settings={
            "notify": _NOTIFY,
            "heating": {"mode": "off"},
            "rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}},
        },
        snapshots={
            "bathroom": _snapshot(temperature=bathroom, co2=1500.0, occupied=True),
            "bedroom": _snapshot(temperature=bedroom, co2=700.0),
        },
        states=[State("binary_sensor.window", "off")],
        services=["mobile_app_phone"],
    )
    coordinator.hass.states.set(_weather(temperature=outdoor, humidity=60))
    _update(coordinator)
    clock[0] += timedelta(minutes=1)
    coordinator.hass.states.set(State("binary_sensor.window", "on"))
    data = _update(coordinator)
    assert data["bedroom"]["airing"]["cooling"] is True
    # Warmer outside than in the bathroom: it airs briefly, for its CO2.
    assert data["bathroom"]["airing"]["cooling"] is False
    planned = data["bathroom"]["airing"]["planned_minutes"]
    coordinator.hass.calls.clear()
    coordinator.hass.events.clear()

    def wait(minutes):
        """Let that many minutes pass, followed as usual."""
        for _ in range(math.ceil(minutes / 5)):
            clock[0] += timedelta(minutes=5)
            data = _update(coordinator)
        return data

    return coordinator, planned, wait


def test_the_heat_of_a_room_behind_the_window_closes_it_once_the_room_at_it_cools_no_more(monkeypatch):
    clock = [datetime(2026, 7, 10, 20, 0, tzinfo=UTC)]
    coordinator, planned, wait = _cooling_bedroom_with_a_bathroom_behind_it(
        monkeypatch, clock, bedroom=29.0, bathroom=25.0, outdoor=26.5
    )
    # About as warm outside as in the bedroom: its window cools it no more.
    # The bathroom is cooler than it is outside, but within the minutes it
    # was given for its fresh air: the window stays open for it.
    coordinator.hass.states.set(_weather(temperature=29.2, humidity=60))
    for data in (wait(5), wait(planned - 10)):
        assert (data["bathroom"]["state"], data["bathroom"]["close_reason"]) == ("airing", None)
        assert (data["bedroom"]["state"], data["bedroom"]["close_reason"]) == ("airing", None)
        assert data["bedroom"]["airing"]["not_cooler"] is True
        assert data["bedroom"]["airing"]["warmer_outside"] is False
        assert data["bedroom"]["airing"]["still_cools"] == []
        assert data["bedroom"]["airing"]["waiting_for"] == ["Bathroom"]
    assert coordinator.hass.calls == []
    # Past those minutes the heat closes the bathroom's airing. The bedroom
    # no longer loses warmth through the window, so that counts for both, and
    # the bedroom, which speaks for its window, names the room it is about.
    data = wait(10)
    for room_id in ("bathroom", "bedroom"):
        assert (data[room_id]["state"], data[room_id]["close_reason"]) == ("close_window", "heat")
    assert data["bedroom"]["close_from"]["room_name"] == "Bathroom"
    said = [(call[2]["title"], call[2]["message"]) for call in coordinator.hass.calls if call[2].get("title")]
    assert said == [
        (
            "Bedroom: close the window",
            "It is warmer outside than in Bathroom now. Close the window to keep the heat out.",
        )
    ]


def test_the_heat_of_a_room_behind_the_window_does_not_close_it_for_a_room_that_still_cools(monkeypatch):
    clock = [datetime(2026, 7, 10, 20, 0, tzinfo=UTC)]
    coordinator, planned, wait = _cooling_bedroom_with_a_bathroom_behind_it(
        monkeypatch, clock, bedroom=30.0, bathroom=26.0, outdoor=27.0
    )

    def closes():
        return [
            payload for _kind, payload in coordinator.hass.events if payload["type"] == "close_window"
        ]

    # Within its minutes the bathroom airs on, as a room alone at its window.
    data = wait(planned - 5)
    assert data["bathroom"]["state"] == "airing"
    assert "waiting_for" not in data["bathroom"]["airing"]
    # Past its minutes it is still warmer outside than in the bathroom. Its
    # air comes through the bedroom, which is three degrees warmer than it is
    # outside and cools through that window: closing it would keep no heat
    # out of the bathroom and only stop the bedroom. So the bathroom is done,
    # says why, and the window stays open for the bedroom.
    data = wait(10)
    assert (data["bathroom"]["state"], data["bathroom"]["close_reason"]) == ("airing", None)
    assert data["bathroom"]["airing"]["warmer_outside"] is True
    assert data["bathroom"]["airing"]["not_cooler"] is False
    assert data["bathroom"]["airing"]["waiting_for"] == ["Bedroom"]
    # The card names the room the window still cools.
    assert data["bathroom"]["airing"]["still_cools"] == ["Bedroom"]
    assert (data["bedroom"]["state"], data["bedroom"].get("close_from")) == ("airing", None)
    assert "waiting_for" not in data["bedroom"]["airing"]
    # Nothing on the phones and nothing on the bus: no room is told to close.
    assert coordinator.hass.calls == []
    assert closes() == []
    # The same on the next update.
    data = wait(5)
    assert data["bathroom"]["airing"]["warmer_outside"] is True
    assert data["bedroom"]["state"] == "airing"
    assert coordinator.hass.calls == []
    # The bedroom's temperature stops reporting for longer than a reading is
    # held: nothing says it still loses warmth through the window, so the
    # heat counts for the window again.
    snapshots = coordinator.hass.data[DOMAIN][ROOM_RUNTIME_COORDINATOR].data
    snapshots["bedroom"] = _snapshot(temperature=None, co2=700.0)
    data = wait(15)
    for room_id in ("bathroom", "bedroom"):
        assert (data[room_id]["state"], data[room_id]["close_reason"]) == ("close_window", "heat")
    assert data["bedroom"]["close_from"]["room_name"] == "Bathroom"
    assert [payload["close_reason"] for payload in closes()] == ["heat", "heat"]
    said = [call[2]["message"] for call in coordinator.hass.calls if call[2].get("title")]
    assert said == ["It is warmer outside than in Bathroom now. Close the window to keep the heat out."]


@pytest.mark.parametrize(
    ("bedroom", "bathroom", "held"),
    [
        # The bedroom at the window is warmer than it is outside and airs
        # for itself: the heat is about the bathroom behind it alone.
        ({}, {}, True),
        # As warm outside as in the bedroom, or warmer, or nobody knows.
        ({"temperature": 26.5}, {}, False),
        ({"temperature": 26.0}, {}, False),
        ({"temperature": None}, {}, False),
        ({}, {"outdoor_temperature": None}, False),
        # The bedroom is done, or has no airing of its own to finish.
        ({"state": "aired_enough"}, {}, False),
        ({"airing": {"started": "2026-07-10T20:00:00+00:00", "open_ended": True}}, {}, False),
        ({"airing": {"started": "2026-07-10T20:00:00+00:00", "borrowed": True}}, {}, False),
        # Another limit of the window than the heat counts for every room.
        ({}, {"close_reason": "cooled"}, False),
        ({}, {"close_reason": "long"}, False),
    ],
)
def test_the_heat_behind_the_window_is_about_that_room_only_while_the_room_at_it_cools_for_itself(
    bedroom, bathroom, held
):
    data, runtime = _shared("airing", "close_window", temperature=29.0)
    data["bathroom"].update({"close_reason": "heat", "temperature": 25.0, "outdoor_temperature": 26.5})
    data["bedroom"]["airing"]["remaining_minutes"] = 12
    data["bedroom"].update(bedroom)
    data["bathroom"].update(bathroom)
    reason = data["bathroom"]["close_reason"]
    air_runtime._share_windows(data, runtime)
    if held:
        assert (data["bathroom"]["state"], data["bathroom"]["close_reason"]) == ("airing", None)
        assert data["bathroom"]["airing"]["warmer_outside"] is True
        assert data["bathroom"]["airing"]["waiting_for"] == ["Bedroom"]
        assert data["bathroom"]["airing"]["still_cools"] == ["Bedroom"]
        assert data["bathroom"]["airing"]["remaining_minutes"] == 12
        assert (data["bedroom"]["state"], data["bedroom"].get("close_from")) == ("airing", None)
        return
    for room_id in ("bathroom", "bedroom"):
        assert (data[room_id]["state"], data[room_id]["close_reason"]) == ("close_window", reason)
    assert data["bedroom"]["close_from"]["room_name"] == "Bathroom"
    assert "close_from" not in data["bathroom"]


def test_the_heat_behind_the_window_does_not_wait_for_another_room_behind_it():
    """Two rooms are aired through the bedroom; the one that airs on is not at the window."""
    data, runtime = _shared("aired_enough", "close_window", temperature=29.0)
    data["bathroom"].update({"close_reason": "heat", "temperature": 25.0, "outdoor_temperature": 26.5})
    data["study"].update(
        {"has_window": False, "via": ["bedroom"], "state": "airing", "temperature": 29.0}
    )
    air_runtime._share_windows(data, runtime)
    # The study is warmer than it is outside, but its air comes through the
    # bedroom too: it is the bedroom that would have to keep the heat out.
    for room_id in ("bathroom", "bedroom", "study"):
        assert (data[room_id]["state"], data[room_id]["close_reason"]) == ("close_window", "heat")


def test_the_held_room_behind_the_window_names_the_rooms_the_window_still_cools():
    """Two rooms are aired through the bedroom, which cools through its window."""
    data, runtime = _shared("airing", "close_window", temperature=29.0)
    data["bathroom"].update({"close_reason": "heat", "temperature": 25.0, "outdoor_temperature": 26.5})
    # The study behind the bedroom still airs for its own fresh air.
    data["study"].update(
        {"has_window": False, "via": ["bedroom"], "state": "airing", "temperature": 25.0}
    )
    air_runtime._share_windows(data, runtime)
    held = data["bathroom"]["airing"]
    assert (data["bathroom"]["state"], held["warmer_outside"]) == ("airing", True)
    # The window stays open for both rooms that air on, but only the room at
    # the window is cooled by it: that is why the heat does not close it.
    assert held["waiting_for"] == ["Bedroom", "Study"]
    assert held["still_cools"] == ["Bedroom"]
    # A room held open for another reason names no such room.
    data, runtime = _shared("aired_enough", "airing")
    air_runtime._share_windows(data, runtime)
    assert data["bedroom"]["airing"]["waiting_for"] == ["Bathroom"]
    assert data["bedroom"]["airing"]["still_cools"] == []


def test_a_window_the_heat_behind_it_closed_opens_again_for_a_clearly_warmer_room():
    """The bedroom's temperature wavers around the 26.5 degrees it is outside."""
    session = {}

    def update(temperature, bathroom="close_window"):
        # Every update starts from what each room says by itself.
        data, runtime = _shared("airing", bathroom, temperature=temperature)
        data["bathroom"].update({"temperature": 25.0, "outdoor_temperature": 26.5})
        if bathroom == "close_window":
            data["bathroom"]["close_reason"] = "heat"
        runtime["bedroom"]["session"] = session
        air_runtime._share_windows(data, runtime)
        return (
            (data["bedroom"]["state"], data["bedroom"]["close_reason"]),
            (data["bathroom"]["state"], data["bathroom"]["close_reason"]),
        )

    closed = (("close_window", "heat"), ("close_window", "heat"))
    held = (("airing", None), ("airing", None))
    # A hair warmer than outside keeps the window open for the bedroom.
    assert update(26.6) == held
    assert session == {}
    # As warm as outside: the heat behind it closes the window for both.
    assert update(26.5) == closed
    assert session == {"group_close_reason": "heat"}
    # Back to a hair warmer, and to half a degree warmer: it stays closed.
    assert update(26.6) == closed
    assert update(27.0) == closed
    assert session == {"group_close_reason": "heat"}
    # Clearly warmer than outside: the bedroom cools through it again.
    assert update(27.1) == held
    assert session == {}
    # From there a hair warmer is enough again to keep it open.
    assert update(26.6) == held
    assert update(26.4) == closed
    # The bathroom is no longer told to close: nothing is left to hold.
    assert update(26.4, bathroom="airing") == held
    assert session == {}
    # A window closed for another room's warmth earlier in this airing is
    # another matter: it asks for no half degree here, and stays noted, as
    # it tells how the room warms up afterwards.
    session["group_close_reason"] = "cooled"
    assert update(26.6) == held
    assert session == {"group_close_reason": "cooled"}


def test_a_shared_window_is_checked_when_the_outdoor_temperature_goes(monkeypatch):
    """Both rooms cool through the bedroom window, and the weather stops reporting."""
    clock = [datetime(2026, 7, 10, 20, 0, tzinfo=UTC)]
    monkeypatch.setattr(air_runtime.dt_util, "utcnow", lambda: clock[0])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    coordinator = _coordinator(
        monkeypatch,
        [_room("bathroom", 0, doors=[_DOOR_RIGHT]), _room("bedroom", 4100, windows=[_WINDOW])],
        settings={
            "notify": _NOTIFY,
            "heating": {"mode": "off"},
            "rooms": {"bedroom": {"window_entities": ["binary_sensor.window"]}},
        },
        snapshots={
            "bathroom": _snapshot(temperature=28.0, co2=700.0),
            "bedroom": _snapshot(temperature=27.5, co2=700.0),
        },
        states=[State("binary_sensor.window", "off")],
        services=["mobile_app_phone"],
    )
    coordinator.hass.states.set(_weather(temperature=20.0, humidity=60))
    _update(coordinator)
    clock[0] += timedelta(minutes=1)
    coordinator.hass.states.set(State("binary_sensor.window", "on"))
    data = _update(coordinator)
    assert data["bathroom"]["airing"]["cooling"] is True
    assert data["bedroom"]["airing"]["cooling"] is True
    coordinator.hass.calls.clear()
    # The weather misses a few updates: its last reading stands for ten
    # minutes, as a reading of the room does. Nothing changes, on the cards,
    # on the phones or on the bus.
    def events():
        return [payload["type"] for _kind, payload in coordinator.hass.events]

    coordinator.hass.events.clear()
    clock[0] += timedelta(minutes=3)
    coordinator.hass.states.set(State("weather.home", "unavailable"))
    for _ in range(2):
        data = _update(coordinator)
        assert coordinator.outdoor["temperature"] == 20.0
        for room_id in ("bathroom", "bedroom"):
            assert data[room_id]["state"] == "airing"
            assert data[room_id]["airing"]["outdoor_unknown"] is False
        clock[0] += timedelta(minutes=5)
    assert coordinator.hass.calls == []
    assert events() == []
    # Still nothing after more than ten minutes: nothing tells whether it is
    # still cooler outside. The room with the window speaks for it, once.
    clock[0] += timedelta(minutes=1)
    data = _update(coordinator)
    assert coordinator.outdoor["temperature"] is None
    for room_id in ("bathroom", "bedroom"):
        assert data[room_id]["state"] == "aired_enough"
        assert data[room_id]["airing"]["cool_unknown"] is True
        assert data[room_id]["airing"]["outdoor_unknown"] is True
    assert events() == ["aired_enough", "aired_enough"]
    said = [(call[2]["title"], call[2]["message"]) for call in coordinator.hass.calls if call[2].get("title")]
    assert said == [
        (
            "Bedroom: check the window",
            "The outdoor temperature is unknown. Close the window once the air coming in no longer feels cooler.",
        )
    ]
    # It reports again and it is still cooler outside: the airing goes on
    # and the check is taken off the phones.
    clock[0] += timedelta(minutes=2)
    coordinator.hass.states.set(_weather(temperature=21.0, humidity=60))
    data = _update(coordinator)
    for room_id in ("bathroom", "bedroom"):
        assert data[room_id]["state"] == "airing"
        assert data[room_id]["airing"]["cool_unknown"] is False
    assert "showing" not in coordinator._runtime["bedroom"]["notified"]


def test_a_room_behind_a_window_waits_while_that_room_warms_up(monkeypatch):
    coordinator = _behind_the_bedroom(monkeypatch, 1500.0, 600.0)
    now = datetime.now(UTC)
    # The bedroom was aired and cooled by 1.5 degrees: it warms up first.
    coordinator._runtime["bedroom"] = {
        "warm_up": {
            "until": (now + timedelta(minutes=14)).isoformat(),
            "forget": (now + timedelta(hours=2)).isoformat(),
            "temperature": 22.5,
        }
    }
    data = _update(coordinator)
    # The bathroom would open the bedroom window again: it waits as well.
    assert data["bathroom"]["state"] == "warming_up"
    assert data["bathroom"]["recommended"] is False
    assert 13 <= data["bathroom"]["warm_up_minutes"] <= 14
    # It says who it waits for, so the advice can name that room.
    assert data["bathroom"]["warm_up_via"] is True
    assert data["bathroom"]["warm_up_rooms"] == ["Bedroom"]
    assert coordinator.hass.calls == []
    # The rooms are still listed in the order of the floor plan.
    assert list(data) == ["bathroom", "bedroom"]



def test_a_room_behind_says_aired_enough_itself_when_its_window_room_cannot(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    now = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    started = (now - timedelta(minutes=6)).isoformat()
    data = {
        # No readings in the bedroom: its airing cannot say when it is done.
        "bedroom": {
            **_windowed("bedroom", "Bedroom", None, None, asks=False),
            "state": "airing", "airing": {"started": started, "open_ended": True},
        },
        "bathroom": {
            **_windowless("bathroom", "Bathroom", 700.0, None),
            "recommended": False, "state": "aired_enough", "airing": {"started": started},
        },
    }
    coordinator._runtime = {room_id: {} for room_id in data}
    settings = normalise_air_settings({"notify": _NOTIFY})
    asyncio.run(coordinator._send_notifications(data, {"bathroom": ["bedroom"]}, settings, now))
    messages = {call[2]["title"]: call[2]["message"] for call in coordinator.hass.calls}
    # The bedroom has nothing to say yet, so the bathroom says it, naming the window.
    assert messages == {"Bathroom: aired enough": "The air is refreshed. You can close the window in Bedroom."}
    # When the bedroom says the same, it speaks for the window, once.
    coordinator.hass.calls.clear()
    coordinator._runtime = {room_id: {} for room_id in data}
    data["bedroom"].update({"state": "aired_enough", "airing": {"started": started}})
    asyncio.run(coordinator._send_notifications(data, {"bathroom": ["bedroom"]}, settings, now))
    assert [call[2]["title"] for call in coordinator.hass.calls] == ["Bedroom: aired enough"]


def test_a_room_that_joins_a_request_is_named_again_within_the_cooldown(monkeypatch):
    data = {
        "bedroom": _windowed("bedroom", "Bedroom", 1500.0, 6, asks=True),
        "bathroom": {**_windowless("bathroom", "Bathroom", 700.0, None), "recommended": False, "state": "ok"},
    }
    coordinator, messages, now = _requests(monkeypatch, data)
    assert "Bathroom" not in messages["Bedroom: time to air"]
    settings = normalise_air_settings({"notify": _NOTIFY})
    # Ten minutes later the bathroom behind it asks too: the message says so
    # now, not after the cooldown, and replaces the first one.
    data["bathroom"] = _windowless("bathroom", "Bathroom", 1500.0, 9)
    coordinator.hass.calls.clear()
    asyncio.run(coordinator._send_notifications(data, {}, settings, now + timedelta(minutes=10)))
    [call] = coordinator.hass.calls
    assert call[2]["title"] == "Bedroom: time to air"
    assert call[2]["message"].endswith("Keep the door to Bathroom open too, so it is aired as well.")
    assert call[2]["data"]["tag"] == "shs-air-bedroom"
    # Nothing new after that: the cooldown holds again.
    coordinator.hass.calls.clear()
    asyncio.run(coordinator._send_notifications(data, {}, settings, now + timedelta(minutes=20)))
    assert coordinator.hass.calls == []


def test_a_room_switched_off_can_still_forget_what_it_learned(monkeypatch):
    coordinator = _coordinator(
        monkeypatch,
        [_room("bedroom", windows=[_WINDOW]), _room("office", 9000, windows=[_WINDOW])],
        snapshots={"bedroom": _snapshot(), "office": _snapshot()},
    )
    _update(coordinator)
    coordinator._runtime["office"]["model"]["exchange_samples"] = 5
    # Switched off: what it learned is kept for when it is switched on again,
    # and can still be forgotten.
    coordinator.store.settings = {**coordinator.store.settings, "rooms": {"office": {"enabled": False}}}
    assert asyncio.run(coordinator.async_reset_learning(["office"])) == ["office"]
    assert coordinator._runtime["office"]["model"]["exchange_samples"] == 0
    # A room never followed has nothing to forget.
    assert asyncio.run(coordinator.async_reset_learning(["gone"])) == []
