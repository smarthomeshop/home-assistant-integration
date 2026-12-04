"""Tests for the air advice inside Home Assistant."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from homeassistant.core import State

from custom_components.smarthomeshop import air_runtime
from custom_components.smarthomeshop.air_runtime import (
    ACTION_DONE,
    ACTION_SNOOZE,
    EVENT_AIR_ADVICE,
    HOME_KEY,
    AirAdviceCoordinator,
    area_window_entities,
    find_weather_entity,
    is_heating,
    mobile_notify_services,
    notify_targets,
    read_outdoor,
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


def _hass(states=(), services=(), language="en", entries=None):
    services = set(services)
    calls: list[tuple] = []
    events: list[tuple] = []
    hass = SimpleNamespace(
        states=_States(states),
        data={DOMAIN: {}},
        config=SimpleNamespace(language=language),
        config_entries=SimpleNamespace(async_get_entry=(entries or {}).get),
        calls=calls,
        events=events,
    )
    hass.services = SimpleNamespace(
        async_services=lambda: {"notify": dict.fromkeys(services)},
        has_service=lambda domain, service: domain == "notify" and service in services,
        async_call=lambda domain, service, data, blocking=False: calls.append(
            (domain, service, data)
        ),
    )
    hass.bus = SimpleNamespace(
        async_fire=lambda event_type, data: events.append((event_type, data))
    )
    hass.async_create_task = lambda task: task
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
            State("sensor.garden_humidity", "140"),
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
    assert outdoor["humidity"] == 100.0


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
    [("heat", 22.0, True), ("off", 2.0, False), ("cool", 2.0, False), ("auto", 8.0, True), ("heat_cool", 20.0, False)],
)
def test_a_thermostat_tells_whether_the_home_is_heated(state, mean, expected):
    hass = _hass([State("climate.living", state)])
    heating = {"mode": "entity", "entity": "climate.living", "below": 15.0}
    assert is_heating(hass, heating, mean, mean) is expected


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
    coordinator._samples = {}
    coordinator._tracked = set()
    coordinator._remove_state_listener = None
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

    coordinator.async_refresh = refresh
    return coordinator


def _update(coordinator):
    coordinator.data = asyncio.run(coordinator._async_update_data())
    return coordinator.data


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
    assert coordinator._outdoor_mean(10.0, start) == 10.0
    hour_later = coordinator._outdoor_mean(0.0, start.replace(hour=13))
    assert 9.0 < hour_later < 10.0
    # Without a new reading the average stays what it was.
    assert coordinator._outdoor_mean(None, start.replace(hour=14)) == pytest.approx(hour_later, abs=0.01)


def test_the_outdoor_average_follows_updates_every_minute(monkeypatch):
    coordinator = _coordinator(monkeypatch, [])
    start = datetime(2026, 1, 10, 0, 0, tzinfo=UTC)
    coordinator._outdoor_mean(14.0, start)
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
    assert payload["message"].startswith("CO2 is at 1500 ppm. Open a window for")
    assert payload["data"]["tag"] == "shs-air-bedroom"
    assert payload["data"]["actions"] == [
        {"action": f"{ACTION_DONE}bedroom", "title": "Done"},
        {"action": f"{ACTION_SNOOZE}bedroom", "title": "Pause 1 hour"},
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
    assert payload["data"]["actions"][0]["title"] == "Klaar"


def test_airing_messages_wait_for_the_quiet_hours_and_come_once(monkeypatch):
    coordinator = _coordinator(monkeypatch, [], services=["mobile_app_phone"])
    monkeypatch.setattr(air_runtime.dt_util, "as_local", lambda value: value)
    settings = normalise_air_settings(
        {"notify": {"enabled": True, "targets": "all", "quiet_start": "22:00", "quiet_end": "07:00"}}
    )
    room = {
        "room_id": "bedroom", "room_name": "Bedroom", "state": "close_window",
        "close_reason": "cooled", "airing": {"started": "2026-01-10T22:40:00+00:00", "cooled": 2.1},
    }
    state: dict = {}
    night = datetime(2026, 1, 10, 23, 30, tzinfo=UTC)
    morning = datetime(2026, 1, 11, 7, 5, tzinfo=UTC)
    # Held back at night, not forgotten: it goes out once the quiet hours end.
    assert coordinator._notify_airing(room, state, settings, night) is False
    assert coordinator.hass.calls == []
    assert coordinator._notify_airing(room, state, settings, morning) is True
    assert coordinator._notify_airing(room, state, settings, morning) is False
    assert len(coordinator.hass.calls) == 1
    assert coordinator.hass.calls[0][2]["title"] == "Bedroom: close the window"
    # The next airing gets its own message.
    room["airing"] = {"started": "2026-01-11T08:00:00+00:00", "cooled": 2.0}
    assert coordinator._notify_airing(room, state, settings, morning) is True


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
    assert asyncio.run(coordinator.async_end_airing("bedroom", True)) is True
    assert coordinator._runtime["bedroom"]["session"] is None
    assert coordinator._runtime["bedroom"]["airings_today"] == 1
    finished = [data for _kind, data in coordinator.hass.events if data["type"] == "airing_finished"]
    assert finished[-1]["room_name"] == "Bedroom"
    assert finished[-1]["source"] == "manual"
    assert "learned" not in finished[-1]

    coordinator._runtime["bedroom"]["session"] = dict(session)
    assert asyncio.run(coordinator.async_end_airing("bedroom", False)) is True
    assert coordinator._runtime["bedroom"]["airings_today"] == 1
    # No airing going on, or no such room: nothing to end.
    assert asyncio.run(coordinator.async_end_airing("bedroom", True)) is False
    assert asyncio.run(coordinator.async_end_airing("gone", True)) is False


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
    assert sorted(public) == sorted([air_runtime.SERVICE_MARK_AIRED, air_runtime.SERVICE_SNOOZE])


def _notify(coordinator, kind, notify, now, **room):
    settings = normalise_air_settings({"notify": notify})
    advice = {"room_id": "bedroom", "room_name": "Bedroom", "state": "air", "reason": "co2", "co2": 1500.0, "minutes": 6, **room}
    return coordinator._notify(kind, advice, settings, now)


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
    finished = [data for _kind, data in coordinator.hass.events if data["type"] == "airing_finished"]
    assert finished == [
        {
            "type": "airing_finished",
            "room_id": "bedroom",
            "room_name": "Bedroom",
            "source": "manual",
        }
    ]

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
