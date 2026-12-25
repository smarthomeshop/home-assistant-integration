"""Concurrency and reservation tests for guarded battery dispatch."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import custom_components.smarthomeshop.battery_control as module
import custom_components.smarthomeshop.energy_guard as energy_guard
from custom_components.smarthomeshop.const import DOMAIN
from custom_components.smarthomeshop.energy_guard import energy_dispatch_lock


class Watch:
    """Keeps what has to be watched, without a clock of its own."""

    def __init__(self):
        self.command = None

    def start(self, power_w, **calls):
        self.command = SimpleNamespace(power_w=power_w, **calls)

    def stop(self):
        self.command = None


@pytest.fixture(autouse=True)
def watch(monkeypatch) -> Watch:
    watch = Watch()
    monkeypatch.setattr(module, "fixed_power_watch", lambda _hass: watch)
    return watch


@pytest.fixture(autouse=True)
def meter(monkeypatch) -> SimpleNamespace:
    """What the P1 meter and the battery sensor say: nothing, unless set."""
    meter = SimpleNamespace(says=(None, None))
    monkeypatch.setattr(module, "meter_and_battery_w", lambda *_args: meter.says)
    return meter


class Services:
    def __init__(self, hass, *, failure: Exception | None = None):
        self.hass = hass
        self.failure = failure
        self.handlers = {}
        self.calls = []

    def has_service(self, domain, service):
        return (domain, service) in self.handlers

    def async_register(self, domain, service, handler, schema=None):
        self.handlers[(domain, service)] = handler

    async def async_call(self, domain, service, data, blocking=False):
        assert energy_dispatch_lock(self.hass).locked()
        reservation = self.hass.data[DOMAIN].get("battery_dispatch_reservation")
        assert reservation and reservation["expected_power_w"] == 600
        self.calls.append((domain, service, data, blocking))
        if self.failure:
            raise self.failure


def make_hass(*, failure: Exception | None = None):
    now = datetime.now(UTC)
    control = SimpleNamespace(
        state="0",
        attributes={"min": -2000, "max": 2000},
        last_updated=now,
        last_reported=now,
    )
    store = SimpleNamespace(
        get_battery=lambda: {
            "enabled": True,
            "execution_mode": "automatic",
            "control_entity": "number.battery_power",
            "control_kind": "number",
            "charge_power": 1000,
            "max_discharge_power": 1000,
            "grid_guard_enabled": True,
        },
        get_smart_loads=lambda: {"control_owners": {}, "loads": []},
        get_smart_ev=lambda: {"control_owners": {}, "vehicles": []},
        get_energy_sources=dict,
        async_append_energy_journal=AsyncMock(),
        get_energy_journal=lambda _limit: [],
    )
    hass = SimpleNamespace(
        data={DOMAIN: {"store": store}},
        states=SimpleNamespace(get={"number.battery_power": control}.get),
    )
    hass.services = Services(hass, failure=failure)

    def create_task(coro, _name):
        coro.close()
        return None

    hass.async_create_background_task = create_task
    return hass


@pytest.mark.parametrize("failure", [None, RuntimeError("dispatch failed")])
def test_battery_dispatch_is_locked_and_reserved_before_service(
    monkeypatch, failure
) -> None:
    hass = make_hass(failure=failure)
    monkeypatch.setattr(module, "waiting_power_w", lambda _hass: (400, 400))
    monkeypatch.setattr(
        module,
        "evaluate_battery_guard",
        lambda _hass, _config, requested, *, without_w=0, **_kwargs: {
            "status": "safe",
            "allowed_power_w": min(float(requested), 1000 + without_w),
            "reason": "safe",
        },
    )
    asyncio.run(module.async_register_battery_services(hass))
    handler = hass.services.handlers[(DOMAIN, module.SERVICE_APPLY_RECOMMENDATION)]

    if failure:
        with pytest.raises(RuntimeError, match="dispatch failed"):
            asyncio.run(handler(SimpleNamespace(data={"action": "charge"})))
    else:
        asyncio.run(handler(SimpleNamespace(data={"action": "charge"})))

    assert hass.data[DOMAIN]["battery_dispatch_reservation"]["expected_power_w"] == 600
    assert not energy_dispatch_lock(hass).locked()


def test_use_that_still_has_to_start_makes_no_room_for_selling(monkeypatch) -> None:
    hass = make_hass()
    monkeypatch.setattr(module, "waiting_power_w", lambda _hass: (400, 400))
    asked = []

    def guard(_hass, _config, requested, *, without_w=0, without_phase_w=0, **_kwargs):
        asked.append((requested, without_w, without_phase_w))
        return {"status": "safe", "allowed_power_w": requested, "reason": "safe"}

    monkeypatch.setattr(module, "evaluate_battery_guard", guard)
    hass.services = PlainServices(hass)
    asyncio.run(module.async_register_battery_services(hass))
    handler = hass.services.handlers[(DOMAIN, module.SERVICE_APPLY_RECOMMENDATION)]
    for action, waiting in (("discharge", 0), ("charge", -400)):
        asked.clear()
        asyncio.run(handler(SimpleNamespace(data={"action": action})))
        assert [abs(power) for power, *_rest in asked] == [1000, 1000]
        assert asked[-1][1:] == (waiting, waiting)


class PlainServices(Services):
    """Records commands without the reservation checks of the charge test."""

    async def async_call(self, domain, service, data, blocking=False):
        value = data.get("value", data.get("option"))
        self.calls.append((domain, service, value))
        if state := self.hass.states.get(data["entity_id"]):
            state.state = {"turn_on": "on", "turn_off": "off"}.get(service, str(value))


def following_hass(monkeypatch, plan: dict | None = None, **config):
    """A Home Assistant whose battery can follow the house."""
    hass = make_hass()
    battery = {**hass.data[DOMAIN]["store"].get_battery(), **config}
    hass.data[DOMAIN]["store"].get_battery = lambda: battery
    hass.states.get = {
        battery["control_entity"]: SimpleNamespace(
            state="0",
            attributes={"min": -2000, "max": 2000},
            last_updated=datetime.now(UTC),
        )
    }.get
    hass.services = PlainServices(hass)
    follower = SimpleNamespace(
        active=False,
        paused=False,
        unchecked=False,
        power_w=None,
        is_reversed=lambda _entity: False,
        is_verified=lambda _entity: True,
        async_follow_power=AsyncMock(return_value=True),
        async_follow_option=AsyncMock(return_value=True),
        released=0,
        taken_back=[],
    )

    def hand_over():
        follower.released += 1
        return "what it was doing"

    follower.hand_over = hand_over
    follower.take_back = follower.taken_back.append
    monkeypatch.setattr(module, "battery_follower", lambda _hass: follower)
    monkeypatch.setattr(module, "waiting_power_w", lambda _hass: (0, 0))
    # No meter to compare the sensor of the battery with.
    monkeypatch.setattr(
        energy_guard, "grid_measurement", lambda *_args: {"fresh": False}
    )
    monkeypatch.setattr(
        module,
        "evaluate_battery_guard",
        lambda _hass, _config, requested, **_kwargs: {
            "status": "safe",
            "allowed_power_w": float(requested),
            "reason": "safe",
        },
    )
    if plan is not None:
        hass.data[DOMAIN]["battery_plan"] = SimpleNamespace(
            data=plan, async_request_refresh=AsyncMock()
        )
    asyncio.run(module.async_register_battery_services(hass))
    handler = hass.services.handlers[(DOMAIN, module.SERVICE_APPLY_RECOMMENDATION)]

    def apply(**data):
        asyncio.run(handler(SimpleNamespace(data=data)))

    return hass, follower, apply


def test_following_with_a_power_number_is_handed_to_the_follower(monkeypatch) -> None:
    hass, follower, apply = following_hass(
        monkeypatch,
        {"recommendation": "self_use", "target_power_w": -400},
        follow_house=True,
    )
    hass.data[DOMAIN]["battery_dispatch_reservation"] = {"expected_power_w": 900}

    apply()

    assert follower.async_follow_power.await_args.args[0] == "self_use"
    assert follower.released == 0
    # The follower writes the power; no fixed command goes out next to it, and
    # nothing keeps claiming power from the grid connection.
    assert hass.services.calls == []
    assert "battery_dispatch_reservation" not in hass.data[DOMAIN]


def test_a_fixed_action_first_takes_the_battery_back(monkeypatch) -> None:
    hass, follower, apply = following_hass(
        monkeypatch,
        {"recommendation": "charge", "requested_power_w": 800},
        follow_house=True,
    )
    apply()
    assert follower.released == 1
    assert hass.services.calls == [("number", "set_value", 800.0)]


def test_following_goes_on_when_a_fixed_action_fails(monkeypatch) -> None:
    hass, follower, apply = following_hass(
        monkeypatch,
        {"recommendation": "charge", "requested_power_w": 800},
        follow_house=True,
    )
    hass.services.async_call = AsyncMock(side_effect=RuntimeError("no answer"))
    with pytest.raises(RuntimeError, match="no answer"):
        apply()
    assert follower.taken_back == ["what it was doing"]
    # Nothing was asked of the battery, so this power teaches nothing.
    assert not hass.data[DOMAIN].get("battery_fixed_command")


def test_a_fixed_command_is_remembered_for_learning(monkeypatch) -> None:
    plan = {"recommendation": "charge", "requested_power_w": 800}
    hass, _follower, apply = following_hass(monkeypatch, plan, follow_house=True)
    apply()
    assert hass.data[DOMAIN]["battery_fixed_command"]["power_w"] == 800
    plan["recommendation"] = "self_use"
    apply()
    assert not hass.data[DOMAIN].get("battery_fixed_command")
    apply(action="discharge")
    assert hass.data[DOMAIN]["battery_fixed_command"]["power_w"] == -1000
    apply(action="hold")
    assert not hass.data[DOMAIN].get("battery_fixed_command")
    # The number goes no further than 500 W, and that is worth learning.
    hass.states.get("number.battery_power").attributes["max"] = 500
    apply(action="charge")
    assert hass.services.calls[-1] == ("number", "set_value", 500.0)
    assert hass.data[DOMAIN]["battery_fixed_command"]["power_w"] == 1000


@pytest.mark.parametrize(
    ("config", "shown"),
    [
        ({"control_kind": "number"}, 800),
        ({"control_kind": "switch", "control_entity": "switch.battery"}, "on"),
        (
            {
                "control_kind": "select",
                "control_entity": "select.battery",
                "charge_option": "Force charge",
                "self_use_option": "Self-use",
            },
            "Force charge",
        ),
    ],
)
def test_a_fixed_command_only_counts_while_it_shows(monkeypatch, config, shown) -> None:
    plan = {"recommendation": "charge", "requested_power_w": 800}
    hass, _follower, apply = following_hass(monkeypatch, plan, **config)
    apply()
    assert hass.data[DOMAIN]["battery_fixed_command"]["shows"] == shown
    assert energy_guard.fixed_command(hass)["sent_w"] > 0
    # Somebody else changes it.
    entity_id = config.get("control_entity", "number.battery_power")
    hass.states.get(entity_id).state = "off" if shown == "on" else "0"
    assert energy_guard.fixed_command(hass) == {}


def test_a_following_battery_is_not_taken_for_an_idle_one(monkeypatch) -> None:
    """It supplies 2500 W to a house of 4000 W, and has no sensor of its own."""
    hass, follower, apply = following_hass(
        monkeypatch,
        {"recommendation": "charge", "requested_power_w": 1000},
        follow_house=True,
    )
    hass.states.get("number.battery_power").state = "-2500"
    follower.power_w = -2500
    running = []

    def evaluate(hass, _config, requested, **_kwargs):
        running.append(energy_guard.running_battery_power_w(hass))
        return {"status": "safe", "allowed_power_w": float(requested)}

    monkeypatch.setattr(module, "evaluate_battery_guard", evaluate)
    apply()
    # The last check is the one that counts: following has stopped by then.
    assert follower.released == 1
    assert running[-1] == -2500
    assert hass.data[DOMAIN]["battery_fixed_command"]["sent_w"] == 1000


def test_a_car_only_reserves_the_current_that_is_set(monkeypatch) -> None:
    now = datetime.now(UTC)

    meter = {"age_seconds": 5}
    monkeypatch.setattr(energy_guard, "grid_measurement", lambda *_args: meter)

    def reserved(minutes_ago, *, kind="number", amps="8", phases=3, seen=0, **owner):
        hass = make_hass()
        store = hass.data[DOMAIN]["store"]
        store.get_battery = dict
        car = {
            "id": "car",
            "control_kind": kind,
            "control_entity": "number.car",
            "power_entity": "sensor.car",
            "phases": phases,
        }
        # The guard allowed 6120 W, and the charger only knows whole amperes.
        store.get_smart_ev = lambda: {
            "vehicles": [car],
            "control_owners": {
                "car": {
                    "expected_power_w": 6120,
                    "commanded_at": (now - timedelta(minutes=minutes_ago)).isoformat(),
                    **owner,
                }
            },
        }
        hass.states.get = {
            "number.car": SimpleNamespace(state=amps, attributes={}),
            "sensor.car": SimpleNamespace(
                state="5500",
                attributes={"unit_of_measurement": "W"},
                last_updated=now - timedelta(seconds=seen),
            ),
        }.get
        return energy_guard.waiting_power_w(hass)

    # In total, and on each of the phases of the car.
    assert reserved(10) == (20, pytest.approx(20 / 3))
    assert reserved(10, phases=1, kind="switch") == (620, 620)
    assert reserved(10, amps="16") == (620, pytest.approx(620 / 3))
    assert reserved(10, amps="unavailable")[0] == 620
    assert reserved(10, kind="switch")[0] == 620
    # Right after a command the car may take more than the meter shows. Only
    # what it took before that command is on the meter for certain.
    assert reserved(0) == (6120, 2040)
    assert reserved(0, power_before_w=5000)[0] == 1120
    assert reserved(0, power_before_w=7000)[0] == 620
    assert reserved(0, power_before_w=5000, set_power_w=5520)[0] == 520
    # When the meter was read after its sensor changed, all of it counts.
    assert reserved(0, set_power_w=5520, seen=20)[0] == 20
    assert reserved(0, set_power_w=5520, seen=12)[0] == 5520
    meter["age_seconds"] = 30
    assert reserved(0, set_power_w=5520, seen=20)[0] == 5520
    meter["age_seconds"] = None
    assert reserved(0, set_power_w=5520, seen=20)[0] == 5520


def test_an_appliance_can_be_on_the_busiest_phase() -> None:
    now = datetime.now(UTC)

    def reserved(minutes, measured="1500", interruptible=False, **staying):
        hass = make_hass()
        store = hass.data[DOMAIN]["store"]
        store.get_smart_ev = dict
        store.get_smart_loads = lambda: {
            "loads": [{"id": "boiler", "power_w": 2000, "power_entity": "sensor.boiler"}],
            "control_owners": {
                "boiler": {
                    "expected_power_w": 2000,
                    "interruptible": interruptible,
                    "reservation_until": (now + timedelta(minutes=minutes)).isoformat(),
                }
            },
        }
        hass.states.get = {
            "sensor.boiler": SimpleNamespace(
                state=measured,
                attributes={"unit_of_measurement": "W"},
                last_updated=now,
            )
        }.get
        return energy_guard.waiting_power_w(hass, **staying)

    # One that may be interrupted makes way for the battery.
    assert reserved(1, staying=True) == (2000, 2000)
    assert reserved(1, staying=True, interruptible=True) == (0, 0)
    assert reserved(1) == (2000, 2000)
    assert reserved(-1) == (500, 500)
    assert reserved(-1, "unavailable") == (2000, 2000)


@pytest.mark.parametrize(
    "plan", [{"recommendation": "self_use"}, {"recommendation": "charge"}]
)
def test_turning_off_wins_from_a_command_that_is_being_prepared(
    monkeypatch, plan
) -> None:
    hass, follower, apply = following_hass(monkeypatch, plan, follow_house=True)

    async def turned_off() -> None:
        hass.services.has_service = lambda *_args: False

    hass.data[DOMAIN]["battery_plan"].async_request_refresh = turned_off
    apply()
    assert follower.async_follow_power.await_count == 0
    assert hass.services.calls == []


def test_turning_off_wins_from_a_command_that_waits_its_turn(monkeypatch) -> None:
    hass, follower, apply = following_hass(monkeypatch, {"recommendation": "charge"})
    lock = module.energy_dispatch_lock(hass)

    class Queue:
        """Smart Energy is turned off while somebody else has the lock."""

        async def __aenter__(self):
            hass.services.has_service = lambda *_args: False
            await lock.acquire()

        async def __aexit__(self, *_error):
            lock.release()

    monkeypatch.setattr(module, "energy_dispatch_lock", lambda _hass: Queue())
    apply(action="charge")
    assert hass.services.calls == []
    assert follower.released == 0
    assert not lock.locked()


def test_a_power_number_without_following_is_never_steered(monkeypatch) -> None:
    hass, follower, apply = following_hass(
        monkeypatch, {"recommendation": "self_use", "target_power_w": -400}
    )
    apply()
    assert follower.async_follow_power.await_count == 0
    assert hass.services.calls == [("number", "set_value", 0.0)]
    with pytest.raises(module.vol.Invalid, match="no way to follow"):
        apply(action="self_use")


def test_without_a_plan_the_battery_keeps_following(monkeypatch) -> None:
    _hass, follower, apply = following_hass(
        monkeypatch, {"status": "not_ready"}, follow_house=True
    )
    apply()
    assert follower.async_follow_power.await_args.args[0] == "self_use"

    hass, follower, apply = following_hass(monkeypatch, {"status": "not_ready"})
    apply()
    assert hass.services.calls == [("number", "set_value", 0.0)]


@pytest.mark.parametrize(
    ("paused", "option"), [(False, "Self-use"), (True, "Standby")]
)
def test_a_mode_select_uses_its_own_self_use_mode(monkeypatch, paused, option) -> None:
    hass, follower, apply = following_hass(
        monkeypatch,
        {"recommendation": "self_use"},
        control_kind="select",
        control_entity="select.battery",
        self_use_option="Self-use",
        idle_option="Standby",
        charge_option="Charge",
    )
    follower.paused = paused
    apply()
    assert hass.services.calls == [("select", "select_option", option)]


def test_a_pause_that_starts_just_before_the_command_counts(monkeypatch) -> None:
    hass, follower, _apply = following_hass(
        monkeypatch,
        {"recommendation": "self_use"},
        control_kind="select",
        control_entity="select.battery",
        self_use_option="Self-use",
        idle_option="Standby",
        charge_option="Charge",
    )
    handler = hass.services.handlers[(DOMAIN, module.SERVICE_APPLY_RECOMMENDATION)]

    async def scenario() -> None:
        async with energy_dispatch_lock(hass):
            waiting = asyncio.create_task(handler(SimpleNamespace(data={})))
            for _ in range(20):
                await asyncio.sleep(0)
            # The follower pauses for the car while the command waits its turn.
            follower.paused = True
        await waiting

    asyncio.run(scenario())
    assert hass.services.calls == [("select", "select_option", "Standby")]


def test_a_repeated_self_use_decision_is_written_down_once(monkeypatch) -> None:
    hass, _follower, apply = following_hass(
        monkeypatch,
        {"recommendation": "self_use"},
        control_kind="select",
        control_entity="select.battery",
        self_use_option="Self-use",
        charge_option="Charge",
    )
    journal = hass.data[DOMAIN]["store"].async_append_energy_journal
    apply()
    assert journal.await_args.args[0]["status"] == "sent"
    written = journal.await_count

    state = SimpleNamespace(state="Self-use", attributes={})
    hass.states = SimpleNamespace(get=lambda _entity_id: state)
    apply()
    # The battery gets it again for certainty, the journal does not.
    assert len(hass.services.calls) == 2
    assert journal.await_count == written


def test_a_mode_select_without_idle_mode_is_held_in_self_use(monkeypatch) -> None:
    hass, _follower, apply = following_hass(
        monkeypatch,
        {"recommendation": "hold"},
        control_kind="select",
        control_entity="select.battery",
        self_use_option="Self-use",
        charge_option="Charge",
    )
    apply()
    assert hass.services.calls == [("select", "select_option", "Self-use")]


def test_a_charge_switch_goes_off_to_follow_the_house(monkeypatch) -> None:
    hass, _follower, apply = following_hass(
        monkeypatch,
        {"recommendation": "self_use"},
        control_kind="switch",
        control_entity="switch.battery",
    )
    apply()
    assert [call[:2] for call in hass.services.calls] == [("switch", "turn_off")]


def test_advice_mode_never_touches_the_battery(monkeypatch) -> None:
    hass, follower, apply = following_hass(
        monkeypatch, {"recommendation": "self_use"}, execution_mode="advice"
    )
    apply()
    assert hass.services.calls == []
    assert follower.async_follow_power.await_count == 0


@pytest.mark.parametrize("action", ["charge", "discharge"])
def test_a_battery_that_does_the_opposite_gets_no_fixed_power(
    monkeypatch, action
) -> None:
    hass, follower, apply = following_hass(monkeypatch, follow_house=True)
    follower.is_reversed = lambda entity: entity == "number.battery_power"
    apply(action=action)
    assert hass.services.calls == [("number", "set_value", 0.0)]
    entry = hass.data[DOMAIN]["store"].async_append_energy_journal.await_args.args[0]
    assert "opposite" in entry["reason"]
    assert entry["target_power_w"] == 0


@pytest.mark.parametrize(
    ("follow_house", "verified", "sold"),
    [(True, False, -1000.0), (True, True, -1800.0), (False, False, -1800.0)],
)
def test_an_unchecked_battery_sells_with_care(
    monkeypatch, follow_house, verified, sold
) -> None:
    hass, follower, apply = following_hass(
        monkeypatch, follow_house=follow_house, max_discharge_power=1800
    )
    follower.is_verified = lambda _entity: verified
    apply(action="discharge")
    assert hass.services.calls == [("number", "set_value", sold)]
    entry = hass.data[DOMAIN]["store"].async_append_energy_journal.await_args.args[0]
    assert entry["target_power_w"] == sold
    assert ("not checked yet" in entry["reason"]) is (sold == -1000)


def test_a_percentage_only_gets_fixed_commands(monkeypatch) -> None:
    hass, follower, apply = following_hass(
        monkeypatch, {"recommendation": "self_use"}, follow_house=True
    )
    number = hass.states.get("number.battery_power")
    number.attributes["unit_of_measurement"] = "%"
    apply()
    assert follower.async_follow_power.await_count == 0
    assert hass.services.calls == [("number", "set_value", 0.0)]


def _room_for(monkeypatch, room_w: float) -> list[float]:
    """Let the main fuse carry this much more, and tell what was asked."""
    asked: list[float] = []

    def evaluate(_hass, _config, requested, **_kwargs):
        asked.append(requested)
        allowed = max(-room_w, min(room_w, requested))
        return {"status": "limited", "allowed_power_w": allowed, "reason": "fuse"}

    monkeypatch.setattr(module, "evaluate_battery_guard", evaluate)
    return asked


@pytest.mark.parametrize(
    ("config", "off", "on"),
    [
        (
            {"control_kind": "switch", "control_entity": "switch.battery"},
            ("switch", "turn_off", None),
            ("switch", "turn_on", None),
        ),
        (
            {
                "control_kind": "select",
                "control_entity": "select.battery",
                "self_use_option": "Self-use",
                "idle_option": "Standby",
                "charge_option": "Charge",
            },
            ("select", "select_option", "Standby"),
            ("select", "select_option", "Charge"),
        ),
    ],
)
def test_the_main_fuse_has_to_carry_the_full_power(monkeypatch, config, off, on) -> None:
    # Little is needed to reach the target, but until then it takes everything.
    plan = {"recommendation": "charge", "requested_power_w": 474}
    hass, _follower, apply = following_hass(
        monkeypatch, plan, charge_power=2500, **config
    )
    asked = _room_for(monkeypatch, 670)
    apply()
    assert set(asked) == {2500}
    assert hass.services.calls == [off]

    _room_for(monkeypatch, 2600)
    apply()
    assert hass.services.calls[1:] == [on]
    reserved = hass.data[DOMAIN]["battery_dispatch_reservation"]["expected_power_w"]
    assert reserved == 2500


def _battery_takes(hass, power_w: float) -> None:
    """Let the sensor of the battery show this much charging."""
    hass.data[DOMAIN]["store"].get_energy_sources = lambda: {
        "battery_power": "sensor.battery"
    }
    known = hass.states.get
    state = SimpleNamespace(
        # The energy sources count discharging as positive.
        state=str(-power_w),
        attributes={"unit_of_measurement": "W"},
    )
    hass.states.get = lambda name: state if name == "sensor.battery" else known(name)


def test_a_battery_that_takes_more_than_was_set_overloads_nothing(monkeypatch) -> None:
    hass, _follower, apply = following_hass(
        monkeypatch,
        {"recommendation": "charge", "requested_power_w": 3000},
        control_kind="switch",
        control_entity="switch.battery",
        charge_power=3000,
    )
    # With the battery off, this is what the main fuse has left.
    asked = _room_for(monkeypatch, 3300)
    apply()
    assert set(asked) == {3000}
    _battery_takes(hass, 5000)
    asked.clear()
    apply()
    assert set(asked) == {5000}
    # Now it is off and nothing shows its real power, but that is not forgotten.
    _battery_takes(hass, 0)
    asked.clear()
    apply()
    assert set(asked) == {5000}
    assert [call[1] for call in hass.services.calls] == [
        "turn_on",
        "turn_off",
        "turn_off",
    ]

    # A power that is only a bit more than was set does not make it last.
    seen = hass.data[DOMAIN]["battery_seen_charge"]
    first = seen["at"]
    hass.data[DOMAIN]["battery_fixed_command"] = {
        "power_w": 3000,
        "sent_w": 3000,
        "entity_id": "switch.battery",
        "shows": "off",
        "at": datetime.now(UTC).isoformat(),
    }
    for power, again in ((3020, False), (4600, True)):
        _battery_takes(hass, power)
        hass.states.get("switch.battery").state = "off"
        module.with_real_charge_power(hass, hass.data[DOMAIN]["store"].get_battery())
        seen = hass.data[DOMAIN]["battery_seen_charge"]
        assert seen["power_w"] == 5000
        assert (seen["at"] > first) is again

    _battery_takes(hass, 0)

    # When there is room for that power, it may run.
    asked = _room_for(monkeypatch, 5400)
    apply()
    assert set(asked) == {5000}
    assert hass.services.calls[-1][1] == "turn_on"
    reserved = hass.data[DOMAIN]["battery_dispatch_reservation"]["expected_power_w"]
    assert reserved == 5000

    # After a day it gets another chance.
    seen = hass.data[DOMAIN]["battery_seen_charge"]
    seen["at"] -= timedelta(hours=25)
    asked.clear()
    apply()
    assert set(asked) == {3000}


@pytest.mark.parametrize(
    ("changed", "charging"),
    [
        ({"charge_power": 4000}, True),
        ({"control_entity": "switch.other"}, True),
        # The wrong sensor was chosen, or its plus and minus were swapped.
        ({"sources": {"battery_power": "sensor.other"}}, True),
        ({"sources": {"battery_invert": True}}, True),
        ({}, False),
    ],
)
def test_the_real_power_belongs_to_these_settings(
    monkeypatch, changed, charging
) -> None:
    hass, _follower, apply = following_hass(
        monkeypatch,
        {"recommendation": "charge"},
        control_kind="switch",
        control_entity="switch.battery",
        charge_power=3000,
    )
    known = hass.states.get
    hass.states.get = lambda name: known(name) or known("switch.battery")
    asked = _room_for(monkeypatch, 9000)
    if charging:
        apply()
    # A battery that stores solar by itself says nothing about the switch.
    _battery_takes(hass, 5000)
    apply()
    assert max(asked) == (5000 if charging else 3000)
    _battery_takes(hass, 0)
    store = hass.data[DOMAIN]["store"]
    sources = {**store.get_energy_sources(), **changed.get("sources", {})}
    store.get_energy_sources = lambda: sources
    battery = {**store.get_battery(), **changed}
    store.get_battery = lambda: battery
    asked.clear()
    apply()
    assert set(asked) == {battery["charge_power"]}


def test_a_power_number_is_told_what_to_take(monkeypatch) -> None:
    hass, _follower, apply = following_hass(monkeypatch)
    asked = _room_for(monkeypatch, 9000)
    apply(action="charge")
    _battery_takes(hass, 1040)
    apply(action="charge")
    assert set(asked) == {1000}


@pytest.mark.parametrize(
    ("action", "room", "written"),
    [
        ("charge", 300, 0.0),
        ("charge", 3000, 100.0),
        ("discharge", 400, 0.0),
        ("discharge", 3000, -100.0),
    ],
)
def test_a_percentage_only_knows_full_power_and_zero(
    monkeypatch, action, room, written
) -> None:
    hass, _follower, apply = following_hass(
        monkeypatch,
        {"recommendation": action, "requested_power_w": 500},
        charge_power=2500,
        max_discharge_power=2500,
    )
    number = hass.states.get("number.battery_power")
    number.attributes.update({"unit_of_measurement": "%", "min": -100, "max": 100})
    _room_for(monkeypatch, room)
    apply()
    assert hass.services.calls == [("number", "set_value", written)]
    entry = hass.data[DOMAIN]["store"].async_append_energy_journal.await_args.args[0]
    # The journal and the reservation count in watts, not in percent.
    assert abs(entry["target_power_w"]) == (2500 if written else 0)
    if written > 0:
        reserved = hass.data[DOMAIN]["battery_dispatch_reservation"]
        assert reserved["expected_power_w"] == 2500


def test_a_very_high_use_does_not_let_the_battery_rest(monkeypatch) -> None:
    hass, _follower, apply = following_hass(
        monkeypatch,
        {"recommendation": "discharge", "requested_power_w": -2500},
        max_discharge_power=2500,
        control_kind="select",
        control_entity="select.battery",
        self_use_option="Self-use",
        discharge_option="Sell",
        idle_option="Standby",
    )
    for allowed, option in ((-2750.0, "Sell"), (-1200.0, "Standby")):
        monkeypatch.setattr(
            module,
            "evaluate_battery_guard",
            lambda *_args, _allowed=allowed, **_kwargs: {
                "status": "safe",
                "allowed_power_w": _allowed,
                "reason": "grid",
            },
        )
        apply()
        assert hass.services.calls[-1] == ("select", "select_option", option)
        journal = hass.data[DOMAIN]["store"].async_append_energy_journal
        # It can never supply more than its full power.
        sent = journal.await_args.args[0]["target_power_w"]
        assert sent == (-2500 if option == "Sell" else 0)


def test_a_percentage_that_cannot_supply_says_so(monkeypatch) -> None:
    hass, _follower, apply = following_hass(monkeypatch, max_discharge_power=2500)
    number = hass.states.get("number.battery_power")
    number.attributes.update({"unit_of_measurement": "%", "min": 0, "max": 100})
    apply(action="discharge")
    assert hass.services.calls == [("number", "set_value", 0.0)]
    entry = hass.data[DOMAIN]["store"].async_append_energy_journal.await_args.args[0]
    assert entry["target_power_w"] == 0


def test_a_mode_select_explains_that_it_cannot_only_store_solar(monkeypatch) -> None:
    _hass, _follower, apply = following_hass(
        monkeypatch,
        control_kind="select",
        control_entity="select.battery",
        self_use_option="Self-use",
        charge_option="Charge",
    )
    with pytest.raises(module.vol.Invalid, match="no way to only store solar"):
        apply(action="store_solar")


def test_a_check_never_judges_a_newer_command(monkeypatch, meter) -> None:
    hass, _follower, apply = following_hass(
        monkeypatch, {"recommendation": "charge", "requested_power_w": 800}
    )
    checks = []
    hass.async_create_background_task = lambda coro, _name: checks.append(coro)
    monkeypatch.setattr(module.asyncio, "sleep", AsyncMock())
    meter.says = (None, 0.0)
    journal = hass.data[DOMAIN]["store"].async_append_energy_journal

    apply()
    before = journal.await_count
    asyncio.run(checks[0])
    assert journal.await_args.args[0]["status"] == "not_following"
    assert journal.await_count == before + 1

    async def replaced(_seconds):
        await handler(SimpleNamespace(data={"action": "hold"}))

    handler = hass.services.handlers[(DOMAIN, module.SERVICE_APPLY_RECOMMENDATION)]
    apply()
    monkeypatch.setattr(module.asyncio, "sleep", replaced)
    asyncio.run(checks[1])
    # Only the new command itself was written down, no verdict on the old one.
    assert journal.await_args.args[0]["kind"] == "execution"
    checks[2].close()


def test_the_logbook_tells_why_the_battery_rests(monkeypatch) -> None:
    waits = "Selling pays more now. Safety guard: The P1 meter gives no fresh reading"
    plan = {"recommendation": "hold", "reason": waits}
    hass, _follower, apply = following_hass(monkeypatch, plan)
    journal = hass.data[DOMAIN]["store"].async_append_energy_journal

    def written() -> str:
        return journal.await_args.args[0]["reason"]

    apply()
    assert written() == waits
    # An own automation asked for it, or the settings are newer than the plan.
    apply(action="hold")
    assert written() == "The battery rests"
    plan["recommendation"] = "self_use"
    apply()
    assert written() == "The battery rests"


@pytest.mark.parametrize("unchecked", [True, False])
def test_a_battery_that_still_holds_back_is_not_blamed_for_it(
    monkeypatch, meter, unchecked
) -> None:
    hass, follower, apply = following_hass(
        monkeypatch,
        {"recommendation": "self_use", "requested_power_w": 0},
        follow_house=True,
    )
    follower.unchecked = unchecked
    checks = []
    hass.async_create_background_task = lambda coro, _name: checks.append(coro)
    monkeypatch.setattr(module.asyncio, "sleep", AsyncMock())
    meter.says = (900.0, -1000.0)
    monkeypatch.setattr(
        module, "grid_measurement", lambda *_args: {"fresh": True, "power_w": 900}
    )
    journal = hass.data[DOMAIN]["store"].async_append_energy_journal

    apply()
    before = journal.await_count
    asyncio.run(checks[0])
    # 1000 W is all it may do before plus and minus are checked.
    assert journal.await_count == before + (0 if unchecked else 1)


def test_a_blocked_charge_leaves_a_battery_without_idle_mode_following(
    monkeypatch,
) -> None:
    hass, _follower, apply = following_hass(
        monkeypatch,
        {"recommendation": "charge", "requested_power_w": 800},
        control_kind="select",
        control_entity="select.battery",
        self_use_option="Self-use",
        charge_option="Charge",
    )
    monkeypatch.setattr(
        module,
        "evaluate_battery_guard",
        lambda *_args, **_kwargs: {
            "status": "blocked",
            "allowed_power_w": 0,
            "reason": "The main fuse is full",
        },
    )
    apply()
    assert hass.services.calls == [("select", "select_option", "Self-use")]
    entry = hass.data[DOMAIN]["store"].async_append_energy_journal.await_args.args[0]
    assert entry["action"] == "self_use"
    assert entry["reason"] == "The main fuse is full"


def test_the_service_form_offers_every_action() -> None:
    from pathlib import Path

    import yaml

    path = Path(module.__file__).with_name("services.yaml")
    form = yaml.safe_load(path.read_text())["apply_battery_recommendation"]
    options = form["fields"]["action"]["selector"]["select"]["options"]
    assert sorted(options) == sorted(module.BATTERY_ACTIONS)


def test_a_practice_run_writes_down_every_change_once(monkeypatch) -> None:
    plan = {"recommendation": "charge", "requested_power_w": 800}
    hass, _follower, apply = following_hass(monkeypatch, plan, execution_mode="shadow")
    journal = [{"kind": "decision", "status": "ready", "action": "charge"}]
    store = hass.data[DOMAIN]["store"]
    store.get_energy_journal = lambda _limit: list(reversed(journal))

    async def append(entry):
        journal.append(entry)

    store.async_append_energy_journal = append
    for power in (800, 800, 850, 1000, 1000):
        plan["requested_power_w"] = power
        apply()
    plan["recommendation"] = "hold"
    apply()
    apply()
    # The same as an hour ago is something new after a rest.
    plan["recommendation"] = "charge"
    apply()
    written = [
        (entry["status"], entry["action"], entry["target_power_w"])
        for entry in journal[1:]
    ]
    assert written == [
        ("would_apply", "charge", 800),
        ("would_apply", "charge", 1000),
        ("would_apply", "hold", 0),
        ("would_apply", "charge", 1000),
    ]
    assert hass.services.calls == []


def test_plus_and_minus_can_be_turned_around(monkeypatch) -> None:
    plan = {"recommendation": "charge", "requested_power_w": 800}
    hass, _follower, apply = following_hass(monkeypatch, plan, control_invert=True)
    apply()
    assert hass.services.calls[-1] == ("number", "set_value", -800.0)
    # Room is kept for charging, whatever the number looks like.
    reserved = hass.data[DOMAIN]["battery_dispatch_reservation"]["expected_power_w"]
    assert reserved == 800
    assert energy_guard.fixed_command(hass)["sent_w"] == 800
    apply(action="discharge")
    assert hass.services.calls[-1] == ("number", "set_value", 1000.0)
    assert "battery_dispatch_reservation" not in hass.data[DOMAIN]
    apply(action="hold")
    assert str(hass.services.calls[-1][2]) == "0.0"


def test_a_fixed_power_is_watched_until_the_next_decision(monkeypatch, watch) -> None:
    plan = {"recommendation": "charge", "requested_power_w": 800}
    hass, _follower, apply = following_hass(monkeypatch, plan, follow_house=True)
    apply()
    assert watch.command.power_w == 800
    assert watch.command.allowed_w() == 800
    # The oven goes on: the same decision is made again, with what still fits.
    _room_for(monkeypatch, 300)
    assert watch.command.allowed_w() == 300
    asyncio.run(watch.command.again())
    assert hass.services.calls[-1] == ("number", "set_value", 300.0)
    assert watch.command.power_w == 300
    plan["recommendation"] = "hold"
    apply()
    assert watch.command is None
    _room_for(monkeypatch, 5000)
    apply(action="discharge")
    assert watch.command.power_w == -1000
    plan["recommendation"] = "self_use"
    apply()
    assert watch.command is None


@pytest.mark.parametrize(
    ("config", "rest"),
    [
        ({}, ("number", "set_value", 0.0)),
        (
            {
                "control_kind": "select",
                "control_entity": "select.battery",
                "charge_option": "Charge",
                "self_use_option": "Self-use",
                "idle_option": "Standby",
            },
            # In this mode it needs nobody.
            ("select", "select_option", "Self-use"),
        ),
    ],
)
def test_a_charge_does_not_outlive_its_plan(monkeypatch, watch, config, rest) -> None:
    plan = {"recommendation": "charge", "requested_power_w": 800}
    hass, _follower, apply = following_hass(monkeypatch, plan, **config)
    apply()
    command = watch.command
    # The automation was turned off, but the plan still wants to charge.
    assert not command.outdated(3600)
    plan["recommendation"] = "hold"
    assert not command.outdated(300)
    assert command.outdated(module.LEASE_SECONDS + 1)
    asyncio.run(command.finish())
    assert hass.services.calls[-1] == rest
    assert watch.command is None
    journal = hass.data[DOMAIN]["store"].async_append_energy_journal
    reasons = [call.args[0]["reason"] for call in journal.await_args_list]
    assert "The planner stopped sending decisions, so the battery rests" in reasons
    # An own automation that asked for it itself knows what it does.
    apply(action="charge")
    assert not watch.command.outdated(36000)


NUMBER = "number.battery_power"


class SwappedHome:
    """A battery or a sensor that may count the other way around.

    The P1 meter shows what really happens, together with the rest of the house.
    """

    def __init__(self, monkeypatch, *, battery=1, sensor=1, **config) -> None:
        self.battery, self.sensor = battery, sensor
        self.plan = {"recommendation": "charge", "requested_power_w": 1000}
        self.hass, self.follower, self.apply = following_hass(
            monkeypatch, self.plan, **config
        )
        self.has_meter = True
        # What the rest of the house uses, and how that goes on.
        self.house_w = 400.0
        self.changes: list[float] = []
        self.checks = []
        self.reversed: list[str] = []
        self.found: list[str | None] = []
        self.hass.async_create_background_task = lambda check, _name: (
            self.checks.append(check)
        )
        self.hass.data[DOMAIN]["store"].get_energy_sources = lambda: {
            "battery_power": "sensor.battery"
        }
        self.follower.found_reversed = self._found_reversed
        self.follower.is_reversed = lambda name: name in self.reversed

        async def wait(seconds) -> None:
            # The house changes with a command, not while the meter is awaited.
            if seconds >= 30 and self.changes:
                self.house_w += self.changes.pop(0)

        monkeypatch.setattr(module.asyncio, "sleep", wait)
        monkeypatch.setattr(module, "meter_and_battery_w", lambda *_args: self.reads())
        monkeypatch.setattr(
            module,
            "grid_measurement",
            lambda *_args: {"fresh": True, "power_w": self.reads()[0]},
        )
        self.control = config.get("control_entity", NUMBER)

    def wants(self, action, charge_w=1000, supply_w=1000) -> None:
        """Let the plan ask for this action, with a minus for supplying."""
        power = {"charge": charge_w, "discharge": -supply_w}.get(action, 0)
        self.plan.update(recommendation=action, requested_power_w=power)

    def _found_reversed(self, name, _config) -> None:
        self.reversed.append(name)
        energy_guard.note_battery_sensor(self.hass, None)

    def reads(self) -> tuple[float | None, float]:
        state = self.hass.states.get(self.control).state
        asked = {"on": 1000.0, "off": 0.0, "Charge": 1000.0, "Self-use": -400.0}
        real = (asked[state] if state in asked else float(state)) * self.battery
        return self.house_w + real if self.has_meter else None, real * self.sensor

    def run(self, **data) -> list:
        """Take one decision and finish every check that comes from it."""
        self.hass.services.calls.clear()
        self.apply(**data)
        while self.checks:
            asyncio.run(self.checks.pop(0))
            self.found.append(energy_guard.battery_sensor_finding(self.hass))
            assert len(self.found) < 200, "It never stops testing"
        return [value for _domain, _service, value in self.hass.services.calls]

    @property
    def reasons(self) -> list[str]:
        journal = self.hass.data[DOMAIN]["store"].async_append_energy_journal
        return [call.args[0]["reason"] for call in journal.await_args_list]


class LateHome(SwappedHome):
    """The same home with a clock: nothing in it happens or is told at once."""

    def __init__(
        self,
        monkeypatch,
        *,
        every,
        offset,
        reacts,
        tells=0,
        polled=1,
        echo=False,
        **kwargs,
    ) -> None:
        super().__init__(monkeypatch, **kwargs)
        self.now = self.start = datetime(2026, 12, 25, 12, tzinfo=UTC)
        self.every, self.offset, self.reacts = every, offset, reacts
        # A battery may supply a lot less than it charges with.
        self.supplies = float("inf")
        # How far the sensor of the battery is behind, how many seconds there are
        # between its reports, and whether it shows what was asked instead.
        self.tells, self.polled, self.echo = tells, polled, echo
        self.sent = [(self.now - timedelta(hours=1), 0.0)]
        home = self

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return home.now

        async def wait(seconds) -> None:
            self.now += timedelta(seconds=seconds)

        send = self.hass.services.async_call

        async def call(domain, service, data, blocking=False) -> None:
            await send(domain, service, data, blocking)
            shown = self.hass.states.get(self.control).state
            powers = {"Charge": 1000.0, "Sell": -self.supplies, "Standby": 0.0}
            powers["Self-use"] = None
            self.sent.append(
                (self.now, powers[shown] if shown in powers else float(shown))
            )

        self.hass.services.async_call = call
        look = self.hass.states.get
        self.hass.states = SimpleNamespace(
            get=lambda name: (
                SimpleNamespace(state="1", attributes={}, last_updated=self._told())
                if name == "sensor.battery"
                else look(name)
            )
        )
        monkeypatch.setattr(module, "datetime", Clock)
        monkeypatch.setattr(energy_guard, "datetime", Clock)
        monkeypatch.setattr(module.asyncio, "sleep", wait)
        monkeypatch.setattr(
            module, "meter_and_battery_w", energy_guard.meter_and_battery_w
        )
        monkeypatch.setattr(energy_guard, "live_grid_reading", self._meter)
        monkeypatch.setattr(
            energy_guard,
            "current_battery_power_w",
            lambda _hass: self._says(self._told() - timedelta(seconds=self.tells)),
        )

    def uses(self, _moment) -> float:
        """What the rest of the house uses."""
        return self.house_w

    def _told(self) -> datetime:
        """When the battery sensor reported last."""
        passed = (self.now - self.start).total_seconds()
        return self.now - timedelta(seconds=(passed - 3) % self.polled)

    def _says(self, moment) -> float:
        if self.echo:
            return [power for at, power in self.sent if at <= moment][-1] * self.sensor
        return self._real(moment) * self.sensor

    def _real(self, moment) -> float:
        """What the battery really does, some time after it was told."""
        known = moment - timedelta(seconds=self.reacts)
        power = [power for at, power in self.sent if at <= known][-1]
        if power is None:
            # It follows the house by itself, whatever is wrong.
            return -min(1000.0, self.supplies, self.uses(moment))
        if self.battery < 0 and power == -self.supplies and self.control != NUMBER:
            # Its two modes are swapped, so it charges at the power for that.
            return 1000.0
        return max(power * self.battery, -self.supplies)

    def follows(self) -> None:
        """Let a battery with a power number follow the house until a command."""
        self.sent.append((self.now, None))
        self.hass.data[DOMAIN]["battery_fixed_command"] = None

    def next_round(self) -> None:
        passed = (self.now - self.start).total_seconds()
        self.now += timedelta(seconds=300 - passed % 300)

    def _meter(self, *_args):
        passed = (self.now - self.start).total_seconds()
        at = self.now - timedelta(seconds=(passed - self.offset) % self.every)
        return self.uses(at) + self._real(at), at


@pytest.mark.parametrize("every", [1, 10, 30, 60])
@pytest.mark.parametrize("wrong", ["battery", "sensor"])
def test_a_meter_that_is_behind_never_blames_the_wrong_one(
    monkeypatch, every, wrong
) -> None:
    for offset in range(0, every, 4):
        for reacts in (1, 6, 14, 27, 35, 58):
            home = LateHome(
                monkeypatch, every=every, offset=offset, reacts=reacts, **{wrong: -1}
            )
            home.run()
            found = {"battery" if home.reversed else None, *home.found}
            seen = (every, offset, reacts, found)
            assert found <= {wrong, "unsure", None}, seen
            # A normal meter also finds it, for a slow battery as well.
            if every <= 30:
                assert wrong in found, seen


@pytest.mark.parametrize("tells", [3, 12, 25, 33, 45, 70])
@pytest.mark.parametrize("wrong", ["battery", "sensor"])
def test_a_battery_sensor_that_is_behind_blames_nobody_wrongly(
    monkeypatch, tells, wrong
) -> None:
    for every in (1, 10, 30):
        for offset in range(0, every, 4):
            home = LateHome(
                monkeypatch,
                every=every,
                offset=offset,
                reacts=4,
                tells=tells,
                **{wrong: -1},
            )
            for action in ("charge", "hold", "discharge", "charge"):
                home.wants(action)
                home.run()
                home.now += timedelta(minutes=5)
            found = {"battery" if home.reversed else None, *home.found}
            assert found <= {wrong, "unsure", None}, (every, offset, found)


@pytest.mark.parametrize("reacts", [1, 14, 35, 45, 58])
@pytest.mark.parametrize("wrong", ["battery", "sensor"])
def test_a_sensor_that_shows_what_was_asked_blames_nobody_wrongly(
    monkeypatch, reacts, wrong
) -> None:
    for every in (1, 10, 30):
        for offset in range(0, every, 4):
            home = LateHome(
                monkeypatch,
                every=every,
                offset=offset,
                reacts=reacts,
                echo=True,
                **{wrong: -1},
            )
            home.run()
            found = {"battery" if home.reversed else None, *home.found}
            assert found <= {wrong, "unsure", None}, (every, offset, found)
            # A battery that does the opposite is hidden by such a sensor.
            assert wrong == "battery" or wrong in found, (every, offset, found)


class RestlessHome(LateHome):
    """Everything is right in this home, but its house never keeps still."""

    def uses(self, moment) -> float:
        passed = (moment - self.start).total_seconds()
        # An oven that goes on right before a command, and off again after it.
        return 1300.0 if (passed + 30) % 300 < self.oven_s else 300.0


@pytest.mark.parametrize("control", ["number", "list"])
@pytest.mark.parametrize("polled", [1, 10, 60, 120])
def test_a_slow_sensor_that_is_right_never_puts_the_blame_on_anyone(
    monkeypatch, control, polled
) -> None:
    for tells in (0, 12, 33, 50):
        for reacts in (1, 6, 14, 35):
            for oven_s in (40, 90, 200):
                home = RestlessHome(
                    monkeypatch,
                    every=10,
                    offset=4,
                    reacts=reacts,
                    tells=tells,
                    polled=polled,
                    **(MODES if control == "list" else {}),
                )
                home.oven_s = oven_s
                day = ["self_use", "charge", "charge", "self_use", "hold", "charge"]
                for action in [*day, *day, *day]:
                    if control == "number" and action == "self_use":
                        action = "discharge"
                    home.wants(action)
                    home.run()
                    passed = (home.now - home.start).total_seconds()
                    home.now += timedelta(seconds=300 - passed % 300)
                found = {"battery" if home.reversed else None, *home.found}
                seen = (tells, reacts, oven_s, found)
                assert found <= {"unsure", None}, seen
                # There is not even a doubt, unless the sensor is very late.
                if polled <= 10 and tells + reacts + polled < 90:
                    assert "unsure" not in found, seen


@pytest.mark.parametrize("wrong", ["battery", "sensor"])
def test_a_slow_meter_in_a_restless_house_blames_nobody_wrongly(
    monkeypatch, wrong
) -> None:
    for offset in range(0, 60, 4):
        for reacts in (6, 35, 58):
            for oven_s in (0, 40, 90, 200):
                home = RestlessHome(
                    monkeypatch, every=60, offset=offset, reacts=reacts, **{wrong: -1}
                )
                home.oven_s = oven_s
                for action in ("discharge", "charge", "charge", "hold", "charge"):
                    home.wants(action)
                    home.run()
                    passed = (home.now - home.start).total_seconds()
                    home.now += timedelta(seconds=300 - passed % 300)
                found = {"battery" if home.reversed else None, *home.found}
                seen = (offset, reacts, oven_s, found)
                assert found <= {wrong, "unsure", None}, seen


@pytest.mark.parametrize("supplies", [330, 500, 740])
@pytest.mark.parametrize("control", ["number", "list"])
@pytest.mark.parametrize("wrong", ["battery", "sensor", None])
def test_a_battery_that_supplies_less_than_it_charges_is_checked_too(
    monkeypatch, wrong, control, supplies
) -> None:
    for reacts in (1, 14, 35):
        for tells in (0, 12, 40):
            home = RestlessHome(
                monkeypatch,
                every=10,
                offset=4,
                reacts=reacts,
                tells=tells,
                max_discharge_power=supplies,
                **({wrong: -1} if wrong else {}),
                **(SELL_MODES if control == "list" else {}),
            )
            home.oven_s, home.supplies = 0, float(supplies)
            for action in ("charge", "hold", "discharge", "hold", "charge", "hold"):
                home.wants(action, supply_w=supplies)
                home.run()
                home.next_round()
            found = {"battery" if home.reversed else None, *home.found}
            seen = (reacts, tells, found)
            assert found <= {wrong, "unsure", None}, seen
            assert wrong in found, seen


def test_a_good_sensor_gets_its_name_back_at_the_next_command(monkeypatch) -> None:
    blamed = 0
    for begin in range(300, 420, 2):
        home = RestlessHome(monkeypatch, every=1, offset=0, reacts=6, polled=120)
        # An appliance around the start of the charge, while the sensor reports
        # right before the battery turns from supplying to charging.
        home.uses = lambda moment, _home=home, _begin=begin: (
            1000.0
            if -90 < (moment - _home.start).total_seconds() - _begin < 45
            else 100.0
        )
        home.follows()
        for step in range(3):
            home.now = home.start + timedelta(seconds=begin + 300 * step)
            home.run()
            if not step:
                blamed += home.found[-1] == "sensor"
        assert not home.reversed
        assert home.found[-1] is None, (begin, home.found)
    # Otherwise this test shows nothing.
    assert blamed


def test_a_doubt_goes_away_as_soon_as_the_sensor_shows_what_was_asked(
    monkeypatch,
) -> None:
    home = LateHome(monkeypatch, every=10, offset=4, reacts=6, **MODES)
    home.run()
    energy_guard.note_battery_sensor(home.hass, "unsure", "battery")
    home.now += timedelta(minutes=5)
    # The same command again, so nothing moves.
    home.run()
    assert home.found[-1] is None


def test_a_slow_battery_is_checked_too(monkeypatch) -> None:
    home = LateHome(monkeypatch, every=10, offset=4, reacts=45)
    home.run()
    assert "The battery charges as asked" in home.reasons
    assert (home.now - home.start).total_seconds() == 50
    # One that never does anything does not keep the check busy.
    home = LateHome(monkeypatch, every=10, offset=4, reacts=900)
    home.run()
    assert "The battery does not charge as asked yet" in home.reasons
    assert (home.now - home.start).total_seconds() == 90


@pytest.mark.parametrize("wrong", ["battery", "sensor"])
@pytest.mark.parametrize("reacts", [6, 35, 58])
def test_the_next_round_does_not_stop_the_search(monkeypatch, wrong, reacts) -> None:
    home = LateHome(monkeypatch, every=10, offset=4, reacts=reacts, **{wrong: -1})
    # Without a reading from before the first command it takes longer.
    home.apply(action="hold")
    home.checks.pop().close()
    home.now += timedelta(seconds=5)
    for _ in range(3):
        home.apply()
        begin = home.now
        while home.checks and home.now - begin < timedelta(minutes=5):
            asyncio.run(home.checks.pop(0))
            home.found.append(energy_guard.battery_sensor_finding(home.hass))
        home.now = max(home.now, begin + timedelta(minutes=5))
        for check in home.checks:
            check.close()
        home.checks.clear()
    assert (wrong in home.found) if wrong == "sensor" else home.reversed


def test_the_same_command_again_is_checked_at_once(monkeypatch) -> None:
    home = LateHome(monkeypatch, every=10, offset=4, reacts=6, sensor=-1)
    home.apply()
    home.checks.pop().close()
    home.now += timedelta(minutes=5)
    energy_guard.note_battery_sensor(home.hass, "unsure")
    begin = home.now
    home.apply()
    asyncio.run(home.checks.pop(0))
    # Nothing moves, so the search goes on with a rest right away.
    assert (home.now - begin).total_seconds() == 30
    assert home.hass.services.calls[-1][2] == 0.0
    home.checks.pop().close()


def test_a_battery_sensor_without_a_reading_is_told_at_once(monkeypatch) -> None:
    home = LateHome(monkeypatch, every=10, offset=4, reacts=6)
    monkeypatch.setattr(energy_guard, "current_battery_power_w", lambda _hass: None)
    home.run()
    assert "The power sensor of the battery gives no reading" in home.reasons
    assert (home.now - home.start).total_seconds() == 30


def test_a_reading_from_before_the_last_command_is_no_start(monkeypatch) -> None:
    home = LateHome(
        monkeypatch, every=30, offset=7, reacts=4, battery=-1, charge_power=2000
    )
    home.plan["requested_power_w"] = 2000
    home.apply()
    home.now += timedelta(seconds=35)
    # It rests for ten seconds. The last report of the meter came too soon.
    home.apply(action="hold")
    home.now += timedelta(seconds=10)
    home.plan["requested_power_w"] = 1000
    home.apply()
    asyncio.run(home.checks.pop())
    note = home.hass.data[DOMAIN]["battery_sensor_finding"]
    assert (note["finding"], note["meter_says"]) == ("unsure", None)
    for check in home.checks:
        check.close()


def test_a_newer_command_ends_the_wait_for_the_meter(monkeypatch) -> None:
    home = LateHome(monkeypatch, every=30, offset=5, reacts=4, battery=-1)
    handler = home.hass.services.handlers[(DOMAIN, module.SERVICE_APPLY_RECOMMENDATION)]
    wait = module.asyncio.sleep

    async def interrupted(seconds) -> None:
        await wait(seconds)
        if seconds == 10:
            monkeypatch.setattr(module.asyncio, "sleep", wait)
            await handler(SimpleNamespace(data={"action": "hold"}))

    home.apply()
    monkeypatch.setattr(module.asyncio, "sleep", interrupted)
    asyncio.run(home.checks.pop(0))
    # What the first check saw belongs to a command that is over.
    assert energy_guard.battery_sensor_finding(home.hass) is None
    assert not any("as asked" in reason for reason in home.reasons)
    home.checks.pop().close()


@pytest.mark.parametrize("wrong", ["battery", "sensor"])
def test_a_command_of_a_moment_ago_does_not_stop_the_search(monkeypatch, wrong) -> None:
    home = LateHome(monkeypatch, every=10, offset=3, reacts=6, **{wrong: -1})
    # Somebody let the battery rest right before the plan starts to charge.
    home.apply(action="hold")
    home.checks.pop().close()
    home.now += timedelta(seconds=5)
    home.run()
    assert (wrong == "battery") == bool(home.reversed)
    assert wrong == "battery" or home.found[-1] == "sensor"


def test_the_meter_finds_the_battery_that_does_the_opposite(monkeypatch) -> None:
    home = SwappedHome(monkeypatch, battery=-1)
    # It rests, that shows it once more, and then it is not used any more.
    assert home.run() == [1000.0, 0.0, 0.0]
    assert home.reversed == ["number.battery_power"]
    # The sensor was right, and nobody said anything else.
    assert "sensor" not in home.found
    assert not any("Read the sensor" in reason for reason in home.reasons)
    assert (
        "The battery seems to do the opposite of what is asked, so it rests"
        in home.reasons
    )


def test_the_meter_finds_the_sensor_that_says_the_opposite(monkeypatch) -> None:
    home = SwappedHome(monkeypatch, sensor=-1)
    assert home.run() == [1000.0, 0.0, 1000.0]
    assert home.reversed == []
    assert home.found == ["unsure", "sensor", "sensor"]
    assert "The battery rests for a moment" in home.reasons[2]
    assert home.reasons[-1].startswith("The power sensor of your battery says")
    # Known is known, so it does not rest again.
    home.plan["recommendation"] = "hold"
    home.run()
    home.plan["recommendation"] = "charge"
    assert home.run() == [1000.0]
    # Turning it around on the Sources tab is a new start.
    home.hass.data[DOMAIN]["store"].get_energy_sources = lambda: {
        "battery_power": "sensor.battery",
        "battery_invert": True,
    }
    assert energy_guard.battery_sensor_finding(home.hass) is None


def test_a_kettle_does_not_make_a_battery_wrong(monkeypatch) -> None:
    home = SwappedHome(monkeypatch, sensor=-1)
    # Switched off at the very moment the battery starts to charge.
    home.changes = [-2000]
    assert home.run()[-1] == 1000.0
    assert home.reversed == []
    assert home.found[-1] == "sensor"
    # An oven of 9 kW tells nothing about a battery of 1 kW.
    home = SwappedHome(monkeypatch, sensor=-1)
    home.changes = [-9000, 0, 0]
    home.run()
    assert (home.reversed, home.found[-1]) == ([], "sensor")


def test_a_meter_that_is_misled_once_takes_one_more_rest(monkeypatch) -> None:
    home = SwappedHome(monkeypatch, battery=-1)
    # The kettle goes on at the first command.
    home.changes = [2000]
    assert home.run() == [1000.0, 0.0, 1000.0, 0.0, 0.0]
    assert home.reversed == ["number.battery_power"]
    assert "sensor" not in home.found


def test_a_house_that_never_calms_down_does_not_stop_the_battery(monkeypatch) -> None:
    home = SwappedHome(monkeypatch, sensor=-1)
    home.changes = [5000, -5000] * 50
    calls = home.run()
    assert calls == [1000.0, 0.0] * module._MOST_SENSOR_TESTS + [1000.0]
    assert home.found[-1] == "unsure"
    # The next rounds do not start all over.
    assert home.run() == [1000.0]


def test_without_a_meter_nobody_is_blamed(monkeypatch) -> None:
    home = SwappedHome(monkeypatch, sensor=-1)
    home.has_meter = False
    assert home.run() == [1000.0]
    assert home.found == ["unsure"]


def test_a_sensor_that_is_late_proves_nothing(monkeypatch) -> None:
    home = SwappedHome(monkeypatch)
    # It still tells about the sale of a minute ago.
    monkeypatch.setattr(module, "meter_and_battery_w", lambda *_args: (400.0, -1000.0))
    assert home.run() == [1000.0]
    assert home.found == [None]


def test_an_own_command_goes_on_after_the_test(monkeypatch) -> None:
    home = SwappedHome(monkeypatch, sensor=-1)
    home.plan["recommendation"] = "self_use"
    assert home.run(action="discharge") == [-1000.0, 0.0, -1000.0]
    # Nothing is sent any more when somebody chose a practice run meanwhile.
    home = SwappedHome(monkeypatch, sensor=-1)
    battery = home.hass.data[DOMAIN]["store"].get_battery()
    home.apply(action="charge")
    battery["execution_mode"] = "shadow"
    home.hass.services.calls.clear()
    asyncio.run(home.checks.pop())
    assert home.hass.services.calls == []
    assert "Practice run: no command was sent" not in home.reasons


SWITCH = {"control_kind": "switch", "control_entity": "switch.battery"}
MODES = {
    "control_kind": "select",
    "control_entity": "select.battery",
    "charge_option": "Charge",
    "self_use_option": "Self-use",
}
SELL_MODES = {**MODES, "discharge_option": "Sell", "idle_option": "Standby"}


@pytest.mark.parametrize(
    ("config", "charge", "rest"), [(SWITCH, "on", "off"), (MODES, "Charge", "Self-use")]
)
@pytest.mark.parametrize("wrong", ["battery", "sensor"])
@pytest.mark.parametrize("then", ["self_use", "hold"])
def test_a_wrong_mode_is_told_apart_from_a_wrong_sensor(
    monkeypatch, config, charge, rest, wrong, then
) -> None:
    home = SwappedHome(monkeypatch, **{wrong: -1}, **config)
    home.hass.states.get(home.control).state = rest
    # A mode is not tested on purpose: the plan switches often enough.
    home.run()
    assert home.hass.states.get(home.control).state == charge
    assert home.found[-1] == "unsure"
    home.plan["recommendation"] = then
    home.run()
    assert home.found[-1] == wrong
    assert home.reversed == []


@pytest.mark.parametrize(
    ("config", "charge", "rest"), [(SWITCH, "on", "off"), (MODES, "Charge", "Self-use")]
)
def test_a_wrong_mode_is_not_used_any_more(monkeypatch, config, charge, rest) -> None:
    home = SwappedHome(monkeypatch, battery=-1, **config)
    state = home.hass.states.get(home.control)
    state.state = rest
    # The kettle goes on at the first command, so the meter is misled once.
    home.changes = [2000]
    home.run()
    home.plan["recommendation"] = "self_use"
    home.run()
    assert home.found[-1] == "unsure"
    home.plan["recommendation"] = "charge"
    home.run()
    assert (home.found[-1], state.state) == ("unsure", charge)
    # Resting or following the house says the same: now it is sure.
    home.plan["recommendation"] = "self_use"
    home.run()
    assert (home.found[-1], state.state) == ("battery", rest)
    home.plan["recommendation"] = "charge"
    home.run()
    assert state.state == rest
    assert (
        "The battery seems to do the opposite of what is asked, so it rests"
        in home.reasons
    )
    # Neither the next rounds nor an own automation try it again.
    home.run()
    home.run(action="charge")
    assert state.state == rest
    # Saving the settings is a new start.
    energy_guard.note_battery_sensor(home.hass, None)
    home.battery = 1
    home.run()
    assert state.state == charge


def test_a_sensor_that_is_right_again_is_believed_again(monkeypatch) -> None:
    home = SwappedHome(monkeypatch, sensor=-1)
    home.run()
    assert energy_guard.running_battery_power_w(home.hass) == 1000
    home.sensor = 1
    home.plan["recommendation"] = "hold"
    home.run()
    home.plan["recommendation"] = "charge"
    home.run()
    assert home.found[-1] is None


def test_the_same_command_again_is_not_a_new_one(monkeypatch) -> None:
    plan = {"recommendation": "charge", "requested_power_w": 800}
    hass, _follower, apply = following_hass(monkeypatch, plan)
    apply()
    first = hass.data[DOMAIN]["battery_fixed_command"]
    apply()
    second = hass.data[DOMAIN]["battery_fixed_command"]
    assert second["since"] == first["since"]
    assert second["at"] > first["at"]
    plan["requested_power_w"] = 500
    apply()
    assert hass.data[DOMAIN]["battery_fixed_command"]["since"] > second["at"]
