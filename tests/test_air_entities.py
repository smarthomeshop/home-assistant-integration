"""Tests for the air advice entities of a room."""

import json
from pathlib import Path

from custom_components.smarthomeshop.air_entities import ADVICE_OPTIONS, AIR_SENSORS

COMPONENT = Path(__file__).parents[1] / "custom_components" / "smarthomeshop"


def _advice_value(advice):
    sensor = next(sensor for sensor in AIR_SENSORS if sensor.key == "air_advice")
    return sensor.value(advice)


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
    assert _advice_value({"state": "aired_enough", "airing_reason": "cooling", "airing": {}}) == "cool_enough"
    hint = {"state": "air", "reason": "cooling", "recommended": False}
    assert _advice_value(hint) == "air_when_cooler"
    assert _advice_value({**hint, "recommended": True}) == "air"

