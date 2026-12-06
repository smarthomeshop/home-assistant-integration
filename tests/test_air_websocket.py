"""Tests for the air advice commands of the panel and Live Home."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import inspect
from types import SimpleNamespace

import pytest
from homeassistant.core import State

from custom_components.smarthomeshop import air_websocket
from custom_components.smarthomeshop.air_runtime import (
    AIR_ADVICE_COORDINATOR,
    AirAdviceCoordinator,
    AiringGoesOn,
    WindowStillOpen,
)
from custom_components.smarthomeshop.air_settings import normalise_air_settings
from custom_components.smarthomeshop.const import DOMAIN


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

_ROOMS = [
    {
        "id": "bathroom",
        "name": "Bathroom",
        "walls": _square(),
        "windows": [],
        "doors": [_DOOR_RIGHT],
        "haAreaId": "bath",
        "house": {"x": 0, "y": 0, "rotationDeg": 0, "floor": 0, "visible": True},
    },
    {
        "id": "bedroom",
        "name": "Bedroom",
        "walls": _square(),
        "windows": [_WINDOW],
        "doors": [],
        "haAreaId": "bed",
        "house": {"x": 4100, "y": 0, "rotationDeg": 0, "floor": 0, "visible": True},
    },
]


class _States:
    def __init__(self, states=()):
        self._states = {state.entity_id: state for state in states}

    def get(self, entity_id):
        return self._states.get(entity_id)

    def async_all(self, domain=None):
        return [
            state
            for state in self._states.values()
            if domain is None or state.entity_id.startswith(f"{domain}.")
        ]


class _Store:
    def __init__(self, settings=None):
        self.settings = settings or {}

    def get_rooms(self):
        return _ROOMS

    def get_room(self, room_id):
        return next((room for room in _ROOMS if room["id"] == room_id), None)

    def get_air_settings(self):
        return normalise_air_settings(self.settings)

    async def async_update_air_settings(self, change):
        self.settings = normalise_air_settings(change(self.get_air_settings()))
        return self.get_air_settings()


class _Connection:
    def __init__(self, admin=True):
        self.result = None
        self.error = None
        self.user = SimpleNamespace(is_admin=admin)

    def send_result(self, _message_id, result):
        self.result = result

    def send_error(self, _message_id, code, message):
        self.error = (code, message)

    def send_message(self, message):
        # An error that says more than its code and text.
        assert message["type"] == "result" and message["success"] is False
        self.error = (message["error"]["code"], message["error"]["message"])
        self.refused = message["error"]


def _coordinator(rooms=("bathroom", "bedroom")):
    coordinator = object.__new__(AirAdviceCoordinator)
    coordinator.data = {"bedroom": {"state": "air", "minutes": 6}}
    coordinator._runtime = {}
    coordinator.outdoor = {"temperature": 6.0, "heating": True}
    coordinator.last_update_success = True
    coordinator.calls = []

    def answer(name, known):
        async def call(room_ids, *args, **_options):
            coordinator.calls.append((name, room_ids, *args))
            chosen = list(rooms) if room_ids is None else room_ids
            return [room_id for room_id in chosen if room_id in known]

        return call

    coordinator.async_mark_aired = answer("aired", rooms)
    coordinator.has_advice = lambda room_id: room_id in rooms

    async def end_airing(room_id, aired, started=None, room_ids=None):
        coordinator.calls.append(("end", room_id, aired, started, *([] if room_ids is None else [room_ids])))
        return [room_id, *(room_ids or [])] if room_id == "bedroom" else []

    coordinator.async_end_airing = end_airing
    coordinator.async_snooze = answer("snooze", rooms)
    coordinator.async_reset_learning = answer("reset", rooms)

    async def refresh():
        coordinator.calls.append(("refresh",))

    coordinator.async_refresh = refresh
    return coordinator


@pytest.fixture
def hass(monkeypatch):
    states = [
        State("weather.home", "cloudy", {"temperature": 6, "humidity": 80, "friendly_name": "Home"}),
        State("binary_sensor.zolder_window", "off", {"device_class": "window", "friendly_name": "Zolder window"}),
        State("binary_sensor.balcony_door", "off", {"device_class": "door", "friendly_name": "Balcony door"}),
        State("binary_sensor.motion", "off", {"device_class": "motion"}),
        State("binary_sensor.own_window", "off", {"device_class": "window", "friendly_name": "Own"}),
    ]
    services = {"mobile_app_phone": None, "persistent_notification": None}
    registry = {"binary_sensor.own_window": SimpleNamespace(platform=DOMAIN)}
    monkeypatch.setattr(
        air_websocket.er, "async_get", lambda _hass: SimpleNamespace(async_get=registry.get)
    )
    monkeypatch.setattr(
        air_websocket,
        "area_window_entities",
        lambda _hass, area_id: ["binary_sensor.bed_window"] if area_id == "bed" else [],
    )
    sent: list = []
    monkeypatch.setattr(
        air_websocket, "async_dispatcher_send", lambda _hass, signal: sent.append(signal)
    )
    hass = SimpleNamespace(
        states=_States(states),
        services=SimpleNamespace(async_services=lambda: {"notify": services}),
        # No phone set up through the app: no names to show.
        config_entries=SimpleNamespace(async_entries=lambda domain: []),
        data={DOMAIN: {"store": _Store(), AIR_ADVICE_COORDINATOR: _coordinator()}},
        sent=sent,
    )
    return hass


def _call(command, hass, connection, **message):
    outcome = inspect.unwrap(command)(hass, connection, {"id": 1, **message})
    if inspect.isawaitable(outcome):
        asyncio.run(outcome)
    return connection


def test_the_overview_brings_settings_advice_and_the_plan_together(hass):
    overview = _call(air_websocket.ws_get_air, hass, _Connection()).result
    assert "rooms" not in overview["settings"]
    assert overview["settings"]["enabled"] is True
    assert overview["available"] is True
    assert overview["outdoor"] == {"temperature": 6.0, "heating": True}

    bathroom, bedroom = overview["rooms"]
    assert bedroom["room_name"] == "Bedroom"
    assert bedroom["advice"] == {"state": "air", "minutes": 6}
    assert bedroom["plan"] == {
        "area_m2": 16.0,
        "volume_m3": 39.2,
        "windows": 1,
        "windows_drawn": 1,
        "fixed_only": False,
        "opening_area_m2": 1.2,
        "has_window": True,
        "auto_opens": True,
        "via": [],
        "via_names": [],
        "route_source": "plan",
        "route_missing": False,
        "route_windows": 1,
        "route_doors": 0,
        "door_neighbours": ["bathroom"],
        "area_contacts": ["binary_sensor.bed_window"],
    }
    # The bathroom has no window: it is aired through the bedroom.
    assert bathroom["advice"] is None
    assert bathroom["plan"]["has_window"] is False
    assert bathroom["plan"]["fixed_only"] is False
    assert bathroom["plan"]["auto_opens"] is False
    assert bathroom["plan"]["via"] == ["bedroom"]
    assert bathroom["plan"]["via_names"] == ["Bedroom"]
    assert bathroom["plan"]["windows"] == 0
    assert bathroom["plan"]["windows_drawn"] == 0
    assert bathroom["plan"]["door_neighbours"] == ["bedroom"]
    assert bathroom["settings"]["enabled"] is True


def test_the_overview_names_the_phones_a_message_could_not_be_sent_to(hass):
    coordinator = hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]
    at = "2026-01-10T12:00:00+00:00"
    coordinator._runtime = {"_home": {"failed_phones": {"mobile_app_phone": at, "mobile_app_gone": at}}}
    # Not while the messages are off.
    assert _call(air_websocket.ws_get_air, hass, _Connection()).result["failed_phones"] == []
    hass.data[DOMAIN]["store"].settings = {"notify": {"enabled": True, "targets": "all"}}
    # Only phones that still exist, and only for an administrator.
    assert _call(air_websocket.ws_get_air, hass, _Connection()).result["failed_phones"] == ["mobile_app_phone"]
    assert _call(air_websocket.ws_get_air, hass, _Connection(admin=False)).result["failed_phones"] == []


def test_the_overview_lists_what_can_be_chosen(hass):
    options = _call(air_websocket.ws_get_air, hass, _Connection()).result["options"]
    assert options["weather_entities"] == [{"entity_id": "weather.home", "name": "Home"}]
    assert options["detected_weather_entity"] == "weather.home"
    assert options["notify_services"] == ["mobile_app_phone"]
    # Windows and doors by name, without motion sensors and our own entities.
    assert [contact["entity_id"] for contact in options["contacts"]] == [
        "binary_sensor.balcony_door",
        "binary_sensor.zolder_window",
    ]
    assert options["contacts"][0]["device_class"] == "door"


def test_somebody_who_is_not_an_administrator_gets_no_settings_lists(hass):
    overview = _call(air_websocket.ws_get_air, hass, _Connection(admin=False)).result
    # The advice itself, but not the phones, contacts and weather to choose from.
    assert overview["rooms"]
    assert overview["options"]["notify_services"] == []
    assert overview["options"]["phone_names"] == {}
    assert overview["options"]["contacts"] == []
    assert all(room["plan"]["area_contacts"] == [] for room in overview["rooms"])


def test_before_the_advice_runs_the_overview_still_answers(hass):
    del hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]
    overview = _call(air_websocket.ws_get_air, hass, _Connection()).result
    assert overview["available"] is False
    assert overview["outdoor"] == {}
    assert [room["advice"] for room in overview["rooms"]] == [None, None]


def test_saving_the_home_settings_keeps_the_rooms(hass):
    store = hass.data[DOMAIN]["store"]
    store.settings = {"rooms": {"bedroom": {"humidity_target": 55}}}
    connection = _call(
        air_websocket.ws_set_air_settings,
        hass,
        _Connection(),
        settings={"humidity_target": 50, "rooms": {"bedroom": {"enabled": False}}},
    )
    assert connection.error is None
    assert connection.result["settings"]["humidity_target"] == 50
    assert store.settings["rooms"]["bedroom"]["humidity_target"] == 55
    assert store.settings["rooms"]["bedroom"]["enabled"] is True
    assert hass.sent
    assert ("refresh",) in hass.data[DOMAIN][AIR_ADVICE_COORDINATOR].calls


def test_saving_one_room_cleans_its_settings(hass):
    connection = _call(
        air_websocket.ws_set_air_room,
        hass,
        _Connection(),
        room_id="bathroom",
        settings={"window_mode": "none", "via_room_ids": ["bedroom"], "humidity_target": 99},
    )
    saved = hass.data[DOMAIN]["store"].settings["rooms"]["bathroom"]
    assert saved["window_mode"] == "none"
    assert saved["via_room_ids"] == ["bedroom"]
    assert saved["humidity_target"] == 75
    assert connection.result["rooms"][0]["settings"] == saved


def test_a_room_that_does_not_exist_cannot_be_saved(hass):
    connection = _call(
        air_websocket.ws_set_air_room, hass, _Connection(), room_id="gone", settings={}
    )
    assert connection.error == ("not_found", "Room not found")
    assert hass.data[DOMAIN]["store"].settings == {}


@pytest.mark.parametrize(
    ("command", "message"),
    [
        (air_websocket.ws_set_air_settings, {"settings": {"enabled": False}}),
        (air_websocket.ws_set_air_room, {"room_id": "bedroom", "settings": {"enabled": False}}),
        (air_websocket.ws_reset_air_learning, {"room_id": "bedroom"}),
    ],
)
def test_only_administrators_change_settings(hass, command, message):
    connection = _call(command, hass, _Connection(admin=False), **message)
    assert connection.error == ("unauthorized", "Administrator required")
    assert connection.result is None
    assert hass.data[DOMAIN]["store"].settings == {}
    assert hass.data[DOMAIN][AIR_ADVICE_COORDINATOR].calls == []


def test_everyone_at_home_can_mark_a_room_as_aired_or_pause_it(hass):
    coordinator = hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]
    visitor = _Connection(admin=False)
    assert _call(air_websocket.ws_mark_aired, hass, visitor, room_id="bedroom").result
    assert _call(air_websocket.ws_snooze_air, hass, visitor, room_id="bedroom", hours=2.0).result
    assert _call(air_websocket.ws_snooze_air, hass, visitor, hours=0.0).result
    assert coordinator.calls == [
        ("aired", ["bedroom"]),
        ("snooze", ["bedroom"], 2.0),
        ("snooze", None, 0.0),
    ]


def test_mark_aired_and_pause_on_a_card_count_for_the_whole_request(hass):
    coordinator = hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]
    asked = ["bedroom", "bathroom"]
    coordinator.data = {
        "bedroom": {"state": "air", "recommended": True, "shared": {"minutes": 9, "asked": asked}},
        "bathroom": {"state": "air", "recommended": True, "shared": {"minutes": 9, "asked": asked}},
    }
    visitor = _Connection(admin=False)
    assert _call(air_websocket.ws_mark_aired, hass, visitor, room_id="bathroom").result
    assert _call(air_websocket.ws_snooze_air, hass, visitor, room_id="bedroom", hours=1.0).result
    assert coordinator.calls == [
        ("aired", ["bathroom", "bedroom"]),
        ("snooze", ["bedroom", "bathroom"], 1.0),
    ]


def test_the_own_reminders_of_a_window_room_can_be_turned_on_alone(hass):
    coordinator = hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]
    asked = ["bathroom"]
    coordinator.data = {
        "bedroom": {"state": "ok", "has_window": True, "shared": {"rooms": ["Bathroom"], "asked": asked}},
        "bathroom": {"state": "air", "recommended": True, "shared": {"asked": asked}},
    }
    visitor = _Connection(admin=False)
    connection = _call(air_websocket.ws_snooze_air, hass, visitor, room_id="bedroom", hours=0.0, alone=True)
    assert connection.result["changed"] == ["bedroom"]
    assert coordinator.calls == [("snooze", ["bedroom"], 0.0)]


def test_marking_an_unknown_room_is_an_error(hass):
    connection = _call(air_websocket.ws_mark_aired, hass, _Connection(), room_id="gone")
    assert connection.error == ("not_found", "Room not found")


def test_a_pause_that_reaches_no_room_says_so(hass):
    connection = _call(air_websocket.ws_snooze_air, hass, _Connection(), room_id="gone", hours=1.0)
    assert connection.error == ("not_found", "No room with air advice to pause")


def test_a_card_of_a_room_whose_advice_was_turned_off_acts_for_no_other_room(hass):
    coordinator = hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]
    until = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    # The attic was paused with the bedroom, then its advice was turned off.
    coordinator._runtime = {
        "attic": {"snoozed_until": until, "paused_with": ["bedroom"]},
        "bedroom": {"snoozed_until": until, "paused_with": ["attic"]},
    }
    connection = _call(air_websocket.ws_mark_aired, hass, _Connection(), room_id="attic")
    assert connection.error == ("not_found", "Room not found")
    connection = _call(air_websocket.ws_snooze_air, hass, _Connection(), room_id="attic", hours=0.0)
    assert connection.error == ("not_found", "No room with air advice to pause")
    assert coordinator.calls == []


def test_forgetting_a_room_without_air_advice_says_so(hass):
    connection = _call(air_websocket.ws_reset_air_learning, hass, _Connection(), room_id="attic")
    assert connection.error == ("not_found", "Nothing learned for this room yet")


def test_resume_on_a_card_ends_the_pause_of_the_rooms_paused_with_it(hass):
    coordinator = hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]
    until = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    coordinator._runtime = {
        "bedroom": {"snoozed_until": until, "paused_with": ["bathroom"]},
        "bathroom": {"snoozed_until": until, "paused_with": ["bedroom"]},
    }
    assert _call(air_websocket.ws_snooze_air, hass, _Connection(admin=False), room_id="bathroom", hours=0.0).result
    assert coordinator.calls == [("snooze", ["bathroom", "bedroom"], 0.0)]


def test_a_card_acts_only_for_the_rooms_it_named(hass):
    coordinator = hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]
    asked = ["bedroom", "bathroom"]
    # The bathroom joined the request after the bedroom's card was drawn.
    coordinator.data = {
        "bedroom": {"state": "air", "recommended": True, "shared": {"minutes": 9, "asked": asked}},
        "bathroom": {"state": "air", "recommended": True, "shared": {"minutes": 9, "asked": asked}},
    }
    visitor = _Connection(admin=False)
    assert _call(air_websocket.ws_mark_aired, hass, visitor, room_id="bedroom", room_ids=[]).result["changed"] == ["bedroom"]
    assert _call(air_websocket.ws_snooze_air, hass, visitor, room_id="bedroom", hours=1.0, room_ids=[]).result
    # A room the card named that is no longer in the request is left alone too.
    assert _call(air_websocket.ws_mark_aired, hass, visitor, room_id="bathroom", room_ids=["bedroom", "attic"]).result
    assert coordinator.calls == [
        ("aired", ["bedroom"]),
        ("snooze", ["bedroom"], 1.0),
        ("aired", ["bathroom", "bedroom"]),
    ]


def test_resume_on_a_card_leaves_a_room_paused_with_it_on_another_screen(hass):
    coordinator = hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]
    until = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    # The card showed the bathroom paused alone; on another screen the
    # bedroom was paused with it since.
    coordinator._runtime = {
        "bedroom": {"snoozed_until": until, "paused_with": ["bathroom"]},
        "bathroom": {"snoozed_until": until, "paused_with": ["bedroom"]},
    }
    connection = _call(air_websocket.ws_snooze_air, hass, _Connection(admin=False), room_id="bathroom", hours=0.0, room_ids=[])
    assert connection.result["changed"] == ["bathroom"]
    assert coordinator.calls == [("snooze", ["bathroom"], 0.0)]


def test_forgetting_what_rooms_learned(hass):
    coordinator = hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]
    assert _call(air_websocket.ws_reset_air_learning, hass, _Connection(), room_id="bedroom").result
    assert _call(air_websocket.ws_reset_air_learning, hass, _Connection()).result
    assert coordinator.calls == [("reset", ["bedroom"]), ("reset", None)]


@pytest.mark.parametrize(
    ("command", "message", "code"),
    [
        (air_websocket.ws_mark_aired, {"room_id": "bedroom"}, "not_ready"),
        (air_websocket.ws_snooze_air, {"hours": 1.0}, "not_ready"),
        (air_websocket.ws_reset_air_learning, {}, "not_ready"),
    ],
)
def test_commands_answer_with_an_error_while_the_advice_is_not_running(hass, command, message, code):
    del hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]
    connection = _call(command, hass, _Connection(), **message)
    assert connection.error is not None and connection.error[0] == code
    assert connection.result is None


def test_home_and_rooms_are_saved_together(hass):
    store = hass.data[DOMAIN]["store"]
    connection = _call(
        air_websocket.ws_set_air_settings,
        hass,
        _Connection(),
        settings={"humidity_target": 52},
        rooms={"bathroom": {"window_mode": "none", "via_room_ids": ["bedroom"]}},
    )
    assert connection.error is None
    assert store.settings["humidity_target"] == 52
    assert store.settings["rooms"]["bathroom"]["window_mode"] == "none"


def test_two_dialogs_saved_one_after_the_other_both_keep_their_changes(hass):
    store = hass.data[DOMAIN]["store"]
    overview = _call(air_websocket.ws_get_air, hass, _Connection()).result
    base = {
        "settings": overview["settings"],
        "rooms": {room["room_id"]: room["settings"] for room in overview["rooms"]},
    }
    home, bedroom = base["settings"], base["rooms"]["bedroom"]

    def save(settings, room):
        connection = _call(
            air_websocket.ws_set_air_settings, hass, _Connection(),
            settings=settings, rooms={"bedroom": room}, base=base,
        )
        assert connection.error is None

    # Both dialogs were opened before either was saved.
    save(
        {**home, "humidity_target": 65, "notify": {**home["notify"], "quiet_start": "23:00"}},
        {**bedroom, "humidity_target": 55},
    )
    save(
        {**home, "insulation": "good", "notify": {**home["notify"], "enabled": True}},
        {**bedroom, "window_mode": "none"},
    )
    saved = store.settings
    assert saved["humidity_target"] == 65
    assert saved["insulation"] == "good"
    assert saved["notify"]["quiet_start"] == "23:00"
    assert saved["notify"]["enabled"] is True
    assert saved["rooms"]["bedroom"]["humidity_target"] == 55
    assert saved["rooms"]["bedroom"]["window_mode"] == "none"
    # The same setting changed in both: the last save counts.
    save({**home, "humidity_target": 50}, bedroom)
    assert store.settings["humidity_target"] == 50
    assert store.settings["insulation"] == "good"


def test_a_room_ticked_in_a_dialog_that_missed_a_save_is_refused_by_name(hass):
    store = hass.data[DOMAIN]["store"]
    # Two dialogs open with the same settings: Bedroom follows the floor
    # plan, where it has a window, and nothing is ticked for Bathroom.
    overview = _call(air_websocket.ws_get_air, hass, _Connection()).result
    base = {
        "settings": overview["settings"],
        "rooms": {room["room_id"]: room["settings"] for room in overview["rooms"]},
    }
    # The other dialog saves Bedroom without a window that opens.
    connection = _call(
        air_websocket.ws_set_air_settings, hass, _Connection(), settings=base["settings"],
        rooms={"bedroom": {**base["rooms"]["bedroom"], "window_mode": "none"}}, base=base,
    )
    assert connection.error is None
    before = store.settings["rooms"].get("bathroom")
    # This one still shows Bedroom with its window and ticks it for Bathroom:
    # refused, and the answer names both rooms, which the dialog cannot.
    connection = _call(
        air_websocket.ws_set_air_settings, hass, _Connection(), settings=base["settings"],
        rooms={"bathroom": {**base["rooms"]["bathroom"], "via_room_ids": ["bedroom"]}}, base=base,
    )
    assert connection.error is not None and connection.error[0] == "via_closed"
    assert connection.refused["rooms"] == [{"room_id": "bathroom", "via_room_id": "bedroom"}]
    assert connection.result is None
    assert store.settings["rooms"].get("bathroom") == before
    assert store.settings["rooms"]["bedroom"]["window_mode"] == "none"


def test_a_save_with_more_than_can_be_kept_is_refused_whole(hass):
    store = hass.data[DOMAIN]["store"]
    for settings, rooms in (
        ({"humidity_target": 52}, {"bathroom": {"window_mode": "none", "via_room_ids": [f"room{n}" for n in range(7)]}}),
        ({"humidity_target": 52}, {"bathroom": {"contact_mode": "chosen", "window_entities": [f"binary_sensor.window_{n}" for n in range(13)]}}),
        ({"notify": {"enabled": True, "targets": "services", "services": [f"mobile_app_{n}" for n in range(13)]}}, {}),
    ):
        connection = _call(air_websocket.ws_set_air_settings, hass, _Connection(), settings=settings, rooms=rooms)
        assert connection.error is not None and connection.error[0] == "too_many"
        assert connection.result is None
        assert store.settings == {}
    connection = _call(
        air_websocket.ws_set_air_room, hass, _Connection(), room_id="bathroom",
        settings={"via_room_ids": [f"room{n}" for n in range(7)]},
    )
    assert connection.error is not None and connection.error[0] == "too_many"
    assert store.settings == {}
    # As many as are kept: every one of them is saved.
    via = [f"room{n}" for n in range(6)]
    contacts = [f"binary_sensor.window_{n}" for n in range(12)]
    phones = [f"mobile_app_{n}" for n in range(12)]
    connection = _call(
        air_websocket.ws_set_air_settings, hass, _Connection(),
        settings={"notify": {"enabled": True, "targets": "services", "services": phones}},
        rooms={"bathroom": {"window_mode": "none", "via_room_ids": via, "contact_mode": "chosen", "window_entities": contacts}},
    )
    assert connection.error is None
    assert store.settings["notify"]["services"] == phones
    assert store.settings["rooms"]["bathroom"]["via_room_ids"] == via
    assert store.settings["rooms"]["bathroom"]["window_entities"] == contacts


def test_a_room_to_air_through_needs_a_window_that_opens(hass):
    store = hass.data[DOMAIN]["store"]
    # Bathroom has no window and is aired through Bedroom, which has one.
    connection = _call(
        air_websocket.ws_set_air_settings, hass, _Connection(),
        settings={"humidity_target": 52}, rooms={"bathroom": {"via_room_ids": ["bedroom"]}},
    )
    assert connection.error is None
    # Bedroom without a window that opens while Bathroom still ticks it:
    # refused through both commands, and nothing changes.
    connection = _call(
        air_websocket.ws_set_air_settings, hass, _Connection(),
        settings={"humidity_target": 52}, rooms={"bedroom": {"window_mode": "none"}},
    )
    assert connection.error is not None and connection.error[0] == "via_closed"
    # The refusal names the room and the room ticked for it.
    assert connection.refused["rooms"] == [{"room_id": "bathroom", "via_room_id": "bedroom"}]
    connection = _call(
        air_websocket.ws_set_air_room, hass, _Connection(), room_id="bedroom", settings={"window_mode": "none"},
    )
    assert connection.error is not None and connection.error[0] == "via_closed"
    assert connection.refused["rooms"] == [{"room_id": "bathroom", "via_room_id": "bedroom"}]
    assert "bedroom" not in store.settings["rooms"]
    assert store.settings["rooms"]["bathroom"]["via_room_ids"] == ["bedroom"]
    # Unticked in the same save: accepted.
    connection = _call(
        air_websocket.ws_set_air_settings, hass, _Connection(),
        settings={"humidity_target": 52},
        rooms={"bedroom": {"window_mode": "none"}, "bathroom": {"via_room_ids": []}},
    )
    assert connection.error is None
    assert store.settings["rooms"]["bedroom"]["window_mode"] == "none"
    # One that was already there (from the floor plan or an older version)
    # does not hold up a save that does not add one.
    store.settings["rooms"]["bathroom"]["via_room_ids"] = ["bedroom"]
    connection = _call(
        air_websocket.ws_set_air_settings, hass, _Connection(), settings={"humidity_target": 55},
    )
    assert connection.error is None
    assert store.settings["humidity_target"] == 55


def test_a_save_with_an_unknown_room_keeps_everything_as_it_was(hass):
    connection = _call(
        air_websocket.ws_set_air_settings,
        hass,
        _Connection(),
        settings={"humidity_target": 52},
        rooms={"gone": {"enabled": False}},
    )
    assert connection.error == ("not_found", "Room not found")
    assert hass.data[DOMAIN]["store"].settings == {}


def test_the_overview_tells_whether_phones_are_linked_to_people(hass):
    options = _call(air_websocket.ws_get_air, hass, _Connection()).result["options"]
    assert options["phones_linked"] is False
    # No phone with the app yet: no names either.
    assert options["phone_names"] == {}


def test_fixed_windows_are_said_only_while_the_room_follows_the_floor_plan(hass, monkeypatch):
    monkeypatch.setitem(_ROOMS[1], "windows", [{**_WINDOW, "windowType": "fixed"}])
    plan = lambda: next(room for room in _call(air_websocket.ws_get_air, hass, _Connection()).result["rooms"] if room["room_id"] == "bedroom")["plan"]
    assert plan()["fixed_only"] is True
    # The settings are told it is drawn, though it does not open: a plan with
    # only fixed glazing still shows its windows.
    assert (plan()["windows"], plan()["windows_drawn"]) == (0, 1)
    # Set to "No window that opens": a room without a window like any other.
    hass.data[DOMAIN]["store"].settings = {"rooms": {"bedroom": {"window_mode": "none"}}}
    assert plan()["fixed_only"] is False
    assert plan()["windows_drawn"] == 1


def test_everyone_can_end_an_airing_that_was_recognised(hass):
    coordinator = hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]
    visitor = _Connection(admin=False)
    assert _call(air_websocket.ws_end_airing, hass, visitor, room_id="bedroom", aired=False).result
    assert coordinator.calls[-1] == ("end", "bedroom", False, None)
    # The card says which airing it showed, for the coordinator to check.
    started = "2026-01-10T09:00:00+00:00"
    assert _call(air_websocket.ws_end_airing, hass, visitor, room_id="bedroom", aired=True, started=started).result
    assert coordinator.calls[-1] == ("end", "bedroom", True, started)
    # Window is closed also ends the airings its card named: the answer says
    # whose airing ended.
    ended = _call(air_websocket.ws_end_airing, hass, visitor, room_id="bedroom", aired=True, started=started, room_ids=["bathroom"])
    assert coordinator.calls[-1] == ("end", "bedroom", True, started, ["bathroom"])
    assert ended.result["changed"] == ["bedroom", "bathroom"]
    missing = _call(air_websocket.ws_end_airing, hass, _Connection(), room_id="bathroom", aired=True)
    assert missing.error == ("not_found", "No airing in this room")
    del hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]
    idle = _call(air_websocket.ws_end_airing, hass, _Connection(), room_id="bedroom", aired=True)
    assert idle.error[0] == "not_ready"


def test_mark_aired_says_when_the_window_is_still_open(hass):
    coordinator = hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]

    async def still_open(room_ids):
        raise WindowStillOpen("open")

    coordinator.async_mark_aired = still_open
    connection = _call(air_websocket.ws_mark_aired, hass, _Connection(admin=False), room_id="bedroom")
    assert connection.error[0] == "window_open"
    assert connection.result is None


def test_ending_an_airing_says_when_the_window_is_still_open(hass):
    coordinator = hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]

    async def still_open(room_id, aired, started=None, room_ids=None):
        raise WindowStillOpen("open")

    coordinator.async_end_airing = still_open
    connection = _call(air_websocket.ws_end_airing, hass, _Connection(), room_id="bedroom", aired=True)
    assert connection.error[0] == "window_open"
    assert connection.result is None


def test_i_did_not_air_says_when_a_window_contact_reported_the_airing(hass):
    coordinator = hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]

    async def reported(room_id, aired, started=None, room_ids=None):
        raise AiringGoesOn("reported")

    coordinator.async_end_airing = reported
    connection = _call(air_websocket.ws_end_airing, hass, _Connection(admin=False), room_id="bedroom", aired=False)
    assert connection.error[0] == "airing_goes_on"
    assert connection.result is None


def test_a_test_message_is_sent_with_the_settings_on_screen(hass):
    coordinator = hass.data[DOMAIN][AIR_ADVICE_COORDINATOR]
    asked: list = []

    async def test_notification(notify):
        asked.append(notify)
        return {"sent": ["mobile_app_phone"], "failed": [], "reason": None}

    coordinator.async_test_notification = test_notification
    refused = _call(air_websocket.ws_test_notify, hass, _Connection(admin=False))
    assert refused.error[0] == "unauthorized"
    assert asked == []

    connection = _call(
        air_websocket.ws_test_notify,
        hass,
        _Connection(),
        notify={"enabled": True, "targets": "services", "services": ["mobile_app_phone", "bad name"]},
    )
    assert connection.result == {"sent": ["mobile_app_phone"], "failed": [], "reason": None}
    # Checked like a save: only valid service names get through.
    assert asked[0]["targets"] == "services"
    assert asked[0]["services"] == ["mobile_app_phone"]
