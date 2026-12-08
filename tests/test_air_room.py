"""Tests for following one room through its airings."""

from datetime import UTC, datetime, timedelta
import json
import math
import statistics
from types import SimpleNamespace

import pytest

from custom_components.smarthomeshop.air_advice import AirSettings
from custom_components.smarthomeshop.air_entities import AIR_SENSORS, SmartHomeShopAiringBinarySensor
from custom_components.smarthomeshop.air_geometry import Opening
from custom_components.smarthomeshop.air_messages import build_message
from custom_components.smarthomeshop.air_physics import (
    absolute_humidity,
    co2_after_presence,
    relative_humidity_from_absolute,
)
from custom_components.smarthomeshop.air_room import (
    AIRED_CO2_PPM,
    CLOSED_AIR_CHANGES_PER_HOUR,
    OUTDOOR_CO2_PPM,
    SAMPLE_MINUTES,
    WIDER_MESSAGE_MINUTES,
    _aired_co2,
    _co2_readings,
    _followed_from,
    _plan_at,
    default_room_state,
    end_airing,
    mark_aired,
    normalise_room_state,
    step_room,
)

START = datetime(2026, 1, 15, 8, 0, tzinfo=UTC)
WINDOW = Opening(area_m2=1.2, height_m=1.2, count=1)
COLD = {"temperature": 5.0, "mean_temperature": 5.0, "humidity": 85.0, "wind_speed": 1.0}
MILD = {**COLD, "temperature": 10.0, "mean_temperature": 10.0}
# A window on the tilt on a mild day without wind: a slow airing.
TILTED = Opening(area_m2=0.15, height_m=1.2, count=1)
STILL = {**COLD, "temperature": 17.0, "mean_temperature": 17.0, "wind_speed": 0.0}


class Room:
    """A room replayed minute by minute."""

    def __init__(self, **defaults):
        self.volume = defaults.pop("volume", 41.6)
        self.opening = defaults.pop("opening", WINDOW)
        self.state = default_room_state()
        self.samples: list[dict] = []
        self.now = START
        self.events: list[dict] = []
        self.defaults = {
            "temperature": 20.0,
            "humidity": 50.0,
            "co2": 600.0,
            "occupied": False,
            "window_open": False,
            "outdoor": COLD,
            "heating": False,
            **defaults,
        }
        self.result: dict = {}

    def step(self, minutes: float = 1, **values):
        self.now += timedelta(minutes=minutes)
        inputs = {**self.defaults, **values}
        self.defaults = inputs
        self.state, self.result, events = step_room(
            self.state,
            now=self.now,
            local_date=self.now.date().isoformat(),
            day_start=datetime(self.now.year, self.now.month, self.now.day, tzinfo=UTC),
            limits=AirSettings(),
            samples=self.samples,
            volume=self.volume,
            opening=self.opening,
            **inputs,
        )
        self.events.extend(events)
        return [event["type"] for event in events]

    def walk(self, minutes: int, **values):
        """Step a minute at a time for `minutes`, as a room is followed.

        One step that is minutes later than the one before is a while in
        which Home Assistant did not run: a break in what the room read.
        """
        return [kind for _ in range(minutes) for kind in self.step(**values)]

    def kinds(self):
        return [event["type"] for event in self.events]


def _advice_value(advice):
    """What the Air advice sensor shows for this advice."""
    sensor = next(sensor for sensor in AIR_SENSORS if sensor.key == "air_advice")
    return sensor.value(advice)


def test_a_fresh_room_needs_nothing():
    room = Room()
    assert room.step() == []
    assert room.result["state"] == "ok"
    assert room.result["recommended"] is False
    assert room.result["available"] is True
    assert room.result["airing"] is None


def test_a_temperature_alone_gives_advice_only_to_cool_down():
    # Warm, but nothing says how the air itself is: no advice, not "fine".
    room = Room(co2=None, humidity=None, occupied=None, temperature=25.0)
    room.step()
    assert room.result["state"] == "ok"
    assert room.result["scores"] == {"cooling": room.result["scores"]["cooling"]}
    assert room.result["available"] is False
    # Hot, and cooler outside: that a temperature can say.
    room.step(temperature=27.0, outdoor={**COLD, "temperature": 18.0, "mean_temperature": 18.0})
    assert room.result["state"] == "air"
    assert room.result["reason"] == "cooling"
    assert room.result["available"] is True


def test_rising_co2_recommends_an_airing_once():
    room = Room(co2=1100.0, occupied=True)
    assert room.step() == []
    assert room.step(co2=1300.0) == ["airing_recommended"]
    assert room.result["state"] == "air"
    assert room.result["recommended"] is True
    assert room.result["next_airing"] == room.now.isoformat()
    # Still needed a minute later, but that is the same recommendation.
    assert room.step(co2=1320.0) == []
    assert room.result["recommended_since"] is not None


def test_a_full_airing_with_a_window_sensor():
    room = Room(co2=1500.0, occupied=True)
    room.step()
    planned = room.result["minutes"]
    assert planned and room.result["state"] == "air"

    assert room.step(window_open=True) == ["airing_started"]
    assert room.result["state"] == "airing"
    assert room.result["recommended"] is False
    assert room.result["airing"]["source"] == "window"
    assert room.result["airing"]["planned_minutes"] == planned

    # The room really exchanges air with a time constant of 5 minutes, and
    # who is in it goes on breathing meanwhile.
    def measured(minute):
        return co2_after_presence(1500.0, 1.0, room.volume, minute, 60 / 5)

    seen = []
    for minute in range(1, 9):
        seen += room.step(co2=measured(minute), temperature=20.0 - minute * 0.1)
    assert "aired_enough" in seen
    assert seen.count("aired_enough") == 1
    assert room.result["state"] == "aired_enough"
    # The share the window replaced in those 8 minutes. The CO2 itself went
    # 77% of its way down, by what the person added meanwhile.
    assert room.result["airing"]["replaced"] == round(1 - math.exp(-8 / 5), 2) == 0.8
    assert room.result["airing"]["replaced_from"] == "co2"
    assert (1500 - measured(8)) / (1500 - OUTDOOR_CO2_PPM) == pytest.approx(0.77, abs=0.01)

    assert room.step(window_open=False, co2=measured(9)) == ["airing_finished"]
    finished = room.events[-1]
    assert finished["aired_minutes"] == 9
    assert finished["learned"]["tracer"] == "co2"
    assert room.result["airing"] is None
    assert room.result["last_aired"] == room.now.isoformat()
    assert room.result["airings_today"] == 1
    assert room.result["minutes_today"] == 9
    assert room.result["model"]["exchange_samples"] == 1
    # The floor plan said about 3.6 minutes, the room showed 5: the window
    # itself, without the CO2 of the person that the readings had in them.
    assert finished["learned"]["time_constant"] == pytest.approx(5, abs=0.05)
    assert room.result["model"]["exchange_factor"] == pytest.approx(1.38, abs=0.03)


def test_an_airing_that_ends_before_its_time_has_no_minutes_left():
    # Half an hour was planned for a window on the tilt. It is open far
    # wider than that: five minutes for the air of the room, which is
    # fresh after 8.
    room = Room(co2=1500.0, occupied=True, co2_sensor=True, volume=40.0, outdoor=STILL, opening=TILTED)
    room.step()
    room.step(window_open=True)
    co2, shown, said = 1500.0, [], []
    for minute in range(1, 11):
        co2 = co2_after_presence(co2, 1.0, 40.0, 1, 12.0)
        said += [(minute, kind) for kind in room.step(co2=co2)]
        airing = room.result["airing"]
        shown.append((room.result["state"], airing["remaining_minutes"], airing["planned_minutes"]))
    # The planned minutes count down until then. Done, none of them are
    # left, where the plan still says how long it was to take.
    assert shown[:7] == [("airing", 30 - minute, 30) for minute in range(1, 8)]
    assert shown[7:] == [("aired_enough", 0, 30)] * 3
    assert said == [(8, "aired_enough")]
    # The Airing sensor has both as its attributes.
    entity = object.__new__(SmartHomeShopAiringBinarySensor)
    entity._room_id = "study"
    entity.coordinator = SimpleNamespace(data={"study": room.result})
    attributes = entity.extra_state_attributes
    assert (attributes["remaining_minutes"], attributes["planned_minutes"]) == (0, 30)
    assert attributes["elapsed_minutes"] == 10
    # A window that is to close before its time has none left either: the
    # heating is on, and the room cools down too far.
    cold = Room(co2=1500.0, heating=True, co2_sensor=True, opening=TILTED)
    cold.step()
    cold.step(window_open=True)
    shown = []
    for minute in range(1, 6):
        cold.step(temperature=20.0 - minute * 0.5, co2=1500.0 - minute * 20)
        airing = cold.result["airing"]
        shown.append((cold.result["state"], cold.result["close_reason"], airing["remaining_minutes"]))
    assert shown[:3] == [("airing", None, 30 - minute) for minute in range(1, 4)]
    assert shown[3:] == [("close_window", "cooled", 0)] * 2
    assert cold.result["airing"]["planned_minutes"] == 30


def test_a_window_contact_counts_as_gone_half_a_day_after_it_went_quiet():
    room = Room(co2=1500.0, occupied=True)
    room.step()
    assert room.step(window_open=True) == ["airing_started"]
    # Open for thirteen hours (an update every ten minutes), then the contact
    # misses one report: the airing goes on, and when the contact reports
    # open again it is the same one.
    for _ in range(78):
        room.step(minutes=10, window_open=True)
    assert room.kinds().count("airing_finished") == 0
    assert room.step(window_open=None) == []
    assert room.result["airing"] is not None
    assert room.step(window_open=True) == []
    assert room.kinds().count("airing_started") == 1
    # Quiet for half a day from here: then it counts as gone, and the
    # airing ends.
    assert room.step(window_open=None) == []
    for _ in range(72):
        assert room.step(minutes=10, window_open=None) == []
    assert room.result["airing"] is not None
    # The room still needs air afterwards, so it asks again.
    assert room.step(minutes=10, window_open=None)[0] == "airing_finished"
    assert room.kinds().count("airing_started") == 1


def test_a_window_opened_for_a_moment_is_not_an_airing():
    room = Room()
    room.step()
    room.step(window_open=True)
    # Ended all the same, so a waiting message is cleared, but not counted.
    assert room.step(window_open=False) == ["airing_finished"]
    assert room.events[-1]["counted"] is False
    assert room.result["airings_today"] == 0
    assert room.result["last_aired"] is None
    assert room.result["model"]["exchange_samples"] == 0


def test_an_advised_one_minute_airing_counts():
    room = Room(co2=1200.0)
    room.step()
    # Frost can ask for a single minute; following that advice is an airing.
    room.state["session"] = {
        "started": room.now.isoformat(),
        "source": "window",
        "planned_minutes": 1,
        "start": {"co2": 1200.0, "absolute_humidity": None, "temperature": 20.0},
        "outdoor": {"absolute_humidity": None, "temperature": 5.0},
        "time_constant": 4.0,
    }
    assert room.step(window_open=False) == ["airing_finished"]
    finished = room.events[-1]
    assert finished["counted"] is True
    assert room.result["airings_today"] == 1
    assert room.result["last_aired"] == room.now.isoformat()
    # Too short to learn from.
    assert room.result["model"]["exchange_samples"] == 0


def test_an_airing_is_noticed_without_a_window_sensor():
    room = Room(co2=1400.0, window_open=None, occupied=True)
    for _ in range(4):
        room.step()
    # The window opens half a minute after a reading and stays open for
    # seven, in a room that exchanges its air in four with somebody in it.
    def measured(minutes):
        return co2_after_presence(1400.0, 1.0, room.volume, minutes, 60 / 4)

    kinds = []
    for minute in range(1, 8):
        kinds += room.step(co2=measured(minute - 0.5))
    assert "airing_started" in kinds
    assert room.result["airing"]["source"] == "detected"
    # It began when the CO2 started to fall, not when it was noticed.
    assert room.result["airing"]["elapsed_minutes"] >= 6

    # The window closes: CO2 creeps up again.
    lowest = measured(7)
    kinds = []
    for rise in (1, 7, 14, 22, 31):
        kinds += room.step(co2=lowest + rise)
    assert "airing_finished" in kinds
    assert room.result["airings_today"] == 1
    assert room.result["model"]["exchange_samples"] == 1
    # The minutes it took to notice the closed window are not part of it.
    finished = room.events[-1]
    assert finished["aired_minutes"] == 7
    assert finished["learned"]["time_constant"] == pytest.approx(4, abs=0.1)
    assert room.result["last_aired"] < room.now.isoformat()


def seldom_airing(every, opened=6, length=16):
    """Air a room without a sensor on its window, whose CO2 sensor reports now and then.

    The room of 40 m3 is at 1400 ppm with somebody in it. Its window is
    open from the minute `opened` on for `length` minutes, which replaces
    the air six times an hour, and the room is followed for 25 minutes
    more. The sensor reports once in `every` minutes. In between the room
    reads its last value again, and is told when that was reported.

    Returns the room and, for each minute from the first, what the card
    says and the events of that minute.
    """
    room = Room(co2=1400.0, window_open=None, occupied=True, co2_sensor=True, volume=40.0)
    co2, held, reported, rows = 1400.0, 1400.0, None, []
    for minute in range(1, opened + length + 26):
        aired = opened < minute <= opened + length
        co2 = co2_after_presence(co2, 1.0, 40.0, 1, 6.0 if aired else 0.3)
        if minute % every == 0 or reported is None:
            held, reported = round(co2), (room.now + timedelta(minutes=1)).timestamp() / 60
        kinds = room.step(co2=held, co2_reported=reported)
        rows.append((room.result["state"], kinds))
    return room, rows


def test_an_airing_is_followed_on_what_its_co2_sensor_reported_however_seldom_that_is():
    def followed(every):
        room, rows = seldom_airing(every)
        airing = [
            minute
            for minute, (state, _kinds) in enumerate(rows, start=1)
            if state in ("airing", "aired_enough")
        ]
        (finished,) = [event for event in room.events if event["type"] == "airing_finished"]
        assert room.kinds().count("airing_started") == 1
        assert (room.result["airings_today"], room.result["minutes_today"]) == (
            1, pytest.approx(finished["aired_minutes"], abs=0.5),
        )
        return room, airing, finished

    # The window is open from minute 6 to minute 22. A sensor that reports
    # every minute shows it from minute 8 until the CO2 rises again.
    room, airing, finished = followed(1)
    assert airing == list(range(8, 24))
    assert (finished["aired_minutes"], finished["counted"]) == (15, True)
    assert finished["learned"]["time_constant"] == pytest.approx(9.5, abs=0.05)
    # Every two minutes: as good as the same, and learned from.
    room, airing, finished = followed(2)
    assert airing == list(range(8, 24))
    assert (finished["aired_minutes"], finished["counted"]) == (14, True)
    assert finished["learned"]["time_constant"] == pytest.approx(8.7, abs=0.05)
    assert room.result["model"]["exchange_samples"] == 1
    # Every five minutes: noticed at the report of minute 10, as begun
    # halfway since the one before. At minutes 11 to 14 the room reads the
    # value of minute 10 again, four level minutes that end nothing: the
    # card says airing until the report of minute 25 shows the CO2 level.
    room, airing, finished = followed(5)
    assert airing == list(range(10, 25))
    assert (finished["aired_minutes"], finished["counted"]) == (15, True)
    # It began and ended somewhere between two reports that are five
    # minutes apart: it counts, and nothing is learned from it.
    assert finished["learned"] is False
    assert room.result["model"]["exchange_samples"] == 0
    # Every ten minutes: the same, with ten minutes that are sure.
    room, airing, finished = followed(10)
    assert airing == list(range(10, 30))
    assert (finished["aired_minutes"], finished["counted"], finished["learned"]) == (10, True, False)
    assert room.result["model"]["exchange_samples"] == 0


def test_no_airing_is_cut_up_or_learned_from_on_what_a_sensor_did_not_report():
    for every in (2, 3, 5, 10):
        for length in (4, 8, 16, 25):
            for opened in range(5, 15):
                room, _rows = seldom_airing(every, opened, length)
                finished = [event for event in room.events if event["type"] == "airing_finished"]
                # One airing, and no second one on the readings of the
                # first. It is noticed whenever the window was open for as
                # long as the sensor takes to report.
                assert room.kinds().count("airing_started") == len(finished) <= 1
                assert finished or length < every
                for event in finished:
                    # Never much longer than the window was open.
                    assert event["aired_minutes"] <= length + every / 2
                    # Learned from only where the reports are close enough
                    # together to tell when it began and ended.
                    assert bool(event["learned"]) is (every == 2 and event["counted"])


def test_an_airing_that_began_or_ended_among_readings_its_sensor_missed_is_not_learned_from():
    def aired(missed):
        """Air the room of `seldom_airing` behind a sensor that reports every minute and misses some."""
        room = Room(co2=1400.0, window_open=None, occupied=True, co2_sensor=True, volume=40.0)
        co2 = 1400.0
        for minute in range(1, 48):
            co2 = co2_after_presence(co2, 1.0, 40.0, 1, 6.0 if 6 < minute <= 22 else 0.3)
            if minute in missed:
                room.step(co2=None)
            else:
                room.step(co2=round(co2), co2_reported=(room.now + timedelta(minutes=1)).timestamp() / 60)
        (finished,) = [event for event in room.events if event["type"] == "airing_finished"]
        assert room.kinds().count("airing_started") == 1
        assert finished["counted"] is True
        assert bool(finished["learned"]) is (room.result["model"]["exchange_samples"] == 1)
        return finished

    # The window is open from minute 6 to minute 22.
    finished = aired(())
    assert finished["aired_minutes"] == 15
    assert finished["learned"]["time_constant"] == pytest.approx(9.5, abs=0.05)
    # One reading missed, wherever: the readings around it are two minutes
    # apart, and the airing is learned from.
    for minute in range(4, 30):
        assert aired({minute})["learned"], minute
    # Three in a row leave four minutes between two readings. An airing
    # that began or ended somewhere in those counts, and how long it took
    # is too much of a guess to learn from: the start for the readings of
    # minutes 4 to 9, the end for those of minutes 19 to 23.
    for first in range(4, 30):
        finished = aired({first, first + 1, first + 2})
        assert bool(finished["learned"]) is (first not in (4, 5, 6, 7, 19, 20, 21)), first


def test_the_window_should_close_when_the_room_cools_in_the_heating_season():
    room = Room(co2=1500.0, heating=True)
    room.step()
    room.step(window_open=True)
    kinds = []
    for minute in range(1, 7):
        kinds += room.step(temperature=20.0 - minute * 0.5, co2=1500.0 - minute * 150)
    assert "close_window" in kinds
    assert kinds.count("close_window") == 1
    closing = next(event for event in room.events if event["type"] == "close_window")
    assert closing["close_reason"] == "cooled"
    assert room.result["state"] == "close_window"
    assert room.result["close_reason"] == "cooled"


def test_a_room_without_co2_is_judged_by_who_is_in_it():
    room = Room(co2=None, occupied=True)
    room.step()
    assert room.result["co2_estimated"] is True
    assert room.result["co2"] == pytest.approx(420, abs=10)
    kinds = []
    for _ in range(60):
        kinds += room.step(5)
    # Five hours of somebody in a closed bedroom.
    assert room.result["co2"] > 1200
    assert "airing_recommended" in kinds
    assert room.result["reason"] == "co2"
    assert room.result["presence_minutes"] == pytest.approx(300, abs=5)

    # Airing brings the estimate down again, and the room empties.
    room.step(window_open=True)
    for _ in range(10):
        room.step()
    room.step(window_open=False, occupied=False)
    assert room.result["co2"] < 700
    assert room.result["presence_minutes"] < 60
    assert room.result["state"] == "ok"


def test_a_room_without_co2_or_presence_gets_no_stale_air_guess():
    room = Room(co2=None, occupied=None)
    room.step()
    assert room.result["co2"] is None
    assert "co2" not in room.result["scores"]
    assert room.result["state"] == "ok"


def _stuffy_by_estimate(**defaults):
    """A room without a CO2 sensor that somebody was in for five hours."""
    room = Room(co2=None, occupied=True, **defaults)
    room.step()
    for _ in range(60):
        room.step(5)
    assert room.result["state"] == "air"
    assert room.result["reason"] == "co2"
    return room


def test_a_presence_sensor_gone_quiet_is_not_an_empty_room():
    room = _stuffy_by_estimate()
    asked = room.result["co2"]

    # A few missed readings: what it last said stands, as for every sensor.
    for _ in range(10):
        assert room.step(occupied=None) == []
    assert room.result["occupied"] is True
    assert room.result["co2_standing"] is False
    assert room.result["co2"] > asked
    held = room.state["estimated_co2"]

    # After that nobody knows whether the room is in use. The estimate
    # stands where it was and the room goes on asking, for hours.
    for _ in range(72):
        assert room.step(5) == []
        assert room.result["occupied"] is None
        assert room.state["estimated_co2"] == held
    assert room.result["co2"] == round(held)
    assert room.result["co2_estimated"] is True
    assert room.result["co2_standing"] is True
    assert room.result["state"] == "air"
    assert room.result["reason"] == "co2"
    assert room.result["recommended"] is True
    assert room.result["available"] is True
    assert room.result["presence_minutes"] == pytest.approx(310, abs=5)

    # Known again: the estimate carries on from where it stood.
    room.step(occupied=True)
    assert room.result["co2_standing"] is False
    assert room.state["estimated_co2"] > held


def test_a_room_known_to_be_empty_still_loses_its_estimated_co2():
    room = _stuffy_by_estimate()
    asked = room.state["estimated_co2"]
    room.step(occupied=False)
    for _ in range(72):
        room.step(5)
    # Six hours of leaks in an empty room: that is known, and it counts.
    assert room.result["occupied"] is False
    assert room.result["co2_standing"] is False
    assert room.state["estimated_co2"] < asked - 500
    assert room.result["recommended"] is False
    assert room.result["state"] == "ok"


def test_a_standing_estimate_comes_back_from_storage_as_it_was():
    room = _stuffy_by_estimate()
    stored = json.loads(json.dumps(room.state))
    estimate = stored["estimated_co2"]
    assert stored["held"]["presence"]["value"] is True

    # Home Assistant was away for three hours and the presence sensor has
    # not reported yet: nothing says the room emptied meanwhile.
    room.state = stored
    assert room.step(180, occupied=None) == []
    assert room.result["occupied"] is None
    assert room.state["estimated_co2"] == estimate
    assert room.result["co2_standing"] is True
    assert room.result["state"] == "air"
    assert room.result["recommended"] is True
    # A short restart is a few missed readings: somebody was in, and is.
    room.state = json.loads(json.dumps(stored))
    room.now -= timedelta(minutes=180)
    room.step(2, occupied=None)
    assert room.result["occupied"] is True
    assert room.result["co2_standing"] is False
    assert room.state["estimated_co2"] > estimate


def test_an_airing_lowers_a_standing_estimate_whoever_is_in_the_room():
    room = _stuffy_by_estimate()
    for _ in range(4):
        room.step(5, occupied=None)
    assert room.result["co2_standing"] is True
    stood = room.state["estimated_co2"]

    room.step(window_open=True)
    for _ in range(15):
        room.step()
    # The open window is what lowers it, and that is no guess about people.
    assert room.result["co2_standing"] is False
    assert room.state["estimated_co2"] < stood - 300
    room.step(window_open=False)
    aired = room.state["estimated_co2"]
    # From the step the window is found closed nothing lowers it any more:
    # it stands at once, not a step later.
    assert room.result["co2_standing"] is True
    for _ in range(12):
        room.step(5)
    # Closed again: it stands where the airing left it.
    assert room.state["estimated_co2"] == aired
    assert room.result["co2_standing"] is True
    assert room.result["recommended"] is False
    # Nothing asks. The estimate that stands goes with the advice, so the
    # card and the sensor call the humidity fine and not the air.
    assert (room.result["state"], room.result["available"]) == ("ok", True)


def test_a_standing_estimate_never_says_the_air_is_fine():
    # Nobody is in this room and its humidity is fine.
    room = Room(co2=None, occupied=False)
    room.step()
    for _ in range(6):
        room.step(5)
    assert room.result["scores"].keys() >= {"co2", "humidity"}
    assert room.result["state"] == "ok"
    assert room.result["available"] is True

    # A few missed readings of the presence sensor change nothing.
    for _ in range(10):
        room.step(occupied=None)
    assert room.result["available"] is True
    assert room.result["co2_standing"] is False
    # Gone for longer: the humidity is still judged and fine, but nobody
    # knows who is in the room. The estimate that stands goes with the
    # advice, so the card and the sensor say that the humidity is fine and
    # not that the air is.
    room.step(occupied=None)
    assert room.result["co2_standing"] is True
    assert room.result["co2"] is not None
    assert room.result["state"] == "ok"
    assert room.result["recommended"] is False
    assert room.result["available"] is True
    for _ in range(24):
        room.step(5)
    assert (room.result["state"], room.result["available"], room.result["co2_standing"]) == ("ok", True, True)
    # Too humid: that it says as always, with the estimate next to it.
    room.step(humidity=78.0)
    assert room.result["state"] != "ok"
    assert room.result["available"] is True
    assert room.result["co2_standing"] is True
    room.step(humidity=50.0)
    assert (room.result["state"], room.result["co2_standing"]) == ("ok", True)
    # Known again: fine is fine.
    room.step(occupied=False)
    assert room.result["co2_standing"] is False
    assert room.result["available"] is True

    # With only a temperature next to the estimate nothing of the room is
    # judged, so there is no advice at all.
    warm = Room(co2=None, occupied=False, humidity=None, temperature=25.0)
    warm.step()
    for _ in range(12):
        warm.step(occupied=None)
    assert warm.result["scores"].keys() == {"co2", "cooling"}
    assert warm.result["co2_standing"] is True
    assert warm.result["available"] is False

    # A room that asked and is said to be aired: fresh as far as anyone
    # knows, which is still no verdict on its CO2.
    stuffy = _stuffy_by_estimate()
    for _ in range(4):
        stuffy.step(5, occupied=None)
    assert stuffy.result["state"] == "air"
    stuffy.state = mark_aired(stuffy.state, stuffy.now, stuffy.now.date().isoformat())
    stuffy.step()
    assert stuffy.result["recommended"] is False
    assert (stuffy.result["state"], stuffy.result["available"], stuffy.result["co2_standing"]) == ("ok", True, True)
    # Without a humidity next to it, it has no advice.
    bare = _stuffy_by_estimate(humidity=None)
    for _ in range(4):
        bare.step(5, occupied=None)
    assert bare.result["state"] == "air"
    bare.state = mark_aired(bare.state, bare.now, bare.now.date().isoformat())
    bare.step()
    assert (bare.result["co2_standing"], bare.result["available"]) == (True, False)


def test_a_room_whose_every_reading_is_gone_has_no_measurements():
    # A presence sensor is all this room has, and somebody was in it for hours.
    room = _stuffy_by_estimate(temperature=None, humidity=None)
    assert room.result["scores"].keys() == {"co2"}
    asked = room.state["estimated_co2"]

    # Its sensor goes offline. A few missed readings change nothing.
    for _ in range(10):
        room.step(occupied=None)
    assert room.result["state"] == "air"
    held = room.state["estimated_co2"]
    assert held > asked
    # After that the room has no measurements, like any room whose sensor is
    # offline: it does not go on asking on a number nothing can update, and
    # it does not say the air is fine.
    for _ in range(72):
        assert room.step(5) == []
        assert room.result["co2"] is None
        assert room.result["co2_estimated"] is False
        assert room.result["state"] == "unknown"
        assert room.result["recommended"] is False
        assert room.result["available"] is False
        # What was estimated is kept, and said to be.
        assert room.result["co2_standing"] is True
        assert room.state["estimated_co2"] == held
    # Online again: the estimate carries on from where it stood, so the room
    # asks again.
    room.step(occupied=True)
    assert room.result["co2_standing"] is False
    assert room.state["estimated_co2"] > held
    assert room.result["state"] == "air"
    assert room.result["available"] is True

    # An airing while it is offline still lowers what is kept.
    room.step(occupied=None)
    for _ in range(12):
        room.step(occupied=None)
    assert room.result["co2"] is None
    kept = room.state["estimated_co2"]
    room.step(window_open=True)
    for _ in range(20):
        room.step()
    assert room.state["estimated_co2"] < kept - 300
    assert room.result["airing"] is not None
    room.step(window_open=False)
    room.step(5)
    assert room.result["co2"] is None
    assert room.result["co2_standing"] is True

    # A room with a CO2 sensor that goes offline as a whole has no
    # measurements either, and its last reading is kept the same way.
    measured = Room(co2=1500.0, occupied=None)
    for _ in range(5):
        measured.step()
    assert measured.result["state"] == "air"
    for _ in range(11):
        measured.step(co2=None, temperature=None, humidity=None)
    assert measured.result["co2"] is None
    assert measured.result["co2_standing"] is True
    assert measured.state["estimated_co2"] == 1500
    assert measured.result["state"] == "unknown"
    assert measured.result["available"] is False
    # Back online while its CO2 is still quiet, as a sensor that warms up
    # is: the last reading is where the estimate stands, so the stuffy room
    # does not look fresh meanwhile.
    measured.step(temperature=20.5, humidity=50.0)
    assert (measured.result["co2"], measured.result["co2_standing"]) == (1500, True)
    assert (measured.result["state"], measured.result["reason"]) == ("air", "co2")

    # A humidity or a temperature alone is the room still reporting: the
    # estimate stands with its number, and the room goes on asking.
    for gone in ("temperature", "humidity"):
        partly = _stuffy_by_estimate(**{gone: None})
        for _ in range(12):
            partly.step(occupied=None)
        assert partly.result["co2"] is not None, gone
        assert (partly.result["co2_standing"], partly.result["state"]) == (True, "air"), gone


