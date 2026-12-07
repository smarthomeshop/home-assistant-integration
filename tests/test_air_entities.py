"""Tests for the air advice entities of a room."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

from custom_components.smarthomeshop import air_entities
from custom_components.smarthomeshop.air_entities import (
    ADVICE_OPTIONS,
    AIR_SENSORS,
    SmartHomeShopAiringBinarySensor,
    SmartHomeShopAirSensor,
    SmartHomeShopMarkAiredButton,
)
from custom_components.smarthomeshop.const import DOMAIN

COMPONENT = Path(__file__).parents[1] / "custom_components" / "smarthomeshop"


def _advice_value(advice):
    sensor = next(sensor for sensor in AIR_SENSORS if sensor.key == "air_advice")
    return sensor.value(advice)


def test_a_brief_airing_that_a_shared_window_makes_longer_is_air_now():
    brief = {"state": "air_briefly", "minutes": 3}
    assert _advice_value(brief) == "air_briefly"
    assert _advice_value({**brief, "shared": {"minutes": 9, "cooling": False}}) == "air"
    assert _advice_value({**brief, "shared": {"minutes": None, "cooling": True}}) == "air"
    # Kept shorter still, or no time to share: still brief.
    assert _advice_value({**brief, "shared": {"minutes": 2, "cooling": False}}) == "air_briefly"
    assert _advice_value({**brief, "shared": {"minutes": None, "cooling": False}}) == "air_briefly"


def test_an_airing_ended_by_the_clock_is_not_called_aired_enough():
    assert _advice_value({"state": "aired_enough", "airing": {"unmeasured": False}}) == "aired_enough"
    assert _advice_value({"state": "aired_enough", "airing": {"unmeasured": True}}) == "airing_time_over"
    assert _advice_value({"state": "unknown"}) is None
    assert "airing_time_over" in ADVICE_OPTIONS
    # Cooling whose temperature went quiet: nothing says it is cool.
    quiet = {"state": "aired_enough", "airing": {"cooling": True, "unmeasured": True, "cool_unknown": True}}
    assert _advice_value(quiet) == "check_window"
    assert "check_window" in ADVICE_OPTIONS


def test_a_room_judged_on_its_co2_alone_says_so():
    fine = {"state": "ok", "co2": 760, "humidity": 66, "temperature": None}
    assert _advice_value(fine) == "co2_fine"
    assert "co2_fine" in ADVICE_OPTIONS
    # A room that reports no humidity at all is judged on its CO2 just the same.
    assert _advice_value({**fine, "humidity": None}) == "co2_fine"
    assert _advice_value({**fine, "humidity": None, "temperature": 20.5}) == "co2_fine"
    # With a temperature next to its humidity, the air as a whole is judged.
    assert _advice_value({**fine, "temperature": 20.5}) == "ok"


def test_a_room_whose_co2_estimate_stands_still_is_judged_on_its_humidity():
    fine = {
        "state": "ok", "co2": 640, "co2_estimated": True, "co2_standing": True,
        "humidity": 48, "temperature": 20.5,
    }
    assert _advice_value(fine) == "humidity_fine"
    assert "humidity_fine" in ADVICE_OPTIONS
    # An estimate that moves judges the air as a whole, and so does a reading.
    assert _advice_value({**fine, "co2_standing": False}) == "ok"
    assert _advice_value({**fine, "co2_estimated": False, "co2_standing": False}) == "ok"
    # A room with no CO2 at all is judged on its humidity too: nothing says
    # more of its air than that.
    bare = {**fine, "co2": None, "co2_estimated": False, "co2_standing": False}
    assert _advice_value(bare) == "humidity_fine"
    # A room that asks says so, whatever stands still in it.
    assert _advice_value({**fine, "state": "air", "co2": 1480}) == "air"
    assert _advice_value({**fine, "state": "airing"}) == "airing"


def test_every_advice_state_has_a_name_and_an_icon():
    icons = json.loads((COMPONENT / "icons.json").read_text())["entity"]["sensor"]["air_advice"]["state"]
    for path in [COMPONENT / "strings.json", *sorted((COMPONENT / "translations").glob("*.json"))]:
        states = json.loads(path.read_text())["entity"]["sensor"]["air_advice"]["state"]
        assert set(states) == set(ADVICE_OPTIONS), path.name
    assert set(icons) == set(ADVICE_OPTIONS)


def test_cooling_says_cool_enough_and_a_hint_is_no_request():
    assert _advice_value({"state": "aired_enough", "airing": {"cooling": True}}) == "cool_enough"
    # The highest need when it started was cooling, but the airing was for
    # fresh air: it ends aired enough.
    assert _advice_value({"state": "aired_enough", "airing_reason": "cooling", "airing": {}}) == "aired_enough"
    hint = {"state": "air", "reason": "cooling", "recommended": False, "outdoor_temperature": None, "minutes": None}
    assert _advice_value(hint) == "air_when_cooler"
    # A cooling request that is paused is a paused request, not the hint.
    paused = {**hint, "outdoor_temperature": 18.0, "snoozed_until": "2099-12-04T20:00:00+00:00"}
    assert _advice_value(paused) == "paused"
    # The hint itself sends no reminders, so a pause does not show there.
    assert _advice_value({**hint, "snoozed_until": "2099-12-04T20:00:00+00:00"}) == "air_when_cooler"
    assert _advice_value({**hint, "recommended": True, "outdoor_temperature": 18.0}) == "air"
    # An airing the clock ended because the outdoor air is unknown.
    assert _advice_value({"state": "aired_enough", "airing": {"timed": True}}) == "airing_time_over"


def test_the_entity_says_time_to_close_and_paused_as_the_card_does():
    # Closing as planned is routine; a room that cooled down is told to close.
    for reason in ("limit", "brief", "humid"):
        assert _advice_value({"state": "close_window", "close_reason": reason}) == "time_to_close"
    for reason in ("heat", "cooled", "long"):
        assert _advice_value({"state": "close_window", "close_reason": reason}) == "close_window"
    # So is the heating season ending an airing that ran past its time
    # before the air is fresh, here or in a room at the same window: the
    # card counted down to it. A window left open after that is not.
    for airing, value in (
        ({"unfinished": True}, "time_to_close"),
        ({"unfinished": False, "unfinished_for": ["Bathroom"]}, "time_to_close"),
        ({"unfinished": False, "unfinished_for": []}, "close_window"),
        ({"unfinished": False}, "close_window"),
        (None, "close_window"),
    ):
        assert _advice_value({"state": "close_window", "close_reason": "long", "airing": airing}) == value, airing
    for reason in ("heat", "cooled"):
        assert _advice_value(
            {"state": "close_window", "close_reason": reason, "airing": {"unfinished": True}}
        ) == "close_window", reason
    # Paused while it asks, or while it holds back the request it was paused with.
    later, earlier = "2099-12-04T20:00:00+00:00", "2020-12-04T20:00:00+00:00"
    assert _advice_value({"state": "air", "snoozed_until": later}) == "paused"
    assert _advice_value({"state": "air_briefly", "snoozed_until": later, "minutes": 4}) == "paused"
    fine = {"state": "ok", "co2": 640, "humidity": 48, "temperature": 20.5}
    assert _advice_value({**fine, "snoozed_until": later, "paused_request": True}) == "paused"
    assert _advice_value({**fine, "snoozed_until": later}) == "ok"
    # The pause is said before what a fine room is judged on, as on its card.
    for judged, one_sided in (
        ("humidity_fine", {"co2_estimated": True, "co2_standing": True}),
        ("humidity_fine", {"co2": None}),
        ("co2_fine", {"temperature": None}),
    ):
        room = {**fine, **one_sided}
        assert _advice_value({**room, "snoozed_until": later, "paused_request": True}) == "paused"
        # Without a request behind it, or once the pause is over: what it is judged on.
        assert _advice_value({**room, "snoozed_until": later}) == judged
        assert _advice_value({**room, "snoozed_until": earlier, "paused_request": True}) == judged
    # A pause that ended, or a room being aired, shows what the room does.
    assert _advice_value({"state": "air", "snoozed_until": earlier}) == "air"
    assert _advice_value({"state": "airing", "snoozed_until": later, "airing": {}}) == "airing"
    attributes = next(sensor for sensor in AIR_SENSORS if sensor.key == "air_advice").attributes
    assert {"close_reason", "snoozed_until"} <= set(attributes)


def test_a_window_room_that_a_request_needs_says_window_needed():
    shared = {"rooms": ["Bathroom"], "asked": ["bathroom"], "minutes": 9}
    for state in ("ok", "unknown", "keep_closed", "wait"):
        needed = {"state": state, "has_window": True, "shared": shared, "airing": None}
        assert _advice_value(needed) == "window_needed"
    # The window that is needed is said before what a fine room is judged on.
    standing = {"co2": 640, "co2_estimated": True, "co2_standing": True, "humidity": 48, "temperature": 20.5}
    assert _advice_value({**standing, "state": "ok", "has_window": True, "shared": shared}) == "window_needed"
    # Without a window, while airing, asking itself or with nobody asking: its own state.
    fine = {"co2": 640, "humidity": 48, "temperature": 20.5}
    assert _advice_value({**fine, "state": "ok", "has_window": False, "shared": shared}) == "ok"
    assert _advice_value({"state": "airing", "has_window": True, "shared": shared, "airing": {}}) == "airing"
    assert _advice_value({"state": "air", "has_window": True, "shared": shared}) == "air"
    assert _advice_value({**fine, "state": "ok", "has_window": True, "shared": {**shared, "asked": []}}) == "ok"
    nobody = {**standing, "state": "ok", "has_window": True, "shared": {**shared, "asked": []}}
    assert _advice_value(nobody) == "humidity_fine"


def test_the_advice_of_a_window_room_without_readings_is_available():
    shared = {"rooms": ["Bathroom"], "asked": ["bathroom"], "minutes": 9}
    advice = {"state": "unknown", "available": False, "has_window": True, "shared": shared, "airing": None}
    coordinator = SimpleNamespace(data={"bedroom": advice}, last_update_success=True)

    def sensor(key):
        entity = object.__new__(SmartHomeShopAirSensor)
        entity.coordinator = coordinator
        entity._room_id = "bedroom"
        entity._description = next(item for item in AIR_SENSORS if item.key == key)
        entity._lasting = entity._description.lasting
        return entity

    # The only sensor is in the bathroom: the bedroom's advice is still known.
    assert sensor("air_advice").available is True
    assert sensor("air_advice").native_value == "window_needed"
    # Its measurements are not.
    assert sensor("air_dew_point").available is False
    # An airing that follows the time of its request is known too.
    advice["shared"] = {**shared, "asked": []}
    advice["airing"] = {"started": "2026-01-10T12:00:00+00:00"}
    assert sensor("air_advice").available is True
    # Nothing asked and no airing: nothing to say without readings.
    advice["airing"] = None
    assert sensor("air_advice").available is False
    coordinator.last_update_success = False
    advice["shared"] = shared
    assert sensor("air_advice").available is False


def test_a_room_that_waits_for_another_room_says_wait_and_which_room():
    waiting = {"state": "warming_up", "warm_up_via": True, "warm_up_rooms": ["Bedroom"], "warm_up_minutes": 11}
    assert _advice_value(waiting) == "wait"
    assert _advice_value({"state": "warming_up", "warm_up_via": False}) == "warming_up"
    sensor = next(sensor for sensor in AIR_SENSORS if sensor.key == "air_advice")
    assert {"warm_up_rooms", "warm_up_minutes"} <= set(sensor.attributes)



def test_the_mark_as_aired_button_counts_for_the_whole_request():
    calls = []

    class Coordinator:
        def asked_with(self, room_id):
            return [room_id, "bathroom"]

        async def async_mark_aired(self, room_ids):
            calls.append(room_ids)
            return room_ids

    button = object.__new__(SmartHomeShopMarkAiredButton)
    button.coordinator = Coordinator()
    button._room_id = "bedroom"
    asyncio.run(button.async_press())
    # As Mark as aired on the card: for every room the request asks to air.
    assert calls == [["bedroom", "bathroom"]]


def test_the_airing_sensor_says_what_an_airing_past_its_time_waits_for():
    # An automation sees why there are no minutes: with who is in the room
    # too little fresh air comes in through the window. And whose minutes
    # they are: until the air is fresh, or until the window closes for the
    # warmth.
    airing = {
        "source": "window",
        "started": "2026-01-10T12:00:00+00:00",
        "elapsed_minutes": 34.0,
        "planned_minutes": 30,
        "remaining_minutes": None,
        "replaced": 0.39,
        "cooled": 0.4,
        "extended": True,
        "closes_first": False,
        "unreachable": True,
        "open_wider": True,
        "settles": True,
        "unfinished": True,
        "unfinished_for": None,
    }
    entity = object.__new__(SmartHomeShopAiringBinarySensor)
    entity._room_id = "bedroom"
    entity.coordinator = SimpleNamespace(
        data={"bedroom": {"airing": airing, "window_entities": ["binary_sensor.window"]}}
    )
    assert entity.is_on is True
    assert entity.extra_state_attributes == {
        "window_entities": ["binary_sensor.window"],
        **airing,
    }
    # No minutes, and `settles` is on: the airing ends once nearly all of
    # the air is replaced, and `replaced` says how far along it is.
    assert (entity.extra_state_attributes["settles"], entity.extra_state_attributes["replaced"]) == (True, 0.39)
    airing.update(remaining_minutes=7, closes_first=True, unreachable=False, settles=False)
    attributes = entity.extra_state_attributes
    assert (attributes["remaining_minutes"], attributes["closes_first"]) == (7, True)
    assert (attributes["unreachable"], attributes["settles"]) == (False, False)
    # Opening the window wider still helps while the minutes are those
    # until it closes: that stays on.
    assert attributes["open_wider"] is True
    # Once the heating season closes the window before the air is fresh,
    # the airing no longer goes on past its time. That it was not done is
    # still there, for an automation to tell it from a forgotten window.
    airing.update(remaining_minutes=0, extended=False, closes_first=False, open_wider=False)
    attributes = entity.extra_state_attributes
    assert (attributes["remaining_minutes"], attributes["extended"], attributes["unfinished"]) == (0, False, True)
    assert (attributes["open_wider"], attributes["unfinished_for"]) == (False, None)
    # A room that is fresh itself names the rooms at its window that are
    # not: they are the ones to air again.
    airing.update(unfinished=False, unfinished_for=["Bathroom"])
    attributes = entity.extra_state_attributes
    assert (attributes["unfinished"], attributes["unfinished_for"]) == (False, ["Bathroom"])
    # No airing: off, and every attribute is there without a value.
    entity.coordinator = SimpleNamespace(data={"bedroom": {"airing": None}})
    assert entity.is_on is False
    assert entity.extra_state_attributes == {
        "window_entities": None,
        **dict.fromkeys(airing),
    }


def test_switching_the_advice_off_keeps_the_entities_in_the_registry(monkeypatch):
    rooms = [{"id": "bedroom", "name": "Bedroom"}, {"id": "office", "name": "Office"}]
    settings = {"enabled": True, "rooms": {}}
    store = SimpleNamespace(get_rooms=lambda: list(rooms), get_air_settings=lambda: settings)

    class Coordinator:
        pass

    removed: list[tuple[str, bool]] = []
    cleared: list[str] = []
    devices: list[str] = []

    class Button:
        def __init__(self, room):
            self.unique_id = f"{DOMAIN}_room_{room['id']}_air_mark_aired"
            self.hass = hass

        def update_room(self, room):
            pass

        async def async_remove(self, *, force_remove=False):
            removed.append((self.unique_id, force_remove))

    hass = SimpleNamespace(
        data={DOMAIN: {air_entities.AIR_ADVICE_COORDINATOR: Coordinator(), "store": store}},
        async_create_task=asyncio.run,
    )
    syncs = []
    monkeypatch.setattr(air_entities, "AirAdviceCoordinator", Coordinator)
    monkeypatch.setitem(air_entities._BUILDERS, "button", lambda _c, room: {"air_mark_aired": Button(room)})
    monkeypatch.setattr(air_entities, "async_dispatcher_connect", lambda _h, _s, sync: syncs.append(sync))
    monkeypatch.setattr(air_entities, "_remove_entity_from_registry", lambda _h, _p, unique_id: cleared.append(unique_id))
    monkeypatch.setattr(air_entities, "_remove_room_device_if_orphaned", lambda _h, room_id: devices.append(room_id))
    entry = SimpleNamespace(async_on_unload=lambda _unsub: None)
    added: list = []
    initial: list = []
    air_entities.setup_air_entities(hass, entry, added.extend, initial, "button")
    assert len(initial) == 2

    # Off for one room: its entity goes, the registry entry stays.
    settings["rooms"] = {"office": {"enabled": False}}
    syncs[0]()
    assert removed == [(f"{DOMAIN}_room_office_air_mark_aired", False)]
    assert cleared == [] and devices == []

    # Off for the home: the same for every room.
    settings["enabled"] = False
    syncs[0]()
    assert removed[-1] == (f"{DOMAIN}_room_bedroom_air_mark_aired", False)
    assert cleared == []

    # On again: the same unique IDs come back, so the registry entries
    # (names, entity IDs, enabled sensors) are used again.
    settings["enabled"] = True
    settings["rooms"] = {}
    syncs[0]()
    assert sorted(entity.unique_id for entity in added) == [
        f"{DOMAIN}_room_bedroom_air_mark_aired",
        f"{DOMAIN}_room_office_air_mark_aired",
    ]

    # A room deleted while its advice is off: its entries go for good.
    settings["rooms"] = {"office": {"enabled": False}}
    syncs[0]()
    rooms.pop()
    syncs[0]()
    assert cleared == [f"{DOMAIN}_room_office_air_mark_aired"]
    assert devices == ["office"]

    # A room deleted while its advice is on: removed and cleared.
    rooms.pop()
    syncs[0]()
    assert removed[-1] == (f"{DOMAIN}_room_bedroom_air_mark_aired", True)

    # An entity that was never added (switched off in its entity settings)
    # has nothing to remove when the advice goes off.
    rooms.append({"id": "attic", "name": "Attic"})
    syncs[0]()
    added[-1].hass = None
    count = len(removed)
    settings["rooms"] = {"attic": {"enabled": False}}
    syncs[0]()
    assert len(removed) == count
    assert cleared[-1] == f"{DOMAIN}_room_bedroom_air_mark_aired"
    assert devices[-1] == "bedroom"
