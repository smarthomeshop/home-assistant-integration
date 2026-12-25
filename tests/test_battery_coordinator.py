"""Tests for the inputs the battery planner gets from Home Assistant."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import custom_components.smarthomeshop.battery_coordinator as module
from custom_components.smarthomeshop import energy_guard
from custom_components.smarthomeshop.battery_planner import committed_power_w
from custom_components.smarthomeshop.const import DOMAIN


def _rows(prices: list[float], feed_in: float = 0.05) -> list[dict]:
    start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    return [
        {
            "start": (start + timedelta(hours=hour)).isoformat(),
            "end": (start + timedelta(hours=hour + 1)).isoformat(),
            "consumer": price,
            "feed_in": feed_in,
            "kind": "confirmed",
            "confidence": 1.0,
        }
        for hour, price in enumerate(prices)
    ]


def _coordinator(rows, *, dynamic: bool = True, model: dict | None = None, **config):
    battery = {
        "enabled": True,
        "execution_mode": "advice",
        "soc_sensor": "sensor.soc",
        "capacity_kwh": 5,
        "reserve_soc": 10,
        "target_soc": 100,
        "charge_power": 2000,
        "max_discharge_power": 2000,
        "follow_house": True,
        "learning_enabled": bool(model),
        "learning_use_for_planning": True,
        **config,
    }
    store = SimpleNamespace(
        get_battery=lambda: dict(battery),
        get_energy_sources=lambda: {},
        get_energy_learning=lambda: {
            "samples": [{"ts": datetime.now(UTC).isoformat()}],
            "model": model or {},
        },
        get_smart_ev=lambda: {"vehicles": []},
        get_smart_loads=lambda: {"loads": []},
        async_append_energy_journal=AsyncMock(),
    )
    coordinator = object.__new__(module.BatteryPlanCoordinator)
    coordinator.hass = SimpleNamespace(
        data={DOMAIN: {"store": store}},
        states=SimpleNamespace(
            get={"sensor.soc": SimpleNamespace(state="50", attributes={})}.get
        ),
    )
    coordinator.prices = SimpleNamespace(
        battery_forecast=lambda: rows,
        supports_price_optimisation=lambda: dynamic,
    )
    coordinator.data = None
    coordinator._last_journal_fingerprint = None
    coordinator._last_journal_at = None
    coordinator._history = []
    coordinator._history_due = None
    coordinator._history_issue = None
    # The history of these sensors was read before.
    coordinator._history_from = [{}]
    return coordinator


@pytest.fixture(autouse=True)
def guard(monkeypatch):
    def evaluate(_hass, _config, requested, **_kwargs):
        return {"status": "safe", "allowed_power_w": requested, "reason": "safe"}

    monkeypatch.setattr(module, "evaluate_battery_guard", evaluate)
    monkeypatch.setattr(module, "meter_hides_fuse", lambda *_args: False)
    monkeypatch.setattr(
        module,
        "household_entities",
        lambda hass, _config: [hass.data[DOMAIN]["store"].get_energy_sources()],
    )


def _plan(coordinator) -> dict:
    return asyncio.run(coordinator._async_update_data())


def test_the_first_day_is_planned_with_a_typical_house() -> None:
    plan = _plan(_coordinator(_rows([0.30] * 24)))

    assert plan["load_source"] == "typical"
    assert plan["recommendation"] == "self_use"
    # The house uses energy, so the battery is expected to supply it.
    assert plan["target_power_w"] == -350
    assert plan["expected_savings"] > 0


def test_the_house_load_prefers_what_is_known_best() -> None:
    rows = _rows([0.30] * 24)
    profile = {f"{day}:{hour}": 0.8 for day in range(7) for hour in range(24)}
    learned = _plan(_coordinator(rows, model={"use": {"load_profile": profile}}))
    assert (learned["load_source"], learned["target_power_w"]) == ("learned", -800)

    configured = _plan(_coordinator(rows, assumed_load_power=500))
    assert (configured["load_source"], configured["target_power_w"]) == (
        "configured",
        -500,
    )


def test_panels_without_a_forecast_are_told_to_the_planner(monkeypatch) -> None:
    seen = []
    build = module.build_battery_plan
    monkeypatch.setattr(
        module,
        "build_battery_plan",
        lambda *args, **kwargs: (
            seen.append(kwargs["solar_unknown"]),
            build(*args, **kwargs),
        )[1],
    )
    coordinator = _coordinator(_rows([0.30] * 24))
    _plan(coordinator)
    store = coordinator.hass.data[DOMAIN]["store"]
    store.get_energy_sources = lambda: {"solar_power": "sensor.solar"}
    _plan(coordinator)
    assert seen == [False, True]


def test_a_fixed_contract_is_planned_too() -> None:
    plan = _plan(_coordinator(_rows([0.27] * 48), dynamic=False))
    assert plan["status"] == "ready"
    assert {item["action"] for item in plan["timeline"]} == {"self_use"}


def test_a_fixed_contract_without_a_price_says_what_is_missing() -> None:
    plan = _plan(_coordinator([], dynamic=False))
    assert plan["status"] == "not_ready"
    assert "no electricity price" in plan["reason"]


def test_the_guard_reduces_charging_but_leaves_following_alone(monkeypatch) -> None:
    requested: list[float] = []

    def blocked(_hass, _config, power, **_kwargs):
        requested.append(power)
        return {"status": "blocked", "allowed_power_w": 0, "reason": "fuse is full"}

    monkeypatch.setattr(module, "evaluate_battery_guard", blocked)

    following = _plan(_coordinator(_rows([0.30] * 24)))
    assert following["recommendation"] == "self_use"
    assert following["target_power_w"] == -350
    assert requested == [0.0]

    charging = _plan(_coordinator(_rows([0.05] * 2 + [0.60] * 10)))
    assert charging["original_recommendation"] == "charge"
    assert charging["recommendation"] == "hold"
    assert charging["target_power_w"] == 0
    assert "fuse is full" in charging["reason"]

    # A mode select without an idle mode cannot stand still: it goes on
    # following the house, and the advice says so.
    config = {
        "execution_mode": "automatic",
        "control_kind": "select",
        "self_use_option": "Self-use",
        "charge_option": "Charge",
    }
    plan = _plan(_coordinator(_rows([0.05] * 2 + [0.60] * 10), **config))
    assert plan["original_recommendation"] == "charge"
    assert plan["recommendation"] == "self_use"


@pytest.mark.parametrize("unit", [None, "%"])
def test_the_guard_checks_what_the_battery_really_takes(monkeypatch, unit) -> None:
    requested: list[float] = []

    def limited(_hass, _config, power, **_kwargs):
        requested.append(power)
        return {"status": "limited", "allowed_power_w": 670, "reason": "fuse"}

    monkeypatch.setattr(module, "evaluate_battery_guard", limited)
    # Half a kWh fits, so the average of this hour is far below its power.
    monkeypatch.setattr(
        module,
        "build_battery_plan",
        lambda *_args, **_kwargs: {
            "status": "ready",
            "recommendation": "charge",
            "target_power_w": 474,
            "available_actions": ["hold"] if unit else ["self_use", "charge"],
        },
    )
    coordinator = _coordinator(
        _rows([0.05] * 2 + [0.60] * 10),
        # The battery once took 2000 W, but the fuse is there for what is set.
        model={"use": {"charge_power_w": 2000}},
        execution_mode="automatic",
        control_kind="number" if unit else "switch",
        control_entity="number.battery" if unit else "switch.battery",
        charge_power=2500,
    )
    states = {
        "sensor.soc": SimpleNamespace(state="50", attributes={}),
        "number.battery": SimpleNamespace(
            state="0", attributes={"unit_of_measurement": unit}
        ),
    }
    coordinator.hass.states.get = states.get
    plan = _plan(coordinator)
    assert plan["original_recommendation"] == "charge"
    assert requested == [2500]
    assert plan["recommendation"] == ("hold" if unit else "self_use")


@pytest.mark.parametrize(
    ("kind", "allowed", "expected"),
    [
        # At its full power it already does all it can against such a high use.
        ("select", -2750, ("discharge", -2500)),
        ("select", -1200, ("hold", 0)),
        ("number", -2750, ("discharge", -2750)),
    ],
)
def test_a_very_high_use_does_not_stop_the_battery_from_supplying(
    monkeypatch, kind, allowed, expected
) -> None:
    monkeypatch.setattr(
        module,
        "evaluate_battery_guard",
        lambda *_args, **_kwargs: {"allowed_power_w": allowed, "reason": "grid"},
    )
    monkeypatch.setattr(
        module,
        "build_battery_plan",
        lambda *_args, **_kwargs: {
            "status": "ready",
            "recommendation": "discharge",
            "target_power_w": -2500,
            "available_actions": ["hold", "discharge"],
            "reason": "Selling pays more now",
        },
    )
    plan = _plan(
        _coordinator(
            _rows([0.60] * 12),
            execution_mode="automatic",
            control_kind=kind,
            control_entity=f"{kind}.battery",
            max_discharge_power=2500,
        )
    )
    assert (plan["recommendation"], plan["target_power_w"]) == expected
    # Only less power than planned needs an explanation.
    assert ("Safety guard" in plan["reason"]) == (expected[1] == 0)


@pytest.mark.parametrize("mode", ["advice", "automatic"])
def test_the_plan_does_not_count_on_charging_that_never_may(monkeypatch, mode) -> None:
    rows = _rows([0.30] * 3 + [0.08] * 4 + [0.41] * 8)
    config = {"execution_mode": mode, "control_kind": "number"}

    def planned(**extra) -> tuple[set, bool]:
        plan = _plan(_coordinator(rows, **config, **extra))
        return {period["action"] for period in plan["timeline"]}, plan["fuse_unknown"]

    actions, unknown = planned()
    assert "charge" in actions and not unknown
    # An old meter never tells how busy the main fuse is, so the guard says no.
    monkeypatch.setattr(module, "meter_hides_fuse", lambda *_args: True)
    actions, unknown = planned()
    assert actions and "charge" not in actions and unknown
    # Without the live check it is up to the user.
    actions, unknown = planned(grid_guard_enabled=False)
    assert "charge" in actions and not unknown


def test_the_guard_checks_the_power_the_battery_was_seen_at(monkeypatch) -> None:
    requested: list[float] = []

    def evaluate(_hass, _config, power, **_kwargs):
        requested.append(power)
        return {"status": "safe", "allowed_power_w": power, "reason": "fits"}

    monkeypatch.setattr(module, "evaluate_battery_guard", evaluate)
    coordinator = _coordinator(
        _rows([0.05] + [0.60] * 10),
        execution_mode="automatic",
        control_kind="switch",
        control_entity="switch.battery",
        charge_power=3000,
    )
    data = coordinator.hass.data[DOMAIN]
    data["store"].get_energy_sources = lambda: {"battery_power": "sensor.battery"}
    data["battery_fixed_command"] = {
        "power_w": 3000,
        "entity_id": "switch.battery",
        "shows": "on",
        "at": datetime.now(UTC).isoformat(),
    }
    coordinator.hass.states.get = {
        "sensor.soc": SimpleNamespace(state="50", attributes={}),
        # The energy sources count discharging as positive.
        "sensor.battery": SimpleNamespace(
            state="-5000", attributes={"unit_of_measurement": "W"}
        ),
        "switch.battery": SimpleNamespace(state="on", attributes={}),
    }.get
    monkeypatch.setattr(
        energy_guard, "grid_measurement", lambda *_args: {"fresh": False}
    )
    plan = _plan(coordinator)
    assert plan["recommendation"] == "charge"
    # The card can tell why.
    assert plan["seen_charge_power"] == 5000
    assert requested == [5000]
    assert plan["target_power_w"] == 5000


def test_a_battery_that_never_fits_keeps_no_room(monkeypatch) -> None:
    """Three phases of 25 A, and a battery of 6 kW behind a switch."""
    room = {"fuse": 0.0, "fresh": True, "started": True}

    def evaluate(_hass, _config, power, *, without_phase_w=0.0, **_kwargs):
        allowed = min(power, max(0.0, room["fuse"] + without_phase_w - 250))
        return {
            "status": "safe" if allowed == power else "limited",
            "allowed_power_w": allowed if room["fresh"] else 0,
            "reason": "fuse",
            "data_fresh": True,
            "fuse_entity_id": "sensor.fuse",
            "fuse_data_fresh": room["fresh"],
        }

    monkeypatch.setattr(module, "evaluate_battery_guard", evaluate)
    monkeypatch.setattr(module, "vehicle_power_w", lambda *_args: room["car"])
    monkeypatch.setattr(module, "waiting_power_w", lambda *_args, **_kwargs: (0, 0))

    def reserved(coordinator, house, car, *, fresh=True, minutes=5):
        """One round of the planner, some minutes after the one before."""
        if since := (coordinator.data or {}).get("no_room_since"):
            earlier = datetime.fromisoformat(since) - timedelta(minutes=minutes)
            coordinator.data["no_room_since"] = earlier.isoformat()
        room.update(fuse=5750 - house - car / 3, car=car, fresh=fresh)
        coordinator.data = _plan(coordinator)
        assert coordinator.data["original_recommendation"] == "charge"
        now, soon, later, evening = coordinator.data["timeline"][:4]
        # A minute after the hour the plan may still be the old one.
        assert committed_power_w(soon) == (
            committed_power_w(now) and coordinator.battery_w
        )
        assert committed_power_w(later) == coordinator.battery_w
        assert committed_power_w(evening) <= 0
        return coordinator.data["recommendation"], committed_power_w(now)

    def battery(charge_power, **config):
        coordinator = _coordinator(
            _rows([0.05] * 3 + [0.60] * 10),
            **{
                "execution_mode": "automatic",
                "control_kind": "switch",
                "control_entity": "switch.battery",
                "charge_power": charge_power,
                "capacity_kwh": 40,
                "assumed_load_power": 2000,
                **config,
            },
        )
        coordinator.battery_w = charge_power
        store = coordinator.hass.data[DOMAIN]["store"]
        store.get_smart_ev = lambda: {
            "vehicles": [{"id": "car", "control_entity": "switch.car", "phases": 3}],
            "control_owners": {"switch.car": {}} if room["started"] else {},
        }
        return coordinator

    # It does not fit, with or without the car: the car may have the room.
    for car in (0, 11040):
        coordinator = battery(6000)
        assert reserved(coordinator, 460, car) == ("self_use", 6000)
        assert reserved(coordinator, 460, car, minutes=1) == ("self_use", 6000)
        assert reserved(coordinator, 460, car) == ("self_use", 0)
        assert reserved(coordinator, 460, 11040) == ("self_use", 0)
        # In the next hour the car does not have to stop first.
        coordinator.data["room_freed_until"] = "an hour ago"
        assert reserved(coordinator, 460, 11040) == ("self_use", 0)
    # Without the car this one fits, so the car makes way.
    coordinator = battery(3000)
    for _round in range(3):
        assert reserved(coordinator, 460, 11040) == ("self_use", 3000)
    assert reserved(coordinator, 460, 0) == ("charge", 3000)
    # A car that somebody started by hand does not make way.
    room["started"] = False
    coordinator = battery(3000)
    assert reserved(coordinator, 460, 11040) == ("self_use", 3000)
    assert reserved(coordinator, 460, 11040) == ("self_use", 0)
    room["started"] = True
    # A meter that is silent for a moment does not tell what fits.
    coordinator = battery(6000)
    for _round in range(3):
        assert reserved(coordinator, 460, 0, fresh=False) == ("self_use", 6000)

    # A kettle does not cost the battery its hour.
    coordinator = battery(5000)
    assert reserved(coordinator, 2600, 0) == ("self_use", 5000)
    assert reserved(coordinator, 300, 6000) == ("self_use", 5000)
    assert reserved(coordinator, 2600, 0) == ("self_use", 5000)
    # When the house stays busy the car gets the room for this hour, so it does
    # not start and stop in turns.
    assert reserved(coordinator, 600, 0) == ("self_use", 0)
    assert reserved(coordinator, 300, 6000) == ("self_use", 0)
    # But a battery that fits after all may charge.
    assert reserved(coordinator, 300, 0) == ("charge", 5000)


@pytest.mark.parametrize(
    ("config", "limits"),
    [
        ({}, (2750, 3750)),
        ({"grid_safety_margin": 0}, (3000, 4000)),
        ({"grid_safety_margin": 5000}, (1, 1)),
        ({"grid_guard_enabled": False}, (3000, 4000)),
    ],
)
def test_the_plan_keeps_the_margin_of_the_guard(monkeypatch, config, limits) -> None:
    seen = []
    build = module.build_battery_plan
    monkeypatch.setattr(
        module,
        "build_battery_plan",
        lambda *args, **kwargs: (seen.append(args[1]), build(*args, **kwargs))[1],
    )
    limited = {"grid_import_limit": 3000, "grid_export_limit": 4000, **config}
    _plan(_coordinator(_rows([0.30] * 24), **limited))
    # Zero means that there is no limit, so it never gets that low.
    assert (seen[0]["grid_import_limit"], seen[0]["grid_export_limit"]) == limits
    _plan(_coordinator(_rows([0.30] * 24), **config))
    assert not seen[1].get("grid_import_limit")


def test_advice_only_follows_the_house_after_it_was_turned_on() -> None:
    rows = _rows([0.30] * 24)
    old = _plan(_coordinator(rows, follow_house=False))
    assert old["recommendation"] in ("hold", "discharge")
    assert _plan(_coordinator(rows))["recommendation"] == "self_use"


def test_hours_without_a_load_forecast_use_what_was_learned() -> None:
    rows = _rows([0.30] * 24)
    profile = {f"{day}:{hour}": 0.8 for day in range(7) for hour in range(24)}
    coordinator = _coordinator(
        rows,
        model={"use": {"load_profile": profile}},
        load_forecast_sensor="sensor.load",
        capacity_kwh=20,
    )
    states = coordinator.hass.states.get
    forecast = SimpleNamespace(
        state="1",
        attributes={
            "unit_of_measurement": "kW",
            "forecast": [{"datetime": rows[1]["start"], "value": 1.5}],
        },
    )
    coordinator.hass.states.get = lambda entity_id: (
        forecast if entity_id == "sensor.load" else states(entity_id)
    )
    plan = _plan(coordinator)
    assert plan["load_source"] == "forecast"
    assert [item["power_w"] for item in plan["timeline"][:3]] == [-800, -1500, -800]


def test_the_plan_waits_for_a_car_that_was_just_started(monkeypatch) -> None:
    """The card must not say that the battery charges while it has to wait."""
    asked = []

    def evaluate(_hass, _config, power, *, without_w=0, without_phase_w=0, **_kwargs):
        asked.append((power, without_w, without_phase_w))
        return {"status": "safe", "allowed_power_w": power, "reason": "fits"}

    monkeypatch.setattr(module, "evaluate_battery_guard", evaluate)
    monkeypatch.setattr(module, "waiting_power_w", lambda _hass: (6000, 2000))
    assert _plan(_coordinator(_rows([0.05] + [0.60] * 10)))["recommendation"] == "charge"
    assert asked.pop() == (2000, -6000, -2000)
    # A battery that sells or follows does not have to wait for it.
    _plan(_coordinator(_rows([0.60] + [0.05] * 10, feed_in=0.55), follow_house=False))
    _plan(_coordinator(_rows([0.30] * 10)))
    assert [without for _power, *without in asked] == [[0, 0], [0, 0]]


@pytest.mark.parametrize(
    ("owner", "guard", "yields"),
    [
        (None, True, (0, 0)),
        ({"interruptible": False}, True, (0, 0)),
        ({"interruptible": True}, True, (2000, 2000)),
        ({"interruptible": True}, False, (2000, 2000)),
    ],
)
def test_only_what_smart_energy_started_makes_way(owner, guard, yields) -> None:
    now = datetime.now(UTC)
    coordinator = _coordinator(_rows([0.30] * 24))
    store = coordinator.hass.data[DOMAIN]["store"]
    store.get_smart_loads = lambda: {
        "loads": [{"id": "boiler", "power_entity": "sensor.boiler"}],
        "control_owners": {"boiler": owner} if owner else {},
    }
    # Without its guard Smart EV never gives way, so that car does not count.
    store.get_smart_ev = lambda: {
        "vehicles": [
            {"id": "car", "control_entity": "switch.car", "phases": 1, "grid_guard": guard}
        ],
        "control_owners": {} if guard else {"switch.car": {"expected_power_w": 3000}},
    }
    coordinator.hass.states.get = {
        "sensor.boiler": SimpleNamespace(
            state="2",
            attributes={"unit_of_measurement": "kW"},
            last_updated=now,
        )
    }.get
    assert coordinator._active_flexible_power_w(yielding=True) == yields
    # What was learned about the house leaves all of it out.
    assert coordinator._active_flexible_power_w()[0] == (2000 if guard else 5000)


def test_a_car_without_a_sensor_is_not_learned_as_house_load() -> None:
    coordinator = _coordinator(_rows([0.30] * 24))
    store = coordinator.hass.data[DOMAIN]["store"]
    store.get_smart_ev = lambda: {
        "vehicles": [{"id": "car", "control_entity": "switch.charger"}],
        "control_owners": {"car": {"expected_power_w": 7400}},
    }
    assert coordinator._active_flexible_power_w() == (7400, 7400 / 3)
    store.get_smart_ev = lambda: {
        "vehicles": [{"id": "car", "control_entity": "switch.charger"}]
    }
    assert coordinator._active_flexible_power_w() == (0, 0)


def test_recorded_history_is_read_once_a_day(monkeypatch) -> None:
    coordinator = _coordinator(_rows([0.30] * 24))
    answers = [
        ([{"ts": "a"}], None),
        ([], None),
        ([{"ts": "b"}], None),
        ([], "car_without_sensor"),
    ]
    read = AsyncMock(side_effect=answers)
    monkeypatch.setattr(module, "async_household_history", read)
    now = datetime(2026, 11, 2, tzinfo=UTC)

    async def scenario() -> list[list[dict]]:
        result = []
        for hours in (0, 1, 25, 25.5, 27, 52):
            result.append(
                await coordinator._household_history({}, now + timedelta(hours=hours))
            )
        return result

    first, same, kept, still, renewed, useless = asyncio.run(scenario())
    assert first == same == kept == still == [{"ts": "a"}]
    assert renewed == [{"ts": "b"}]
    # The card says that this history does not count, so it does not.
    assert useless == []
    assert read.await_count == 4


def test_another_sensor_is_used_right_away(monkeypatch) -> None:
    coordinator = _coordinator(_rows([0.30] * 24), learning_enabled=True)
    store = coordinator.hass.data[DOMAIN]["store"]
    store.async_set_energy_learning = AsyncMock()
    read = AsyncMock(return_value=([], "battery_without_sensor"))
    monkeypatch.setattr(module, "async_household_history", read)
    now = datetime.now(UTC)
    asyncio.run(coordinator._household_history({}, now))

    # Nothing else was chosen: the last sample is young, so nothing is read.
    assert _plan(coordinator)["history_issue"] == "battery_without_sensor"
    assert read.await_count == 1

    profile = {f"{day}:{hour}": 0.8 for day in range(7) for hour in range(24)}
    monkeypatch.setattr(
        module, "learn_battery", lambda *_a, **_k: {"use": {"load_profile": profile}}
    )
    read.return_value = ([{"ts": "a"}], None)
    store.get_energy_sources = lambda: {"battery_power": "sensor.battery"}
    plan = _plan(coordinator)
    assert plan["history_issue"] is None
    assert plan["load_source"] == "learned"
    assert read.await_count == 2


def test_what_is_missing_is_known_right_after_a_start(monkeypatch) -> None:
    coordinator = _coordinator(_rows([0.30] * 24), learning_enabled=True)
    coordinator._history_from = None
    store = coordinator.hass.data[DOMAIN]["store"]
    store.async_set_energy_learning = AsyncMock()
    read = AsyncMock(return_value=([], "solar_without_sensor"))
    monkeypatch.setattr(module, "async_household_history", read)
    # The last sample is young, but the card should not wait for the next one.
    assert _plan(coordinator)["history_issue"] == "solar_without_sensor"
    _plan(coordinator)
    assert read.await_count == 1


def test_a_reading_that_was_cut_short_is_done_again(monkeypatch) -> None:
    coordinator = _coordinator(_rows([0.30] * 24), learning_enabled=True)
    coordinator._history_from = None
    store = coordinator.hass.data[DOMAIN]["store"]
    store.async_set_energy_learning = AsyncMock()
    answers = [asyncio.CancelledError(), ([], "solar_without_sensor")]
    read = AsyncMock(side_effect=answers)
    monkeypatch.setattr(module, "async_household_history", read)
    # Home Assistant does not wait long for the first plan.
    with pytest.raises(asyncio.CancelledError):
        _plan(coordinator)
    assert _plan(coordinator)["history_issue"] == "solar_without_sensor"


def test_history_of_other_sensors_is_forgotten(monkeypatch) -> None:
    coordinator = _coordinator(_rows([0.30] * 24))
    read = AsyncMock(side_effect=[([{"ts": "a"}], None), ([], None)])
    monkeypatch.setattr(module, "async_household_history", read)
    now = datetime.now(UTC)
    assert asyncio.run(coordinator._household_history({}, now)) == [{"ts": "a"}]
    store = coordinator.hass.data[DOMAIN]["store"]
    store.get_energy_sources = lambda: {"battery_power": "sensor.other"}
    assert asyncio.run(coordinator._household_history({}, now)) == []


def test_panels_that_only_show_on_the_meter_count_as_panels(monkeypatch) -> None:
    seen = []
    build = module.build_battery_plan
    monkeypatch.setattr(
        module,
        "build_battery_plan",
        lambda *args, **kwargs: (
            seen.append(kwargs["solar_unknown"]),
            build(*args, **kwargs),
        )[1],
    )
    coordinator = _coordinator(_rows([0.30] * 24))
    coordinator._history_issue = "solar_without_sensor"
    _plan(coordinator)
    assert seen == [True]


@pytest.mark.parametrize(
    ("minutes", "asked"), [(3, 2400), (30, None), (None, None)]
)
def test_a_sample_knows_what_was_asked_of_the_battery(
    monkeypatch, minutes, asked
) -> None:
    coordinator = _coordinator(_rows([0.30] * 24), learning_enabled=True)
    data = coordinator.hass.data[DOMAIN]
    data["store"].get_energy_learning = lambda: {}
    data["store"].async_set_energy_learning = AsyncMock()
    if minutes is not None:
        sent = datetime.now(UTC) - timedelta(minutes=minutes)
        data["battery_fixed_command"] = {
            "power_w": 2400,
            "entity_id": "sensor.soc",
            "shows": 50,
            "at": sent.isoformat(),
        }
    monkeypatch.setattr(
        module, "async_household_history", AsyncMock(return_value=([], None))
    )
    monkeypatch.setattr(
        module, "grid_measurement", lambda *_args: {"fresh": True, "power_w": 900}
    )
    monkeypatch.setattr(module, "current_battery_power_w", lambda _hass: 2300.0)
    monkeypatch.setattr(module, "solar_power_w", lambda _hass: None)
    _plan(coordinator)
    saved = data["store"].async_set_energy_learning.await_args.args[0]
    assert saved["samples"][-1].get("asked_w") == asked


@pytest.mark.parametrize(("unit", "advice"), [("W", "self_use"), ("%", "hold")])
def test_a_number_without_a_power_unit_is_not_planned_to_follow(unit, advice) -> None:
    coordinator = _coordinator(
        _rows([0.30] * 24),
        execution_mode="automatic",
        control_kind="number",
        control_entity="number.battery",
    )
    states = {
        "sensor.soc": SimpleNamespace(state="50", attributes={}),
        "number.battery": SimpleNamespace(
            state="0", attributes={"unit_of_measurement": unit}
        ),
    }
    coordinator.hass.states.get = states.get
    plan = _plan(coordinator)
    assert ("self_use" in plan["available_actions"]) is (unit == "W")
    assert (plan["recommendation"] == "self_use") is (advice == "self_use")


class _Sun:
    """The forecast of the account: two kilowatts in every hour."""

    def series(self, starts):
        return [2.0] * len(starts)


def _sensor(coordinator, name: str, state: str, **attributes) -> None:
    known = coordinator.hass.states.get
    found = SimpleNamespace(state=state, attributes=attributes)
    coordinator.hass.states.get = lambda wanted: (
        found if wanted == name else known(wanted)
    )


def test_the_sun_of_a_whole_day_is_no_power_for_every_hour() -> None:
    rows = _rows([0.30] * 24)
    starts = [row["start"] for row in rows]
    coordinator = _coordinator(rows, pv_forecast_sensor="sensor.sun_today")
    _sensor(coordinator, "sensor.sun_today", "3", unit_of_measurement="kWh")
    config = coordinator._config()
    assert coordinator._solar_series(config, starts) == (None, "none", "no_hours")
    plan = _plan(coordinator)
    assert (plan["solar_source"], plan["solar_sensor_issue"]) == ("none", "no_hours")
    # The forecast of the account is better than nothing.
    coordinator.hass.data[DOMAIN]["solar_forecast"] = _Sun()
    assert coordinator._solar_series(config, starts)[0] == [2.0] * 24
    plan = _plan(coordinator)
    assert (plan["solar_source"], plan["solar_sensor_issue"]) == ("account", "no_hours")


@pytest.mark.parametrize("state", ["unavailable", "unknown", None])
def test_a_solar_sensor_that_is_away_is_not_a_wrong_choice(state) -> None:
    coordinator = _coordinator(_rows([0.30] * 24), pv_forecast_sensor="sensor.sun")
    if state:
        _sensor(coordinator, "sensor.sun", state, unit_of_measurement="kWh")
    assert _plan(coordinator)["solar_sensor_issue"] is None


@pytest.mark.parametrize("name", ["forecast", "hourly", "detailedHourly"])
def test_a_solar_sensor_with_hours_is_used(name) -> None:
    rows = _rows([0.30] * 4)
    starts = [row["start"] for row in rows]
    coordinator = _coordinator(rows, pv_forecast_sensor="sensor.sun")
    hours = [{"period_start": starts[1], "pv_estimate": 1.5}]
    _sensor(
        coordinator, "sensor.sun", "9", unit_of_measurement="kWh", **{name: hours}
    )
    series, source, _issue = coordinator._solar_series(coordinator._config(), starts)
    assert (series[1], source) == (1.5, "sensor")


def test_a_solar_sensor_that_only_knows_today_is_completed(monkeypatch) -> None:
    start = datetime(2026, 6, 10, 10, tzinfo=UTC)
    monkeypatch.setattr(module.dt_util, "now", lambda *_args: start)
    starts = [(start + timedelta(hours=hour)).isoformat() for hour in range(36)]
    rows = [{"start": moment, "consumer": 0.30, "feed_in": 0.1} for moment in starts]
    coordinator = _coordinator(rows, pv_forecast_sensor="sensor.sun")
    sun = [
        {"period_start": moment, "pv_estimate": 1.5}
        for moment in starts
        if moment < "2026-06-10T18"
    ]
    _sensor(
        coordinator, "sensor.sun", "9", unit_of_measurement="kWh", detailedHourly=sun
    )
    noon, evening, tomorrow = 2, 10, 24
    config = coordinator._config()
    series, source, issue = coordinator._solar_series(config, starts)
    # Without a value on a day it does know, it is dark. Tomorrow is unknown.
    assert (series[noon], series[evening], series[tomorrow]) == (1.5, 0.0, None)
    assert (source, issue) == ("sensor", "no_tomorrow")
    # In the evening there is nothing left that it can tell.
    late = coordinator._solar_series(config, starts[tomorrow:])
    assert late == (None, "none", "no_tomorrow")
    # The account knows the other days.
    coordinator.hass.data[DOMAIN]["solar_forecast"] = _Sun()
    series, source, issue = coordinator._solar_series(config, starts)
    assert (series[noon], series[evening], series[tomorrow]) == (1.5, 0.0, 2.0)
    assert (source, issue) == ("sensor", None)
    late = coordinator._solar_series(config, starts[tomorrow:])
    assert late == ([2.0] * 12, "account", None)


def test_only_a_power_can_be_the_use_of_every_hour() -> None:
    rows = _rows([0.30] * 24)
    coordinator = _coordinator(rows, load_forecast_sensor="sensor.use")
    _sensor(coordinator, "sensor.use", "600", unit_of_measurement="W")
    assert _plan(coordinator)["target_power_w"] == -600
    # What is still to come today is not a power.
    _sensor(coordinator, "sensor.use", "6", unit_of_measurement="kWh")
    plan = _plan(coordinator)
    assert (plan["load_source"], plan["target_power_w"]) == ("typical", -350)


def test_the_sun_is_up_by_day() -> None:
    coordinator = _coordinator(_rows([0.30]))
    hours = [f"2026-06-21T{hour:02d}:00:00+00:00" for hour in (0, 12, 23)]
    # Without a place nobody knows.
    coordinator.hass.config = SimpleNamespace()
    assert coordinator._daylight(hours) is None
    coordinator.hass.config = SimpleNamespace(latitude=52.1, longitude=5.2, elevation=5)
    assert coordinator._daylight(hours) == [False, True, False]


def test_the_planner_knows_when_it_is_dark(monkeypatch) -> None:
    seen = []
    build = module.build_battery_plan
    monkeypatch.setattr(
        module,
        "build_battery_plan",
        lambda *args, **kwargs: (
            seen.append(kwargs["daylight"]),
            build(*args, **kwargs),
        )[1],
    )
    # The sun is up from 8 to 16.
    monkeypatch.setattr(
        module, "elevation", lambda _place, at: 10 if 8 <= at.hour < 16 else -10
    )
    rows = _rows([0.30] * 24)
    coordinator = _coordinator(rows)
    store = coordinator.hass.data[DOMAIN]["store"]
    store.get_energy_sources = lambda: {"solar_power": "sensor.solar"}
    coordinator.hass.config = SimpleNamespace(latitude=52, longitude=5, elevation=0)
    _plan(coordinator)
    hours = [datetime.fromisoformat(row["start"]).hour for row in rows]
    light = [8 <= hour < 16 for hour in hours]
    assert seen == [light]
    # A sensor that only knows some of the days leaves hours open too.
    series = [0.0] * 23 + [None]
    coordinator._solar_series = lambda *_args: (series, "sensor", "no_tomorrow")
    _plan(coordinator)
    assert seen == [light, light]
    # Nobody has to guess when every hour is known.
    coordinator._solar_series = lambda *_args: ([0.0] * 24, "sensor", None)
    _plan(coordinator)
    assert seen[-1] is None