def test_a_co2_sensor_gone_quiet_is_no_fresh_air_in_a_room_nobody_is_known_to_be_in():
    # Stuffy by its own CO2 sensor, the window closed, the humidity fine, and
    # nothing tells who is in the room.
    room = Room(co2=1500.0, occupied=None)
    room.step()
    for _ in range(5):
        room.step()
    assert room.result["state"] == "air"
    assert room.result["reason"] == "co2"
    assert room.result["co2_estimated"] is False

    # The CO2 sensor stops; temperature and humidity go on. Its last reading
    # stands for ten minutes, as a reading.
    for _ in range(10):
        assert room.step(co2=None) == []
    assert room.result["co2_held"] is True
    # After that it is where the estimate stands: the room goes on asking,
    # for hours, and never says the air is fine.
    for _ in range(72):
        assert room.step(5) == []
        assert room.result["co2"] == 1500
        assert room.result["co2_held"] is False
        assert room.result["co2_estimated"] is True
        assert room.result["co2_standing"] is True
        assert room.result["state"] == "air"
        assert room.result["reason"] == "co2"
        assert room.result["recommended"] is True
        assert room.result["available"] is True
    # The sensor reports again: its reading is what counts.
    room.step(co2=1450.0)
    assert room.result["co2_estimated"] is False
    assert room.result["co2_standing"] is False
    assert room.state["estimated_co2"] is None

    # A sensor that stops in a room that was fresh: nothing asks, and the
    # estimate that stands keeps the air from being called fine.
    fresh = Room(co2=620.0, occupied=None)
    fresh.step()
    for _ in range(12):
        fresh.step(co2=None)
    assert fresh.result["co2"] == 620
    assert (fresh.result["state"], fresh.result["available"], fresh.result["co2_standing"]) == ("ok", True, True)
    # With nothing but a temperature next to it, the room has no advice.
    bare = Room(co2=620.0, occupied=None, humidity=None)
    bare.step()
    for _ in range(12):
        bare.step(co2=None)
    assert (bare.result["co2"], bare.result["co2_standing"], bare.result["available"]) == (620, True, False)


def test_an_airing_after_the_last_co2_reading_is_not_lost():
    def stuffy(**defaults):
        room = Room(co2=1500.0, occupied=None, **defaults)
        for _ in range(5):
            room.step()
        assert (room.result["state"], room.result["reason"]) == ("air", "co2")
        return room

    def aired(room):
        room.state = mark_aired(room.state, room.now, room.now.date().isoformat())

    # The CO2 sensor stops, and its last reading still stands in for it when
    # somebody says the room was aired: that reading is from before the
    # airing, so it counts at the first press.
    room = stuffy()
    room.step(co2=None)
    assert (room.result["co2"], room.result["co2_held"]) == (1500, True)
    aired(room)
    room.step()
    assert room.result["co2_held"] is False
    assert (room.result["co2"], room.result["co2_estimated"]) == (AIRED_CO2_PPM, True)
    assert room.result["state"] == "ok"
    # Nor does the old reading come back once its ten minutes are over.
    for _ in range(24):
        assert room.step(5) == []
        assert (room.result["co2"], room.result["state"]) == (AIRED_CO2_PPM, "ok")
    # What the sensor reads next is what counts, at once.
    room.step(co2=1300.0)
    assert (room.result["co2"], room.result["co2_estimated"]) == (1300, False)
    assert room.result["state"] == "air"
    # And a reading missed after that stands in again, as before.
    room.step(co2=None)
    assert (room.result["co2"], room.result["co2_held"]) == (1300, True)

    # Without an airing the reading stands for its ten minutes and is then
    # where the estimate stands.
    plain = stuffy()
    for _ in range(12):
        plain.step(co2=None)
    assert (plain.result["co2"], plain.result["co2_standing"], plain.result["state"]) == (1500, True, "air")
    # Aired after that: the same fresh start.
    aired(plain)
    plain.step()
    assert (plain.result["co2"], plain.result["state"]) == (AIRED_CO2_PPM, "ok")

    # The whole sensor offline: nothing is shown, but what is kept is
    # lowered by an airing all the same, whichever of the two went first.
    for hold in (3, 12):
        offline = stuffy()
        for _ in range(hold):
            offline.step(co2=None, temperature=None, humidity=None)
        aired(offline)
        for _ in range(12):
            offline.step()
        assert offline.result["co2"] is None, hold
        assert offline.result["available"] is False, hold
        assert offline.state["estimated_co2"] == AIRED_CO2_PPM, hold
        # Back online before its CO2 is: the room does not ask again with the
        # reading from before the airing.
        offline.step(temperature=20.5, humidity=50.0)
        assert (offline.result["co2"], offline.result["co2_standing"]) == (AIRED_CO2_PPM, True), hold
        assert offline.result["state"] == "ok", hold

    # A window contact that tells of the airing during the outage does the same.
    contact = stuffy()
    for _ in range(12):
        contact.step(co2=None, temperature=None, humidity=None)
    assert contact.state["estimated_co2"] == 1500
    contact.step(window_open=True)
    for _ in range(30):
        contact.step()
    contact.step(window_open=False)
    lowered = contact.state["estimated_co2"]
    assert lowered < 900
    contact.step(temperature=20.5, humidity=50.0)
    assert (contact.result["co2"], contact.result["co2_standing"]) == (round(lowered), True)
    assert contact.result["state"] == "ok"


def test_an_open_window_lowers_the_last_reading_of_a_quiet_co2_sensor_by_what_it_did():
    def stuffy(volume=120.0):
        # A large room: its air is replaced in about ten minutes.
        room = Room(co2=1500.0, occupied=None, co2_sensor=True, volume=volume)
        for _ in range(5):
            room.step()
        assert (room.result["state"], room.result["reason"]) == ("air", "co2")
        return room

    def restarted(room):
        # Home Assistant restarts: the room comes back from what was stored.
        room.state = normalise_room_state(json.loads(json.dumps(room.state)))

    def modelled(minutes, constant):
        return OUTDOOR_CO2_PPM + (1500 - OUTDOOR_CO2_PPM) * math.exp(-minutes / constant)

    closing = []

    def short_airing(quiet_for, restart=False, volume=120.0):
        """A window contact reports two minutes of airing, `quiet_for` minutes after the last reading."""
        room = stuffy(volume)
        for _ in range(quiet_for):
            room.step(co2=None)
        room.step(co2=None, window_open=True)
        shown = []
        for window_open in (True, False):
            if restart:
                restarted(room)
            constant = room.state["session"]["time_constant"]
            room.step(window_open=window_open)
            shown.append((room.result["co2"], room.result["co2_held"]))
        # At the step the window is found closed the number stands already,
        # so the card and the sensor do not call it a moving estimate for
        # the minute until the next step.
        closing.append((room.result["co2_standing"], _advice_value(room.result), room.result["co2_last_reading"]))
        finished = [event for event in room.events if event["type"] == "airing_finished"]
        assert [event["counted"] for event in finished] == [True]
        if restart:
            restarted(room)
        room.step()
        return room, constant, shown

    # Two minutes of airing do not make a stuffy room fresh: its number is
    # the last reading lowered by what two minutes of open window do, and
    # the room goes on asking. While the window is open the reading still
    # stands, as any reading missed during an airing does; from the step the
    # window is found closed the room has what the airing left of it.
    room, constant, shown = short_airing(quiet_for=1)
    assert 9 < constant < 12
    kept = room.result["co2"]
    # Still asking at the step the window closed, on a number that stands.
    assert closing[-1] == (True, "air", False)
    assert shown == [(1500, True), (kept, False)]
    assert kept == pytest.approx(modelled(2, constant), abs=1)
    assert AIRED_CO2_PPM + 500 < kept < 1450
    assert (room.result["state"], room.result["reason"]) == ("air", "co2")
    assert room.result["co2_held"] is False
    # No longer the last reading, but an estimate of a sensor that is quiet.
    assert (room.result["co2_standing"], room.result["co2_sensor_silent"], room.result["co2_last_reading"]) == (
        True, True, False
    )
    # It stays where the airing left it, also when its ten minutes are over.
    for _ in range(6):
        room.step(5)
        assert room.result["co2"] == kept
    # What the sensor reads next counts at once, and nothing of the airing
    # is left on that reading.
    room.step(co2=1400.0)
    assert (room.result["co2"], room.result["co2_estimated"]) == (1400, False)
    assert room.state["co2_seen"] == {"value": 1400.0, "at": room.now.isoformat()}

    # The same airing after the reading's ten minutes, when it is an estimate
    # already, leaves the same number: it does not matter which of the two
    # the open window found.
    later, _, shown = short_airing(quiet_for=12)
    assert [held for _, held in shown] == [False, False]
    assert later.result["co2"] == kept
    assert later.result["state"] == "air"
    # A restart in the middle of either changes nothing.
    for quiet_for in (1, 12):
        again, _, _ = short_airing(quiet_for=quiet_for, restart=True)
        assert again.result["co2"] == kept, quiet_for
        assert again.result["state"] == "air", quiet_for

    # The window opens a minute after the last reading and closes 9, 10, 11
    # or 15 minutes after it: the longer it was open, the lower the number
    # that is kept, also across the end of the reading's ten minutes.
    numbers = []
    for closed_at in (9, 10, 11, 15):
        room = stuffy()
        room.step(co2=None, window_open=True)
        constant = None
        for _ in range(closed_at - 2):
            room.step()
            constant = room.state["session"]["time_constant"]
        room.step(window_open=False)
        room.step()
        assert room.result["co2"] == pytest.approx(modelled(closed_at - 1, constant), abs=2), closed_at
        assert room.result["co2_held"] is False, closed_at
        numbers.append(room.result["co2"])
    assert numbers == sorted(numbers, reverse=True)
    assert len(set(numbers)) == 4
    # One minute more never brings the stuffy reading back.
    assert numbers[2] < numbers[1] < 1200

    # Mark as aired says the room is fresh, whatever a short airing left.
    room, _, _ = short_airing(quiet_for=1)
    room.state = mark_aired(room.state, room.now, room.now.date().isoformat())
    room.step()
    assert (room.result["co2"], room.result["state"]) == (AIRED_CO2_PPM, "ok")

    # In a small room the same two minutes do replace most of the air: the
    # room is done asking from the step the window closes, and nothing asks
    # again with the reading from before.
    small, constant, shown = short_airing(quiet_for=1, volume=41.6)
    assert constant < 4
    assert small.result["co2"] == pytest.approx(modelled(2, constant), abs=1)
    assert shown[1] == (small.result["co2"], False)
    assert small.result["state"] == "ok"
    assert small.kinds()[-1] == "airing_finished"
    # Fine on its humidity from that step on, the same a minute later: a
    # number that stands is never what calls the air fine.
    assert closing[-1] == (True, "humidity_fine", False)
    assert _advice_value(small.result) == "humidity_fine"


def test_who_is_in_the_room_goes_on_breathing_while_the_window_is_open():
    # The balance itself, in a small room in use whose air is replaced in an
    # hour: half an hour of that leaves 1500 ppm well above the 1200 that
    # asks, where the empty room is under it.
    assert _aired_co2(1500.0, 1.0, 40.0, 30.0, 60.0) == pytest.approx(1262, abs=1)
    assert _aired_co2(1500.0, 0.0, 40.0, 30.0, 60.0) == pytest.approx(1075, abs=1)
    # Nobody knows who is in: only the window counts. Nor without a volume.
    assert _aired_co2(1500.0, None, 40.0, 30.0, 60.0) == _aired_co2(1500.0, 0.0, 40.0, 30.0, 60.0)
    assert _aired_co2(1500.0, 1.0, 0.0, 30.0, 60.0) == _aired_co2(1500.0, 0.0, 40.0, 30.0, 60.0)
    # A window wide open hardly notices one person.
    assert 0 < _aired_co2(1500.0, 1.0, 40.0, 30.0, 5.0) - _aired_co2(1500.0, 0.0, 40.0, 30.0, 5.0) < 45

    def restarted(room):
        room.state = normalise_room_state(json.loads(json.dumps(room.state)))

    def slow_airing(occupied, quiet_for, restart=False):
        """Half an hour of a window on the tilt, `quiet_for` minutes after the CO2 sensor's last reading."""
        room = Room(co2=1500.0, occupied=occupied, co2_sensor=True, volume=40.0, outdoor=STILL, opening=TILTED)
        for _ in range(5):
            room.step()
        for _ in range(quiet_for):
            room.step(co2=None)
        room.step(co2=None, window_open=True)
        constant = room.state["session"]["time_constant"]
        # What the open window starts from: the reading while it still
        # stands, else the estimate that took over from it.
        start = room.state["estimated_co2"] or 1500.0
        people = None if occupied is None else float(occupied)
        seen = []
        # What the airing said along the way, and how the card showed it.
        room.said, room.shown = [], []
        for minute in range(1, 31):
            if restart:
                restarted(room)
            room.said += room.step()
            airing = room.result["airing"]
            room.shown.append((room.result["state"], airing["extended"], airing["remaining_minutes"]))
            lowered = room.state["co2_seen"].get("lowered")
            number = lowered if room.result["co2_held"] else room.state["estimated_co2"]
            # Minute by minute the balance of that window and who is in.
            assert number == pytest.approx(_aired_co2(start, people, 40.0, minute, constant), abs=1), minute
            seen.append((room.result["co2"], room.result["co2_held"]))
        assert room.state["session"]["time_constant"] == constant
        if restart:
            restarted(room)
        closing = room.step(window_open=False)
        # The minute until the window was found closed still counts.
        closed = room.state["estimated_co2"]
        assert closed == pytest.approx(_aired_co2(start, people, 40.0, 31, constant), abs=1)
        assert room.result["co2"] == round(closed)
        if restart:
            restarted(room)
        after = room.step()
        return room, constant, seen, closed, closing + after

    # Somebody is in the room, its CO2 sensor went quiet a minute ago and the
    # window goes on the tilt: the air is replaced in about an hour.
    used, constant, seen, used_closed, used_events = slow_airing(True, quiet_for=1)
    assert 55 < constant < 70
    # The reading stands on the card for its ten minutes, as always. What
    # the window and the person made of it meanwhile is where the estimate
    # goes on from, so the card then shows that balance and not a new start.
    assert seen[:8] == [(1500, True)] * 8
    assert [held for _, held in seen[8:]] == [False] * 22
    assert seen[8][0] == pytest.approx(_aired_co2(1500.0, 1.0, 40.0, 9, constant), abs=1)
    # The same airing of the same room with nobody in it.
    empty, _, _, empty_closed, empty_events = slow_airing(False, quiet_for=1)
    assert empty_closed == pytest.approx(OUTDOOR_CO2_PPM + (1500 - OUTDOOR_CO2_PPM) * math.exp(-31 / constant), abs=1)
    # One person keeps the room well above what the window alone leaves:
    # still stuffy, where the empty room is done asking.
    assert used_closed > empty_closed + 150
    assert used_closed > 1200 > empty_closed
    # The same number from the balance written out: the 19 litres of CO2 an
    # hour of one person in 40 m3, against what that window takes away.
    level = OUTDOOR_CO2_PPM + 0.019 / 40.0 * 1_000_000 / (60 / constant)
    assert used_closed == pytest.approx(level + (1500 - level) * math.exp(-31 / constant), abs=1)
    assert (used.result["state"], used.result["reason"]) == ("air", "co2")
    assert used_events == ["airing_finished", "airing_recommended"]
    assert empty.result["state"] == "ok"
    assert empty_events == ["airing_finished"]
    # Half an hour was planned for both, the longest there is. The empty
    # room is told that the time is over. The room in use is not: its
    # estimate still asks, so it was never called done before it asked
    # again. Its card says to keep the window open instead, and for about
    # how long: until the balance of that window and the person is under
    # where the room stops asking.
    assert empty.shown[28:] == [("airing", False, 1), ("aired_enough", False, 0)]
    assert empty.said == ["aired_enough"]
    balance = OUTDOOR_CO2_PPM + 475 * constant / 60
    assert 900 < balance < 1130

    assert used.shown[28] == ("airing", False, 1)
    assert used.shown[29][:2] == ("airing", True)
    assert 30 < used.shown[29][2] < 40
    assert used.said == []
    # Closed again, the room in use fills up and the empty one settles, each
    # by the balance of the closed room.
    assert used.state["estimated_co2"] == pytest.approx(
        co2_after_presence(used_closed, 1.0, 40.0, 1, CLOSED_AIR_CHANGES_PER_HOUR), abs=1
    )
    assert used.state["estimated_co2"] > used_closed > empty_closed > empty.state["estimated_co2"]
    # The sensor of both is still what is quiet, and neither number stands.
    for room in (used, empty):
        assert (room.result["co2_standing"], room.result["co2_sensor_silent"]) == (False, True)

    # The window opens after the reading's ten minutes, when the room has an
    # estimate already: the same balance from there.
    later, _, seen, later_closed, _ = slow_airing(True, quiet_for=12)
    assert [held for _, held in seen] == [False] * 30
    assert later_closed > 1200
    assert later.result["state"] == "air"
    assert later.shown[28] == ("airing", False, 1)
    assert later.shown[29][:2] == ("airing", True)
    assert 30 < later.shown[29][2] < 45
    assert later.said == []
    # A restart of Home Assistant at every step changes none of it.
    for occupied, quiet_for, expected in ((True, 1, used_closed), (False, 1, empty_closed), (True, 12, later_closed)):
        again, _, _, closed, _ = slow_airing(occupied, quiet_for=quiet_for, restart=True)
        assert closed == expected, (occupied, quiet_for)
        assert again.result["state"] == ("air" if occupied else "ok"), (occupied, quiet_for)
        assert again.said == ([] if occupied else ["aired_enough"]), (occupied, quiet_for)

    # Nobody ever knew who is in this room: the window is all that counts,
    # as for the empty room, and the number stands once it is closed.
    unknown, _, _, unknown_closed, _ = slow_airing(None, quiet_for=1)
    assert unknown_closed == empty_closed
    assert unknown.state["estimated_co2"] == unknown_closed
    assert unknown.result["co2_standing"] is True
    assert unknown.said == ["aired_enough"]


def test_a_slow_airing_of_a_room_in_use_is_done_when_its_estimate_stops_asking():
    # The same room in use behind its window on the tilt, with no CO2 reading
    # for a quarter of an hour: an estimate, and the longest time planned.
    room = Room(co2=1500.0, occupied=True, co2_sensor=True, volume=40.0, outdoor=STILL, opening=TILTED)
    for _ in range(5):
        room.step()
    for _ in range(12):
        room.step(co2=None)
    room.step(co2=None, window_open=True)
    assert room.result["airing"]["planned_minutes"] == 30
    constant = room.state["session"]["time_constant"]
    start = room.state["estimated_co2"]
    said = []
    # The minutes the card said were still to go, past the planned time.
    told = []
    for minute in range(1, 91):
        kinds = room.step()
        if kinds:
            said.append((minute, kinds, round(room.result["co2"])))
        airing = room.result["airing"]
        if room.result["state"] == "airing" and minute >= 30:
            # Past its time and still asking: kept open, and the card says
            # for about how long, with the person in the room counted.
            assert (airing["extended"], airing["timed"], airing["unreachable"]) == (True, False, False), minute
            assert room.result["co2"] >= 1130, minute
            told.append((minute, airing["remaining_minutes"]))
    # Told once, when the estimate came under where a room that asked keeps
    # asking: well past the half hour, and by the balance of that window
    # and the person in the room.
    assert [kinds for _, kinds, _ in said] == [["aired_enough"]]
    minute, _, co2 = said[0]
    assert 60 < minute < 70
    assert co2 == round(_aired_co2(start, 1.0, 40.0, minute, constant))
    assert 1120 <= co2 < 1130
    # The minutes it gave on the way were the ones it took: half an hour
    # more at the end of the planned half hour, counting down to one. An
    # empty room would have been told a third of that.
    assert told[0][0] == 30 and len(told) == minute - 30
    assert 30 <= told[0][1] <= 36
    for at, more in told:
        assert abs(at + more - minute) <= 1, (at, more)
    assert told[-1][1] == 1
    assert constant * math.log((_aired_co2(start, 1.0, 40.0, 30, constant) - 420) / (1130 - 420)) < 12
    # It is the clock that says so: an estimate never calls the air fresh.
    assert room.result["state"] == "aired_enough"
    assert (room.result["airing"]["timed"], room.result["airing"]["extended"]) == (True, False)
    # Closed now, the room is fine for a while: it does not ask again
    # straight after it was told it could close.
    assert room.step(window_open=False) == ["airing_finished"]
    assert room.result["state"] == "ok"
    quiet = 0
    while room.step() == []:
        quiet += 1
    assert room.kinds()[-1] == "airing_recommended"
    assert quiet > 20

    # The same window with one degree between inside and outside is too
    # slow for the room in use: one person and that window settle above
    # where the room stops asking, so no number of minutes gets it there.
    # The card says that, for as long as somebody is in, and never that the
    # time is over.
    warm = {**STILL, "temperature": 19.0, "mean_temperature": 19.0}
    slow = Room(co2=1500.0, occupied=True, co2_sensor=True, volume=40.0, outdoor=warm, opening=TILTED)
    for _ in range(5):
        slow.step()
    for _ in range(12):
        slow.step(co2=None)
    slow.step(co2=None, window_open=True)
    assert slow.result["airing"]["planned_minutes"] == 30
    slower = slow.state["session"]["time_constant"]
    assert slower > 95
    assert OUTDOOR_CO2_PPM + 475 * slower / 60 > 1200
    for minute in range(1, 61):
        assert slow.step() == [], minute
        airing = slow.result["airing"]
        assert slow.result["state"] == "airing"
        assert (airing["extended"], airing["unreachable"]) == (minute >= 30, minute >= 30), minute
        assert (airing["remaining_minutes"] is None) is (minute >= 30), minute
    # The person leaves: now the window can, and the card counts the minutes.
    assert slow.step(occupied=False) == []
    airing = slow.result["airing"]
    assert (airing["extended"], airing["unreachable"]) == (True, False)
    left = airing["remaining_minutes"]
    assert left == math.ceil(slower * math.log((slow.state["estimated_co2"] - 420) / (1130 - 420))) > 5
    for _ in range(left - 1):
        assert slow.step() == []
    assert slow.step() + slow.step() == ["aired_enough"]
    # A restart of Home Assistant in the middle of it says the same.
    again = Room(co2=1500.0, occupied=True, co2_sensor=True, volume=40.0, outdoor=warm, opening=TILTED)
    for _ in range(5):
        again.step()
    for _ in range(12):
        again.step(co2=None)
    again.step(co2=None, window_open=True)
    for minute in range(1, 41):
        again.state = normalise_room_state(json.loads(json.dumps(again.state)))
        again.step()
    assert (again.result["airing"]["extended"], again.result["airing"]["unreachable"]) == (True, True)

    # In the heating season the half hour is a limit: the window closes at
    # its end to keep the warmth in, and the room warms up before it asks.
    # A stuffier room on a colder day, where that window is still too slow.
    cold = {**STILL, "temperature": 12.0, "mean_temperature": 12.0}
    heated = Room(co2=2000.0, occupied=True, co2_sensor=True, volume=40.0, outdoor=cold, opening=TILTED, heating=True)
    for _ in range(5):
        heated.step()
    for _ in range(12):
        heated.step(co2=None)
    heated.step(co2=None, window_open=True)
    planned = heated.result["airing"]["planned_minutes"]
    assert heated.result["airing"]["limited_by"] in ("maximum", "temperature")
    said = []
    for _ in range(int(planned) + 1):
        said += heated.step()
    assert said == ["close_window"]
    assert (heated.result["state"], heated.result["close_reason"]) == ("close_window", "limit")
    assert heated.result["co2"] >= 1130
    assert heated.step(window_open=False) == ["airing_finished"]
    assert heated.result["state"] == "warming_up"


def measured_airing(opening, occupied, breathing, minutes, restart=False):
    """Replay a window in a room whose CO2 sensor reports, with `breathing` people in it."""
    room = Room(co2=1500.0, occupied=occupied, co2_sensor=True, volume=40.0, outdoor=STILL, opening=opening)
    room.step()
    room.step(window_open=True)
    constant = room.state["session"]["time_constant"]
    co2, shown, said = 1500.0, [], []
    for minute in range(1, minutes + 1):
        if restart:
            room.state = normalise_room_state(json.loads(json.dumps(room.state)))
        co2 = co2_after_presence(co2, breathing, 40.0, 1, 60 / constant)
        kinds = room.step(co2=co2)
        said += [(minute, kind) for kind in kinds]
        airing = room.result["airing"]
        shown.append((room.result["state"], airing["extended"], airing["unreachable"],
                      airing["remaining_minutes"], airing["replaced"], airing["replaced_from"]))
    return room, constant, co2, shown, said


def test_a_room_in_use_with_a_co2_sensor_says_what_its_window_did_and_can_do():
    # The window on the tilt, about an hour for the air of this room, and
    # somebody in it all the time. Half an hour was planned, the longest.
    room, constant, co2, shown, said = measured_airing(TILTED, True, 1.0, 45)
    assert 55 < constant < 70
    assert room.state["session"]["planned_minutes"] == 30
    # The bar shows the air the window replaced, minute by minute, not how
    # far the CO2 came down: after half an hour that is 38% and not 20%.
    for minute, (_, _, _, _, replaced, basis) in enumerate(shown, start=1):
        assert basis == "co2"
        assert replaced == pytest.approx(1 - math.exp(-minute / constant), abs=0.006), minute
    assert shown[29][4] == 0.38
    half_hour = co2_after_presence(1500.0, 1.0, 40.0, 30, 60 / constant)
    assert (1500 - half_hour) / (1500 - OUTDOOR_CO2_PPM) == pytest.approx(0.2, abs=0.01)
    # Until its time is up the card counts the planned minutes down.
    assert [(state, extended, unreachable, left) for state, extended, unreachable, left, _, _ in shown[:29]] == [
        ("airing", False, False, 30 - minute) for minute in range(1, 30)
    ]
    # From there it is not fresh, and with this person in it will not be:
    # the two settle at about 920 ppm, above the 700 that ends the airing.
    assert OUTDOOR_CO2_PPM + 475 * constant / 60 == pytest.approx(918, abs=2)
    assert [(state, extended, unreachable, left) for state, extended, unreachable, left, _, _ in shown[29:]] == [
        ("airing", True, True, None)
    ] * 16
    assert said == []
    # A restart of Home Assistant at every step shows the same.
    assert measured_airing(TILTED, True, 1.0, 45, restart=True)[3] == shown

    # The same readings where nobody knows who is in the room: the drop is
    # all there is. It is that of a window of more than two hours, and the
    # minutes are what such a window takes to where the airing is done.
    _, _, _, unknown, _ = measured_airing(TILTED, None, 1.0, 45)
    assert unknown[29][:3] == ("airing", True, False)
    drop = -30 / math.log((half_hour - 420) / 1080)
    assert 125 < drop < 140
    assert unknown[29][3] == math.ceil(drop * math.log((half_hour - 420) / 280))
    assert unknown[29][4:] == (0.2, "co2")

    # A window that is open wider gets there with the person in: the card
    # says how many minutes more, and those are the minutes it takes.
    wide = Opening(area_m2=0.5, height_m=1.2, count=1)
    room, constant, co2, shown, said = measured_airing(wide, True, 1.0, 45)
    assert 17 < constant < 21
    assert room.state["session"]["planned_minutes"] == 30
    assert shown[29][:3] == ("airing", True, False)
    assert said == [(30 + shown[29][3], "aired_enough")]
    assert 5 <= shown[29][3] <= 10
    for minute in range(30, 30 + shown[29][3]):
        assert shown[minute - 1][:4] == ("airing", True, False, 30 + shown[29][3] - minute), minute
    # The person leaves at the end of the planned time, and the readings
    # are those of the empty room from there: the minutes of the empty room.
    room = Room(co2=1500.0, occupied=True, co2_sensor=True, volume=40.0, outdoor=STILL, opening=wide)
    room.step()
    room.step(window_open=True)
    co2 = 1500.0
    for minute in range(1, 31):
        co2 = co2_after_presence(co2, 1.0, 40.0, 1, 60 / constant)
        room.step(co2=co2, occupied=minute < 30)
    airing = room.result["airing"]
    assert (airing["extended"], airing["unreachable"]) == (True, False)
    assert airing["remaining_minutes"] == pytest.approx(constant * math.log((co2 - 420) / 280), abs=1)


