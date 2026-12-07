"""Tests for the stored settings of the room air advice."""

import asyncio
import contextlib
import copy

import pytest

from custom_components.smarthomeshop.air_settings import (
    INSULATION_FACTORS,
    advice_limits,
    default_air_settings,
    default_room_air_settings,
    in_quiet_hours,
    normalise_air_settings,
    normalise_room_air_settings,
)
from custom_components.smarthomeshop.storage import SmartHomeShopStore


def test_a_new_home_starts_with_the_defaults():
    settings = normalise_air_settings(None)
    assert settings == default_air_settings()
    assert settings["enabled"] is True
    assert settings["notify"]["enabled"] is False
    assert settings["humidity_target"] == 60.0
    assert settings["max_temperature_drop"] == 2.0
    assert settings["rooms"] == {}


@pytest.mark.parametrize("raw", ["on", 3, [], {"outdoor": "weather.home", "notify": 1, "rooms": []}])
def test_damaged_settings_fall_back_to_the_defaults(raw):
    assert normalise_air_settings(raw) == default_air_settings()


def test_numbers_stay_inside_their_range():
    settings = normalise_air_settings(
        {
            "humidity_target": 20,
            "max_temperature_drop": 40,
            "heating": {"mode": "auto", "below": -30},
            "notify": {"cooldown_minutes": 5},
        }
    )
    assert settings["humidity_target"] == 40
    assert settings["max_temperature_drop"] == 6
    assert settings["heating"]["below"] == 5
    assert settings["notify"]["cooldown_minutes"] == 15


@pytest.mark.parametrize("value", [True, "55", None, float("nan")])
def test_a_value_that_is_no_number_keeps_the_default(value):
    settings = normalise_air_settings({"humidity_target": value, "max_temperature_drop": value})
    assert settings["humidity_target"] == 60.0
    assert settings["max_temperature_drop"] == 2.0


def test_only_real_entities_and_known_choices_are_kept():
    settings = normalise_air_settings(
        {
            "outdoor": {
                "weather_entity": "weather.home",
                "temperature_entity": "Sensor Outside",
                "humidity_entity": 12,
            },
            "heating": {"mode": "sometimes", "entity": "climate.living room"},
            "insulation": "castle",
        }
    )
    assert settings["outdoor"] == {
        "weather_entity": "weather.home",
        "temperature_entity": None,
        "humidity_entity": None,
    }
    assert settings["heating"]["mode"] == "auto"
    assert settings["heating"]["entity"] is None
    assert settings["insulation"] == "average"


def test_notifications_are_off_until_someone_turns_them_on():
    settings = normalise_air_settings({"notify": {"enabled": "yes", "recommend": False}})
    assert settings["notify"]["enabled"] is False
    assert settings["notify"]["recommend"] is False
    assert settings["notify"]["wider"] is True
    assert settings["notify"]["enough"] is True
    assert settings["notify"]["close"] is True
    # Settings saved before "Open the window wider" had a box of its own
    # have it ticked, and only a plain no unticks it.
    assert normalise_air_settings({"notify": {"wider": False}})["notify"]["wider"] is False
    assert normalise_air_settings({"notify": {"wider": None}})["notify"]["wider"] is True


def test_notification_details_are_checked():
    settings = normalise_air_settings(
        {
            "notify": {
                "enabled": True,
                "targets": "everyone",
                "services": ["mobile_app_phone", "notify.bad", 4, "mobile_app_tablet"],
                "quiet_start": "25:00",
                "quiet_end": "06:30",
            }
        }
    )
    notify = settings["notify"]
    assert notify["enabled"] is True
    assert notify["targets"] == "home"
    assert notify["services"] == ["mobile_app_phone", "mobile_app_tablet"]
    assert notify["quiet_start"] == "22:00"
    assert notify["quiet_end"] == "06:30"


def test_room_settings_are_completed_and_cleaned():
    assert normalise_room_air_settings("bedroom") == default_room_air_settings()
    room = normalise_room_air_settings(
        {
            "enabled": False,
            "window_entities": [
                "binary_sensor.window",
                "binary_sensor.window",
                "not an entity",
                "binary_sensor.balcony_door",
            ],
            "window_mode": "skylight",
            "via_room_ids": ["hall", "", 7, "kitchen"],
            "humidity_target": 90,
        }
    )
    assert room == {
        "enabled": False,
        "window_entities": ["binary_sensor.window", "binary_sensor.balcony_door"],
        # Ticked contacts from before the choice existed were chosen ones.
        "contact_mode": "chosen",
        "window_mode": "auto",
        "via_room_ids": ["hall", "kitchen"],
        "humidity_target": 75,
    }


def test_a_room_chooses_where_its_window_contacts_come_from():
    assert default_room_air_settings()["contact_mode"] == "auto"
    assert normalise_room_air_settings({"contact_mode": "none"})["contact_mode"] == "none"
    # An unknown choice falls back to the area, or to the contacts that are ticked.
    assert normalise_room_air_settings({"contact_mode": "radar"})["contact_mode"] == "auto"
    assert (
        normalise_room_air_settings(
            {"contact_mode": "radar", "window_entities": ["binary_sensor.window"]}
        )["contact_mode"]
        == "chosen"
    )
    # Switching to automatic keeps the ticked contacts for later.
    kept = normalise_room_air_settings(
        {"contact_mode": "auto", "window_entities": ["binary_sensor.window"]}
    )
    assert kept["contact_mode"] == "auto"
    assert kept["window_entities"] == ["binary_sensor.window"]


