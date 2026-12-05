"""Tests for the air advice entities of a room."""

import asyncio
import json
from pathlib import Path

from custom_components.smarthomeshop.air_entities import (
    ADVICE_OPTIONS,
    AIR_SENSORS,
    SmartHomeShopMarkAiredButton,
)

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
    # A cooling request that is paused is still a request, not the hint.
    paused = {**hint, "outdoor_temperature": 18.0, "snoozed_until": "2026-12-04T20:00:00+00:00"}
    assert _advice_value(paused) == "air"
    assert _advice_value({**hint, "recommended": True, "outdoor_temperature": 18.0}) == "air"
    # An airing the clock ended because the outdoor air is unknown.
    assert _advice_value({"state": "aired_enough", "airing": {"timed": True}}) == "airing_time_over"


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