def test_a_window_that_is_opened_wider_gets_its_minutes_back():
    # The window on the tilt and somebody in the room: about an hour for
    # the air of this room, where half an hour was planned. From the end of
    # the half hour the card has no minutes and says to open the window
    # wider. No end was ever counted, and the room keeps that.
    room, constant, co2, shown, said = measured_airing(TILTED, True, 1.0, 45)
    assert 55 < constant < 70
    assert [row[:4] for row in shown[29:]] == [("airing", True, True, None)] * 16
    assert room.result["airing"]["open_wider"] is True
    assert room.state["session"]["fresh_by"] == {"minute": None, "people": 1.0, "late": True}
    opened_wider = co2
    assert opened_wider == pytest.approx(1202.24, abs=0.005)

    def wider(room, co2, last=58, lost=None, restart=False):
        """Go on from minute 45 behind a window that takes ten minutes for the air."""
        steps, kept, heard = [], [], []
        for minute in range(46, last + 1):
            co2 = co2_after_presence(co2, 1.0, 40.0, 1, 6.0)
            if minute == lost:
                # Home Assistant restarted: the readings of the last
                # minutes are gone, what the room stored is not.
                room.samples.clear()
            if restart or minute == lost:
                room.state = normalise_room_state(json.loads(json.dumps(room.state)))
            heard += [(minute, kind) for kind in room.step(co2=co2)]
            airing = room.result["airing"]
            steps.append(
                (room.result["state"], airing["unreachable"], airing["open_wider"], airing["remaining_minutes"])
            )
            kept.append(dict(room.state["session"]["fresh_by"]))
        return steps, kept, heard, co2

    # At minute 45 somebody does: from here the window takes ten minutes
    # for the air of the room.
    steps, kept, heard, co2 = wider(room, co2)
    # A card without minutes measures the window from the readings of the
    # last five minutes. For four minutes those still hold some of the
    # tilt, and the end they show comes earlier at every step. From there
    # they are all of the window as it is now and the end stays where it
    # is. The minutes come back once it has for three steps more: in a
    # draught the CO2 at a sensor dips for two or three minutes, and that
    # is no window opened wider.
    assert steps[:6] == [("airing", True, True, None)] * 6
    # Seven minutes after the window was opened wider: 6 minutes, as there
    # are, and one fewer at every step. The airing is done at minute 58.
    assert steps[6:12] == [("airing", False, False, left) for left in (6, 5, 4, 3, 2, 1)]
    assert steps[12] == ("aired_enough", False, False, 0)
    assert heard == [(58, "aired_enough")]
    assert co2 == pytest.approx(691, abs=1)
    # While it had no minutes the room kept that and no more: the fall of
    # the whole airing, most of it on the tilt, shows no window that ends
    # it once nearly all of the air is replaced.
    assert kept[:6] == [{"minute": None, "people": 1.0, "late": True}] * 6
    # With the minutes back it keeps the reading they came back with, the
    # one of minute 47, and the earliest end counted since: the ends that
    # were counted before were those of the tilt. The end of a step is the
    # latest of those of its reading and the three before it, so what is
    # kept follows three readings behind: one that dips brings nothing
    # forward.
    assert kept[6] == {"minute": 59.01, "people": 1.0, "since": [47.0, 1074.79]}
    assert [sorted(row) for row in kept[7:]] == [["minute", "people", "since"]] * 6
    assert all(row["since"] == [47.0, 1074.79] for row in kept[7:])
    assert [row["minute"] for row in kept[7:]] == [59.01, 58.72, 58.56, 58.46, 58.4, 58.4]
    # A restart of Home Assistant at every step shows the same, as long as
    # the readings of the last minutes are still there.
    again = measured_airing(TILTED, True, 1.0, 45, restart=True)[0]
    assert wider(again, opened_wider, restart=True)[:3] == (steps, kept, heard)
    # The room stores them with what it knows. Should they be lost all
    # the same, at minute 49 here, the card has no minutes until eight
    # minutes of new ones show the window: 1 minute at minute 57, and done
    # at 58 as before.
    lost = measured_airing(TILTED, True, 1.0, 45)[0]
    after, _, heard, _ = wider(lost, opened_wider, lost=49)
    assert after[:11] == [("airing", True, True, None)] * 11
    assert after[11] == ("airing", False, False, 1)
    assert heard == [(58, "aired_enough")]
    # Lost while the minutes are back, at minute 54, takes nothing away:
    # the reading they came back with is stored, and so is the minute the
    # card counts to. It goes on to that one, a minute less at every
    # step. For five minutes nothing new is said on the readings, which
    # have too few before them to tell a dip by: the airing is not done
    # at minute 58 but at 59, at the first reading with five minutes of
    # them behind it.
    back = measured_airing(TILTED, True, 1.0, 45)[0]
    after, _, heard, _ = wider(back, opened_wider, last=59, lost=54)
    assert after[:12] == steps[:12]
    assert after[12:] == [("airing", False, False, 1), ("aired_enough", False, False, 0)]
    assert heard == [(59, "aired_enough")]
    # A stored reading that cannot be read is none: the window is measured
    # from the start again, which is far from the end that was kept, and
    # the card is back at what to do about the window. With the bar: the
    # readings the room has show a window that ends the airing.
    for broken in ("soon", [45.0], [45.0, "x"], [45.0, 1202.24, 3.0], [True, 1202.24], None):
        unread = measured_airing(TILTED, True, 1.0, 45)[0]
        _, _, _, level = wider(unread, opened_wider, last=53)
        assert unread.result["airing"]["remaining_minutes"] == 5
        unread.state["session"]["fresh_by"]["since"] = broken
        unread.step(co2=co2_after_presence(level, 1.0, 40.0, 1, 6.0))
        airing = unread.result["airing"]
        assert (airing["unreachable"], airing["remaining_minutes"]) == (True, None), broken
        assert unread.state["session"]["fresh_by"] == {
            "minute": 59.01, "people": 1.0, "late": True, "settles": True,
        }, broken
    # While there are no minutes the card shows the bar when `settles`
    # says the airing ends once nearly all of the air is replaced. Not
    # here: the tilt was no such window, and by the time the readings
    # show the one that is, the minutes are back.
    bar = measured_airing(TILTED, True, 1.0, 45)[0]
    assert bar.result["airing"]["settles"] is False
    flags = []
    level = opened_wider
    for _ in range(6):
        level = co2_after_presence(level, 1.0, 40.0, 1, 6.0)
        bar.step(co2=level)
        flags.append((bar.result["airing"]["settles"], bar.result["airing"]["replaced"]))
    assert flags == [(False, 0.57), (False, 0.62), (False, 0.66), (False, 0.7), (False, 0.73), (False, 0.77)]
    # A window that had minutes before: a wide one, 19 minutes for the
    # air, in a room that started at 3000 ppm. At the half hour 26 minutes
    # are left, to the 57th minute. Then it is put on the tilt: the end
    # moves away, and once it has at four readings in a row, from minute
    # 38, the card has no minutes. At minute 45 the window is opened to
    # where it takes 20 minutes. Seven minutes later the minutes are
    # back, 18 of them where 17 are left, and the end the room
    # keeps is that of the window as it is now, the 76th minute: held
    # against the end of the first window they would be gone again at the
    # next step. An end that far off is the same end to within a quarter
    # of the minutes still to go, which is what brings them back a step
    # before the four ends lie within five minutes of each other.
    wide = Opening(area_m2=0.5, height_m=1.2, count=1)
    twice = Room(co2=3000.0, occupied=True, co2_sensor=True, volume=40.0, outdoor=STILL, opening=wide)
    twice.step()
    twice.step(window_open=True)
    first = twice.state["session"]["time_constant"]
    assert 17 < first < 21
    level, cards, ends, bars = 3000.0, {}, {}, []
    for minute in range(1, 70):
        rate = 60 / first if minute <= 30 else 1.0 if minute <= 45 else 3.0
        level = co2_after_presence(level, 1.0, 40.0, 1, rate)
        twice.step(co2=level)
        airing = twice.result["airing"]
        cards[minute] = (twice.result["state"], airing["unreachable"], airing["remaining_minutes"])
        ends[minute] = dict(twice.state["session"].get("fresh_by") or {})
        bars += [minute] if airing["settles"] else []
    assert [cards[minute] for minute in range(30, 38)] == [
        ("airing", False, left) for left in (26, 27, 28, 28, 29, 29, 29, 30)
    ]
    assert ends[37] == {"minute": 56.38, "people": 1.0}
    assert all(cards[minute] == ("airing", True, None) for minute in range(38, 52))
    # The fall of the wide half hour shows a window that ends the airing
    # once nearly all of the air is replaced, as the readings of the last
    # minutes did all along: the card has the bar from the step at which
    # it has no minutes. Ten minutes on the tilt is what the readings of
    # the last minutes take to show that this is no such window, and
    # once four of them in a row have, from minute 43, the bar is gone
    # and the room no longer keeps it. With the window opened again they
    # go along with the whole airing. Once they have at four steps in a
    # row the bar is back, until the minutes are.
    assert bars == [38, 39, 40, 41, 42, 50, 51]
    assert ends[38] == {"minute": 56.38, "people": 1.0, "late": True, "settles": True}
    assert ends[42] == {"minute": 56.38, "people": 1.0, "late": True, "settles": True}
    assert ends[43] == {"minute": 56.38, "people": 1.0, "late": True}
    assert ends[48] == {"minute": 56.38, "people": 1.0, "late": True}
    assert ends[51] == {"minute": 56.38, "people": 1.0, "late": True, "settles": True}
    assert ends[52] == {"minute": 75.47, "people": 1.0, "since": [47.0, 984.3]}
    assert [cards[minute] for minute in range(52, 58)] == [("airing", False, left) for left in (18, 17, 16, 15, 13, 12)]
    assert cards[69] == ("aired_enough", False, 0)


def test_the_minutes_past_the_planned_time_run_out_as_the_airing_ends():
    # Nobody in, and the window on the tilt: about an hour for the air of
    # this room, where half an hour was planned. The readings reach the 700
    # ppm that ends the airing after 85 minutes.
    room, constant, co2, shown, said = measured_airing(TILTED, False, 0.0, 86)
    assert 55 < constant < 70
    assert room.state["session"]["planned_minutes"] == 30
    assert constant * math.log(1080 / 280) == pytest.approx(84.8, abs=0.1)
    assert [(state, extended, unreachable, left) for state, extended, unreachable, left, _, _ in shown[:29]] == [
        ("airing", False, False, 30 - minute) for minute in range(1, 30)
    ]
    # From the end of the half hour the card says the minutes these readings
    # still take: 55, and one less every minute down to 1.
    assert [(state, extended, unreachable, left) for state, extended, unreachable, left, _, _ in shown[29:84]] == [
        ("airing", True, False, 85 - minute) for minute in range(30, 85)
    ]
    assert shown[29][3] == 55 and shown[83][3] == 1
    assert said == [(85, "aired_enough")]
    assert shown[84][0] == "aired_enough"
    # An empty room keeps no count to compare with: nobody adds to its air.
    assert "fresh_by" not in room.state["session"]
    # A restart of Home Assistant at every step shows the same.
    assert measured_airing(TILTED, False, 0.0, 86, restart=True)[3] == shown


def test_minutes_that_keep_ending_later_turn_into_what_to_do_about_the_window():
    # Two people behind a window that takes 19 minutes for the air of this
    # room. They and the window settle above the 700 ppm that ends the
    # airing. The presence sensor says that somebody is in, not how many,
    # and the minutes are counted for one.
    wide = Opening(area_m2=0.5, height_m=1.2, count=1)
    room, constant, co2, shown, said = measured_airing(wide, True, 2.0, 60)
    assert 17 < constant < 21
    assert OUTDOOR_CO2_PPM + 2 * 475 * constant / 60 == pytest.approx(719, abs=2)
    assert room.state["session"]["planned_minutes"] == 30
    # At the end of the half hour the count says 28 minutes, the 58th of
    # the airing. It hardly goes down from there: twenty-four minutes
    # later it says 20, the 74th.
    assert [left for _, _, _, left, _, _ in shown[29:54]] == [
        28, 28, 28, 27, 27, 26, 26, 25, 25, 25, 24, 24, 24, 23, 23, 23, 22, 22, 22, 22, 21, 21, 21, 21, 20,
    ]
    assert all(row[:3] == ("airing", True, False) for row in shown[29:54])
    # An end that moved more than five minutes away, also for a reading 15
    # ppm lower than the sensor gave, is not one the card goes on
    # promising. This one has at minute 52. Once it has at four readings
    # in a row, at minute 55, the card says what to do about the window:
    # a reading that sticks out above the others takes no minutes away.
    assert [row[:4] for row in shown[54:]] == [("airing", True, True, None)] * 6
    assert said == []
    # The room keeps the earliest end it counted, who it counted for, and
    # that the end has moved away from it. That end is the one of a reading
    # 15 ppm higher than the sensor gave at the half hour: the 62nd minute.
    # With that it keeps that the window leaves the CO2 in the range where
    # the air is fine: the two settle at 719 ppm, as the readings of the
    # three minutes before showed as well, and the bar says how far along
    # the airing is from the step at which the card has no minutes.
    assert [
        measured_airing(wide, True, 2.0, minutes)[0].state["session"]["fresh_by"] for minutes in (30, 54, 55, 56)
    ] == [
        {"minute": 61.72, "people": 1.0},
        {"minute": 61.72, "people": 1.0},
        {"minute": 61.72, "people": 1.0, "late": True, "settles": True},
        {"minute": 61.72, "people": 1.0, "late": True, "settles": True},
    ]
    assert room.state["session"]["fresh_by"] == {"minute": 61.72, "people": 1.0, "late": True, "settles": True}
    assert [
        measured_airing(wide, True, 2.0, minutes)[0].result["airing"]["settles"] for minutes in (30, 54, 55, 56, 60)
    ] == [False, False, True, True, True]
    # A restart of Home Assistant at every step shows the same.
    again, _, _, replayed, _ = measured_airing(wide, True, 2.0, 60, restart=True)
    assert replayed == shown
    assert again.state["session"]["fresh_by"] == room.state["session"]["fresh_by"]
    # Once the end has moved away, a reading that is a little lower does not
    # bring the minutes back: the last five minutes have to show a window
    # that gets there, as they do after it was opened wider, and have to
    # have shown it at each of the three minutes before as well. Readings
    # that go up and down would otherwise make the card change its mind
    # at every step.
    assert co2 == pytest.approx(751, abs=1)

    def next_reading(reading, late=True, settles=True):
        twin = measured_airing(wide, True, 2.0, 60)[0]
        twin.state["session"]["fresh_by"]["late"] = late
        twin.state["session"]["fresh_by"]["settles"] = settles
        twin.step(co2=reading)
        airing = twin.result["airing"]
        return airing["unreachable"], airing["remaining_minutes"], twin.state["session"]["fresh_by"]

    # 715 ppm at the next step, the 61st minute: for all the sensor says
    # the air could be at its 700. Still no minutes: the five minutes
    # before it showed no window that gets there, and one reading does not
    # make one. The card says what it says until the airing is done.
    settling = {"minute": 61.72, "people": 1.0, "late": True, "settles": True}
    assert next_reading(715.0) == (True, None, settling)
    # The same reading where the end had not moved away, or where what was
    # stored about that cannot be read. The CO2 did not fall to it: 36 ppm
    # in a minute, where the minute before took 2 off. The card goes on
    # with the minutes of the readings before it, 19, and not with the 6
    # of this one.
    assert room.samples[-2]["co2"] - room.samples[-1]["co2"] == pytest.approx(1.8, abs=0.05)
    for unset in (False, None, "yes", 1):
        assert next_reading(715.0, unset, False) == (False, 19, {"minute": 61.72, "people": 1.0}), unset
    # The bar stays for a reading that goes along with those of the last
    # minutes. Five minutes ago the sensor gave 759 ppm: 789 now is what
    # it may make of a room behind a window that ends the airing, and 790
    # is not, nor is anything above it. One such reading does not take
    # the bar back, nor do three in a row: a reading before them still
    # went along. At the fourth it is gone, and the room no longer keeps
    # it.
    assert room.samples[-5]["co2"] == pytest.approx(759, abs=1)
    assert next_reading(789.0) == (True, None, settling)
    for reading in (790.0, 970.0, 1000.0):
        assert next_reading(reading) == (True, None, settling), reading
        twin, bars = measured_airing(wide, True, 2.0, 60)[0], []
        for _ in range(5):
            twin.step(co2=reading)
            bars.append(twin.result["airing"]["settles"])
        assert bars == [True, True, True, False, False], reading
        assert twin.state["session"]["fresh_by"] == {"minute": 61.72, "people": 1.0, "late": True}, reading
    # Nothing is kept before the planned time is up.
    early = measured_airing(wide, True, 2.0, 29)[0]
    assert "fresh_by" not in early.state["session"]
    # A stored count that cannot be read is no count: the room starts one.
    for broken in ("soon", {"minute": "soon", "people": 1.0}, {"minute": None, "people": 1.0}, {"people": 1.0}):
        early.state["session"]["fresh_by"] = broken
        early.step(co2=co2_after_presence(1500.0, 2.0, 40.0, 30, 60 / constant))
        assert early.result["airing"]["remaining_minutes"] == 28
        assert early.state["session"]["fresh_by"] == {"minute": 61.72, "people": 1.0}
        early.now -= timedelta(minutes=1)
    # A reading that ends sooner does not bring the earliest end forward
    # by itself: it may be a dip in a draught. The card goes on with the
    # minutes it had, and the room keeps the end it had. Four of them in
    # a row are what the room reads: the card counts from them, the end
    # comes forward to the latest of theirs, and a later one after them
    # does not move it back.
    early.now += timedelta(minutes=1)
    assert early.samples[-1]["co2"] == pytest.approx(878, abs=1)
    for left in (27, 26, 25):
        early.step(co2=760.0)
        assert early.result["airing"]["remaining_minutes"] == left
        assert early.state["session"]["fresh_by"] == {"minute": 61.72, "people": 1.0}
    early.step(co2=760.0)
    assert early.result["airing"]["remaining_minutes"] == 9
    assert early.state["session"]["fresh_by"] == {"minute": 45.06, "people": 1.0}
    early.step(co2=775.0)
    assert early.result["airing"]["remaining_minutes"] == 12
    assert early.state["session"]["fresh_by"] == {"minute": 45.06, "people": 1.0}
    # One person behind that window is counted right: the minutes run out.
    alone, _, _, counted, heard = measured_airing(wide, True, 1.0, 45)
    assert not any(unreachable for _, _, unreachable, _, _, _ in counted)
    assert heard == [(30 + counted[29][3], "aired_enough")]
    # The two stay, and the window stays as it is. The card goes on saying
    # what to do about it, and the airing is done once the window has done
    # what it can: 95% of the air replaced, at minute 100, with 722 ppm in
    # the room. That is said once, with the reading as it is.
    longer, _, _, on, told = measured_airing(wide, True, 2.0, 105)
    assert [row[:4] for row in on[54:99]] == [("airing", True, True, None)] * 45
    assert [row[:4] for row in on[99:]] == [("aired_enough", False, False, 0)] * 6
    # All that time the bar fills up: from 86% at minute 55 to the 95%.
    assert [on[minute - 1][4] for minute in (55, 60, 75, 90, 99)] == [0.86, 0.88, 0.91, 0.94, 0.95]
    assert (on[98][4], on[99][4:]) == (0.95, (0.95, "co2"))
    assert told == [(100, "aired_enough")]
    done = measured_airing(wide, True, 2.0, 100)[0]
    assert done.events[-1] == {"type": "aired_enough", "measured": True}
    assert build_message("enough", {**done.result, "room_name": "Study"}, "en") == (
        "Study: aired enough",
        "CO2 is down to 722 ppm. You can close the window.",
    )
    # A step that counts nothing, such as a reading back above that of the
    # start, does not forget what was counted. Nor does one such reading
    # take the bar back.
    room.step(co2=1510.0)
    assert (room.result["airing"]["unreachable"], room.result["airing"]["remaining_minutes"]) == (True, None)
    assert room.state["session"]["fresh_by"] == {"minute": 61.72, "people": 1.0, "late": True, "settles": True}
    # Both leave. The count that was kept was for somebody in the room: it
    # goes, and the minutes are those of the readings of an empty room.
    for _ in range(3):
        co2 = co2_after_presence(co2, 0.0, 40.0, 1, 60 / constant)
        room.step(co2=co2, occupied=False)
        airing = room.result["airing"]
        assert (room.result["state"], airing["extended"], airing["unreachable"]) == ("airing", True, False)
        assert airing["remaining_minutes"] is not None
        assert "fresh_by" not in room.state["session"]


def paced_airing(paces, minutes, restart=False):
    """Replay a room with one person in it behind a window whose pace changes.

    `paces` are (the last minute, the air changes an hour up to there). Each
    row is the minute, the card (state, `unreachable`, the minutes left),
    `settles`, the share of the air that is replaced and what was told.
    """
    room = Room(co2=1500.0, occupied=True, co2_sensor=True, volume=40.0, outdoor=STILL, opening=TILTED)
    room.step()
    room.step(window_open=True)
    co2, rows = 1500.0, []
    for minute in range(1, minutes + 1):
        if restart:
            room.state = normalise_room_state(json.loads(json.dumps(room.state)))
        pace = next(pace for last, pace in paces if minute <= last)
        co2 = co2_after_presence(co2, 1.0, 40.0, 1, pace)
        kinds = room.step(co2=co2)
        airing = room.result["airing"]
        rows.append((
            minute,
            (room.result["state"], airing["unreachable"], airing["remaining_minutes"]),
            airing["settles"],
            airing["replaced"],
            kinds,
        ))
    return room, co2, rows


def test_the_bar_is_for_an_airing_that_ends_once_nearly_all_of_the_air_is_replaced():
    # One person behind a window that takes 40 minutes for the air of this
    # room: the two settle at 737 ppm, above the 700 that ends an airing.
    # From the end of the planned half hour the card has no minutes and
    # says what to do about the window.
    steady = [(999, 1.5)]
    room, co2, rows = paced_airing(steady, 121)
    assert room.state["session"]["planned_minutes"] == 30
    assert OUTDOOR_CO2_PPM + 475 * 40 / 60 == pytest.approx(737, abs=1)
    assert [row[1] for row in rows[:29]] == [("airing", False, 30 - minute) for minute in range(1, 30)]
    assert [row[1] for row in rows[29:119]] == [("airing", True, None)] * 90
    # The airing does end: once 95% of the air is replaced, at minute 120,
    # with 775 ppm in the room. From minute 33 the readings show that for
    # a reading 15 ppm higher as well. Once they have at four steps in a
    # row, at minute 36, the card has the bar, which fills up to that
    # end.
    assert [row[0] for row in rows if row[2]] == list(range(36, 120))
    assert [rows[minute - 1][3] for minute in (30, 36, 60, 90, 119)] == [0.53, 0.59, 0.78, 0.89, 0.95]
    assert rows[119][1:] == (("aired_enough", False, 0), False, 0.95, ["aired_enough"])
    assert co2_after_presence(1500.0, 1.0, 40.0, 120, 1.5) == pytest.approx(775, abs=1)
    assert [kinds for _, _, _, _, kinds in rows if kinds] == [["aired_enough"]]
    # A restart of Home Assistant at every step shows the same.
    assert paced_airing(steady, 121, restart=True)[2] == rows
    # The room keeps that the bar was shown, and holds it for a reading
    # that would not bring it by itself: the one of minute 32.
    kept = [paced_airing(steady, minutes)[0].state["session"]["fresh_by"] for minutes in (30, 35, 36)]
    assert kept == [
        {"minute": None, "people": 1.0, "late": True},
        {"minute": None, "people": 1.0, "late": True},
        {"minute": None, "people": 1.0, "late": True, "settles": True},
    ]
    for stored, held in ((True, True), (False, False), (None, False), ("yes", False), (1, False)):
        twin, level, _ = paced_airing(steady, 31)
        twin.state["session"]["fresh_by"]["settles"] = stored
        twin.step(co2=co2_after_presence(level, 1.0, 40.0, 1, 1.5))
        assert twin.result["airing"]["settles"] is held, stored
        assert twin.state["session"]["fresh_by"] == {
            "minute": None, "people": 1.0, "late": True, **({"settles": True} if held else {}),
        }, stored
    # After an hour the window is closed most of the way, to where it
    # takes 75 minutes. The CO2 goes up from there, to 1014 ppm in the
    # end. Six minutes later the readings no longer go along with the
    # bar. Once four in a row have not, at minute 69, it is gone, and it
    # stays away: the card says what it said, and this airing has no end
    # to show.
    room, co2, rows = paced_airing([(60, 1.5), (999, 0.8)], 140)
    assert OUTDOOR_CO2_PPM + 475 * 75 / 60 == pytest.approx(1014, abs=1)
    assert [row[0] for row in rows if row[2]] == list(range(36, 69))
    assert [row[1] for row in rows[29:]] == [("airing", True, None)] * 111
    assert co2 == pytest.approx(977, abs=1)
    assert room.state["session"]["fresh_by"] == {"minute": None, "people": 1.0, "late": True}
    # Closed less far, to where it takes 55 minutes and leaves 855 ppm:
    # the CO2 still falls, and it takes fourteen minutes to tell.
    room, co2, rows = paced_airing([(60, 1.5), (999, 60 / 55)], 140)
    assert OUTDOOR_CO2_PPM + 475 * 55 / 60 == pytest.approx(855, abs=1)
    assert [row[0] for row in rows if row[2]] == list(range(36, 74))
    assert [row[1] for row in rows[29:]] == [("airing", True, None)] * 111
    # A window that only just leaves the CO2 in the range where the air
    # is fine gets no bar: the one that takes 43 minutes leaves 759 ppm,
    # and the airing goes on for a quarter of an hour after 95% of the
    # air is replaced, until the CO2 is under the 785.
    room, co2, rows = paced_airing([(999, 1.4)], 146)
    assert OUTDOOR_CO2_PPM + 475 / 1.4 == pytest.approx(759, abs=1)
    assert not any(row[2] for row in rows)
    assert [row[1] for row in rows[29:144]] == [("airing", True, None)] * 115
    assert [row[1] for row in rows[144:]] == [("aired_enough", False, 0)] * 2
    assert [kinds for _, _, _, _, kinds in rows if kinds] == [["aired_enough"]]
    assert (60 / 1.4) * math.log(20) == pytest.approx(128.4, abs=0.05)
    assert rows[127][3] == 0.95
    assert co2 == pytest.approx(784, abs=1)


# What the CO2 sensor on the ceiling of a room in a home logged, a reading a
# minute, each with the number of readings before the fall that shows the
# window being opened: the room has no contact on it. In the draught of an
# open window the CO2 at the sensor dips by a hundred ppm or more for two
# or three minutes at a time, and comes back.
LOGGED = {
    # Two hours behind a window that leaves the CO2 above 800 ppm.
    "draught": (15, """
        1211 1209 1204 1204 1203 1201 1201 1201 1199 1198 1195 1193 1192 1182 1181 1181
        1131 1115 1127 1132 1135 1137 1122 1085 1034 1042 1042 986 950 956 1062 1081
        1093 1095 1098 1098 1102 1100 1104 1065 1066 1070 991 1014 1035 1044 1050 1048
        1040 1040 1042 1045 1051 983 985 1014 1047 1055 1056 1045 1006 873 851 855
        944 941 924 950 966 982 912 907 936 937 1029 1047 1020 954 964 970
        974 973 979 832 820 814 960 981 982 919 917 933 936 936 935 937
        940 953 976 980 988 993 993 887 802 926 948 1000 967 972 979 972
        804 930 988 1028 1035 1039 1042 1048 1053 1061 1023 1028 870 871 933 932
        976 1019 1051 1063 1088 1090 1073 948 953 856 899 901 1014 951 964 1037
        1058 1045 1043 1051 1087 1088
    """),
    # The same room on another day, for an hour and three quarters.
    "again": (12, """
        1187 1186 1183 1183 1178 1176 1174 1172 1173 1170 1168 1166 1165 1065 1073 994
        1061 1063 1073 1102 1102 1050 1074 1094 1100 1060 919 1038 1071 1075 1081 1071
        1073 1078 1087 1093 1094 1091 1088 1083 1088 1088 1094 1069 1067 1071 1081 1085
        1085 970 974 1017 1034 1040 1047 1050 987 999 934 987 1023 1025 1041 1045
        1071 1069 1068 1066 1061 1064 1063 1057 1041 1004 975 1004 1009 1018 990 991
        998 997 997 996 901 948 978 975 857 871 948 963 965 976 978 979
        850 806 870 834 885 897 885 911 911 839 903 954 950 946 946 946
        956 944 944 934 952 975 860
    """),
    # A window opened wide: the CO2 is under 700 ppm two minutes later.
    "wide": (15, """
        1097 1095 1098 1102 1106 1123 1199 1260 1277 1278 1279 1291 1321 1323 1317 1313
        1007 631 540 521 503 499 493 490 477 472 469 469 465 465 459
    """),
    # A room that was nearly fresh, and takes a quarter of an hour.
    "gentle": (13, """
        624 626 631 639 693 697 700 718 717 713 713 714 713 705 691 667
        660 657 647 633 628 629 634 634 633 628 590 577 569 564 565
    """),
}


def logged_airing(name):
    """Replay logged readings as those of a room of 40 m3 with somebody in it.

    The window opens at the first reading of the fall. Each row is the card
    a minute further into the airing, from there: the state, `unreachable`,
    the minutes left and `settles`.
    """
    before, logged = LOGGED[name]
    readings = [float(reading) for reading in logged.split()]
    room = Room(co2=readings[0], occupied=True, co2_sensor=True, volume=40.0, outdoor=STILL, opening=WINDOW)
    rows, told = [], []
    for index, co2 in enumerate(readings):
        kinds = room.step(co2=co2, window_open=index > before)
        told += [(index - before - 1, kind) for kind in kinds]
        if index > before:
            airing = room.result["airing"]
            rows.append((room.result["state"], airing["unreachable"], airing["remaining_minutes"], airing["settles"]))
    return room, rows, told


def test_readings_logged_in_a_draught_do_not_make_the_card_change_its_mind(monkeypatch):
    # Nine minutes were planned, and the card counts them down. The CO2
    # falls by 150 ppm in that time and then goes up and down between 800
    # and 1100 ppm for two hours: with somebody in, this window does not
    # get it down to where an airing is done.
    room, rows, told = logged_airing("draught")
    assert room.state["session"]["planned_minutes"] == 9
    assert len(rows) == 134
    assert rows[:9] == [("airing", False, 9 - minute, False) for minute in range(9)]
    assert min(float(reading) for reading in LOGGED["draught"][1].split()) > 800
    # From there the card says that too little fresh air comes in, at
    # every step: no minutes that come back in a dip and go with it, and
    # no bar. Nothing is told after the window opened.
    assert rows[9:] == [("airing", True, None, False)] * 125
    assert told == [(-16, "airing_recommended"), (0, "airing_started")]
    # The same on the other day, from the end of the 12 minutes planned.
    room, rows, told = logged_airing("again")
    assert room.state["session"]["planned_minutes"] == 12
    assert rows[:12] == [("airing", False, 12 - minute, False) for minute in range(12)]
    assert rows[12:] == [("airing", True, None, False)] * 94
    assert told == [(0, "airing_started")]

    # The three steps the minutes and the bar wait for are what does that.
    # A dip looks like a window that was opened wider for as long as it
    # lasts: with one step the card of the first day has minutes at nine
    # of its steps, in three runs of three, and the bar at three. With
    # two it still has minutes at three steps of that day and the bar at
    # three. The other day has neither.
    def comes_and_goes(name, steps):
        monkeypatch.setattr("custom_components.smarthomeshop.air_advice.RECENT_STEPS", steps)
        planned = logged_airing(name)[0].state["session"]["planned_minutes"]
        cards = logged_airing(name)[1]
        return (
            [minute for minute, card in enumerate(cards) if minute >= planned and card[2] is not None],
            [minute for minute, card in enumerate(cards) if card[3]],
        )

    assert comes_and_goes("draught", 1) == ([12, 13, 14, 46, 47, 48, 68, 69, 70], [9, 10, 11])
    assert comes_and_goes("draught", 2) == ([69, 70, 71], [13, 14, 15])
    assert comes_and_goes("again", 1) == comes_and_goes("again", 2) == ([], [])
    assert comes_and_goes("draught", 3) == comes_and_goes("again", 3) == ([], [])
    monkeypatch.undo()
    # An airing that does its work ends as it did: the wide window a
    # minute after it was opened, with the CO2 at 631 ppm, and the one
    # that takes its time when its 12 minutes are over, at 590 ppm.
    room, rows, told = logged_airing("wide")
    assert rows[0] == ("airing", False, 12, False)
    assert rows[1:] == [("aired_enough", False, 0, False)] * 14
    assert told == [(-10, "airing_recommended"), (0, "airing_started"), (1, "aired_enough")]
    room, rows, told = logged_airing("gentle")
    assert rows[:12] == [("airing", False, 12 - minute, False) for minute in range(12)]
    assert rows[12:] == [("aired_enough", False, 0, False)] * 5
    assert told == [(0, "airing_started"), (12, "aired_enough")]