def test_rooms_keep_their_own_settings():
    settings = normalise_air_settings(
        {"rooms": {"bath": {"humidity_target": 70, "window_mode": "none"}, "junk": "x"}}
    )
    assert list(settings["rooms"]) == ["bath"]
    assert settings["rooms"]["bath"]["humidity_target"] == 70
    assert settings["rooms"]["bath"]["window_mode"] == "none"
    assert settings["rooms"]["bath"]["enabled"] is True


def test_a_room_can_have_its_own_humidity_target():
    settings = normalise_air_settings(
        {
            "humidity_target": 55,
            "insulation": "good",
            "max_temperature_drop": 1.5,
            "rooms": {"bath": {"humidity_target": 70}, "living": {}},
        }
    )
    home = advice_limits(settings)
    assert home.humidity_target == 55
    assert home.temperature_factor == INSULATION_FACTORS["good"]
    assert home.max_temperature_drop == 1.5
    assert advice_limits(settings, "bath").humidity_target == 70
    assert advice_limits(settings, "living").humidity_target == 55
    assert advice_limits(settings, "unknown").humidity_target == 55


def test_better_insulation_means_warmer_walls():
    factors = [INSULATION_FACTORS[key] for key in ("poor", "average", "good", "new")]
    assert factors == sorted(factors)
    assert all(0 < factor < 1 for factor in factors)


def test_quiet_hours_can_run_past_midnight():
    assert in_quiet_hours(23 * 60, "22:00", "07:00") is True
    assert in_quiet_hours(3 * 60, "22:00", "07:00") is True
    assert in_quiet_hours(7 * 60, "22:00", "07:00") is False
    assert in_quiet_hours(12 * 60, "22:00", "07:00") is False
    assert in_quiet_hours(22 * 60, "22:00", "07:00") is True


def test_quiet_hours_within_one_day():
    assert in_quiet_hours(13 * 60, "12:30", "14:00") is True
    assert in_quiet_hours(12 * 60, "12:30", "14:00") is False
    assert in_quiet_hours(14 * 60, "12:30", "14:00") is False


def test_equal_times_mean_no_quiet_hours():
    assert in_quiet_hours(0, "00:00", "00:00") is False
    assert in_quiet_hours(9 * 60, "09:00", "09:00") is False


def _store(saved=None, fail=False):
    """A store whose Home Assistant write fails, or is only logged as failed."""
    store = SmartHomeShopStore.__new__(SmartHomeShopStore)
    store._data = {"air_advice": normalise_air_settings({"humidity_target": 55})}

    class Writer:
        async def async_save(self, _data):
            if fail:
                raise OSError("disk full")

        async def async_load(self):
            return {"air_advice": saved}

    store._store = Writer()
    return store


@pytest.mark.parametrize("fail", [True, False])
def test_air_settings_that_were_not_written_are_not_kept(fail):
    # Home Assistant raised, or only logged the failure: either way the
    # settings that run stay the ones a restart would load.
    store = _store(saved=normalise_air_settings({"humidity_target": 55}), fail=fail)
    with pytest.raises(OSError):
        asyncio.run(store.async_set_air_settings({"humidity_target": 65}))
    assert store.get_air_settings()["humidity_target"] == 55.0


def test_air_settings_that_were_written_are_kept():
    store = _store(saved=normalise_air_settings({"humidity_target": 65}))
    assert asyncio.run(store.async_set_air_settings({"humidity_target": 65}))["humidity_target"] == 65.0
    assert store.get_air_settings()["humidity_target"] == 65.0


def _slow_store(fail):
    """A store whose write waits until the test lets it go on."""
    store = SmartHomeShopStore.__new__(SmartHomeShopStore)
    store._data = {"air_advice": normalise_air_settings({"humidity_target": 55})}
    written = {}

    class Writer:
        def __init__(self):
            self.go_on = asyncio.Event()
            self.writing = asyncio.Event()

        async def async_save(self, data):
            self.writing.set()
            await self.go_on.wait()
            if fail:
                raise OSError("disk full")
            written.update(copy.deepcopy(data))

        async def async_load(self):
            return copy.deepcopy(written)

    store._store = Writer()
    return store


@pytest.mark.parametrize("fail", [True, False])
def test_the_advice_runs_on_the_old_settings_until_a_save_is_confirmed(fail):
    store = _slow_store(fail)
    seen = []

    async def run():
        saving = asyncio.create_task(store.async_set_air_settings({"humidity_target": 65}))
        await store._store.writing.wait()
        # An update of the advice while the settings are being written.
        seen.append(store.get_air_settings()["humidity_target"])
        store._store.go_on.set()
        with contextlib.suppress(OSError):
            await saving

    asyncio.run(run())
    assert seen == [55.0]
    assert store.get_air_settings()["humidity_target"] == (55.0 if fail else 65.0)


def test_two_settings_saves_at_the_same_time_both_keep_their_change():
    store = _slow_store(False)
    store._store.go_on.set()

    def room(room_id):
        def change(current):
            rooms = {**current["rooms"], room_id: {"enabled": False}}
            return {**current, "rooms": rooms}

        return change

    async def run():
        await asyncio.gather(
            store.async_update_air_settings(room("bedroom")),
            store.async_update_air_settings(room("kitchen")),
        )

    asyncio.run(run())
    assert set(store.get_air_settings()["rooms"]) == {"bedroom", "kitchen"}
