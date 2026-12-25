"""Tests for the household load taken from recorded statistics."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

import custom_components.smarthomeshop.load_history as module
from custom_components.smarthomeshop.const import DOMAIN

HOUR = datetime(2026, 11, 2, 12, tzinfo=UTC).timestamp()


def test_the_energy_balance_uses_the_direction_of_every_source() -> None:
    rows = module.rows_from_statistics(
        {
            "sensor.grid": [
                {"start": HOUR, "mean": 300.0},
                {"start": HOUR + 3600, "mean": 100.0},
            ],
            "sensor.solar": [{"start": HOUR, "mean": 1000.0}],
            # The source counts discharging as positive.
            "sensor.battery": [
                {"start": HOUR, "mean": -500.0},
                {"start": HOUR + 3600, "mean": 400.0},
            ],
            "sensor.car": [{"start": HOUR, "mean": 200.0}],
        },
        grid="sensor.grid",
        solar="sensor.solar",
        battery="sensor.battery",
        flexible=["sensor.car", "sensor.car"],
    )

    assert rows[0] == {
        "ts": "2026-11-02T12:00:00+00:00",
        "grid_w": 300.0,
        "solar_w": 1000.0,
        "battery_w": 500.0,
        "ev_w": 200.0,
    }
    # The inverter is off in the second hour, the battery supplies the house.
    assert rows[1]["solar_w"] == 0.0
    assert rows[1]["battery_w"] == -400.0


def test_an_hour_without_battery_measurement_is_left_out() -> None:
    rows = module.rows_from_statistics(
        {
            "sensor.grid": [
                {"start": HOUR, "mean": 300.0},
                {"start": HOUR + 3600, "mean": 100.0},
            ],
            "sensor.battery": [{"start": HOUR, "mean": 500.0}],
        },
        grid="sensor.grid",
        battery="sensor.battery",
        battery_invert=True,
    )
    assert [row["battery_w"] for row in rows] == [500.0]


def _series(powers: list[float], first: int = 0) -> list[dict]:
    return [
        {"start": HOUR + 3600 * (first + index), "mean": float(power)}
        for index, power in enumerate(powers)
    ]


def _loads(rows: list[dict]) -> list[float]:
    return [
        row["grid_w"] + row["solar_w"] - row["battery_w"] - row["ev_w"] for row in rows
    ]


def test_a_new_battery_uses_the_weeks_from_before_it_was_there() -> None:
    # Panels, and since the last two hours a battery that supplies the house.
    grid = [400.0, -1600.0, 400.0] * 24 + [0.0, 0.0]
    rows = module.rows_from_statistics(
        {
            "sensor.grid": _series(grid),
            "sensor.solar": _series([0.0, 2000.0, 0.0] * 24 + [0.0, 0.0]),
            "sensor.battery": _series([400.0, 400.0], 72),
        },
        grid="sensor.grid",
        solar="sensor.solar",
        battery="sensor.battery",
    )
    assert _loads(rows) == [400.0] * 74


def test_an_old_battery_with_a_new_sensor_does_not_look_like_an_empty_house() -> None:
    # It supplied the house until it was empty, long before it was measured.
    grid = [10.0, 5.0, 400.0] * 24 + [0.0, 0.0]
    rows = module.rows_from_statistics(
        {
            "sensor.grid": _series(grid),
            "sensor.battery": _series([400.0, 400.0], 72),
        },
        grid="sensor.grid",
        battery="sensor.battery",
    )
    assert _loads(rows) == [400.0] * 2


@pytest.mark.parametrize("exports", [False, True])
def test_hours_before_the_solar_sensor_only_count_without_panels(exports) -> None:
    before = [400.0, -1600.0 if exports else 500.0] * 24
    rows = module.rows_from_statistics(
        {
            "sensor.grid": _series([*before, -1600.0]),
            "sensor.solar": _series([2000.0], 48),
            "sensor.battery": _series([0.0] * 49),
        },
        grid="sensor.grid",
        solar="sensor.solar",
        battery="sensor.battery",
    )
    assert _loads(rows) == ([400.0] if exports else [*before, 400.0])


def test_hours_before_the_car_sensor_are_left_out() -> None:
    rows = module.rows_from_statistics(
        {
            "sensor.grid": _series([7800.0, 400.0, 7800.0]),
            "sensor.battery": _series([0.0] * 3),
            "sensor.car": _series([0.0, 7400.0], 1),
        },
        grid="sensor.grid",
        battery="sensor.battery",
        flexible=["sensor.car"],
        cars=["sensor.car"],
    )
    assert _loads(rows) == [400.0, 400.0]


def _hass(
    vehicles: list[dict],
    battery: str = "sensor.battery",
    solar: str = "sensor.solar",
) -> SimpleNamespace:
    store = SimpleNamespace(
        get_energy_sources=lambda: {
            "solar_power": solar,
            "battery_power": battery,
        },
        get_smart_ev=lambda: {"vehicles": vehicles},
        get_smart_loads=lambda: {"loads": []},
    )
    return SimpleNamespace(
        data={DOMAIN: {"store": store}},
        config=SimpleNamespace(components={"recorder"}),
    )


def _history(monkeypatch, hass, statistics) -> tuple[list[dict], str | None]:
    from homeassistant.components import recorder

    async def run_in_executor(_function, *args):
        assert args[4] == "hour"
        if isinstance(statistics, Exception):
            raise statistics
        return statistics

    monkeypatch.setattr(
        recorder,
        "get_instance",
        lambda _hass: SimpleNamespace(async_add_executor_job=run_in_executor),
    )
    return asyncio.run(
        module.async_household_history(hass, {"grid_power_sensor": "sensor.grid"})
    )


def test_history_is_read_from_home_assistant(monkeypatch) -> None:
    statistics = {
        "sensor.grid": [{"start": HOUR, "mean": 250.0}],
        "sensor.solar": [{"start": HOUR, "mean": 0.0}],
        "sensor.battery": [{"start": HOUR, "mean": 0.0}],
    }
    rows, issue = _history(monkeypatch, _hass([]), statistics)
    assert [row["grid_w"] for row in rows] == [250.0]
    assert issue is None
    # Without its power, nobody knows what the battery hides from the meter.
    assert _history(monkeypatch, _hass([], battery=""), statistics) == (
        [],
        "battery_without_sensor",
    )


def test_panels_without_a_sensor_are_noticed(monkeypatch) -> None:
    hass = _hass([], solar="")
    # The house uses 400 W and the battery takes 1100 W: the sun did that.
    sunny = {
        "sensor.grid": _series([400.0, 0.0, 0.0] * 40),
        "sensor.battery": _series([0.0, -1100.0, -1100.0] * 40),
    }
    assert _history(monkeypatch, hass, sunny) == ([], "solar_without_sensor")

    # Selling from the battery is no sun, and neither is one odd hour.
    selling = {
        "sensor.grid": _series([400.0, -2100.0, -700.0] + [400.0] * 117),
        "sensor.battery": _series([0.0, 2500.0, 0.0] + [0.0] * 117),
    }
    rows, issue = _history(monkeypatch, hass, selling)
    assert issue is None
    assert len(rows) == 120

    # With the sensor there is nothing to complain about.
    sunny["sensor.solar"] = _series([0.0, 1500.0, 1500.0] * 40)
    assert _history(monkeypatch, _hass([]), sunny)[1] is None


def test_every_chosen_sensor_counts_for_the_history(monkeypatch) -> None:
    monkeypatch.setattr(
        module, "resolve_grid_power_entity", lambda _hass, config: config.get("grid")
    )
    seen = [
        module.household_entities(_hass([]), {"grid": "sensor.a"}),
        module.household_entities(_hass([]), {"grid": "sensor.b"}),
        module.household_entities(_hass([], battery="sensor.new"), {}),
        module.household_entities(_hass([], solar=""), {}),
        module.household_entities(_hass([{"id": "car"}]), {}),
        module.household_entities(
            _hass([{"id": "car", "power_entity": "sensor.car"}]), {}
        ),
    ]
    assert all(item not in seen[:at] for at, item in enumerate(seen))
    assert module.household_entities(_hass([], solar=""), {}) == seen[3]


def test_a_car_that_got_its_sensor_later_is_no_house_load(monkeypatch) -> None:
    statistics = {
        "sensor.grid": _series([7800.0, 400.0]),
        "sensor.solar": _series([0.0, 0.0]),
        "sensor.battery": _series([0.0, 0.0]),
        "sensor.car": _series([0.0], 1),
    }
    hass = _hass([{"id": "car", "power_entity": "sensor.car"}])
    rows, _issue = _history(monkeypatch, hass, statistics)
    assert _loads(rows) == [400.0]


@pytest.mark.parametrize(
    ("vehicles", "statistics", "issue"),
    [
        # Solar production without a record would look like a very frugal house.
        (
            [],
            {"sensor.grid": [{"start": HOUR, "mean": 250.0}]},
            "missing_statistics",
        ),
        # A car that is not measured would look like house load every night.
        (
            [{"id": "car"}],
            {
                "sensor.grid": [{"start": HOUR, "mean": 250.0}],
                "sensor.solar": [{"start": HOUR, "mean": 0.0}],
            },
            "car_without_sensor",
        ),
        ([], RuntimeError("the recorder is not ready"), None),
    ],
)
def test_an_incomplete_history_is_not_used(
    monkeypatch, vehicles, statistics, issue
) -> None:
    assert _history(monkeypatch, _hass(vehicles), statistics) == ([], issue)