def replayed(pace, minutes, people=1.0, offsets=None, every=None, change=None, timed=True, lost=None, down=()):
    """Replay an airing of a room of 40 m3 that starts at 1500 ppm, a minute at a time.

    The window is planned as one on the tilt: half an hour. The air of the
    room is replaced `pace` times an hour, or as `change` says: pairs of
    the last minute a pace holds for, and that pace. `people` are in it,
    of whom the room knows that somebody is. `offsets` is what the sensor
    read off at a minute, in ppm. With `every` the sensor reports once in
    that many minutes and the room reads its last value in between;
    `timed` says whether the room is told when it reported. At the minute
    `lost` Home Assistant restarts: the readings of the last minutes are
    gone, what the room stored is not. At the minutes in `down` it does
    not run: the room has no step, and the row of such a minute is that
    of the step before it.

    Each row is the card of a minute, from the first: the state,
    `unreachable`, the minutes left, `settles` and `tell_wider`.
    """
    room = Room(co2=1500.0, occupied=True, co2_sensor=True, volume=40.0, outdoor=STILL, opening=TILTED)
    room.step()
    room.step(window_open=True, **({"co2_reported": 0.0} if every and timed else {}))
    co2, held, reported, rows, told, waited = 1500.0, 1500.0, 0.0, [], [], 0
    for minute in range(1, minutes + 1):
        rate = pace if change is None else next(rate for last, rate in change if minute <= last)
        co2 = co2_after_presence(co2, people, 40.0, 1, rate)
        read, more = co2 + (offsets or {}).get(minute, 0.0), {}
        if every:
            if minute % every == 0:
                held, reported = read, float(minute)
            read = held
            if timed:
                more = {"co2_reported": reported}
        if minute in down:
            rows.append(rows[-1])
            waited += 1
            continue
        if minute == lost:
            room.samples.clear()
            room.state = normalise_room_state(json.loads(json.dumps(room.state)))
        told += [(minute, kind) for kind in room.step(waited + 1, co2=read, **more)]
        waited = 0
        airing = room.result["airing"]
        rows.append(
            (room.result["state"], airing["unreachable"], airing["remaining_minutes"], airing["settles"], airing["tell_wider"])
        )
    return room, rows, told


def turns(rows):
    """Return the minutes at which the card changes what it says, and what it says from there.

    What it says: the state, `unreachable`, whether it has minutes,
    `settles` and `tell_wider`.
    """
    changes, last = [], None
    for minute, (state, unreachable, left, settles, tell_wider) in enumerate(rows, start=1):
        says = (state, unreachable, left is not None, settles, tell_wider)
        if says != last:
            changes.append((minute, says))
            last = says
    return changes


# What the card says, as `turns` gives it.
COUNTING = ("airing", False, True, False, False)
TOO_LITTLE = ("airing", True, False, False, False)
TOO_LITTLE_TOLD = ("airing", True, False, False, True)
BAR = ("airing", True, False, True, False)
BAR_TOLD = ("airing", True, False, True, True)
DONE = ("aired_enough", False, True, False, False)
# No minutes, and no window that lets too little air in: keep it open.
WAITING = ("airing", False, False, False, False)


def test_a_dip_in_a_draught_leaves_the_minutes_of_an_airing_as_they_are():
    # One person behind a window that takes 30 minutes for the air of the
    # room. The two settle at 658 ppm, and the CO2 is at the 700 that ends
    # the airing after an hour and a half.
    assert OUTDOOR_CO2_PPM + 475 * 30 / 60 == 657.5
    room, plain, told = replayed(2.0, 100)
    assert room.state["session"]["planned_minutes"] == 30
    assert turns(plain) == [(1, COUNTING), (90, DONE)]
    assert told == [(90, "aired_enough")]
    # Past the planned half hour the card counts down to that, and the
    # room keeps the end of a reading 15 ppm higher.
    assert [plain[minute - 1][2] for minute in (29, 30, 35, 40, 60, 89)] == [1, 60, 55, 50, 30, 1]
    assert room.state["session"]["fresh_by"] == {"minute": 92.77, "people": 1.0}
    # A draught at the sensor: readings that are 60, 100, 150 or 300 ppm
    # lower for one, two or three minutes, from any of the ten minutes
    # after the half hour. The CO2 did not fall to them. The card says at
    # every step what it says without the dip: the same minutes, counting
    # down, and no window that lets too little air in once it is over.
    # The end the room keeps stays where it was.
    for by in (60.0, 100.0, 150.0, 300.0):
        for lasts in (1, 2, 3):
            for first in range(31, 41):
                dip = {first + step: -by for step in range(lasts)}
                room, rows, heard = replayed(2.0, 100, offsets=dip)
                assert rows == plain, (by, lasts, first)
                assert heard == told, (by, lasts, first)
                kept = room.state["session"]["fresh_by"]
                assert kept == {"minute": pytest.approx(92.77, abs=0.02), "people": 1.0}, (by, lasts, first)
    # The room stores its readings with what it knows, and has them back
    # after a restart of Home Assistant. Should they be lost all the
    # same, at minute 35 here, a dip has nothing before it to be told by.
    # For five minutes the card then says nothing new on a reading: it
    # goes on to the minute it was counting to, which the room stored.
    # By itself that changes nothing. Nor does a dip of one, two or three
    # minutes at any of the readings around it, however deep: the card
    # says at every step what it says without, and the end the room keeps
    # stays where it was.
    assert replayed(2.0, 100, lost=35)[1:] == (plain, told)
    assert 89 < replayed(2.0, 36, lost=35)[0].state["session"]["shown_by"] <= 90
    for by in (60.0, 100.0, 150.0, 300.0):
        for lasts in (1, 2, 3):
            for first in range(33, 43):
                dip = {first + step: -by for step in range(lasts)}
                room, rows, heard = replayed(2.0, 100, offsets=dip, lost=35)
                assert rows == plain, (by, lasts, first)
                assert heard == told, (by, lasts, first)
                kept = room.state["session"]["fresh_by"]
                assert kept == {"minute": pytest.approx(92.77, abs=0.02), "people": 1.0}, (by, lasts, first)
    # A breath at the sensor in those minutes is not counted from either:
    # readings that are 60, 130 or 300 ppm high for one, two or three
    # minutes. The card never says that too little fresh air comes in,
    # and the phones hear what they hear without. One case is left: a
    # breath of three minutes that ends where the five minutes do. The
    # room has the readings of it and three others, which is too few to
    # tell it by, as at the start of an airing: for four steps the card
    # counts 62 minutes down where 50 are left.
    more = {}
    for by in (60.0, 130.0, 300.0):
        for lasts in (1, 2, 3):
            for first in range(33, 43):
                breath = {first + step: by for step in range(lasts)}
                room, rows, heard = replayed(2.0, 100, offsets=breath, lost=35)
                assert turns(rows) == turns(plain), (by, lasts, first)
                assert heard == told, (by, lasts, first)
                kept = room.state["session"]["fresh_by"]
                assert kept == {"minute": pytest.approx(92.77, abs=0.05), "people": 1.0}, (by, lasts, first)
                if rows != plain:
                    more[by, lasts, first] = [
                        (minute, row[2], plain[minute - 1][2])
                        for minute, row in enumerate(rows, start=1)
                        if row != plain[minute - 1]
                    ]
    assert more == {(60.0, 3, 38): [(40, 62, 50), (41, 61, 49), (42, 60, 48), (43, 59, 47)]}
    # Home Assistant that does not run for a while leaves the same break
    # in what the room read, from two steps that it missed: three
    # minutes or longer between two readings. The readings from before
    # are there, and too old to hold the next ones against. A dip or a
    # breath at any of the seven readings after it changes nothing, and
    # neither does the break itself.
    for down in ((36, 37), (36, 37, 38, 39), tuple(range(36, 46)), tuple(range(36, 50))):
        back = down[-1] + 1
        for by in (0.0, -300.0, -100.0, 60.0, 130.0, 300.0):
            for lasts in (1, 2, 3):
                for first in range(back, back + 7):
                    off = {first + step: by for step in range(lasts)}
                    room, rows, heard = replayed(2.0, 100, offsets=off, down=down)
                    same = [
                        minute
                        for minute, row in enumerate(rows, start=1)
                        if minute not in down and row != plain[minute - 1]
                    ]
                    assert same == [], (down, by, lasts, first)
                    assert heard == told, (down, by, lasts, first)
    # One step that it missed is no break: the readings of the last
    # minutes are all there, and a dip after it is told as any other.
    room, rows, heard = replayed(2.0, 100, offsets={37: -150.0, 38: -150.0}, down=(36,))
    assert [row for minute, row in enumerate(rows, start=1) if minute != 36] == plain[:35] + plain[36:]
    assert heard == told
    # Behind a window that takes 20 minutes the airing is done at minute
    # 41, with the CO2 at 697 ppm. A dip does not end it sooner, though
    # every reading of it lies under the 700: it is done at the first
    # reading after the dip that says so. Until then the minutes are those
    # without the dip, to within one.
    room, plain, told = replayed(3.0, 50)
    assert told == [(41, "aired_enough")]
    assert [round(sample["co2"]) for sample in room.samples[-11:-8]] == [703, 697, 691]
    assert room.samples[-11]["minute"] == room.samples[-1]["minute"] - 10
    for by in (60.0, 100.0, 150.0, 300.0):
        for lasts in (1, 2, 3):
            for first in range(31, 41):
                dip = {first + step: -by for step in range(lasts)}
                room, rows, heard = replayed(3.0, 50, offsets=dip)
                done = max(41, first + lasts)
                assert heard == [(done, "aired_enough")], (by, lasts, first)
                assert [row[0] for row in rows] == ["airing"] * (done - 1) + ["aired_enough"] * (51 - done)
                for minute in range(30, 41):
                    row, same = rows[minute - 1], plain[minute - 1]
                    assert row[1] is False and abs(row[2] - same[2]) <= 1, (by, lasts, first, minute)


def test_a_dip_does_not_take_the_bar_of_an_airing_away():
    # One person behind a window that takes 40 minutes: the two settle at
    # 737 ppm, and the card has no minutes after the planned half hour.
    # From minute 36 it has the bar: the readings show an airing that is
    # done once nearly all of the air is replaced, at minute 120.
    assert OUTDOOR_CO2_PPM + 475 * 40 / 60 == pytest.approx(737, abs=1)
    room, plain, told = replayed(1.5, 125)
    assert turns(plain) == [(1, COUNTING), (30, TOO_LITTLE), (36, BAR), (40, BAR_TOLD), (120, DONE)]
    assert told == [(120, "aired_enough")]
    # Readings that are 60, 100 or 150 ppm lower for one, two or three
    # minutes change nothing of that at any step: no minutes that come and
    # go, and the bar stays. Also twenty minutes on, when the readings of
    # the dip are the oldest the room still has.
    assert SAMPLE_MINUTES == 20
    for by in (60.0, 100.0, 150.0):
        for lasts in (1, 2, 3):
            for first in (40, 45, 50, 60, 80, 100):
                dip = {first + step: -by for step in range(lasts)}
                room, rows, heard = replayed(1.5, 125, offsets=dip)
                assert rows == plain, (by, lasts, first)
                assert heard == told, (by, lasts, first)
    # Four low readings in a row are what a window gives that was opened
    # wider for that long and closed again: the card has minutes at the
    # fourth, 9 of them. The three readings after them stick out above
    # those four, and the card goes on counting down. At the fourth it
    # says again that too little fresh air comes in, without the bar
    # for as long as the room has the low readings.
    room, rows, heard = replayed(1.5, 125, offsets={50 + step: -100.0 for step in range(4)})
    assert turns(rows) == [
        (1, COUNTING), (30, TOO_LITTLE), (36, BAR), (40, BAR_TOLD),
        (53, COUNTING), (57, TOO_LITTLE), (67, TOO_LITTLE_TOLD), (71, BAR_TOLD), (120, DONE),
    ]
    assert [row[2] for row in rows[52:56]] == [9, 8, 7, 6]
    assert heard == told


def test_no_airing_ends_on_a_dip_and_one_that_is_done_stays_done():
    # One person behind a window that takes 20 minutes: done at minute 41.
    room, plain, told = replayed(3.0, 60)
    assert turns(plain) == [(1, COUNTING), (41, DONE)]
    assert told == [(41, "aired_enough")]
    # At minute 35 the room has 738 ppm. A reading that is 60, 150 or 300
    # ppm lower there lies under the 700 that ends an airing, and the CO2
    # did not fall to it: the airing goes on for one, two or three of
    # them, and ends where it does without them.
    assert co2_after_presence(1500.0, 1.0, 40.0, 35, 3.0) == pytest.approx(738.5, abs=0.05)
    for by in (60.0, 150.0, 300.0):
        for lasts in (1, 2, 3):
            room, rows, heard = replayed(3.0, 60, offsets={35 + step: -by for step in range(lasts)})
            assert turns(rows) == turns(plain), (by, lasts)
            assert heard == told, (by, lasts)
        # Four such readings in a row are what the room reads: the airing
        # is done at the fourth. It stays done after them, with 710 ppm in
        # the room: the air is fine, and the card does not go back to the
        # three minutes that were left.
        for lasts in (4, 5):
            room, rows, heard = replayed(3.0, 60, offsets={35 + step: -by for step in range(lasts)})
            assert turns(rows) == [(1, COUNTING), (38, DONE)], (by, lasts)
            assert heard == [(38, "aired_enough")], (by, lasts)
    assert plain[37][2] == 3
    assert co2_after_presence(1500.0, 1.0, 40.0, 39, 3.0) == pytest.approx(710, abs=1)
    # The readings of the last minutes are lost at minute 35, as when
    # Home Assistant restarts and cannot read what it stored. Nothing
    # tells a dip from a fall at the readings after it, and no airing
    # ends on one of the next five minutes: readings under the 700
    # there, with 738 ppm or less in the room, do not end it, however
    # many of the five they are. The airing is done at minute 41, as
    # without. In one case later, and never sooner: two readings as low
    # as outdoor air right where the others were lost are the first the
    # room has, and the ones after them look like a rise that stopped.
    assert replayed(3.0, 60, lost=35)[1:] == (plain, told)
    later = {}
    for by in (60.0, 100.0, 300.0):
        for first in (35, 36, 37, 38, 39):
            for lasts in range(1, 41 - first):
                low = {first + step: -by for step in range(lasts)}
                room, rows, heard = replayed(3.0, 60, offsets=low, lost=35)
                (start, counting), (done, said) = turns(rows)
                assert (start, counting, said) == (1, COUNTING, DONE), (by, first, lasts)
                assert heard == [(done, "aired_enough")], (by, first, lasts)
                if done != 41:
                    later[by, first, lasts] = done
    assert later == {(300.0, 35, 2): 43}
    # Six low readings from there on are all the room has read by then,
    # and where it is: done at the sixth.
    room, rows, heard = replayed(3.0, 60, offsets={35 + step: -100.0 for step in range(6)}, lost=35)
    assert turns(rows) == [(1, COUNTING), (40, DONE)]
    assert heard == [(40, "aired_enough")]
    # Lost a minute before the airing is done, it is done at minute 45,
    # at the first reading with five minutes of them behind it: the card
    # counts its last minute until then. Lost a minute after, it stays
    # done.
    room, rows, heard = replayed(3.0, 60, lost=40)
    assert turns(rows) == [(1, COUNTING), (45, DONE)]
    assert [row[2] for row in rows[39:45]] == [1, 1, 1, 1, 1, 0]
    assert heard == [(45, "aired_enough")]
    assert replayed(3.0, 60, lost=42)[1:] == (plain, told)
    # The same after a while in which Home Assistant did not run, from
    # minute 38 to 43: done at minute 49, whatever the first reading
    # after it is.
    for by in (0.0, -150.0, 150.0):
        room, rows, heard = replayed(3.0, 60, offsets={44: by}, down=range(38, 44))
        assert turns(rows) == [(1, COUNTING), (49, DONE)], by
        assert heard == [(49, "aired_enough")], by
    # Done, and readings that come back up: the card stays where it is
    # until the CO2 lies at the 800 ppm where the range of fine air ends,
    # or above it, at four readings in a row. One, two or three that
    # stick out above the others change nothing, however far they do.
    assert AirSettings().co2_good == 800
    assert [round(sample["co2"]) for sample in replayed(3.0, 43)[0].samples[-2:]] == [691, 686]
    for higher in (
        {42: 40.0}, {42: 40.0, 43: 80.0}, {43: 98.0}, {43: 100.0}, {43: 130.0}, {43: 300.0},
        {43: 130.0, 44: 130.0, 45: 130.0}, {42: 300.0, 43: 300.0, 44: 300.0},
    ):
        room, rows, heard = replayed(3.0, 60, offsets=higher)
        assert (rows, heard) == (plain, told), higher
    # Four readings in a row that are 130 ppm high, from 816 down to 801:
    # the room is aired again at the fourth, and done at the next reading
    # under the 800. The phones heard it once. Four that are 111 ppm high
    # start at 802 and have 797 for their second: the airing stays done.
    assert [round(co2_after_presence(1500.0, 1.0, 40.0, minute, 3.0) + 130) for minute in (43, 46)] == [816, 801]
    room, rows, heard = replayed(3.0, 60, offsets={43 + step: 130.0 for step in range(4)})
    assert turns(rows) == [(1, COUNTING), (41, DONE), (46, TOO_LITTLE), (47, DONE)]
    assert heard == told
    assert [round(co2_after_presence(1500.0, 1.0, 40.0, minute, 3.0) + 111) for minute in (42, 43)] == [802, 797]
    room, rows, heard = replayed(3.0, 60, offsets={42 + step: 111.0 for step in range(4)})
    assert (turns(rows), heard) == (turns(plain), told)
    # Readings lost after the airing is done, at minute 46, or Home
    # Assistant that did not run from minute 43 to 45: the card stays
    # done through the five minutes after it, whatever the readings
    # are. Six that are 150 ppm high from there are what the room reads,
    # and take it back at the sixth: with the bar where they are all the
    # room has, and without where the readings from before say that the
    # CO2 came back up. The phones heard it once.
    for break_, again in (({"lost": 46}, BAR), ({"down": (43, 44, 45)}, TOO_LITTLE)):
        for lasts in (1, 2, 3, 4, 5):
            high = {46 + step: 150.0 for step in range(lasts)}
            room, rows, heard = replayed(3.0, 60, offsets=high, **break_)
            assert (turns(rows), heard) == (turns(plain), told), (break_, lasts)
        room, rows, heard = replayed(3.0, 60, offsets={46 + step: 150.0 for step in range(6)}, **break_)
        assert turns(rows) == [(1, COUNTING), (41, DONE), (51, again), (52, DONE)], break_
        assert heard == told, break_


def test_the_dips_logged_in_a_draught_do_not_end_an_airing_early():
    # What the sensor read under its own trend on the logged day: each
    # reading less the median of the eleven around it. 38 of the 134 lie
    # more than 15 ppm under it, 26 more than 45 ppm, and the lowest 175.
    before, logged = LOGGED["draught"]
    readings = [float(reading) for reading in logged.split()][before + 1:]
    dips = {
        30 + index: min(0.0, reading - statistics.median(readings[max(0, index - 5): index + 6]))
        for index, reading in enumerate(readings)
    }
    assert (len(dips), sum(dip < -15 for dip in dips.values()), sum(dip < -45 for dip in dips.values())) == (134, 38, 26)
    assert min(dips.values()) == -175
    # Laid over an airing that gets there, from its 30th minute. Behind
    # the window of 20 minutes the readings of minute 41, 42 and 43 are
    # 56, 92 and 86 ppm low: the airing is done at the first one after
    # them, three minutes later than without, and stays done.
    assert [dips[minute] for minute in (40, 41, 42, 43, 44)] == [0, -56, -92, -86, 0]
    room, rows, told = replayed(3.0, 60, offsets=dips)
    assert turns(rows) == [(1, COUNTING), (44, DONE)]
    assert told == [(44, "aired_enough")]
    # Behind the window of 30 minutes the room is at 709 ppm at minute 84,
    # and its reading is 29 ppm low: no further than two readings may be
    # off between them, and so a reading of the room. The airing is done
    # there, six minutes before the room is at the 700, and stays done
    # through the readings that follow, which go up and down.
    assert [dips[minute] for minute in (83, 84, 85, 86, 87, 88)] == [0, -29, -43, -18, -27, 0]
    assert 2 * 15 > 29
    room, rows, told = replayed(2.0, 100, offsets=dips)
    assert turns(rows) == [(1, COUNTING), (84, DONE)]
    assert told == [(84, "aired_enough")]
    # Behind the window of 40 minutes the card says what it says without
    # them, the bar two minutes sooner, and the airing ends where it does.
    room, rows, told = replayed(1.5, 125, offsets=dips)
    assert turns(rows) == [(1, COUNTING), (30, TOO_LITTLE), (34, BAR), (40, BAR_TOLD), (120, DONE)]
    assert told == [(120, "aired_enough")]


def test_readings_that_stick_out_above_the_others_change_nothing_of_what_the_card_says():
    # A breath at the sensor, or a door that lets the air of the next room
    # in: readings that are 60, 100 or 150 ppm higher for one, two or
    # three minutes, from any of the ten minutes after the planned half
    # hour. The CO2 did not rise to them.
    def spikes(firsts=range(31, 41)):
        for by in (60.0, 100.0, 150.0):
            for lasts in (1, 2, 3):
                for first in firsts:
                    yield (by, lasts, first), {first + step: by for step in range(lasts)}

    # Behind the window of 30 minutes the card says at every step what it
    # says without them: the same minutes, counting down to the 90th, and
    # no window that lets too little air in. The end the room keeps stays
    # where it was. The same later in the airing.
    room, plain, told = replayed(2.0, 100)
    assert (turns(plain), told) == ([(1, COUNTING), (90, DONE)], [(90, "aired_enough")])
    for case, spike in (*spikes(), *spikes(range(45, 88, 3))):
        room, rows, heard = replayed(2.0, 100, offsets=spike)
        assert rows == plain, case
        assert heard == told, case
        assert room.state["session"]["fresh_by"] == {"minute": pytest.approx(92.77, abs=0.03), "people": 1.0}, case
    # The same at the first step past the planned half hour, where no end
    # is kept yet, and in the two minutes before it, for readings that
    # are as much lower as well.
    for by in (-150.0, -100.0, -60.0, 60.0, 100.0, 150.0):
        for lasts in (1, 2, 3):
            for first in (28, 29, 30):
                room, rows, heard = replayed(2.0, 100, offsets={first + step: by for step in range(lasts)})
                assert (rows, heard) == (plain, told), (by, lasts, first)
    # A reading that is up to 30 ppm higher is one the room may have read:
    # no further off than two readings may be between them. The card
    # counts from it as it reads for as long as it lasts, three minutes
    # more for 15 ppm and six for 30, and says nothing else.
    for by, more in ((15.0, 3), (30.0, 6)):
        for lasts in (1, 2, 3):
            for first in (31, 34, 37, 40, 45):
                bump = {first + step: by for step in range(lasts)}
                room, rows, heard = replayed(2.0, 100, offsets=bump)
                differ = [minute for minute, row in enumerate(rows, start=1) if row != plain[minute - 1]]
                assert differ == sorted(bump), (by, lasts, first)
                for minute in differ:
                    was = plain[minute - 1]
                    assert rows[minute - 1] == (was[0], was[1], was[2] + more, was[3], was[4]), (by, lasts, first)
                assert heard == told, (by, lasts, first)
    # Behind the window of 20 minutes the airing is done at minute 41,
    # with the CO2 at 697 ppm. Up to there the card counts as it does
    # without them. Where the reading of that minute is one of them, the
    # airing is done at the first one after: no reading says before that
    # that the room is there.
    room, plain, told = replayed(3.0, 60)
    assert (turns(plain), told) == ([(1, COUNTING), (41, DONE)], [(41, "aired_enough")])
    for case, spike in spikes():
        room, rows, heard = replayed(3.0, 60, offsets=spike)
        done = max(41, case[2] + case[1])
        assert rows[:40] == plain[:40], case
        assert [row[:3] for row in rows[40:done - 1]] == [("airing", False, 1)] * (done - 41), case
        assert turns(rows) == [(1, COUNTING), (done, DONE)], case
        assert heard == [(done, "aired_enough")], case
    # Behind the window of 40 minutes the card has no minutes after the
    # half hour and says that too little fresh air comes in, from minute
    # 40 to the phones as well, until the airing is done at minute 120.
    # None of that changes. The bar is first shown once the readings
    # have shown its end at four steps in a row, at minute 36: a reading
    # that sticks out is not one of those, and the bar comes as many
    # minutes later as there are of them, and stays.
    room, plain, told = replayed(1.5, 125)
    assert turns(plain) == [(1, COUNTING), (30, TOO_LITTLE), (36, BAR), (40, BAR_TOLD), (120, DONE)]
    first_shown = set()
    for case, spike in spikes():
        room, rows, heard = replayed(1.5, 125, offsets=spike)
        assert [(*row[:3], row[4]) for row in rows] == [(*row[:3], row[4]) for row in plain], case
        assert heard == told, case
        bar = [minute for minute, row in enumerate(rows, start=1) if row[3]]
        assert bar == list(range(bar[0], 120)), case
        assert 36 <= bar[0] <= 36 + case[1], case
        first_shown.add(bar[0])
    assert first_shown == {36, 37, 38, 39}
    # Once it is shown, such readings leave the card as it is at every
    # step: also twenty minutes on, when they are the oldest the room
    # still has.
    for case, spike in spikes((40, 45, 50, 60, 80, 100)):
        room, rows, heard = replayed(1.5, 125, offsets=spike)
        assert (rows, heard) == (plain, told), case


def test_the_readings_logged_in_a_draught_leave_an_airing_that_gets_there_as_it_is():
    # What the sensor read off its own trend on the logged day, either
    # way: each reading less the median of the eleven around it. 66 of the
    # 134 lie more than 15 ppm from it and 36 more than 45 ppm. Above it
    # are 28 and 10 of those, the highest by 83 ppm.
    before, logged = LOGGED["draught"]
    readings = [float(reading) for reading in logged.split()][before + 1:]
    off = {
        30 + index: reading - statistics.median(readings[max(0, index - 5): index + 6])
        for index, reading in enumerate(readings)
    }
    high = {minute: max(0.0, by) for minute, by in off.items()}
    assert (len(off), sum(abs(by) > 15 for by in off.values()), sum(abs(by) > 45 for by in off.values())) == (134, 66, 36)
    assert (sum(by > 15 for by in high.values()), sum(by > 45 for by in high.values()), max(high.values())) == (28, 10, 83)

    def laid_over(pace, minutes, offsets):
        plain = replayed(pace, minutes)[1]
        room, rows, told = replayed(pace, minutes, offsets=offsets)
        apart = [
            abs(row[2] - same[2])
            for row, same in zip(rows, plain)
            if row[2] is not None and same[2] is not None
        ]
        return turns(rows), told, max(apart)

    # Laid over an airing that gets there, from its 30th minute, the card
    # counts down to the end at every step and never says that too little
    # fresh air comes in. Behind the window of 20 minutes the high
    # readings change nothing of when the airing is done, minute 41. With
    # the low ones as well it is done three minutes later: the readings
    # of minute 41, 42 and 43 are 56, 92 and 86 ppm low. The minutes are
    # those without them to within two.
    assert laid_over(3.0, 60, high) == ([(1, COUNTING), (41, DONE)], [(41, "aired_enough")], 2)
    assert laid_over(3.0, 60, off) == ([(1, COUNTING), (44, DONE)], [(44, "aired_enough")], 2)
    # Behind the window of 30 minutes the room is at the 700 at minute
    # 90. The readings of minute 88, 89 and 90 are 65, 83 and 50 ppm high:
    # the airing is done at the first one after them.
    assert [high[minute] for minute in (87, 88, 89, 90, 91)] == [0, 65, 83, 50, 0]
    assert laid_over(2.0, 100, high)[:2] == ([(1, COUNTING), (91, DONE)], [(91, "aired_enough")])
    # With the low ones as well, those of minute 84 to 87 are 29, 43, 18
    # and 27 ppm low, after two that were high. Four in a row are what
    # the room reads: the airing is done at the fourth, three minutes
    # before the room is at the 700, and stays done through the readings
    # that follow, which go up and down.
    assert [off[minute] for minute in range(82, 89)] == [29, 41, -29, -43, -18, -27, 65]
    assert co2_after_presence(1500.0, 1.0, 40.0, 87, 2.0) == pytest.approx(704, abs=1)
    assert laid_over(2.0, 100, off)[:2] == ([(1, COUNTING), (87, DONE)], [(87, "aired_enough")])
    # In between the minutes are those without them to within ten: three
    # readings in a row that drift up to 41 ppm high show a slower window
    # for as long, 17 minutes at minute 83 where 7 are left.
    assert laid_over(2.0, 100, high)[2] == laid_over(2.0, 100, off)[2] == 10
    assert replayed(2.0, 100, offsets=off)[1][82][:3] == ("airing", False, 17)
    # Behind the window of 40 minutes the card says what it says without
    # them from the half hour to the end, the bar four minutes later.
    for offsets in (high, off):
        room, rows, told = replayed(1.5, 125, offsets=offsets)
        assert turns(rows) == [(1, COUNTING), (30, TOO_LITTLE), (40, BAR_TOLD), (120, DONE)]
        assert told == [(120, "aired_enough")]


