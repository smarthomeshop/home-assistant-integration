"""Household load from the statistics Home Assistant already keeps.

The battery planner needs to know what a house normally uses. Learning that
from its own samples takes weeks. Home Assistant often has those weeks on
record already, so they are read once a day and used as extra measurements.
Nothing is copied or stored and nothing leaves Home Assistant.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN, LOGGER
from .energy_guard import resolve_grid_power_entity
from .energy_intelligence import IMPOSSIBLE_LOAD_KW, number

HISTORY_DAYS = 28
# A house always uses more than this in an hour, unless something supplies it.
_ALWAYS_USED_W = 30.0
_SUNLESS_W = 10.0


def _flexible_entities(store: Any) -> tuple[list[str], list[str]]:
    """Return the power entities of cars and of other flexible devices."""
    vehicles = store.get_smart_ev().get("vehicles", [])
    loads = getattr(store, "get_smart_loads", dict)().get("loads", [])
    cars = [str(item.get("power_entity") or "") for item in vehicles]
    others = [str(item.get("power_entity") or "") for item in loads]
    return cars, [item for item in others if item]


def household_entities(hass: HomeAssistant, config: dict[str, Any]) -> list[Any]:
    """Return the chosen sensors that tell what the house uses."""
    store = hass.data.get(DOMAIN, {}).get("store")
    if store is None:
        return []
    sources = store.get_energy_sources()
    chosen = ("solar_power", "solar_invert", "battery_power", "battery_invert")
    return [
        resolve_grid_power_entity(hass, config),
        *(sources.get(key) or None for key in chosen),
        *_flexible_entities(store),
    ]


def _has_hidden_panels(rows: list[dict[str, Any]]) -> bool:
    """Whether the house supplied more than its battery did, again and again."""
    hours = sum(
        item["grid_w"] - item["battery_w"] < IMPOSSIBLE_LOAD_KW * 1000 for item in rows
    )
    return hours > max(3, len(rows) / 50)


def _only_the_meter_supplied(hours: list[tuple[float, float]]) -> bool:
    """Whether these hours of grid and solar power had no hidden source.

    A new battery has no readings from before it was there, and neither have
    new panels. The meter then simply saw the house. But a battery or panels
    that only got their sensor now left hours in which the grid seems to supply
    next to nothing while no sun was measured.
    """
    sunless = [grid_w for grid_w, solar_w in hours if solar_w < _SUNLESS_W]
    supplied = sum(grid_w < _ALWAYS_USED_W for grid_w in sunless)
    return bool(sunless) and supplied <= len(sunless) / 50


def rows_from_statistics(
    statistics: dict[str, list[dict[str, Any]]],
    *,
    grid: str,
    solar: str | None = None,
    solar_invert: bool = False,
    battery: str | None = None,
    battery_invert: bool = False,
    flexible: list[str] | None = None,
    cars: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Combine hourly averages into the shape of the learning samples.

    ``cars`` are the flexible entities that never go unnoticed: hours from
    before their first reading may hide a charging car.
    """
    by_entity: dict[str, dict[float, float]] = {}
    for entity_id, items in statistics.items():
        series: dict[float, float] = {}
        for item in items:
            start = item.get("start")
            if isinstance(start, datetime):
                start = start.timestamp()
            start, mean = number(start), number(item.get("mean"))
            if start is not None and mean is not None:
                series[start] = mean
        by_entity[entity_id] = series

    def solar_at(start: float) -> float:
        # Many inverters switch off at night and then report nothing.
        raw = by_entity.get(solar or "", {}).get(start, 0.0)
        return max(0.0, -raw if solar_invert else raw)

    def first_reading(*entity_ids: str | None) -> float:
        firsts = [min(by_entity[item]) for item in entity_ids if by_entity.get(item)]
        return max(firsts, default=0.0)

    cars_known = first_reading(*(cars or []))
    battery_known = first_reading(battery)
    hours = sorted(
        item for item in by_entity.get(grid, {}).items() if item[0] >= cars_known
    )
    sources_known = first_reading(solar, battery)
    earlier = [(grid_w, solar_at(at)) for at, grid_w in hours if at < sources_known]
    if not _only_the_meter_supplied(earlier):
        hours = [item for item in hours if item[0] >= sources_known]

    result: list[dict[str, Any]] = []
    for start, grid_w in hours:
        battery_w = 0.0
        if battery and start >= battery_known:
            raw = by_entity.get(battery, {}).get(start)
            if raw is None:
                # Without it the house load of this hour cannot be known.
                continue
            # The energy sources count discharging as positive, the learning
            # samples count charging as positive.
            battery_w = raw if battery_invert else -raw
        result.append(
            {
                "ts": datetime.fromtimestamp(start, UTC).isoformat(),
                "grid_w": grid_w,
                "solar_w": solar_at(start),
                "battery_w": battery_w,
                "ev_w": sum(
                    max(0.0, by_entity.get(entity_id, {}).get(start, 0.0))
                    for entity_id in dict.fromkeys(flexible or [])
                ),
            }
        )
    return result


async def async_household_history(
    hass: HomeAssistant, config: dict[str, Any]
) -> tuple[list[dict[str, Any]], str | None]:
    """Read the hourly energy balance of the last weeks, or nothing at all.

    The second value tells why the history cannot be used, when the user can
    do something about it.
    """
    store = hass.data.get(DOMAIN, {}).get("store")
    grid = resolve_grid_power_entity(hass, config)
    if store is None or not grid or "recorder" not in hass.config.components:
        return [], None
    sources = store.get_energy_sources()
    solar = str(sources.get("solar_power") or "") or None
    battery = str(sources.get("battery_power") or "") or None
    cars, others = _flexible_entities(store)
    if "" in cars:
        # A car without a power sensor hides in the history as house load.
        return [], "car_without_sensor"
    if battery is None:
        # The planner is for a battery, and this one hides what the house uses.
        return [], "battery_without_sensor"

    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period

    wanted = {grid, battery, *cars, *others} | ({solar} if solar else set())
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    try:
        statistics = await get_instance(hass).async_add_executor_job(
            statistics_during_period,
            hass,
            end - timedelta(days=HISTORY_DAYS),
            end,
            wanted,
            "hour",
            {"power": "W"},
            {"mean"},
        )
    except Exception:  # noqa: BLE001 - history is a bonus, never a requirement.
        LOGGER.warning("Could not read the household history", exc_info=True)
        return [], None
    required = {grid, battery, *cars} | ({solar} if solar else set())
    if any(not statistics.get(entity_id) for entity_id in required):
        return [], "missing_statistics"
    rows = rows_from_statistics(
        statistics,
        grid=grid,
        solar=solar,
        solar_invert=bool(sources.get("solar_invert")),
        battery=battery,
        battery_invert=bool(sources.get("battery_invert")),
        flexible=[*cars, *others],
        cars=cars,
    )
    if solar is None and _has_hidden_panels(rows):
        # What the sun supplied looks like a house that uses nothing.
        return [], "solar_without_sensor"
    return rows, None