def test_a_value_the_sensor_did_not_report_again_is_no_new_reading():
    def sample(minute, co2, reported):
        return {"minute": minute, "co2": co2, "co2_reported": reported}

    # The window opened at minute 100. A sensor that reports at every step
    # gives a reading a step, each at its minute of the airing.
    steps = [sample(100.0 + step, 900.0 - 10 * step, 100.0 + step) for step in range(4)]
    assert _co2_readings(steps, 100.0) == [(0.0, 900.0), (1.0, 890.0), (2.0, 880.0), (3.0, 870.0)]
    # Only those since the window opened, and none without a CO2.
    assert _co2_readings(steps, 101.5) == [(0.5, 880.0), (1.5, 870.0)]
    assert _co2_readings([*steps, sample(104.0, None, None)], 102.0) == [(0.0, 880.0), (1.0, 870.0)]
    assert _co2_readings([], 100.0) == []
    # A value that is still the one of the report before is no new
    # reading. The last report is that of now: it is the latest reading,
    # at the minute of now.
    held = [
        sample(100.0, 900.0, 100.0), sample(101.0, 900.0, 100.0),
        sample(102.0, 880.0, 102.0), sample(103.0, 880.0, 102.0),
    ]
    assert _co2_readings(held, 100.0) == [(0.0, 900.0), (3.0, 880.0)]
    assert _co2_readings(held[:3], 100.0) == [(0.0, 900.0), (2.0, 880.0)]
    # Asked for as it was first read, it stays at the step that had it.
    assert _co2_readings(held, 100.0, False) == [(0.0, 900.0), (2.0, 880.0)]
    # A report from before the window opened that the room still reads is
    # the first reading of the airing.
    assert _co2_readings([sample(99.0, 900.0, 99.0), *held[:1]], 100.0) == [(0.0, 900.0)]
    assert _co2_readings([sample(99.0, 900.0, 100.0), *held[:2]], 100.0) == [(1.0, 900.0)]
    # A value that changed is a reading, also where the time of the
    # report did not: the room read something new.
    assert _co2_readings([sample(100.0, 900.0, 100.0), sample(101.0, 890.0, 100.0)], 100.0) == [
        (0.0, 900.0), (1.0, 890.0),
    ]
    # The same value reported anew is a reading, and so is every step
    # where nothing says when the sensor reported.
    assert _co2_readings([sample(100.0, 900.0, 100.0), sample(101.0, 900.0, 101.0)], 100.0) == [
        (0.0, 900.0), (1.0, 900.0),
    ]
    assert _co2_readings([sample(100.0, 900.0, None), sample(101.0, 900.0, None)], 100.0) == [
        (0.0, 900.0), (1.0, 900.0),
    ]

    # A window on the tilt that is opened wide at minute 45, with a sensor
    # that reports every minute: the minutes are back at minute 52, once
    # three readings before showed the same end, and the airing is done at
    # minute 58. Told when it reported or not, the room counts the same.
    wide = ((45, 1.0), (999, 6.0))
    room, each, told = replayed(None, 70, change=wide)
    assert turns(each) == [(1, COUNTING), (30, TOO_LITTLE), (40, TOO_LITTLE_TOLD), (52, COUNTING), (58, DONE)]
    assert told == [(58, "aired_enough")]
    assert replayed(None, 70, change=wide, every=1)[1:] == (each, told)
    # A draught while the card has no minutes brings none back. With the
    # readings of minutes 52 to 54 100 ppm low, the card goes on saying
    # that too little fresh air comes in, shows the bar from minute 55,
    # and the airing is done at minute 58 all the same.
    room, rows, heard = replayed(None, 70, change=wide, offsets={52: -100.0, 53: -100.0, 54: -100.0})
    assert turns(rows) == [(1, COUNTING), (30, TOO_LITTLE), (40, TOO_LITTLE_TOLD), (55, BAR_TOLD), (58, DONE)]
    assert [row[2] for row in rows[29:57]] == [None] * 28
    assert heard == told
    # A sensor that reports every two minutes shows the same end at three
    # reports before only at minute 56: the room has read each report
    # twice by then, and counted it once.
    room, rows, heard = replayed(None, 70, change=wide, every=2)
    assert turns(rows) == [(1, COUNTING), (30, TOO_LITTLE), (40, TOO_LITTLE_TOLD), (56, COUNTING), (58, DONE)]
    assert heard == told
    # Read as a reading a minute, the same values would bring the minutes
    # back at minute 53, on half as many reports.
    untimed = replayed(None, 70, change=wide, every=2, timed=False)[1]
    assert turns(untimed)[3] == (53, COUNTING)
    # One that reports every five or ten minutes has no readings of the
    # last minutes to show the window as it is now: no minutes come back,
    # and the airing is done at the first report that says so.
    for every in (5, 10):
        room, rows, heard = replayed(None, 70, change=wide, every=every)
        assert turns(rows) == [(1, COUNTING), (30, TOO_LITTLE), (40, TOO_LITTLE_TOLD), (60, DONE)], every
        assert heard == [(60, "aired_enough")], every
    # Nor has it readings to tell a dip from. One low report of such a
    # sensor ends the airing behind the window of 20 minutes at minute 35,
    # with the room at 738 ppm. It stays done from there: the next report
    # is one of fine air.
    room, rows, heard = replayed(3.0, 60, offsets={35: -150.0}, every=5)
    assert turns(rows) == [(1, COUNTING), (35, DONE)]
    assert heard == [(35, "aired_enough")]


def test_a_report_that_sticks_out_is_still_one_in_the_minutes_until_the_next_report():
    # A sensor that reports every two, three or four minutes leaves two
    # readings or one in the five minutes a reading is held against, and
    # the room reads each report again until the next one. Behind the
    # window of 30 minutes, reports that are 60, 100 or 150 ppm off either
    # way, starting at any report from minute 24 to minute 60: the card
    # says at every minute what it says without them, also in the minutes
    # between two reports, when the reading before is five minutes old,
    # and the phones hear the same. Two such reports in a row of a sensor
    # that reports every two minutes, one of a sensor that reports every
    # three or four. The minutes are within 2, 4 and 7 of those without.
    for every, in_a_row, within, done in ((2, 2, 2, 90), (3, 1, 4, 90), (4, 1, 7, 91)):
        room, plain, told = replayed(2.0, 100, every=every)
        assert (turns(plain), told) == ([(1, COUNTING), (done, DONE)], [(done, "aired_enough")]), every
        for by in (-150.0, -100.0, -60.0, 60.0, 100.0, 150.0):
            for count in range(1, in_a_row + 1):
                for first in range(24, 61, every):
                    off = {first + step * every: by for step in range(count)}
                    room, rows, heard = replayed(2.0, 100, offsets=off, every=every)
                    case = (every, by, count, first)
                    assert [(row[0], row[1], row[3], row[4]) for row in rows] == [
                        (row[0], row[1], row[3], row[4]) for row in plain
                    ], case
                    assert all(abs(row[2] - was[2]) <= within for row, was in zip(rows, plain)), case
                    assert heard == told, case
    # One more in a row is where the room is, as far as such a sensor can
    # tell: the readings it would be held against are over five minutes
    # old. Three reports 100 ppm low of the sensor that reports every two
    # minutes end the airing at the third, and two of the one that
    # reports every three at the second.
    room, rows, heard = replayed(2.0, 100, offsets={52: -100.0, 54: -100.0, 56: -100.0}, every=2)
    assert (turns(rows), heard) == ([(1, COUNTING), (56, DONE)], [(56, "aired_enough")])
    room, rows, heard = replayed(2.0, 100, offsets={54: -100.0, 57: -100.0}, every=3)
    assert (turns(rows), heard) == ([(1, COUNTING), (57, DONE)], [(57, "aired_enough")])
    # Where the readings of the last five minutes all dipped, the latest
    # one before them that the CO2 got to says whether the card has
    # minutes. Behind the window of 40 minutes the card says at the half
    # hour that too little fresh air comes in, also with the two reports
    # before it 150 ppm low; the bar comes eight minutes later for them.
    room, plain, told = replayed(1.5, 125, every=2)
    assert turns(plain) == [(1, COUNTING), (30, TOO_LITTLE), (40, BAR_TOLD), (120, DONE)]
    room, rows, heard = replayed(1.5, 125, offsets={26: -150.0, 28: -150.0}, every=2)
    assert turns(rows) == [(1, COUNTING), (30, TOO_LITTLE), (40, TOO_LITTLE_TOLD), (48, BAR_TOLD), (120, DONE)]
    assert heard == told


def test_one_report_that_sticks_out_does_not_change_what_the_card_of_a_seldom_sensor_says():
    # A sensor that reports every five or ten minutes has no readings of
    # the last minutes to hold a report against, and what the CO2 did
    # since its report before cannot be told from a window that changed.
    # That report stands in for them: what the card says changes on two
    # reports in a row. Behind the window of 30 minutes the airing is
    # done at minute 90.
    for every in (5, 10):
        room, plain, told = replayed(2.0, 100, every=every)
        assert (turns(plain), told) == ([(1, COUNTING), (90, DONE)], [(90, "aired_enough")]), every
        # One report that is 60 or 150 ppm high, as with somebody
        # breathing at the sensor: the card counts from it as it reads
        # for as long as it stands, which is more minutes, and says
        # nothing else. The phones hear nothing of it.
        for by in (60.0, 150.0):
            for first in (40, 50):
                room, rows, heard = replayed(2.0, 100, offsets={first: by}, every=every)
                differ = [minute for minute, row in enumerate(rows, start=1) if row != plain[minute - 1]]
                assert differ == list(range(first, first + every)), (every, by, first)
                for minute in differ:
                    was, row = plain[minute - 1], rows[minute - 1]
                    assert (row[0], row[1], row[3], row[4]) == (was[0], was[1], was[3], was[4]), (every, by, first)
                    assert row[2] > was[2], (every, by, first)
                assert heard == told, (every, by, first)
    # 62 minutes where 50 are left for a report that is 60 ppm high, and
    # 83 for one that is 150 ppm high.
    assert [replayed(2.0, 100, offsets={40: by}, every=5)[1][39][2] for by in (0.0, 60.0, 150.0)] == [50, 62, 83]
    # One that is 300 ppm high shows a window that does not get the CO2
    # down at all, and has no minutes of its own: the card counts down to
    # the end the room keeps until the next report, and says nothing else.
    for every, left in ((5, [54, 53, 52, 51, 50]), (10, [56, 55, 54, 53, 52, 51, 50, 49, 48, 47])):
        room, plain, told = replayed(2.0, 100, every=every)
        room, rows, heard = replayed(2.0, 100, offsets={40: 300.0}, every=every)
        assert [row[2] for row in rows[39 : 39 + every]] == left, every
        assert [(row[0], row[1], row[3], row[4]) for row in rows] == [
            (row[0], row[1], row[3], row[4]) for row in plain
        ], every
        assert rows[39 + every :] == plain[39 + every :], every
        assert heard == told, every
    # Two such reports in a row are what a window that lets too little
    # air in looks like: the card says so at the second, and the phones
    # hear it ten minutes later. The airing ends where it would have.
    room, rows, heard = replayed(2.0, 100, offsets={40: 60.0, 45: 60.0}, every=5)
    assert turns(rows) == [(1, COUNTING), (45, TOO_LITTLE), (55, TOO_LITTLE_TOLD), (56, BAR_TOLD), (90, DONE)]
    assert heard == [(90, "aired_enough")]
    room, rows, heard = replayed(2.0, 100, offsets={40: 150.0, 50: 150.0}, every=10)
    assert turns(rows) == [(1, COUNTING), (50, TOO_LITTLE), (60, TOO_LITTLE_TOLD), (90, DONE)]
    assert heard == [(90, "aired_enough")]
    # A window that does let too little air in is told at the half hour
    # as with any sensor: the report before showed no end to count to
    # either.
    for every, says in (
        (5, [(1, COUNTING), (30, TOO_LITTLE), (40, TOO_LITTLE_TOLD), (50, BAR_TOLD), (120, DONE)]),
        (10, [(1, COUNTING), (30, TOO_LITTLE), (40, TOO_LITTLE_TOLD), (120, DONE)]),
    ):
        room, rows, heard = replayed(1.5, 125, every=every)
        assert (turns(rows), heard) == (says, [(120, "aired_enough")]), every
        assert turns(replayed(1.0, 80, every=every)[1]) == [(1, COUNTING), (30, TOO_LITTLE), (40, TOO_LITTLE_TOLD)], every
    # Behind the window of 20 minutes the airing is done at the report
    # of minute 50 of a sensor that reports every ten. Where that report
    # is 150 ppm high, it is done at the next one. Where that one is too,
    # the card has no minutes from there, and the airing is done at the
    # first report that says so.
    assert turns(replayed(3.0, 80, every=10)[1]) == [(1, COUNTING), (50, DONE)]
    room, rows, heard = replayed(3.0, 80, offsets={50: 150.0}, every=10)
    assert (turns(rows), heard) == ([(1, COUNTING), (60, DONE)], [(60, "aired_enough")])
    room, rows, heard = replayed(3.0, 80, offsets={50: 150.0, 60: 150.0}, every=10)
    assert (turns(rows), heard) == ([(1, COUNTING), (60, TOO_LITTLE), (70, DONE)], [(70, "aired_enough")])
    # An airing that is done stays done on reports that stick out, as it
    # does on readings. A sensor that reports every two minutes has this
    # one done at minute 42. Two reports after it that are 130, 150 or
    # 200 ppm high lie at 800 ppm or above, and change nothing: not at
    # the minute of a report, and not at the one after it, at which the
    # room reads the same value again. Three in a row are what the room
    # reads: the card is back at its minutes at the third, and the phones
    # are not told again.
    room, base, said = replayed(3.0, 60, every=2)
    assert (turns(base), said) == ([(1, COUNTING), (42, DONE)], [(42, "aired_enough")])
    assert round(co2_after_presence(1500.0, 1.0, 40.0, 46, 3.0) + 130) == 801
    for by in (130.0, 150.0, 200.0):
        room, rows, heard = replayed(3.0, 60, offsets={44: by, 46: by}, every=2)
        assert (rows, heard) == (base, said), by
    room, rows, heard = replayed(3.0, 60, offsets={44: 150.0, 46: 150.0, 48: 150.0}, every=2)
    assert turns(rows) == [(1, COUNTING), (42, DONE), (48, COUNTING), (50, DONE)]
    assert heard == said


def test_a_break_around_the_planned_end_leaves_a_card_without_minutes_until_the_room_can_tell():
    # One person behind a window that takes 30 minutes for the air: past
    # the planned half hour the card counts down to minute 90.
    room, plain, told = replayed(2.0, 100)
    assert turns(plain) == [(1, COUNTING), (90, DONE)]
    assert told == [(90, "aired_enough")]
    # The room lost its readings in the minutes before the half hour was
    # over, or as it ended. Until then the card counts the planned
    # minutes down. Past them it has no end yet that it was counting to,
    # and a reading that stands alone gives none: for the five minutes
    # after the break the card has no minutes and asks to keep the
    # window open. From there it says what it says without the break.
    for lost in range(26, 31):
        room, rows, heard = replayed(2.0, 100, lost=lost)
        assert turns(rows) == [(1, COUNTING), (30, WAITING), (lost + 5, COUNTING), (90, DONE)], lost
        assert rows[:29] + rows[lost + 4 :] == plain[:29] + plain[lost + 4 :], lost
        assert heard == told, lost
    # Lost earlier or later, nothing changes.
    for lost in (20, 25, 31, 32):
        assert replayed(2.0, 100, lost=lost)[1:] == (plain, told), lost
    # The same when Home Assistant did not run for three minutes.
    room, rows, heard = replayed(2.0, 100, down=(27, 28, 29))
    assert [row[2] for row in rows[29:35]] == [None] * 5 + [55]
    assert rows[:26] + rows[34:] == plain[:26] + plain[34:]
    assert heard == told
    # A dip or a breath of one, two or three minutes at any of the six
    # readings after the break: the first of them is all the room has,
    # and the ones after are held against a few that may have stuck out
    # themselves. The card never says that too little fresh air comes
    # in, and the phones hear what they hear without. What differs is
    # steps without minutes, until the break is ten minutes ago at the
    # latest. One case is left, as later in an airing: a breath of 60 ppm
    # at the fourth, fifth and sixth reading passes for the room, and for
    # four steps the card counts 13 minutes more.
    more = {}
    for lost in range(22, 31):
        for by in (-150.0, 60.0, 130.0):
            for lasts in (1, 2, 3):
                for first in range(lost, lost + 6):
                    case = (lost, by, lasts, first)
                    off = {first + step: by for step in range(lasts)}
                    room, rows, heard = replayed(2.0, 100, offsets=off, lost=lost)
                    assert heard == told, case
                    assert not any(says[1] for _minute, says in turns(rows)), case
                    differs = [
                        (minute, row[2], plain[minute - 1][2])
                        for minute, row in enumerate(rows, start=1)
                        if row != plain[minute - 1]
                    ]
                    assert all(30 <= minute < lost + 10 for minute, left, _ in differs if left is None), case
                    if any(left is not None for _minute, left, _ in differs):
                        more[case] = [step for step in differs if step[1] is not None]
    assert more == {
        (lost, 60.0, 3, lost + 3): [
            (minute, plain[minute - 1][2] + 13, plain[minute - 1][2])
            for minute in range(lost + 5, lost + 9)
        ]
        for lost in range(25, 31)
    }
    # Behind a window on the tilt too little fresh air comes in: the
    # card says so at the half hour, and the phones hear it ten minutes
    # later. With the readings lost in the minutes before, the card says
    # it once the five minutes are over, and the phones ten minutes
    # after that.
    room, tilt, told = replayed(1.0, 60)
    assert turns(tilt) == [(1, COUNTING), (30, TOO_LITTLE), (40, TOO_LITTLE_TOLD)]
    for lost in range(26, 31):
        room, rows, heard = replayed(1.0, 60, lost=lost)
        assert turns(rows) == [
            (1, COUNTING), (30, WAITING), (lost + 5, TOO_LITTLE), (lost + 15, TOO_LITTLE_TOLD),
        ], lost
        assert heard == told == []


def test_the_room_tells_from_when_it_has_its_co2_without_a_break():
    def at(*minutes):
        return [{"minute": float(minute), "co2": 600.0} for minute in minutes]

    # The window opened at minute 100. A sample at every step from before
    # that, or from the step it opened at: the room has all there is.
    assert _followed_from(at(*range(95, 121)), 100.0) is None
    assert _followed_from(at(100, 101, 102), 100.0) is None
    # As it has when its samples go back for as long as it keeps them:
    # twenty minutes, of which the last five may be missing yet.
    assert SAMPLE_MINUTES == 20
    assert _followed_from(at(*range(130, 151)), 100.0) is None
    assert _followed_from(at(*range(135, 151)), 100.0) is None
    # Samples that begin later than that, in the middle of the airing,
    # are missing the ones before: lost, as after a restart of Home
    # Assistant that could not read them. The room has its CO2 from
    # minute 35 of the airing, or from its first when that is what is
    # missing.
    assert _followed_from(at(135), 100.0) == 35
    assert _followed_from(at(*range(135, 150)), 100.0) == 35
    assert _followed_from(at(101, 102), 100.0) == 1
    # One step that was missed leaves the readings of the last minutes
    # in place. Two are a break: Home Assistant did not run.
    assert _followed_from(at(*range(95, 131), 132, 133), 100.0) is None
    assert _followed_from(at(*range(95, 131), 133, 134), 100.0) == 33
    # So are steps at which the sensor had no value, and the latest
    # break is the one that counts.
    silent = at(*range(95, 141))
    for sample in silent[30:33] + silent[38:41]:
        sample["co2"] = None
    assert [sample["minute"] for sample in silent if sample["co2"] is None] == [125, 126, 127, 133, 134, 135]
    assert _followed_from(silent, 100.0) == 36
    # A sensor that reports now and then leaves none: the room reads its
    # last value at every step in between.
    assert _followed_from([{**sample, "co2_reported": 120.0} for sample in at(*range(95, 141))], 100.0) is None
    # Without a CO2 there is nothing to follow.
    assert _followed_from([{"minute": 135.0, "co2": None}], 100.0) is None
    assert _followed_from([], 100.0) is None


def test_more_people_than_the_minutes_are_counted_for_show_in_what_the_card_says():
    # A window that takes 20 minutes for the air of the room. Presence
    # says that somebody is in, not how many, and the card counts for one:
    # with one in, it is done at minute 41.
    room, rows, told = replayed(3.0, 130)
    assert (turns(rows), told) == ([(1, COUNTING), (41, DONE)], [(41, "aired_enough")])
    assert room.samples[-1]["co2"] == pytest.approx(OUTDOOR_CO2_PPM + 475 * 20 / 60, abs=2)
    # Two settle at 737 ppm. The minutes of the card keep ending later,
    # and once they have at four readings in a row, at minute 54, it
    # says that too little fresh air comes in, with the bar: the window
    # gets the air into the range where it is fine. Ten minutes of that
    # and the phones may hear it. The airing is done once nearly all of
    # the air is replaced.
    room, rows, told = replayed(3.0, 130, people=2.0)
    assert turns(rows) == [(1, COUNTING), (54, BAR), (64, BAR_TOLD), (107, DONE)]
    assert told == [(107, "aired_enough")]
    assert room.samples[-1]["co2"] == pytest.approx(OUTDOOR_CO2_PPM + 2 * 475 * 20 / 60, abs=2)
    # Three settle at 895 ppm, which is not fine. For one person the fall
    # of the first half hour is that of a window that ends the airing
    # once nearly all of the air is replaced. From the half hour the
    # readings show no end at the 700 to count to: the card counts on
    # for three steps, 74 minutes to where the window has done what it
    # can, and says that too little fresh air comes in at the fourth,
    # with the bar. That is what the readings predict, not an end: once
    # four in a row no longer go along with it, at minute 69, the bar is
    # gone, and the airing goes on until somebody opens the window wider
    # or leaves.
    room, rows, told = replayed(3.0, 130, people=3.0)
    assert turns(rows) == [(1, COUNTING), (33, BAR), (43, BAR_TOLD), (69, TOO_LITTLE_TOLD)]
    assert [row[2] for row in rows[28:32]] == [1, 74, 73, 73]
    assert told == []
    assert room.samples[-1]["co2"] == pytest.approx(OUTDOOR_CO2_PPM + 3 * 475 * 20 / 60, abs=2)


def test_a_window_that_is_opened_wide_for_a_moment_brings_no_minutes_back():
    # One person behind a window on the tilt: no minutes after the planned
    # half hour, and after ten minutes of that the phones may hear it.
    assert WIDER_MESSAGE_MINUTES == 10
    room, tilt, told = replayed(1.0, 80)
    assert turns(tilt) == [(1, COUNTING), (30, TOO_LITTLE), (40, TOO_LITTLE_TOLD)]
    assert room.state["session"]["wider_since"] == 30
    # Opened wide at minute 45 and left so: the minutes are back at minute
    # 52 and the airing is done at 58. The card no longer says that too
    # little fresh air comes in, and the room no longer keeps since when.
    room, rows, told = replayed(None, 80, change=((45, 1.0), (999, 6.0)))
    assert turns(rows) == [(1, COUNTING), (30, TOO_LITTLE), (40, TOO_LITTLE_TOLD), (52, COUNTING), (58, DONE)]
    assert "wider_since" not in room.state["session"]
    # Put back on the tilt after one to four minutes: the five minutes the
    # card looks back at hold that fall for a while and show the same end
    # at step after step, but the CO2 does not fall that way any more. The
    # card says at every step what it says on the tilt.
    for back in (46, 47, 48, 49):
        room, rows, told = replayed(None, 80, change=((45, 1.0), (back, 6.0), (999, 1.0)))
        assert turns(rows) == turns(tilt), back
        assert all(row[2] is None for row in rows[29:]), back
        assert told == [], back
        assert room.state["session"]["wider_since"] == 30, back
    # Put back after six minutes, the minutes are back at minute 52.
    # They go once four readings in a row have shown the tilt, at minute
    # 59, and the ten minutes after which the phones may hear of it start
    # again from there.
    room, rows, told = replayed(None, 80, change=((45, 1.0), (51, 6.0), (999, 1.0)))
    assert turns(rows) == [
        (1, COUNTING), (30, TOO_LITTLE), (40, TOO_LITTLE_TOLD),
        (52, COUNTING), (59, BAR), (68, TOO_LITTLE), (69, TOO_LITTLE_TOLD),
    ]
    assert room.state["session"]["wider_since"] == 59
    assert told == []


def test_a_stuffy_and_humid_room_gets_no_minutes_while_its_window_does_not_get_the_co2_down():
    # Stuffy and humid, somebody in it, and a window on the tilt that takes
    # 52 minutes for the air of the room: with that person the CO2 settles
    # at 831 ppm, far above the 700 at which the airing is done. The room
    # airs for its humidity as well, which is a few minutes from done.
    slow = Opening(area_m2=0.1, height_m=1.2, count=1)
    outdoor = {**STILL, "temperature": 10.0, "mean_temperature": 10.0, "humidity": 60.0}
    room = Room(
        co2=1500.0, humidity=68.0, occupied=True, co2_sensor=True, volume=40.0, outdoor=outdoor, opening=slow
    )
    room.step()
    room.step(window_open=True)
    session = room.state["session"]
    constant = session["time_constant"]
    assert set(session["targets"]) == {"co2", "absolute_humidity"}
    assert session["planned_minutes"] == 30
    assert OUTDOOR_CO2_PPM + 475 * constant / 60 == pytest.approx(831, abs=2)
    co2 = 1500.0
    for minute in range(1, 32):
        co2 = co2_after_presence(co2, 1.0, 40.0, 1, 60 / constant)
        room.step(co2=co2, humidity=68.0 - min(minute, 30) * 0.2)
    # Past the half hour: no minutes, and what to do about the window. The
    # minutes the humidity still takes are not the airing's: the air would
    # not be fresh when they are over.
    airing = room.result["airing"]
    assert (room.result["state"], airing["extended"], airing["unreachable"]) == ("airing", True, True)
    assert (airing["remaining_minutes"], airing["closes_first"]) == (None, False)
    # The Airing sensor has them as its attributes: none with `unreachable`.
    entity = object.__new__(SmartHomeShopAiringBinarySensor)
    entity._room_id = "study"
    entity.coordinator = SimpleNamespace(data={"study": room.result})
    attributes = entity.extra_state_attributes
    assert (attributes["extended"], attributes["unreachable"]) == (True, True)
    assert (attributes["remaining_minutes"], attributes["closes_first"]) == (None, False)
    # With fresh air in the room the humidity has the say, and its minutes
    # are the card's. The CO2 did not fall to that reading, so it takes
    # four of them in a row.
    for _ in range(4):
        room.step(co2=600.0)
    airing = room.result["airing"]
    assert (room.result["state"], airing["extended"], airing["unreachable"]) == ("airing", True, False)
    assert airing["remaining_minutes"] == 8
    # Dry as well: aired enough.
    room.step(humidity=55.0)
    assert room.result["state"] == "aired_enough"


def test_in_the_heating_season_the_minutes_past_the_planned_time_are_those_until_the_window_closes():
    # A stuffy room on a mild day with the heating on, and somebody in it.
    # The plan takes the window for a wide one: 7 minutes. It is open less
    # wide than that, and the readings fall as behind a window that takes
    # 20 minutes for the air of the room.
    room = Room(
        co2=1500.0, occupied=True, co2_sensor=True, volume=40.0, outdoor=MILD, opening=WINDOW, heating=True
    )
    room.step()
    room.step(window_open=True)
    airing = room.result["airing"]
    assert (airing["planned_minutes"], airing["limited_by"]) == (7, None)
    assert room.state["session"]["time_constant"] < 5
    co2, shown, said = 1500.0, [], []
    for minute in range(1, 15):
        co2 = co2_after_presence(co2, 1.0, 40.0, 1, 3.0)
        said += [(minute, kind) for kind in room.step(co2=co2)]
        airing = room.result["airing"]
        shown.append((room.result["state"], airing["extended"], airing["closes_first"], airing["remaining_minutes"]))
    # The planned minutes count down.
    assert shown[:6] == [("airing", False, False, 7 - minute) for minute in range(1, 7)]
    # At their end the air is far from fresh: 1260 ppm, and about 28 more
    # minutes to get there. The heating does not give those. The window
    # closes at twice the planned time, and the card counts down to that.
    assert co2_after_presence(1500.0, 1.0, 40.0, 7, 3.0) == pytest.approx(1228, abs=2)
    assert shown[6:13] == [("airing", True, True, 14 - minute) for minute in range(7, 14)]
    assert (shown[6][3], shown[12][3]) == (7, 1)
    # Then the window closes, as the card said it would.
    assert shown[13][:3] == ("close_window", False, False)
    assert room.result["close_reason"] == "long"
    assert said == [(14, "close_window")]
    # It closes with the air not fresh yet, and the card and the message
    # say so: this is no window that was forgotten.
    assert room.result["airing"]["unfinished"] is True
    assert room.events[-1] == {"type": "close_window", "close_reason": "long", "unfinished": True}
    assert build_message("close", {**room.result, "room_name": "Study"}, "en") == (
        "Study: time to close the window",
        "The air is not fresh yet, but close the window now to keep the warmth in. Air again a little later.",
    )
    # The Advice sensor says the same: time to close, as planned.
    assert _advice_value(room.result) == "time_to_close"
    # Closed at 1036 ppm: better than it was, and not yet where the room
    # asks again.
    assert co2 == pytest.approx(1036, abs=2)
    assert room.step(window_open=False) == ["airing_finished"]
    assert (room.result["state"], room.result["airing"]) == ("ok", None)
    # The same room without heating has nothing that closes the window:
    # the minutes are those to fresh air.
    mild = Room(co2=1500.0, occupied=True, co2_sensor=True, volume=40.0, outdoor=MILD, opening=WINDOW)
    mild.step()
    mild.step(window_open=True)
    co2 = 1500.0
    for minute in range(1, 8):
        co2 = co2_after_presence(co2, 1.0, 40.0, 1, 3.0)
        mild.step(co2=co2)
    airing = mild.result["airing"]
    assert (airing["extended"], airing["closes_first"], airing["unreachable"]) == (True, False, False)
    assert airing["remaining_minutes"] == pytest.approx(20 * math.log((co2 - 578.3) / (700 - 578.3)), abs=1.5)
    assert airing["remaining_minutes"] > 20


def test_a_room_without_a_co2_sensor_goes_on_learning_its_window_while_it_is_in_use():
    def aired(occupied, leaves_after=None):
        """Eight minutes of airing in a damp room that learns from its humidity."""
        room = Room(co2=None, humidity=75.0, occupied=occupied)
        for _ in range(3):
            room.step()
        room.step(window_open=True)
        for minute in range(1, 9):
            gone = leaves_after is not None and minute > leaves_after
            room.step(humidity=75.0 - minute * 4, **({"occupied": False} if gone else {}))
            if minute == 8:
                room.tally = dict(room.state["session"]["presence"])
        room.step(window_open=False)
        return room, room.events[-1]["learned"]

    # Nobody in, or nobody knows: learned from its humidity, as always.
    empty, plain = aired(False)
    assert plain["tracer"] == "humidity"
    assert empty.state["model"]["exchange_samples"] == 1
    assert aired(None)[1] == plain
    # Whoever opens the window is in the room for that minute. That airing
    # is learned from as well: a room that is aired by who is in it would
    # otherwise never learn, and say "Still learning this room" for good.
    opened, seen = aired(True, leaves_after=1)
    assert opened.tally == {"known": 8.0, "occupied": 1.0}
    assert seen["tracer"] == "humidity"
    assert opened.state["model"]["exchange_samples"] == 1
    # A minute of one person hardly changes what the window is read as.
    assert seen["time_constant"] == pytest.approx(plain["time_constant"], rel=0.02)
    assert seen["time_constant"] <= plain["time_constant"]
    # In the room all the time: learned from too, with the moisture of that
    # person taken out. The same readings then mean a somewhat faster window.
    used, seen = aired(True)
    assert used.tally == {"known": 8.0, "occupied": 8.0}
    assert seen["tracer"] == "humidity"
    assert used.state["model"]["exchange_samples"] == 1
    assert 0.8 * plain["time_constant"] < seen["time_constant"] < plain["time_constant"]
    # Three such airings and the room has learned.
    room = Room(co2=None, humidity=75.0, occupied=True)
    for _ in range(3):
        room.step(humidity=75.0)
        room.step(window_open=True)
        for minute in range(1, 9):
            room.step(humidity=75.0 - minute * 4)
        room.step(window_open=False)
        for _ in range(240):
            room.step(humidity=75.0)
    assert room.state["model"]["exchange_samples"] == 3
    assert room.result["learned"] is True


def test_a_room_in_use_learns_its_window_and_not_who_is_in_it():
    def restarted(room):
        room.state = normalise_room_state(json.loads(json.dumps(room.state)))

    def measured_airing(occupied, breathing, restart=False, leaves_after=None):
        """Half an hour of a window on the tilt in a room whose CO2 sensor reports.

        The readings are those of a room whose window does what the floor
        plan says, with `breathing` people in it, for `leaves_after` minutes
        or all the time.
        """
        room = Room(co2=1500.0, occupied=occupied, co2_sensor=True, volume=40.0, outdoor=STILL, opening=TILTED)
        room.step()
        room.step(window_open=True)
        constant = room.state["session"]["time_constant"]
        assert room.state["session"]["modelled_time_constant"] == constant
        co2 = 1500.0
        for minute in range(1, 32):
            if restart:
                restarted(room)
            gone = leaves_after is not None and minute > leaves_after
            co2 = co2_after_presence(co2, 0.0 if gone else breathing, 40.0, 1, 60 / constant)
            room.step(co2=co2, window_open=minute < 31, **({"occupied": False} if gone else {}))
            if minute == 30:
                room.tally = dict(room.state["session"]["presence"])
        finished = next(event for event in reversed(room.events) if event["type"] == "airing_finished")
        return room, constant, co2, finished["learned"]

    # Somebody in the room all the time. The CO2 came down far slower than
    # the window replaced the air, by what that person breathed out.
    used, constant, end, learned = measured_airing(True, 1.0)
    assert 55 < constant < 70
    assert end == pytest.approx(co2_after_presence(1500.0, 1.0, 40.0, 31, 60 / constant), abs=0.01)
    assert used.tally == {"known": 30.0, "occupied": 30.0}
    # Learned: the window, as the floor plan had it. Nothing to correct.
    assert learned["tracer"] == "co2"
    assert learned["time_constant"] == pytest.approx(constant, abs=0.1)
    assert used.state["model"]["exchange_factor"] == pytest.approx(1.0, abs=0.002)
    assert used.state["model"]["exchange_samples"] == 1
    # The drop alone would have made that window twice as slow.
    plain = -31 / math.log((end - OUTDOOR_CO2_PPM) / (1500 - OUTDOOR_CO2_PPM))
    assert plain > 1.9 * constant
    # Which is what a room learns where nobody knows who is in it: the
    # readings are all it has, and its estimate adds nobody either.
    unknown, _, _, learned = measured_airing(None, 1.0)
    assert unknown.tally == {"known": 0.0, "occupied": 0.0}
    assert learned["time_constant"] == pytest.approx(plain, abs=0.1)
    assert unknown.state["model"]["exchange_factor"] == pytest.approx(plain / constant, abs=0.002)
    # The empty room, with the readings of an empty room: its window too.
    empty, _, _, learned = measured_airing(False, 0.0)
    assert empty.tally == {"known": 30.0, "occupied": 0.0}
    assert learned["time_constant"] == pytest.approx(constant, abs=0.1)
    assert empty.state["model"]["exchange_factor"] == pytest.approx(1.0, abs=0.002)
    # In the room for the first quarter of an hour: half a person over the
    # whole of it, which reads the window nearly right.
    half, _, _, learned = measured_airing(True, 1.0, leaves_after=15)
    assert half.tally == {"known": 30.0, "occupied": 15.0}
    assert half.state["model"]["exchange_factor"] == pytest.approx(1.0, abs=0.05)
    # A restart of Home Assistant at every step learns the same.
    again, _, _, learned_again = measured_airing(True, 1.0, restart=True)
    assert again.tally == used.tally
    assert again.state["model"] == used.state["model"]
    assert learned_again["time_constant"] == pytest.approx(constant, abs=0.1)

    # What was learned is used again once the CO2 sensor stops reporting:
    # the same person behind the same window, now on an estimate.
    for restart in (False, True):
        room, constant, _, _ = measured_airing(True, 1.0, restart=restart)
        for _ in range(12):
            room.step(co2=None)
        assert (room.result["co2_estimated"], room.result["co2_held"]) == (True, False)
        if restart:
            restarted(room)
        room.step(window_open=True)
        start = room.state["estimated_co2"]
        # The window is taken for what it was learned to be.
        assert room.state["session"]["time_constant"] == pytest.approx(constant, abs=0.1)
        for _ in range(30):
            if restart:
                restarted(room)
            room.step()
        # The estimate is where that room really is after half an hour: the
        # person counted once. On a window learned twice as slow it would
        # be some 165 ppm higher.
        real = co2_after_presence(start, 1.0, 40.0, 30, 60 / constant)
        assert room.state["estimated_co2"] == pytest.approx(real, abs=2), restart
        assert _aired_co2(start, 1.0, 40.0, 30, plain) > real + 150


def test_an_airing_learned_up_to_its_target_counts_who_was_in_until_then():
    # A window wide open in a room in use: fresh within minutes. The person
    # then leaves and the window stays open for a while.
    room = Room(co2=1500.0, occupied=True)
    room.step()
    room.step(window_open=True)

    def measured(minute):
        return co2_after_presence(1500.0, 1.0, room.volume, minute, 60 / 5)

    minute = 0
    while room.result["state"] != "aired_enough":
        minute += 1
        room.step(co2=measured(minute))
    reached = room.state["session"]["reached"]
    assert reached["minutes"] == minute
    assert reached["presence"] == {"known": float(minute), "occupied": float(minute)}
    for later in range(1, 11):
        room.step(co2=430.0 + 10 / later, occupied=False)
    assert room.state["session"]["presence"] == {"known": minute + 10.0, "occupied": float(minute)}
    assert room.step(window_open=False, co2=431.0) == ["airing_finished"]
    learned = room.events[-1]["learned"]
    # Learned from the stretch up to the target, with the person who was in
    # the room all of that time, not the share of the whole airing.
    assert learned["minutes"] == minute
    assert learned["time_constant"] == pytest.approx(5, abs=0.05)


def test_an_airing_that_was_none_gives_a_quiet_co2_sensor_its_last_reading_back():
    falling = [(20.7, 48.5), (20.4, 47.5), (20.1, 46.5), (19.9, 45.8), (19.7, 45.2),
               (19.5, 44.6), (19.4, 44.2), (19.3, 43.8), (19.2, 43.4), (19.1, 43.0), (19.0, 42.7)]

    def recognised(steps):
        """No window contact: the room cools and dries, which is taken for an airing."""
        room = Room(co2=1500.0, window_open=None, occupied=None, co2_sensor=True, temperature=21.0, humidity=50.0)
        for _ in range(5):
            room.step()
        for temperature, humidity in falling[:steps]:
            room.step(co2=None, temperature=temperature, humidity=humidity)
        assert room.result["airing"]["source"] == "detected"
        return room

    # Within the ten minutes of the reading: it stands, and what the open
    # window would have done to it is kept next to it.
    room = recognised(9)
    assert (room.result["co2"], room.result["co2_held"]) == (1500, True)
    assert room.state["co2_seen"]["lowered"] < 1500
    room.state, events = end_airing(room.state, room.now, latest=room.samples[-1], aired=False)
    assert events[-1]["counted"] is False
    # No window was open: nothing lowered the reading.
    assert "lowered" not in room.state["co2_seen"]
    for _ in range(4):
        room.step()
    assert room.result["airing"] is None
    assert room.result["co2"] == 1500
    assert (room.result["co2_standing"], room.result["co2_last_reading"]) == (True, True)
    assert room.result["state"] == "air"

    # The ten minutes ran out during it: the estimate started lower, and goes
    # back to the reading just the same.
    room = recognised(11)
    for _ in range(3):
        room.step()
    assert room.result["airing"]["source"] == "detected"
    assert room.result["co2_held"] is False
    assert room.result["co2"] < 1500
    assert room.state["session"]["closed_co2"] == 1500
    room.state, _ = end_airing(room.state, room.now, latest=room.samples[-1], aired=False)
    assert room.state["estimated_co2"] == 1500
    assert "lowered" not in room.state["co2_seen"]
    room.step()
    assert room.result["co2"] == 1500
    assert (room.result["co2_standing"], room.result["co2_last_reading"]) == (True, True)
    assert room.result["state"] == "air"

    # Said to be aired before it, so the reading was no longer what the room
    # had: the airing that was none goes back to that estimate, and the
    # reading from before Mark as aired still does not come back.
    room = Room(co2=1500.0, window_open=None, occupied=None, co2_sensor=True, temperature=21.0, humidity=50.0)
    for _ in range(5):
        room.step()
    for _ in range(3):
        room.step(co2=None)
    room.state = mark_aired(room.state, room.now, room.now.date().isoformat())
    for _ in range(25):
        room.step()
    assert (room.result["co2"], room.result["state"]) == (AIRED_CO2_PPM, "ok")
    for temperature, humidity in falling:
        room.step(temperature=temperature, humidity=humidity)
    assert room.result["airing"]["source"] == "detected"
    assert room.result["co2"] < AIRED_CO2_PPM
    assert not room.state["session"].get("lowered_reading")
    room.state, _ = end_airing(room.state, room.now, latest=room.samples[-1], aired=False)
    assert room.state["estimated_co2"] == AIRED_CO2_PPM
    assert room.state["co2_seen"]["lowered"] == AIRED_CO2_PPM
    room.step()
    assert (room.result["co2"], room.result["state"]) == (AIRED_CO2_PPM, "ok")
    assert (room.result["co2_standing"], room.result["co2_last_reading"]) == (True, False)


def test_a_quiet_co2_sensor_is_told_apart_from_a_room_whose_use_is_unknown():
    def told(room):
        result = room.result
        return result["co2_standing"], result["co2_sensor_silent"], result["co2_last_reading"]

    # A CO2 sensor is linked to the room and went quiet: its last reading is
    # what stands, and it is said to be that.
    room = Room(co2=1500.0, occupied=None, co2_sensor=True)
    for _ in range(5):
        room.step()
    assert told(room) == (False, False, False)
    for _ in range(10):
        room.step(co2=None)
        # Standing in for a missed reading is not an estimate yet.
        assert told(room) == (False, False, False)
    for _ in range(12):
        room.step(5)
        assert room.result["co2"] == 1500
        assert told(room) == (True, True, True)
    # Somebody is known to be in: the estimate moves on and nothing stands,
    # but it is still the CO2 sensor of the room that is quiet.
    for _ in range(6):
        room.step(5, occupied=True)
    assert told(room) == (False, True, False)
    assert room.result["co2_estimated"] is True
    # One person in a room this size lets 1500 ppm settle lower.
    moved = room.result["co2"]
    assert moved < 1490
    # Unknown again, and who was last seen no longer counts: what stands
    # now is an estimate, not the last reading.
    for _ in range(12):
        room.step(occupied=None)
    stood = room.result["co2"]
    assert stood < 1490
    for _ in range(6):
        room.step(5)
        assert room.result["co2"] == stood
        assert told(room) == (True, True, False)
    # The sensor reports again.
    room.step(co2=1450.0)
    assert told(room) == (False, False, False)

    # Aired since the last reading: the number is no reading either.
    aired = Room(co2=1500.0, occupied=None, co2_sensor=True)
    for _ in range(5):
        aired.step()
    for _ in range(12):
        aired.step(co2=None)
    assert told(aired) == (True, True, True)
    aired.state = mark_aired(aired.state, aired.now, aired.now.date().isoformat())
    aired.step()
    assert aired.result["co2"] == AIRED_CO2_PPM
    assert told(aired) == (True, True, False)
    # Also in a room that read just as fresh before: aired is not measured.
    fresh = Room(co2=float(AIRED_CO2_PPM), occupied=None, co2_sensor=True)
    for _ in range(5):
        fresh.step()
    for _ in range(12):
        fresh.step(co2=None)
    assert told(fresh) == (True, True, True)
    fresh.state = mark_aired(fresh.state, fresh.now, fresh.now.date().isoformat())
    fresh.step()
    assert fresh.result["co2"] == AIRED_CO2_PPM
    assert told(fresh) == (True, True, False)

    # Nothing says which sensors the room has: its last reading stands all
    # the same, and no sensor is called quiet.
    unknown = Room(co2=1500.0, occupied=None)
    for _ in range(5):
        unknown.step()
    for _ in range(12):
        unknown.step(co2=None)
    assert unknown.result["co2"] == 1500
    assert told(unknown) == (True, False, False)

    # A room without a CO2 sensor: its estimate stands because nobody knows
    # whether it is in use, and no sensor is called quiet, nor while the
    # estimate moves with who is in the room.
    for co2_sensor in (False, None):
        radar = _stuffy_by_estimate(co2_sensor=co2_sensor)
        assert told(radar) == (False, False, False), co2_sensor
        for _ in range(12):
            radar.step(occupied=None)
        assert told(radar) == (True, False, False), co2_sensor
    # A room with a CO2 sensor that never reported has nothing to call an
    # estimate while nobody is known to be in.
    never = Room(co2=None, occupied=None, co2_sensor=True)
    for _ in range(12):
        never.step()
    assert never.result["co2"] is None
    assert told(never) == (False, False, False)
    # Nor once somebody is in and an estimate starts from who is in the
    # room: nothing ever came from it, so nothing says a sensor is behind
    # it. The room is told what a room without a CO2 sensor is told.
    for _ in range(30):
        never.step(occupied=True)
    assert never.result["co2_estimated"] is True
    assert never.result["co2"] > OUTDOOR_CO2_PPM
    assert told(never) == (False, False, False)
    for _ in range(12):
        never.step(occupied=None)
    assert told(never) == (True, False, False)

    # The whole sensor offline: nothing is shown, and the room has no
    # measurements, whatever stands behind it.
    offline = Room(co2=1500.0, occupied=None, co2_sensor=True)
    for _ in range(5):
        offline.step()
    for _ in range(12):
        offline.step(co2=None, temperature=None, humidity=None)
    assert offline.result["co2"] is None
    assert told(offline) == (True, True, False)


def test_an_estimate_is_not_kept_for_a_sensor_taken_out_of_the_room():
    room = _stuffy_by_estimate()
    for _ in range(12):
        room.step(occupied=None)
    assert room.result["co2_standing"] is True
    assert room.result["state"] == "air"
    # The presence sensor is taken out of the room, but a CO2 sensor is
    # linked to it: that can still tell, so the estimate waits for it.
    room.step(presence_sensor=False)
    assert room.result["co2_standing"] is True
    # No sensor of the room measures CO2 or tells who is in it any more:
    # nothing can bring the estimate back, so the room is judged on what it
    # still measures, like a room that never had one.
    room.step(co2_sensor=False)
    assert room.state["estimated_co2"] is None
    assert room.result["co2"] is None
    assert room.result["co2_standing"] is False
    assert room.result["state"] == "ok"
    assert room.result["available"] is True

    # A CO2 sensor taken out of a room nobody is known to be in: its last
    # reading is not where an estimate starts.
    measured = Room(co2=1500.0, occupied=None)
    for _ in range(5):
        measured.step()
    for _ in range(12):
        measured.step(co2=None, co2_sensor=False)
    assert measured.result["co2"] is None
    assert measured.result["co2_standing"] is False
    assert measured.state["estimated_co2"] is None


def test_the_closed_room_of_a_noticed_airing_stands_still_with_presence_unknown():
    room = Room(co2=None, window_open=None, occupied=True, temperature=21.0, humidity=50.0)
    for _ in range(60):
        room.step(10)
    for _ in range(4):
        room.step()
    falling = [(20.7, 48.5), (20.4, 47.5), (20.1, 46.5), (19.9, 45.8), (19.7, 45.2),
               (19.5, 44.6), (19.4, 44.2), (19.3, 43.8), (19.2, 43.4), (19.1, 43.0), (19.0, 42.7)]
    for temperature, humidity in falling:
        room.step(temperature=temperature, humidity=humidity)
    assert room.result["airing"]["source"] == "detected"
    closed = room.state["session"]["closed_co2"]
    for _ in range(3):
        room.step(5, occupied=None, temperature=19.0, humidity=42.7)
    assert room.result["occupied"] is None
    stood = room.state["session"]["closed_co2"]
    for _ in range(3):
        room.step(5, temperature=19.0, humidity=42.7)
    # Neither somebody breathing nor an empty room: what the closed room
    # would have reached is kept as it was.
    assert room.state["session"]["closed_co2"] == stood >= closed


def test_the_forecast_says_when_an_occupied_room_needs_air():
    room = Room(co2=None, occupied=True)
    room.step()
    for _ in range(12):
        room.step(5)
    assert room.result["recommended"] is False
    forecast = datetime.fromisoformat(room.result["next_airing"])
    assert timedelta(minutes=20) < forecast - room.now < timedelta(hours=6)

    room.step(occupied=False)
    assert room.result["next_airing"] is None


def test_no_forecast_when_an_estimate_levels_off_below_the_limit():
    # In 100 m3 one person and the leaks level off at 800 ppm: never due.
    room = Room(co2=None, occupied=True, volume=100.0)
    room.step()
    for _ in range(24):
        room.step(10)
    assert room.result["recommended"] is False
    assert room.result["co2"] < 800
    assert room.result["next_airing"] is None


def test_build_up_is_learned_while_the_windows_stay_closed():
    room = Room(co2=600.0, occupied=True, humidity=50.0)
    room.step()
    for minute in range(1, 62):
        room.step(co2=600.0 + minute * 5, humidity=50.0 + minute * 0.02)
    model = room.result["model"]
    assert model["co2_rise_per_hour"] == pytest.approx(300, abs=15)
    assert model["humidity_rise_per_hour"] > 0


def test_nothing_is_learned_right_after_an_airing():
    room = Room(co2=1500.0, occupied=True)
    room.step()
    room.step(window_open=True)
    for minute in range(1, 6):
        room.step(co2=1500.0 - minute * 150)
    room.step(window_open=False)
    assert room.state["build_up"] is None
    for _ in range(19):
        room.step()
    assert room.state["build_up"] is None
    room.step(2)
    assert room.state["build_up"] is not None


def test_a_long_pause_does_not_count_as_hours_of_presence():
    room = Room(co2=None, occupied=True)
    room.step()
    room.step(600)
    assert room.result["presence_minutes"] == 5
    assert room.result["co2"] < 520


def test_the_counters_start_again_each_day():
    room = Room(co2=1500.0)
    room.step()
    room.step(window_open=True)
    for _ in range(5):
        room.step()
    room.step(window_open=False)
    assert room.result["airings_today"] == 1
    room.now = datetime(2026, 1, 16, 0, 0, tzinfo=UTC)
    room.step()
    assert room.result["airings_today"] == 0
    assert room.result["minutes_today"] == 0
    assert room.result["last_aired"] is not None


def test_snoozing_silences_the_recommendation():
    room = Room(co2=1500.0)
    room.step()
    assert room.result["recommended"] is True
    room.state["snoozed_until"] = (room.now + timedelta(hours=1)).isoformat()
    room.step()
    assert room.result["recommended"] is False
    assert room.result["state"] == "air"
    assert room.result["snoozed_until"] is not None
    room.step(61)
    assert room.result["recommended"] is True
    assert room.result["snoozed_until"] is None


def test_marking_a_room_as_aired():
    room = Room(co2=None, occupied=True)
    room.step()
    for _ in range(60):
        room.step(5)
    assert room.result["recommended"] is True
    room.state = mark_aired(room.state, room.now, room.now.date().isoformat())
    room.step(occupied=False)
    assert room.result["recommended"] is False
    assert room.result["airings_today"] == 1
    assert room.result["presence_minutes"] == 0
    assert room.result["last_aired"] is not None


def test_marked_as_aired_with_the_window_still_open_is_not_counted_twice():
    # No window contact. The window opens and somebody says "Aired" right
    # away, before the readings show the airing.
    room = Room(co2=1400.0, window_open=None, occupied=True)
    for _ in range(4):
        room.step()
    room.step(co2=1300.0)
    room.state = mark_aired(room.state, room.now, room.now.date().isoformat())
    room.samples.clear()
    assert room.state["airings_today"] == 1
    # The CO2 goes on falling while the window is open: that is the airing
    # just marked, not a new one to recognise and count.
    kinds = []
    for minute in range(1, 19):
        kinds += room.step(co2=420 + (1300 - 420) * math.exp(-(minute - 0.5) / 4))
    assert "airing_started" not in kinds
    assert room.result["airing"] is None
    assert room.result["airings_today"] == 1
    assert room.state["detect_after"] is not None
    # Twenty minutes after the mark the room is watched again.
    for _ in range(3):
        room.step(co2=421.0)
    assert room.state["detect_after"] is None


def test_a_room_through_its_neighbour_airs_slower():
    def planned(**capacity):
        state, result, _events = step_room(
            default_room_state(),
            now=START,
            local_date="2026-01-15",
            temperature=20.0, humidity=50.0, co2=1500.0, occupied=True,
            window_open=False, outdoor=COLD, heating=False,
            limits=AirSettings(), samples=[], opening=WINDOW, **capacity,
        )
        return result["minutes"]

    own_window = planned(volume=10.0)
    through_bedroom = planned(volume=10.0, airing_volume=50.0, slowdown=1.5)
    assert through_bedroom > own_window * 3


def test_stored_state_is_repaired_on_load():
    state = normalise_room_state(
        {
            "presence_minutes": "long",
            "airings_today": -3,
            "notified": "yes",
            "session": "open",
            "build_up": 4,
            "estimated_co2": 12,
            "model": {"exchange_factor": 80},
            "unknown": True,
        }
    )
    assert state["presence_minutes"] == 0
    assert state["airings_today"] == 0
    assert state["notified"] == {}
    assert state["session"] is None
    assert state["build_up"] is None
    assert state["estimated_co2"] is None
    assert state["model"]["exchange_factor"] == 5.0
    assert "unknown" not in state
    assert normalise_room_state(None) == default_room_state()


def test_a_noticed_airing_is_planned_from_the_room_as_it_was():
    room = Room(co2=1400.0, window_open=None, occupied=True)
    room.step()
    planned_before = room.result["minutes"]
    for _ in range(3):
        room.step()
    kinds = []
    for minute in range(1, 6):
        kinds += room.step(co2=420 + (1400 - 420) * math.exp(-(minute - 0.5) / 4))
    assert "airing_started" in kinds
    # Not the shorter time the already fresher air would ask for now.
    assert room.result["airing"]["planned_minutes"] == planned_before


def test_an_airing_can_be_ended_by_hand():
    room = Room(co2=1400.0, window_open=None, occupied=True)
    for _ in range(4):
        room.step()
    for minute in range(1, 7):
        room.step(co2=420 + (1400 - 420) * math.exp(-(minute - 0.5) / 4))
    assert room.result["airing"]["source"] == "detected"
    saved = normalise_room_state(room.state)

    # The window is closed now: the airing counts and is learned from.
    state, events = end_airing(saved, room.now, latest=room.samples[-1], aired=True)
    assert state["session"] is None
    assert state["airings_today"] == 1
    assert state["last_aired"] == room.now.isoformat()
    assert events[-1]["type"] == "airing_finished"
    assert events[-1]["source"] == "manual"
    # With its own minutes, and the room learns from it: here from the CO2.
    assert events[-1]["aired_minutes"] == 6
    assert events[-1]["counted"] is True
    assert events[-1]["learned"]["tracer"] == "co2"

    # There was no window open at all: dropped without a trace.
    state, events = end_airing(saved, room.now, latest=None, aired=False)
    assert state["session"] is None
    assert state["airings_today"] == 0
    assert state["last_aired"] is None
    assert events == [
        {"type": "airing_finished", "aired_minutes": 0, "source": "manual", "counted": False, "learned": False}
    ]

    # Nothing going on: nothing to end.
    assert end_airing(default_room_state(), room.now, latest=None, aired=True)[1] == []


def test_an_airing_ended_by_hand_just_after_midnight_counts_for_the_new_day():
    room = Room(co2=1400.0, window_open=None, occupied=True)
    room.now = datetime(2026, 1, 15, 23, 45, tzinfo=UTC)
    for _ in range(4):
        room.step()
    for minute in range(1, 7):
        room.step(co2=420 + (1400 - 420) * math.exp(-(minute - 0.5) / 4))
    assert room.result["airing"]["source"] == "detected"
    assert room.state["today"] == "2026-01-15"
    # An airing earlier that day, so the count of yesterday is not empty.
    room.state["airings_today"] = 2
    room.state["minutes_today"] = 11.0

    # The window is closed by hand at 00:01, before the room is looked at again.
    room.now = datetime(2026, 1, 16, 0, 1, tzinfo=UTC)
    room.state, events = end_airing(
        room.state, room.now, latest=room.samples[-1], aired=True, local_date="2026-01-16"
    )
    assert events[-1]["counted"] is True
    assert room.state["today"] == "2026-01-16"
    assert room.state["airings_today"] == 1
    minutes = room.state["minutes_today"]
    assert minutes > 0
    # The next look at the room keeps them: they are today's.
    room.step()
    assert room.result["airings_today"] == 1
    assert room.state["minutes_today"] == minutes


def test_an_airing_that_ended_before_midnight_stays_out_of_the_new_day():
    room = Room(co2=1400.0, window_open=None, occupied=True)
    room.now = datetime(2026, 1, 15, 23, 44, tzinfo=UTC)
    for _ in range(4):
        room.step()
    # The window is open from 23:48 to 23:56: CO2 falls, then stays level.
    kinds = []
    for minute in range(1, 9):
        kinds += room.step(co2=420 + (1400 - 420) * math.exp(-(minute - 0.5) / 4))
    assert room.result["airing"]["source"] == "detected"
    level = room.defaults["co2"]
    while "airing_finished" not in kinds:
        kinds = room.step(co2=level)
        assert room.now < datetime(2026, 1, 16, 0, 30, tzinfo=UTC)
    # Noticed after midnight that it had ended before.
    assert room.now >= datetime(2026, 1, 16, 0, 0, tzinfo=UTC)
    ended = datetime.fromisoformat(room.state["last_aired"])
    assert ended < datetime(2026, 1, 16, 0, 0, tzinfo=UTC)
    assert room.events[-1]["counted"] is True
    # It was yesterday's airing: today has none yet.
    assert room.state["today"] == "2026-01-16"
    assert room.result["airings_today"] == 0
    assert room.result["minutes_today"] == 0


def test_an_airing_lost_in_a_gap_over_midnight_stays_out_of_the_new_day():
    room = Room(co2=1500.0, occupied=True)
    room.now = datetime(2026, 1, 15, 23, 40, tzinfo=UTC)
    room.step()
    room.step(window_open=True)
    for _ in range(3):
        room.step(co2=1200.0)
    # Home Assistant was stopped from 23:45 until 00:15; the window is closed by then.
    assert room.step(30, window_open=False, co2=700.0) == ["airing_finished"]
    assert room.events[-1]["counted"] is True
    assert room.events[-1]["aired_minutes"] == 3
    assert room.state["last_aired"] == datetime(2026, 1, 15, 23, 45, tzinfo=UTC).isoformat()
    assert room.state["today"] == "2026-01-16"
    assert room.result["airings_today"] == 0
    assert room.result["minutes_today"] == 0

    # Seen for the last time after midnight: that one is today's.
    room = Room(co2=1500.0, occupied=True)
    room.now = datetime(2026, 1, 15, 23, 57, tzinfo=UTC)
    room.step()
    room.step(window_open=True)
    for _ in range(3):
        room.step(co2=1200.0)
    assert room.step(30, window_open=False, co2=700.0) == ["airing_finished"]
    assert room.result["airings_today"] == 1
    assert room.result["minutes_today"] == 3


def test_after_i_did_not_air_the_same_fall_starts_no_new_airing():
    room = Room(co2=1400.0, window_open=None, occupied=True)
    for _ in range(4):
        room.step()
    for minute in range(1, 7):
        room.step(co2=420 + (1400 - 420) * math.exp(-(minute - 0.5) / 4))
    assert room.result["airing"]["source"] == "detected"

    room.state, events = end_airing(room.state, room.now, latest=room.samples[-1], aired=False)
    room.samples.clear()
    assert events[-1]["counted"] is False
    # Whatever made the CO2 fall goes on, a fan for example: no new airing.
    kinds = []
    for minute in range(7, 25):
        kinds += room.step(co2=420 + (1400 - 420) * math.exp(-(minute - 0.5) / 4))
    assert "airing_started" not in kinds
    assert room.result["airing"] is None
    assert room.state["detect_after"] is not None
    # Twenty minutes later the room is watched again.
    for _ in range(6):
        room.step(co2=421.0)
    assert room.state["detect_after"] is None


def test_i_did_not_air_takes_back_the_fall_of_the_estimated_co2():
    # No CO2 sensor: the CO2 is estimated from presence. Somebody is in, so
    # it builds up; then the room cools and dries, which is taken for an airing.
    room = Room(co2=None, window_open=None, occupied=True, temperature=21.0, humidity=50.0)
    for _ in range(60):
        room.step(10)
    for _ in range(4):
        room.step()
    before = room.result["co2"]
    assert before > 1200
    assert room.result["state"] == "air"
    falling = [(20.7, 48.5), (20.4, 47.5), (20.1, 46.5), (19.9, 45.8), (19.7, 45.2),
               (19.5, 44.6), (19.4, 44.2), (19.3, 43.8), (19.2, 43.4), (19.1, 43.0), (19.0, 42.7)]
    for temperature, humidity in falling:
        room.step(temperature=temperature, humidity=humidity)
    assert room.result["airing"]["source"] == "detected"
    # While it counts as an airing the estimate falls ...
    assert room.result["co2"] < before
    # ... and what the closed room reaches is kept with it.
    closed = room.state["session"]["closed_co2"]
    assert closed > before

    room.state, events = end_airing(room.state, room.now, latest=room.samples[-1], aired=False)
    assert events[-1]["counted"] is False
    assert room.state["estimated_co2"] == pytest.approx(closed)
    room.step(temperature=19.0, humidity=42.7)
    # No airing recorded, and the room asks what it asked before.
    assert room.result["airing"] is None
    assert room.result["airings_today"] == 0
    assert room.result["co2"] >= before
    assert room.result["state"] == "air"
    assert room.result["recommended"] is True


def test_a_reading_that_drops_out_is_said_on_the_airing():
    room = Room(co2=1500.0, occupied=True)
    room.step()
    room.step(window_open=True)
    room.step(co2=1300.0)
    assert room.result["airing"]["unmeasured"] is False
    # One missed reading: the last one stands in, still a measurement.
    room.step(co2=None)
    assert room.result["airing"]["unmeasured"] is False
    # Gone for longer: only the clock is left.
    room.step(11, co2=None)
    assert room.result["airing"]["unmeasured"] is True


def test_a_sensor_that_drops_out_does_not_end_a_noticed_airing():
    # No window contact and no CO2 sensor: the airing is noticed because the
    # room cools and dries.
    room = Room(co2=None, window_open=None, temperature=21.0, humidity=50.0)
    for _ in range(4):
        room.step()
    falling = [(20.7, 48.5), (20.4, 47.5), (20.1, 46.5), (19.9, 45.8), (19.7, 45.2),
               (19.5, 44.6), (19.4, 44.2), (19.3, 43.8), (19.2, 43.4), (19.1, 43.0), (19.0, 42.7)]
    kinds = []
    for temperature, humidity in falling:
        kinds += room.step(temperature=temperature, humidity=humidity)
    assert "airing_started" in kinds
    assert room.result["airing"]["source"] == "detected"
    assert room.result["airing"]["elapsed_minutes"] >= 10
    # The sensor misses three readings: the room is still being aired.
    kinds = []
    for _ in range(3):
        kinds += room.step(temperature=None, humidity=None)
    assert "airing_finished" not in kinds
    assert room.result["airing"]["source"] == "detected"
    # It comes back, still cooling: the same airing goes on.
    kinds = []
    for temperature, humidity in ((18.6, 42.0), (18.5, 41.8), (18.4, 41.6)):
        kinds += room.step(temperature=temperature, humidity=humidity)
    assert "airing_finished" not in kinds
    assert room.result["airing"]["source"] == "detected"


def test_a_missed_temperature_reading_does_not_hand_an_airing_to_the_clock():
    # A warm evening, aired to cool down: the thermometer decides the end.
    evening = {"temperature": 17.0, "mean_temperature": 19.0, "humidity": 60.0, "wind_speed": 1.0}
    room = Room(temperature=27.0, co2=600.0, outdoor=evening, occupied=True)
    room.step()
    room.step(window_open=True)
    room.step(5, temperature=26.0)
    # One reading missing: the room looks the same, and is not called done.
    room.step(temperature=None)
    assert room.result["temperature"] == 26.0
    assert room.result["state"] == "airing"
    assert room.result["airing"]["unmeasured"] is False
    assert room.result["airing"]["cooling"] is True
    # The card names the temperature the airing goes down to.
    assert room.result["airing"]["cool_to"] == AirSettings().cooling_from == 24.0
    # Missing for longer: not held any more.
    room.step(11, temperature=None)
    assert room.result["temperature"] is None


def test_a_paused_room_sends_its_event_once_the_pause_ends():
    room = Room(co2=600.0)
    room.step()
    room.state["snoozed_until"] = (room.now + timedelta(hours=1)).isoformat()
    # The room starts asking during the pause: no event for automations.
    assert "airing_recommended" not in room.step(co2=1500.0)
    assert "airing_recommended" not in room.step()
    # The pause ends while it still asks: now the event comes, once.
    assert "airing_recommended" in room.step(61)
    assert "airing_recommended" not in room.step()


def test_a_long_airing_is_learned_up_to_the_moment_it_was_enough():
    room = Room(co2=1500.0, occupied=True)
    room.step()
    room.step(window_open=True)
    # The room exchanges with a time constant of 5 minutes. The window stays
    # open long after the air was fresh, and the sensor reads 40 ppm high.
    for minute in range(1, 31):
        room.step(co2=420 + (1500 - 420) * math.exp(-minute / 5) + 40 * (1 - math.exp(-minute / 5)))
    assert room.step(window_open=False) == ["airing_finished"]
    learned = room.events[-1]["learned"]
    assert learned["tracer"] == "co2"
    # Learned from start to enough, not from start to a closed window half an
    # hour later, where the offset would have doubled the time constant.
    assert learned["time_constant"] == pytest.approx(5.2, abs=0.4)


def test_a_room_that_asks_to_cool_down_says_to_what_temperature():
    evening = {"temperature": 17.0, "mean_temperature": 19.0, "humidity": 60.0, "wind_speed": 1.0}

    def asked(temperature, co2, outdoor=evening):
        room = Room(temperature=temperature, co2=co2, outdoor=outdoor, occupied=True)
        room.step()
        return room, (room.result["reason"], room.result["minutes"], room.result["cool_to"])

    # Warm with some CO2: cooling is the reason, without a time, down to
    # where cooling starts.
    _warm_room, warm = asked(27.0, 950.0)
    assert warm == ("cooling", None, 24.0)
    # Stuffy and warm at once: the CO2 is the reason that is said, but the
    # airing has no time either and lasts until the room is cool. The message
    # that asks for it needs that temperature just the same.
    room, stuffy = asked(27.0, 1700.0)
    assert stuffy == ("co2", None, 24.0)
    room.step(window_open=True)
    assert room.state["session"]["cooling"] is True
    assert room.result["airing"]["cool_to"] == 24.0
    # Stuffy and hardly warm: an airing with a time, and no temperature to
    # go down to.
    _timed_room, timed = asked(25.0, 1700.0)
    assert timed[0] == "co2" and timed[1] is not None and timed[2] is None
    # Warm while it is warmer outside: the windows stay closed, so there is
    # nothing to cool down to.
    hot = {**evening, "temperature": 31.0, "mean_temperature": 29.0}
    room, closed = asked(27.0, 950.0, hot)
    assert room.result["state"] == "keep_closed"
    assert closed == ("cooling", None, None)


def test_a_cooling_airing_is_not_ended_by_fresh_air():
    # A warm summer evening: 27 degrees and some CO2 inside, cool outside.
    evening = {"temperature": 17.0, "mean_temperature": 19.0, "humidity": 60.0, "wind_speed": 1.0}
    room = Room(temperature=27.0, co2=950.0, outdoor=evening, occupied=True)
    room.step()
    assert room.result["state"] == "air"
    assert room.result["minutes"] is None
    room.step(window_open=True)
    assert room.state["session"]["cooling"] is True
    # The CO2 is long gone, the room is still warm: keep it open.
    room.step(5, co2=600.0, temperature=26.0)
    assert room.result["state"] == "airing"
    # Back where cooling starts: done.
    room.step(5, co2=500.0, temperature=23.8)
    assert room.result["state"] == "aired_enough"


def test_a_guessed_end_of_an_airing_is_followed_by_the_measured_end_once():
    evening = {"temperature": 17.0, "mean_temperature": 19.0, "humidity": 60.0, "wind_speed": 1.0}
    room = Room(temperature=27.0, co2=950.0, outdoor=evening, occupied=True)
    room.step()
    room.step(window_open=True)
    room.walk(5, co2=900.0, temperature=26.0)
    room.walk(5, co2=880.0, temperature=None)
    room.walk(6, co2=860.0, temperature=None)

    def enough():
        return [event for event in room.events if event["type"] == "aired_enough"]

    # Fresh, but the temperature is gone: only a guess that the room is done.
    room.walk(5, co2=600.0, temperature=None)
    assert room.result["state"] == "aired_enough"
    assert enough() == [{"type": "aired_enough", "measured": False}]
    # The temperature is back and the room still warm: the airing goes on.
    room.step(1, temperature=25.5)
    assert room.result["state"] == "airing"
    # Cool enough as measured: the measured end follows, once.
    room.step(5, temperature=23.5)
    assert room.result["state"] == "aired_enough"
    room.step(1)
    # The temperature goes again: no guess after the measured end.
    room.step(12, temperature=None)
    assert enough() == [
        {"type": "aired_enough", "measured": False},
        {"type": "aired_enough", "measured": True},
    ]


def test_an_airing_for_an_estimated_co2_ends_as_a_guess():
    # No CO2 sensor: the CO2 is estimated from presence, and only the
    # planned time can say the airing is done.
    room = Room(co2=None, occupied=True)
    for _ in range(60):
        room.step(5)
    assert room.result["state"] == "air"
    assert room.result["reason"] == "co2"
    room.step(window_open=True)
    planned = room.state["session"]["planned_minutes"]
    assert planned
    room.step(planned - 1)
    assert room.result["state"] == "airing"
    room.step(1)
    assert room.result["state"] == "aired_enough"
    assert room.result["airing"]["timed"] is True
    assert room.result["airing"]["unmeasured"] is False
    room.step(1)
    room.step(1)
    enough = [event for event in room.events if event["type"] == "aired_enough"]
    assert enough == [{"type": "aired_enough", "measured": False}]


def test_a_cooling_airing_that_loses_its_temperature_asks_to_check_the_window():
    evening = {"temperature": 17.0, "mean_temperature": 19.0, "humidity": 60.0, "wind_speed": 1.0}
    room = Room(temperature=27.0, co2=950.0, outdoor=evening, occupied=True)
    room.step()
    room.step(window_open=True)
    room.walk(5, co2=900.0, temperature=26.0)
    assert room.result["state"] == "airing"
    # A missed reading is held for a while: nothing changes yet.
    room.walk(5, co2=880.0, temperature=None)
    assert room.result["state"] == "airing"
    assert room.result["airing"]["cool_unknown"] is False
    # Then it is gone. The room was stuffy when the window opened, so the
    # CO2 decides now, and the card says the temperature is gone.
    assert room.walk(6, co2=860.0, temperature=None) == []
    assert room.result["state"] == "airing"
    assert room.result["airing"]["cool_unknown"] is True
    # Fresh: nothing can tell when the room is cool enough, check the window.
    kinds = room.walk(5, co2=600.0, temperature=None)
    assert room.result["state"] == "aired_enough"
    assert room.result["airing"]["cool_unknown"] is True
    assert room.result["airing"]["cooling"] is True
    # Said once, as the end of the airing, so a message can go out.
    assert kinds.count("aired_enough") == 1
    assert room.step(1) == []
    # Closing it ends the airing as usual.
    room.step(1, window_open=False)
    assert room.result["airing"] is None


def test_a_cooling_airing_closes_when_it_is_no_longer_cooler_outside():
    evening = {"temperature": 20.0, "mean_temperature": 21.0, "humidity": 60.0, "wind_speed": 1.0}
    room = Room(temperature=28.0, co2=600.0, outdoor=evening)
    room.step()
    room.step(window_open=True)
    assert room.state["session"]["cooling"] is True
    room.step(10, temperature=27.0)
    assert room.result["state"] == "airing"
    # Still a little cooler outside: the window goes on cooling.
    room.step(10, outdoor={**evening, "temperature": 26.8})
    assert room.result["state"] == "airing"
    # The day warms up: as warm outside as inside, the window cools no more.
    kinds = room.step(10, outdoor={**evening, "temperature": 27.0})
    assert (room.result["state"], room.result["close_reason"]) == ("close_window", "not_cooler")
    assert room.result["airing"]["cooling"] is True
    assert kinds == ["close_window"]
    assert room.events[-1] == {"type": "close_window", "close_reason": "not_cooler", "unfinished": False}
    assert _advice_value(room.result) == "close_window"
    # A reading that wavers around the room's temperature keeps it closing,
    # and says nothing new.
    assert room.step(5, outdoor={**evening, "temperature": 26.7}) == []
    assert (room.result["state"], room.result["close_reason"]) == ("close_window", "not_cooler")
    # A few tenths warmer outside is still about as warm.
    assert room.step(5, outdoor={**evening, "temperature": 27.4}) == []
    assert (room.result["state"], room.result["close_reason"]) == ("close_window", "not_cooler")
    # Clearly warmer outside: the heat comes in now. Still one advice to close.
    assert room.step(5, outdoor={**evening, "temperature": 27.6}) == []
    assert (room.result["state"], room.result["close_reason"]) == ("close_window", "heat")
    assert room.step(5, outdoor={**evening, "temperature": 26.7}) == []
    assert (room.result["state"], room.result["close_reason"]) == ("close_window", "heat")
    # Clearly cooler again: the airing goes on.
    assert room.step(5, outdoor={**evening, "temperature": 26.0}) == []
    assert room.result["state"] == "airing"
    assert room.result["close_reason"] is None


def test_a_cooling_airing_told_to_close_keeps_that_when_the_outdoor_temperature_goes():
    evening = {"temperature": 20.0, "mean_temperature": 21.0, "humidity": 60.0, "wind_speed": 1.0}
    room = Room(temperature=28.0, co2=600.0, outdoor=evening)
    room.step()
    room.step(window_open=True)
    room.step(10, temperature=27.0)
    assert room.step(10, outdoor={**evening, "temperature": 27.0}) == ["close_window"]
    # The weather stops reporting: the advice to close stands, and no weaker
    # "check the window" follows it on the bus or on the sensor.
    assert room.step(5, outdoor={**evening, "temperature": None}) == []
    assert (room.result["state"], room.result["close_reason"]) == ("close_window", "not_cooler")
    assert room.result["airing"]["cool_unknown"] is False
    assert room.result["airing"]["outdoor_unknown"] is False
    assert _advice_value(room.result) == "close_window"
    assert room.step(5) == []
    assert "aired_enough" not in room.kinds()
    # Back and clearly cooler: the airing goes on.
    assert room.step(5, outdoor={**evening, "temperature": 24.0}) == []
    assert room.result["state"] == "airing"


def test_an_airing_under_changing_weather_teaches_nothing_about_warmth_or_drying():
    def aired(outdoor_at_the_end):
        room = Room(co2=1500.0, humidity=70.0, occupied=True)
        room.step()
        room.step(window_open=True)
        for minute in range(1, 9):
            # The outdoor air moves while the window is open.
            share = minute / 8
            outdoor = {
                key: COLD[key] + (outdoor_at_the_end[key] - COLD[key]) * share
                for key in COLD
            }
            room.step(
                co2=420 + (1500 - 420) * math.exp(-minute / 5),
                temperature=20.0 - minute * 0.3,
                humidity=70.0 - minute * 3,
                outdoor=outdoor,
            )
        room.step(window_open=False)
        return room.events[-1]["learned"], room.result["model"]

    steady, model = aired(COLD)
    assert steady["tracer"] == "co2"
    assert "thermal_time_constant" in steady
    assert model["thermal_samples"] == 1
    # Three degrees warmer outside by the end: how fast the room cooled says
    # nothing about the room any more. Its CO2 still does.
    warmer, model = aired({**COLD, "temperature": 8.0})
    assert warmer["tracer"] == "co2"
    assert warmer["time_constant"] == steady["time_constant"]
    assert "thermal_time_constant" not in warmer
    assert (model["exchange_samples"], model["thermal_samples"]) == (1, 0)


def test_an_airing_under_changing_outdoor_moisture_is_not_learned_from_by_its_humidity():
    def aired(humidity_at_the_end, warmer=0.0):
        # No CO2 sensor: the humidity is what the air exchange is learned from.
        room = Room(co2=None, humidity=75.0, occupied=None)
        for _ in range(3):
            room.step()
        room.step(window_open=True)
        for minute in range(1, 9):
            share = minute / 8
            outdoor = {**COLD, "humidity": 85.0 + (humidity_at_the_end - 85.0) * share}
            if warmer:
                # Warmer outside, with as much water in the air as before.
                outdoor["temperature"] = COLD["temperature"] + warmer * share
                outdoor["humidity"] = relative_humidity_from_absolute(
                    outdoor["temperature"], absolute_humidity(COLD["temperature"], 85.0)
                )
            room.step(humidity=75.0 - minute * 4, outdoor=outdoor)
        room.step(window_open=False)
        return room.events[-1]["learned"]

    assert aired(85.0)["tracer"] == "humidity"
    # Much drier outside by the end than as the window opened.
    assert "tracer" not in aired(60.0)
    # Three degrees warmer outside with the same water in the air: moisture
    # is compared at the temperature of the air, so that teaches nothing
    # about the air exchange either.
    assert "tracer" not in aired(85.0, warmer=3.0)


def test_weather_that_changes_after_the_room_was_done_does_not_spoil_what_is_learned():
    def aired(outdoor_afterwards):
        room = Room(co2=1500.0, humidity=70.0, occupied=True)
        room.step()
        room.step(window_open=True)
        done = None
        for minute in range(1, 17):
            if done is None and room.result["state"] != "airing":
                done = minute - 1
            room.step(
                co2=420 + (1500 - 420) * math.exp(-minute / 5),
                temperature=20.0 - min(minute, 10) * 0.45,
                humidity=70.0 - min(minute, 10) * 3,
                # The weather turns once the room said it was done.
                outdoor=COLD if done is None else outdoor_afterwards,
            )
        room.step(window_open=False)
        return done, room.events[-1]["learned"], room.result["model"]

    done, steady, model = aired(COLD)
    assert done == 7
    assert steady["minutes"] == 7.0
    assert "thermal_time_constant" in steady
    # The window stayed open nine more minutes while it got four degrees
    # warmer outside. What is learned ends where the room was done, so it is
    # the same lesson.
    assert aired({**COLD, "temperature": 9.0}) == (done, steady, model)


def test_a_cooling_airing_that_loses_the_outdoor_temperature_asks_to_check_the_window():
    evening = {"temperature": 20.0, "mean_temperature": 21.0, "humidity": 60.0, "wind_speed": 1.0}
    unknown = {**evening, "temperature": None}
    room = Room(temperature=28.0, co2=600.0, outdoor=evening)
    room.step()
    room.step(window_open=True)
    room.step(10, temperature=27.0)
    assert room.result["state"] == "airing"
    assert room.result["airing"]["outdoor_unknown"] is False
    # The weather stops reporting: nothing tells whether it is still cooler
    # outside, and the room is not cool. Said once, as a guess.
    kinds = room.step(5, outdoor=unknown)
    assert room.result["state"] == "aired_enough"
    assert room.result["airing"]["cool_unknown"] is True
    assert room.result["airing"]["outdoor_unknown"] is True
    assert room.result["temperature"] == 27.0
    assert kinds == ["aired_enough"]
    assert room.events[-1] == {"type": "aired_enough", "measured": False}
    # The Air advice sensor says to check the window, as the card does.
    assert _advice_value(room.result) == "check_window"
    assert room.step(1) == []
    # It is back and still cooler outside: the airing goes on.
    assert room.step(5, outdoor=evening) == []
    assert room.result["state"] == "airing"
    assert room.result["airing"]["cool_unknown"] is False
    assert room.result["airing"]["outdoor_unknown"] is False
    # Gone once more: the same guess, not said again on the bus.
    assert room.step(5, outdoor=unknown) == []
    assert room.result["state"] == "aired_enough"
    room.step(5, outdoor=evening)
    # Cool as measured: the measured end follows, once.
    kinds = room.step(10, temperature=23.8)
    assert room.result["state"] == "aired_enough"
    assert room.result["airing"]["cool_unknown"] is False
    assert kinds == ["aired_enough"]
    assert room.events[-1] == {"type": "aired_enough", "measured": True}


def test_a_cooling_airing_whose_outdoor_temperature_comes_back_warmer_closes():
    evening = {"temperature": 20.0, "mean_temperature": 21.0, "humidity": 60.0, "wind_speed": 1.0}
    room = Room(temperature=28.0, co2=600.0, outdoor=evening)
    room.step()
    room.step(window_open=True)
    room.step(10, temperature=27.0)
    room.step(5, outdoor={**evening, "temperature": None})
    assert room.result["airing"]["cool_unknown"] is True
    kinds = room.step(5, outdoor={**evening, "temperature": 29.0})
    assert (room.result["state"], room.result["close_reason"]) == ("close_window", "heat")
    assert room.result["airing"]["cool_unknown"] is False
    assert kinds == ["close_window"]


def test_a_window_opened_on_the_hint_to_cool_down_is_not_told_to_check():
    # No outdoor temperature at all: the hint says to air once it is cooler
    # outside, and a window opened on it is an airing like any other.
    nothing = {"temperature": None, "mean_temperature": None, "humidity": None, "wind_speed": None}
    room = Room(temperature=28.0, co2=600.0, outdoor=nothing)
    room.step()
    assert room.result["state"] == "air"
    assert room.result["recommended"] is False
    room.step(window_open=True)
    assert room.state["session"]["cooling"] is True
    room.step(10, temperature=27.5)
    assert room.result["state"] == "airing"
    assert room.result["airing"]["cool_unknown"] is False
    # The card can still say when to close it.
    assert room.result["airing"]["outdoor_unknown"] is True
    assert "aired_enough" not in room.kinds()
    # An outdoor temperature that turns up is counted on from then on.
    cooler = {**nothing, "temperature": 20.0}
    room.step(5, outdoor=cooler)
    assert room.result["airing"]["outdoor_unknown"] is False
    kinds = room.step(5, outdoor=nothing)
    assert room.result["state"] == "aired_enough"
    assert room.result["airing"]["cool_unknown"] is True
    assert kinds == ["aired_enough"]


def test_after_a_cut_short_airing_the_room_warms_up_first():
    room = Room(co2=2000.0, occupied=True, heating=True)
    room.step()
    assert room.result["state"] == "air"
    assert room.result["limited_by"] == "temperature"
    room.step(window_open=True)
    assert room.state["session"]["heating"] is True
    planned = room.state["session"]["planned_minutes"]
    room.step(planned, co2=1500.0, temperature=18.6)
    assert room.result["state"] == "close_window"
    room.step(window_open=False, co2=1500.0, temperature=18.6)
    # Still stuffy, but the room cooled: it warms up before the next airing.
    assert room.result["state"] == "warming_up"
    assert room.result["recommended"] is False
    assert 1 <= room.result["warm_up_minutes"] <= 20
    assert room.result["next_airing"] is not None
    # Warm again within half a degree, but the window stays closed for at
    # least 10 minutes; then it asks again.
    room.step(5, temperature=19.6)
    assert room.result["state"] == "warming_up"
    room.step(5)
    assert room.result["state"] == "air"
    assert room.result["recommended"] is True
    assert room.state["warm_up"] is None


def test_a_room_without_a_temperature_also_warms_up_after_an_airing_kept_short():
    room = Room(co2=2000.0, occupied=True, heating=True, temperature=None)
    room.step()
    assert room.result["state"] == "air"
    assert room.result["limited_by"] == "temperature"
    room.step(window_open=True)
    room.step(room.state["session"]["planned_minutes"], co2=1500.0)
    assert room.result["state"] == "close_window"
    room.step(window_open=False, co2=1500.0)
    # Still stuffy, and nothing tells when it is warm again: the usual wait.
    assert room.result["state"] == "warming_up"
    assert room.result["recommended"] is False
    assert 1 <= room.result["warm_up_minutes"] <= 20
    room.step(10, co2=1550.0)
    assert room.result["state"] == "warming_up"
    room.step(11, co2=1600.0)
    assert room.result["state"] == "air"
    assert room.state["warm_up"] is None


def _air_until_closed(room, **values):
    room.step(window_open=True)
    for _ in range(60):
        room.step(**values)
        if room.result["state"] == "close_window":
            return room.result["close_reason"]
    return None


def test_an_airing_closed_after_a_long_time_waits_to_warm_up():
    # Mild weather in the heating season: nothing keeps the time short, so
    # the window closes once it has been open for twice the planned time.
    room = Room(co2=2000.0, occupied=True, heating=True, outdoor=MILD)
    room.step()
    assert room.result["state"] == "air"
    assert room.result["limited_by"] is None
    assert _air_until_closed(room, co2=1900.0, temperature=19.0) == "long"
    room.step(window_open=False)
    assert room.result["state"] == "warming_up"
    assert room.result["recommended"] is False
    # Warm again, but the window stays closed for at least 10 minutes.
    room.step(5, temperature=19.8)
    assert room.result["state"] == "warming_up"
    assert room.result["warm_up_minutes"] == 5
    # Then it asks for the air that is still stuffy.
    room.step(5)
    assert room.result["state"] == "air"
    # Without a temperature it waits the usual 20 minutes.
    room = Room(co2=2000.0, occupied=True, heating=True, outdoor=MILD, temperature=None)
    room.step()
    assert _air_until_closed(room, co2=1900.0) == "long"
    room.step(window_open=False)
    assert room.result["state"] == "warming_up"
    room.step(10)
    assert room.result["state"] == "warming_up"
    room.step(11)
    assert room.result["state"] == "air"


def test_a_room_closed_to_keep_the_warmth_in_is_not_asked_to_open_at_once():
    # The heating keeps up, so the room did not cool, but the window was
    # open long: it stays closed a little while before it asks again.
    room = Room(co2=2000.0, occupied=True, heating=True, outdoor=MILD)
    room.step()
    assert _air_until_closed(room, co2=1900.0) == "long"
    room.step(window_open=False)
    assert room.result["state"] == "warming_up"
    assert room.result["warm_up_minutes"] == 10
    room.step(9)
    assert room.result["state"] == "warming_up"
    room.step(1)
    assert room.result["state"] == "air"


def test_a_room_closed_long_for_another_room_at_its_window_also_warms_up():
    room = Room(co2=2000.0, occupied=True, heating=True, outdoor=MILD, temperature=None)
    room.step()
    room.step(window_open=True)
    room.step(3, co2=1900.0)
    # The room it shares the window with closed it for being open long.
    room.state["session"]["group_close_reason"] = "long"
    room.step(window_open=False)
    assert room.result["state"] == "warming_up"


def test_a_held_co2_reading_keeps_the_learned_forecast():
    room = Room(co2=700.0, occupied=True)
    room.state["model"]["co2_rise_per_hour"] = 200.0
    room.step()
    # 500 ppm to go at the learned 200 ppm an hour.
    left = datetime.fromisoformat(room.result["next_airing"]) - room.now
    assert abs(left - timedelta(minutes=150)) < timedelta(minutes=1)
    # The sensor misses a reading: the last one is held and still counts as
    # measured, so the forecast does not switch to the estimate's model.
    room.step(co2=None)
    assert room.result["co2"] == 700.0
    held = datetime.fromisoformat(room.result["next_airing"]) - room.now
    assert abs(held - left) < timedelta(minutes=1)


def test_the_next_airing_after_warming_up_counts_what_is_still_cooled():
    room = Room(co2=2000.0, occupied=True, heating=True)
    room.step()
    full = room.result["minutes"]
    room.step(window_open=True)
    room.step(room.state["session"]["planned_minutes"], co2=1500.0, temperature=18.6)
    room.step(window_open=False)
    # Twenty minutes on, still more than a degree cooler than before.
    room.step(21, temperature=18.8)
    assert room.result["state"] == "air"
    assert room.result["minutes"] < full


def test_the_mould_risk_follows_the_humidity_of_the_day():
    room = Room(humidity=55.0, heating=True)
    for _ in range(72):
        room.step(10)
    calm = room.result["mould_level"]
    # A shower: the humidity peaks, the risk of the day hardly moves.
    room.step(humidity=85.0)
    assert room.result["surface_humidity"] > room.result["surface_humidity_day"]
    assert room.result["mould_level"] == calm


def test_marking_a_room_as_aired_is_not_a_new_request_to_air():
    room = Room(co2=1500.0)
    room.step()
    since = room.result["recommended_since"]
    room.state = mark_aired(room.state, room.now, room.now.date().isoformat())
    # The sensors still ask for air: the same request, no new event.
    assert room.step() == []
    assert room.result["recommended_since"] == since


def test_a_second_cold_airing_keeps_the_first_start_temperature():
    room = Room(co2=2000.0, occupied=True, heating=True)
    room.step()
    room.step(window_open=True)
    room.step(room.state["session"]["planned_minutes"], co2=1500.0, temperature=18.6)
    room.step(window_open=False)
    assert room.state["warm_up"]["temperature"] == 20.0
    # Not warm again yet, but stuffy: a shorter airing from 18.8 degrees.
    room.step(21, temperature=18.8)
    assert room.result["state"] == "air"
    room.step(window_open=True)
    room.step(room.state["session"]["planned_minutes"], co2=1300.0, temperature=18.2)
    room.step(window_open=False)
    # The room still has to get back to where the first airing started.
    assert room.state["warm_up"]["temperature"] == 20.0
    # Half a degree back up is not warm again.
    room.step(25, temperature=18.7)
    assert room.state["warm_up"] is not None


def test_the_cooling_allowance_is_set_when_an_airing_starts():
    room = Room(co2=2000.0, occupied=True, heating=True)
    room.step()
    room.step(window_open=True)
    room.step(room.state["session"]["planned_minutes"], co2=1500.0, temperature=18.6)
    room.step(window_open=False)
    room.step(21, temperature=18.8)
    room.step(window_open=True)
    allowance = room.state["session"]["max_drop"]
    # 1.2 degrees still cooled from the last airing counts against this one.
    assert allowance == pytest.approx(0.8)
    # Cooling during this airing does not shrink what it may cool.
    room.step(1, temperature=18.6)
    assert room.state["session"]["max_drop"] == allowance


def test_a_request_for_fresh_air_in_a_warm_room_stays_one_for_fresh_air():
    mild = {"temperature": 20.0, "mean_temperature": 20.0, "humidity": 60.0, "wind_speed": 1.0}
    room = Room(temperature=25.5, co2=1300.0, occupied=True, outdoor=mild)
    assert room.step() == ["airing_recommended"]
    assert room.state["asked_reasons"] == ["co2"]
    planned = room.result["minutes"]
    assert planned is not None
    # A minute later the warmth does not take the request over.
    room.step()
    assert room.result["reason"] == "co2"
    assert room.result["minutes"] == planned
    assert room.state["asked_reasons"] == ["co2"]
    room.step(window_open=True)
    assert room.state["session"]["cooling"] is False
    assert room.result["airing"]["cool_to"] is None
    assert room.state["session"]["planned_minutes"] == planned
    # Once the request is over, nothing is held any more.
    room.step(window_open=False, co2=700.0)
    assert room.state["asked_reasons"] is None


def test_co2_around_the_limit_asks_for_air_once():
    room = Room(co2=1210.0)
    assert room.step() == ["airing_recommended"]
    # A sensor that hovers around 1200 ppm for a quarter of an hour.
    for minute in range(15):
        assert room.step(co2=1190.0 if minute % 2 == 0 else 1210.0) == []
        assert room.result["recommended"] is True
    assert room.kinds().count("airing_recommended") == 1
    # Clearly better: the request ends.
    room.step(co2=1050.0)
    assert room.result["recommended"] is False


def test_a_co2_sensor_that_misses_readings_does_not_make_the_room_fresh():
    room = Room(co2=1400.0, occupied=True)
    assert room.step() == ["airing_recommended"]
    assert room.result["co2_held"] is False
    for _ in range(8):
        assert room.step(co2=None) == []
        assert room.result["recommended"] is True
        assert room.result["co2"] == 1400
        # The sensor's own last reading, said as such and not as an estimate.
        assert room.result["co2_held"] is True
    # Quiet for longer: estimated on from the last reading, not from fresh air.
    room.step(5, co2=None)
    assert room.result["co2_held"] is False
    assert room.result["co2_estimated"] is True
    assert room.result["co2"] > 1300
    assert room.result["recommended"] is True
    assert room.kinds().count("airing_recommended") == 1


def test_a_reading_no_room_can_have_counts_as_missed():
    room = Room(co2=1500.0, occupied=True)
    room.step()
    assert room.step(window_open=True) == ["airing_started"]
    room.step(co2=1300.0)
    # A sensor that says 0 ppm for a moment does not end the airing: the
    # last real reading stands in, as for a missed one.
    assert room.step(co2=0.0) == []
    assert room.result["state"] == "airing"
    assert room.result["co2"] == 1300
    assert room.result["co2_held"] is True
    # The same for a humidity of 0% and a temperature no room has, or one
    # above what the advice judges a room at.
    room.step(co2=1280.0, humidity=0.0, temperature=-80.0)
    assert room.result["temperature"] == 20.0
    room.step(co2=1280.0, humidity=0.0, temperature=65.0)
    assert room.result["state"] == "airing"
    assert room.result["humidity"] == 50.0
    assert room.result["temperature"] == 20.0
    assert all(sample.get("co2") != 0.0 for sample in room.samples)


def test_a_sensor_stopping_in_a_room_with_two_does_not_start_an_airing():
    # Two sensors, 2000 and 600 ppm: the room reads 1300.
    both = {"co2": ["a", "b"]}
    room = Room(co2=1300.0, occupied=True, window_open=None, sources=both)
    for _ in range(5):
        room.step()
    # The first one stops: the room reads the second one's 600 ppm.
    assert room.step(co2=600.0, sources={"co2": ["b"]}) == []
    assert room.result["airing"] is None
    assert room.state["sources"]["co2"] == ["b"]
    # The same drop from the same sensors is an airing.
    same = Room(co2=1300.0, occupied=True, window_open=None, sources=both)
    for _ in range(5):
        same.step()
    assert "airing_started" in same.step(co2=600.0)


def test_an_airing_is_not_judged_across_a_change_of_its_sensors():
    both = {"co2": ["a", "b"]}
    room = Room(co2=1300.0, humidity=None, temperature=None, occupied=True, sources=both)
    room.step()
    assert room.step(window_open=True) == ["airing_started"]
    room.step(co2=1250.0)
    # The first sensor stops: 600 ppm from the second alone, the air unchanged.
    # Not Aired enough: the last comparable reading stands in.
    assert room.step(co2=600.0, sources={"co2": ["b"]}) == []
    assert room.result["state"] == "airing"
    assert room.result["co2"] == 1250
    assert room.result["co2_held"] is True
    assert room.state["session"]["mixed"] == ["co2"]
    # A reading no room can have, or none at all: the same.
    assert room.step(co2=0.0) == []
    assert room.step(co2=None, sources={"co2": []}) == []
    # It comes back: still not compared with the start of this airing.
    assert room.step(co2=1150.0, sources=both) == []
    assert room.result["co2"] == 1250
    assert room.state["session"]["mixed"] == ["co2"]
    # After the hold the estimate carries on, on the time the window is open.
    for _ in range(8):
        room.step()
    assert room.result["co2_held"] is False
    assert room.result["co2_estimated"] is True
    # Closed: it counts, and the CO2 of this airing is not learned from.
    model = dict(room.state["model"])
    room.step(window_open=False)
    finished = [event for event in room.events if event["type"] == "airing_finished"][-1]
    assert finished["counted"] is True
    assert "tracer" not in finished["learned"]
    assert room.state["model"]["exchange_factor"] == model["exchange_factor"]
    # The next readings are compared again, from the sensors there are now.
    assert room.state["session"] is None
    room.step(co2=1100.0)
    assert room.result["co2"] == 1100
    assert room.result["co2_estimated"] is False


@pytest.mark.parametrize("how", ["changed", "stopped"])
def test_an_airing_noticed_from_the_readings_ends_when_none_of_them_is_left(how):
    # No window contact: the CO2 falling shows the airing.
    both = {"co2": ["a", "b"], "temperature": ["a", "b"], "humidity": ["a", "b"]}
    room = Room(co2=1300.0, occupied=True, window_open=None, sources=both)
    for _ in range(5):
        room.step()
    for co2 in (1250.0, 1150.0, 1050.0):
        room.step(co2=co2)
    assert "airing_started" in room.kinds()
    for co2 in (1000.0, 960.0, 920.0, 890.0, 860.0, 830.0, 800.0, 780.0, 760.0):
        room.step(co2=co2)
    if how == "changed":
        # One of two multi-sensors drops out: CO2, temperature and humidity
        # all change sensors at once, so none is compared with the start.
        one = {"co2": ["b"], "temperature": ["b"], "humidity": ["b"]}
        assert room.step(co2=600.0, temperature=21.0, humidity=45.0, sources=one) == []
    else:
        # The room's only sensor goes offline.
        none = {"co2": [], "temperature": [], "humidity": []}
        assert room.step(co2=None, temperature=None, humidity=None, sources=none) == []
    assert room.result["state"] == "airing"
    # Ten minutes without a reading that can show the window shut: the
    # airing ends, on the readings from before, not an hour later.
    for _ in range(9):
        assert room.step() == []
    assert room.result["state"] == "airing"
    room.step()
    room.step()
    finished = [event for event in room.events if event["type"] == "airing_finished"]
    assert len(finished) == 1
    assert finished[0]["counted"] is True
    # It ended where the CO2 was last seen falling, not when it was given up.
    assert finished[0]["aired_minutes"] <= 13
    assert room.state["session"] is None


def test_an_airing_noticed_before_a_restart_waits_for_the_readings():
    # The history is kept in memory only: after a quick restart the airing
    # goes on with none, and the sensors take a few minutes to report.
    room = Room(co2=1300.0, occupied=True, window_open=None)
    for _ in range(5):
        room.step()
    for co2 in (1250.0, 1150.0, 1050.0, 1000.0, 960.0):
        room.step(co2=co2)
    assert room.result["state"] == "airing"
    room.samples.clear()
    for _ in range(9):
        assert room.step(co2=None, temperature=None, humidity=None) == []
    assert room.result["state"] == "airing"
    # Back: the airing goes on as before.
    room.step(co2=900.0, temperature=20.0, humidity=50.0)
    assert room.result["state"] == "airing"
    assert room.kinds().count("airing_finished") == 0


def test_an_airing_ends_when_the_room_loses_its_way_to_air_it():
    room = Room(co2=1300.0, occupied=True, window_open=True)
    for _ in range(6):
        room.step()
    assert room.result["state"] == "airing"
    # Its window is set to none: no window left to close or to follow.
    room.step(window_open=None, detect=False)
    finished = [event for event in room.events if event["type"] == "airing_finished"]
    assert len(finished) == 1
    assert finished[0]["learned"] is False
    assert room.state["session"] is None
    assert room.result["airing"] is None


def test_an_airing_noticed_from_the_readings_is_not_ended_by_a_change_of_sensors():
    # No window contact: the CO2 falling shows the airing. The temperature
    # stays level, as on a mild day.
    both = {"co2": ["a", "b"]}
    room = Room(co2=1300.0, occupied=True, window_open=None, sources=both)
    for _ in range(5):
        room.step()
    for co2 in (1250.0, 1150.0, 1050.0):
        room.step(co2=co2)
    assert "airing_started" in room.kinds()
    for co2 in (1000.0, 960.0, 920.0, 890.0, 860.0, 830.0, 800.0, 780.0, 760.0):
        room.step(co2=co2)
    assert room.result["state"] == "airing"
    # Eleven minutes in, the first sensor stops: the second one alone reads
    # 600 ppm. The airing goes on, on the last comparable reading.
    assert room.step(co2=600.0, sources={"co2": ["b"]}) == []
    assert room.result["state"] == "airing"
    assert room.result["co2_held"] is True
    assert room.result["airing"]["sensors_changed"] == ["co2"]
    # As for a sensor gone quiet: the level temperature only decides once
    # the CO2 has been missing for ten minutes.
    for _ in range(8):
        assert room.step() == []
    assert room.result["state"] == "airing"
    for _ in range(4):
        room.step()
    finished = [event for event in room.events if event["type"] == "airing_finished"]
    assert len(finished) == 1
    assert finished[0]["counted"] is True
    # Over: the readings from before are set aside, so the second sensor's
    # 600 ppm is not compared with them, and a new airing starts only from
    # a real drop.
    assert room.state["session"] is None
    room.step()
    assert room.state["unsettled"] == []
    assert all(sample["co2"] in (None, 600.0) for sample in room.samples)
    for _ in range(4):
        room.step()
    assert room.kinds().count("airing_started") == 1


@pytest.mark.parametrize(
    ("metric", "before", "after"),
    [("humidity", 50.0, 60.0), ("temperature", 20.0, 22.5)],
)
def test_a_change_of_sensors_teaches_no_build_up_of_moisture(metric, before, after):
    sources = {"temperature": ["t1", "t2"], "humidity": ["h1", "h2"], "co2": ["c"]}
    room = Room(window_open=None, sources=sources, **{metric: before})
    for _ in range(30):
        room.step()
    # One of two sensors stops: the room reads differently, the air is the same.
    room.step(**{metric: after}, sources={**sources, metric: sources[metric][1:]})
    assert room.state["build_up"]["at"] == room.now.isoformat()
    for _ in range(61):
        room.step()
    model = room.state["model"]
    assert model["humidity_rise_samples"] == 1
    assert model["humidity_rise_per_hour"] == 0.0
    assert room.kinds() == []


def test_a_room_without_a_way_to_air_it_does_not_start_an_airing_from_its_readings():
    # A door opened: the CO2 drops, but there is no window to close afterwards.
    room = Room(co2=1500.0, occupied=True, window_open=None, detect=False)
    for _ in range(5):
        room.step()
    for co2 in (1300.0, 1100.0, 900.0, 700.0, 600.0):
        room.step(co2=co2)
    assert "airing_started" not in room.kinds()
    assert room.result["airing"] is None


def test_the_day_humidity_is_a_plain_mean_until_a_day_is_known():
    from custom_components.smarthomeshop.air_physics import absolute_humidity

    room = Room(humidity=50.0)
    room.step()
    for _ in range(24):
        room.step(10, humidity=50.0)
    # Too few hours for a mould risk.
    assert room.result["day_hours"] is None
    assert room.result["mould_level"] is None
    for _ in range(24):
        room.step(10, humidity=70.0)
    mean = (absolute_humidity(20.0, 50.0) + absolute_humidity(20.0, 70.0)) / 2
    assert room.state["day_humidity"]["value"] == pytest.approx(mean, rel=1e-6)
    assert room.result["day_hours"] == 8


def test_hours_without_readings_do_not_count_for_the_day_humidity():
    from custom_components.smarthomeshop.air_physics import absolute_humidity

    room = Room(humidity=50.0)
    room.step()
    for _ in range(12):
        room.step(10, humidity=50.0)
    # Six hours without a reading, then a shower when it comes back.
    room.step(6 * 60, humidity=85.0)
    # Two hours of readings plus a quarter of an hour for the gap, not eight.
    assert room.state["day_humidity"]["observed"] == pytest.approx(135)
    assert room.result["mould_level"] is None
    # The shower weighs for that quarter of an hour, not for six hours.
    expected = absolute_humidity(20.0, 50.0) + (absolute_humidity(20.0, 85.0) - absolute_humidity(20.0, 50.0)) * 15 / 135
    assert room.state["day_humidity"]["value"] == pytest.approx(expected, rel=1e-6)


def test_a_day_average_from_before_a_long_gap_no_longer_counts():
    from custom_components.smarthomeshop.air_physics import absolute_humidity

    room = Room(humidity=55.0)
    # A full day of readings, from three days ago.
    room.state["day_humidity"] = {"value": 14.0, "at": (START - timedelta(days=3)).isoformat(), "observed": 24 * 60}
    room.step()
    # It starts again from now: no mould risk on readings that old.
    assert room.state["day_humidity"]["value"] == pytest.approx(absolute_humidity(20.0, 55.0), rel=1e-6)
    assert room.state["day_humidity"]["observed"] == 0
    assert room.result["day_hours"] is None
    assert room.result["mould_level"] is None
    # Twenty hours ago: only its last four hours still lie within the past day,
    # too few to judge the mould risk on.
    room = Room(humidity=55.0)
    room.state["day_humidity"] = {"value": 14.0, "at": (START - timedelta(hours=20)).isoformat(), "observed": 24 * 60}
    room.step()
    assert room.state["day_humidity"]["observed"] == pytest.approx(4 * 60 - 1 + 15)
    assert room.result["mould_level"] is None


def test_an_airing_asked_together_with_another_room_follows_the_one_plan():
    alone = Room(co2=1500.0, occupied=True)
    alone.step()
    own = alone.result["minutes"]
    alone.step(window_open=True)
    assert alone.result["airing"]["planned_minutes"] == own
    # One message for this room and the room aired through its window, kept
    # short by the warmth of a room at that window.
    room = Room(co2=1500.0, occupied=True)
    room.step()
    room.step(window_open=True, plan={"minutes": own + 5, "limited_by": "temperature"})
    assert room.result["airing"]["planned_minutes"] == own + 5
    assert room.state["session"]["limited_by"] == "temperature"


def test_a_day_average_kept_from_before_counts_as_a_whole_day():
    room = Room(humidity=55.0)
    room.state["day_humidity"] = {"value": 9.0, "at": START.isoformat()}
    room.step()
    assert room.result["day_hours"] == 24
    assert room.state["day_humidity"]["observed"] == 24 * 60
    # A record that knew when it began counts the time since then.
    room = Room(humidity=55.0)
    room.state["day_humidity"] = {
        "value": 9.0,
        "at": START.isoformat(),
        "since": (START - timedelta(hours=7)).isoformat(),
    }
    room.step()
    assert room.result["day_hours"] == 7


def test_an_airing_noticed_later_follows_the_plan_of_when_it_began():
    start = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
    early, late = {"minutes": 9}, {"minutes": 4}
    history = [(start, early), (start + timedelta(minutes=6), late)]
    # Opened at minute 3, noticed at minute 8: the plan of minute 3.
    assert _plan_at(history, start + timedelta(minutes=3), late) is early
    assert _plan_at(history, start + timedelta(minutes=7), late) is late
    # Before anything was known, the oldest plan; without a history, the current one.
    assert _plan_at(history, start - timedelta(minutes=5), late) is early
    assert _plan_at([], start, late) is late


def test_an_airing_advised_briefly_ends_at_its_planned_time():
    # Stale air, but the outdoor air is more humid: a short airing only.
    humid = {"temperature": 24.0, "mean_temperature": 20.0, "humidity": 85.0, "wind_speed": 1.0}
    room = Room(temperature=21.0, humidity=72.0, co2=1500.0, occupied=True, outdoor=humid)
    room.step()
    assert room.result["state"] == "air_briefly"
    planned = room.result["minutes"]
    room.step(window_open=True)
    assert room.state["session"]["brief"] == "humid"
    kinds = []
    for _ in range(math.ceil(planned) + 1):
        kinds += room.step(co2=1300.0)
    # Past its time and the air is not fresh yet: close all the same.
    assert room.result["state"] == "close_window"
    assert room.result["close_reason"] == "brief"
    assert room.result["airing"]["brief"] == "humid"
    assert kinds.count("close_window") == 1


def test_an_airing_across_a_gap_ends_where_it_was_last_seen():
    room = Room(co2=1500.0, occupied=True)
    room.step()
    room.step(window_open=True)
    for _ in range(3):
        room.step(co2=1200.0)
    samples = room.result["model"]["exchange_samples"]
    # The advice was off for half an hour; the window is closed by then.
    assert room.step(30, window_open=False, co2=700.0) == ["airing_finished"]
    finished = room.events[-1]
    # Counted up to where it was last seen, and nothing learned from it.
    assert finished["aired_minutes"] == 3
    assert finished["counted"] is True and finished["learned"] is False
    assert room.result["minutes_today"] == 3
    assert room.result["model"]["exchange_samples"] == samples
    assert room.result["airing"] is None

    # A window still open after the gap starts a new airing.
    room = Room(co2=1500.0, occupied=True)
    room.step()
    room.step(window_open=True)
    room.step(co2=1300.0)
    assert room.step(30, co2=900.0) == ["airing_finished", "airing_started"]
    assert room.result["airing"]["elapsed_minutes"] == 0


def test_a_room_without_readings_follows_the_time_of_its_request():
    # No readings and no presence sensor: nothing to plan an airing from.
    room = Room(temperature=None, humidity=None, co2=None, occupied=None)
    room.step()
    assert room.result["state"] == "unknown"
    plan = {"minutes": 9, "limited_by": None, "limit_room_id": None}
    room.step(window_open=True, plan=plan)
    airing = room.result["airing"]
    assert airing["planned_minutes"] == 9
    assert airing["borrowed"] is True and airing["open_ended"] is False
    for _ in range(9):
        room.step()
    # The time is over; nothing measured the air, so nothing calls it fresh.
    assert room.result["state"] == "aired_enough"
    assert room.result["airing"]["timed"] is True


def test_a_routine_airing_without_a_co2_reading_ends_as_a_guess():
    # A temperature and a comfortable humidity, no CO2 and no presence: the
    # room asks for nothing, and a window that opens gets the routine time.
    room = Room(co2=None, occupied=None)
    room.step()
    assert room.result["state"] == "ok"
    room.step(window_open=True)
    session = room.state["session"]
    planned = session["planned_minutes"]
    assert planned and session["targets"] == {} and session["borrowed"] is False
    room.step(math.ceil(planned) - 1)
    assert room.result["state"] == "airing"
    room.step(1)
    # The time is over and no reading says the air is fresh: not "measured".
    assert room.result["state"] == "aired_enough"
    assert room.result["airing"]["timed"] is True
    assert room.result["airing"]["unmeasured"] is False
    room.step(1)
    assert [event for event in room.events if event["type"] == "aired_enough"] == [
        {"type": "aired_enough", "measured": False}
    ]

    # The same room with a CO2 sensor that reads fresh air: that is measured.
    room = Room(co2=620.0, occupied=None)
    room.step()
    room.step(window_open=True)
    session = room.state["session"]
    assert session["targets"] == {}
    room.step(math.ceil(session["planned_minutes"]), co2=560.0)
    assert room.result["state"] == "aired_enough"
    assert room.result["airing"]["timed"] is False
    assert [event for event in room.events if event["type"] == "aired_enough"] == [
        {"type": "aired_enough", "measured": True}
    ]


def test_a_routine_airing_noticed_from_the_readings_ends_as_a_guess():
    # No window contact, no CO2 and no presence: the airing is noticed
    # because the room cools and dries, and it has nothing to reach.
    room = Room(co2=None, window_open=None, occupied=None, temperature=21.0, humidity=50.0)
    for _ in range(4):
        room.step()
    assert room.result["state"] == "ok"
    falling = [(20.7, 48.5), (20.4, 47.5), (20.1, 46.5), (19.9, 45.8), (19.7, 45.2),
               (19.5, 44.6), (19.4, 44.2), (19.3, 43.8), (19.2, 43.4), (19.1, 43.0), (19.0, 42.7)]
    for temperature, humidity in falling:
        room.step(temperature=temperature, humidity=humidity)
    assert room.result["airing"]["source"] == "detected"
    session = room.state["session"]
    assert session["targets"] == {} and session["planned_minutes"]
    temperature, humidity = falling[-1]
    while room.result["state"] == "airing":
        temperature, humidity = temperature - 0.1, humidity - 0.3
        room.step(temperature=temperature, humidity=humidity)
    assert room.result["state"] == "aired_enough"
    assert room.result["airing"]["source"] == "detected"
    assert room.result["airing"]["timed"] is True
    assert [event for event in room.events if event["type"] == "aired_enough"] == [
        {"type": "aired_enough", "measured": False}
    ]


def test_a_co2_sensor_that_missed_the_start_still_judges_the_airing():
    # A reading missed as the window opens: the held one is the start.
    room = Room(co2=1500.0, occupied=True)
    room.step()
    room.step(window_open=True, co2=None)
    assert room.state["session"]["start"]["co2"] == 1500.0
    planned = room.result["airing"]["planned_minutes"]
    for _ in range(math.ceil(planned) + 2):
        room.step(co2=1450.0)
    # Back and still high: not aired enough on the clock.
    assert room.result["state"] == "airing"
    assert room.result["airing"]["extended"] is True

    # Gone for longer, so the window opens on an estimate: when the sensor
    # comes back, its reading decides all the same.
    room = Room(co2=1500.0, occupied=True)
    room.step()
    room.step(11, co2=None)
    room.step(window_open=True)
    assert room.state["session"]["start"]["co2"] is None
    planned = room.result["airing"]["planned_minutes"]
    for _ in range(math.ceil(planned) + 2):
        room.step(co2=1450.0)
    assert room.result["state"] == "airing"
    # A reading the CO2 did not fall to ends nothing by itself, as it
    # may be a dip in a draught: the fourth in a row does.
    for _ in range(3):
        room.step(co2=650.0)
        assert room.result["state"] == "airing"
    room.step(co2=650.0)
    assert room.result["state"] == "aired_enough"
    assert room.result["airing"]["timed"] is False

    # Nobody is known to be in the room and its CO2 sensor has not reported
    # yet, so there is no estimate: the airing starts on humidity alone, and
    # the first reading still sets the target it has to reach.
    room = Room(co2=None, humidity=75.0, occupied=None)
    room.step()
    room.step(11)
    room.step(window_open=True)
    session = room.state["session"]
    assert session["start"]["co2"] is None
    assert session["targets"].get("co2") is None
    planned = room.result["airing"]["planned_minutes"]
    for _ in range(math.ceil(planned) + 2):
        room.step(co2=1450.0, humidity=55.0)
    assert room.state["session"]["targets"]["co2"] is not None
    assert room.result["state"] == "airing"
    for _ in range(4):
        room.step(co2=650.0, humidity=55.0)
    assert room.result["state"] == "aired_enough"


def test_co2_that_rises_during_an_airing_judges_it_too():
    # Aired for the humidity at 600 ppm, then people come in and the CO2
    # rises: the dry air alone does not make it aired enough.
    room = Room(co2=600.0, humidity=75.0, occupied=None)
    room.step()
    room.step(window_open=True)
    assert room.state["session"]["targets"].get("co2") is None
    planned = room.result["airing"]["planned_minutes"]
    for _ in range(math.ceil(planned) + 2):
        room.step(co2=1450.0, humidity=55.0)
    assert room.state["session"]["targets"]["co2"] is not None
    assert room.result["state"] == "airing"
    assert room.result["airing"]["extended"] is True
    for _ in range(4):
        room.step(co2=650.0, humidity=55.0)
    assert room.result["state"] == "aired_enough"

    # Low all the time: the humidity decides, as before.
    room = Room(co2=600.0, humidity=75.0, occupied=None)
    room.step()
    room.step(window_open=True)
    for _ in range(math.ceil(planned) + 2):
        room.step(co2=620.0, humidity=55.0)
    assert room.state["session"]["targets"].get("co2") is None
    assert room.result["state"] == "aired_enough"


def test_a_co2_sensor_that_came_back_and_went_quiet_does_not_call_the_air_fresh():
    room = Room(co2=1500.0, humidity=75.0, occupied=None)
    room.step()
    room.step(11, co2=None)
    room.step(window_open=True)
    room.step(co2=1450.0, humidity=55.0)
    assert room.state["session"]["co2_measured"] is True
    planned = room.result["airing"]["planned_minutes"]
    # Quiet again, for longer than a reading is held, and past the planned time.
    room.step(11, co2=None, humidity=55.0)
    for _ in range(math.ceil(planned)):
        room.step(co2=None, humidity=55.0)
    assert room.result["state"] in ("aired_enough", "close_window")
    assert room.result["airing"]["unmeasured"] is True


def test_a_held_co2_reading_at_the_start_is_not_learned_from():
    def finished(held: bool) -> dict:
        room = Room(co2=1500.0, occupied=True)
        room.step()
        room.step(window_open=True, co2=None if held else 1500.0)
        assert room.state["session"]["start"]["co2_held"] is held
        for minute in range(1, 9):
            room.step(co2=420 + (1500 - 420) * math.exp(-minute / 5), temperature=20.0 - minute * 0.1)
        assert room.step(window_open=False, co2=500.0) == ["airing_finished"]
        return room.events[-1]["learned"]

    # Measured at the start: learned from the CO2.
    assert finished(False)["tracer"] == "co2"
    # Held from a reading minutes before: not from the CO2.
    assert finished(True).get("tracer") != "co2"


def test_a_held_temperature_or_humidity_at_either_end_is_not_learned_from():
    def aired(co2=True, missed=None, when=(), close_after=8):
        """One airing in which a sensor misses readings at the named moments."""
        room = Room(
            co2=1500.0 if co2 else None,
            humidity=70.0 if co2 else 75.0,
            occupied=True if co2 else None,
        )
        for _ in range(3):
            room.step()
        if "opening" in when:
            # Quiet for the minutes before the window opens, and as it opens.
            room.step(3, **{missed: None})
        room.step(window_open=True)
        assert room.state["session"]["start"]["held"] == ([missed] if "opening" in when else [])
        for minute in range(1, close_after + 1):
            values = {
                "temperature": 20.0 - minute * 0.3,
                "humidity": 70.0 - minute * 3 if co2 else 75.0 - minute * 4,
            }
            if co2:
                values["co2"] = 420 + (1500 - 420) * math.exp(-minute / 5)
            if minute in when:
                values[missed] = None
            room.step(**values)
        reached = (room.state["session"].get("reached") or {}).get("minutes")
        room.step(window_open=False, **({missed: None} if "close" in when else {}))
        return reached, room.events[-1]["learned"]

    # Every reading measured: the CO2 teaches the air exchange and the
    # temperature how fast the room cools. Done after seven minutes.
    done, fresh = aired()
    assert done == 7.0
    assert (fresh["tracer"], "thermal_time_constant" in fresh) == ("co2", True)
    # The temperature at the opening was a reading of minutes before: how far
    # the room cooled since then is not what this airing did. Its CO2 still
    # teaches the same.
    done, held = aired(missed="temperature", when=("opening",))
    assert held == {key: fresh[key] for key in ("minutes", "tracer", "time_constant")}
    # The same when it was held at the moment the room was done, which is
    # where the lesson ends, although it reported again before the close.
    done, held = aired(missed="temperature", when=(6, 7))
    assert done == 7.0
    assert held == {key: fresh[key] for key in ("minutes", "tracer", "time_constant")}
    # Closed before the room was done: the lesson ends at the close.
    done, early = aired(close_after=4)
    assert done is None
    assert "thermal_time_constant" in early
    done, held = aired(missed="temperature", when=("close",), close_after=4)
    assert held == {key: early[key] for key in ("minutes", "tracer", "time_constant")}
    # A held humidity says nothing about the temperature.
    assert aired(missed="humidity", when=("opening",))[1] == fresh

    # Without a CO2 sensor the humidity teaches the air exchange.
    done, fresh = aired(co2=False)
    assert done == 4.0
    assert (fresh["tracer"], "thermal_time_constant" in fresh) == ("humidity", True)
    # A held humidity at the opening: nothing about the air exchange, and the
    # temperature still teaches how fast the room cools.
    done, held = aired(co2=False, missed="humidity", when=("opening",))
    assert held == {key: fresh[key] for key in ("minutes", "thermal_time_constant")}
    # A held temperature: the moisture in the air is worked out with it, so
    # neither is learned from.
    assert aired(co2=False, missed="temperature", when=("opening",))[1] == {"minutes": 4.0}
    # Held at the close, minutes after the room was done: the lesson ended
    # where it was done, on measured readings.
    assert aired(co2=False, missed="humidity", when=("close",)) == (done, fresh)


def test_a_brief_airing_follows_a_request_kept_open_to_cool_a_room():
    humid = {"temperature": 24.0, "mean_temperature": 20.0, "humidity": 85.0, "wind_speed": 1.0}
    room = Room(temperature=21.0, humidity=72.0, co2=1500.0, occupied=True, outdoor=humid)
    room.step()
    assert room.result["state"] == "air_briefly"
    planned = room.result["minutes"]
    # The window is kept open while the room behind it cools down.
    cooling = {"minutes": None, "cooling": True, "limited_by": None, "limit_room_id": None}
    room.step(window_open=True, plan=cooling)
    assert room.state["session"]["brief"] is None
    kinds = []
    for _ in range(math.ceil(planned) + 2):
        kinds += room.step(co2=1300.0)
    # Its own short time does not close the window the request keeps open.
    assert room.result["state"] == "airing"
    assert "close_window" not in kinds
