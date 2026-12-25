"""Pure battery planning logic for dynamic electricity prices.

The module deliberately has no Home Assistant imports. Keeping the optimiser
pure makes its decisions repeatable, testable and reusable by entities, the
panel and future hardware adapters.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite
from statistics import median
from typing import Any

# What the battery can be asked to do, in order of preference when two of them
# cost the same. The first two follow the house: their power is not fixed but
# moves with the live grid power, so they never buy or sell on purpose.
SELF_USE = "self_use"
STORE_SOLAR = "store_solar"
HOLD = "hold"
CHARGE = "charge"
DISCHARGE = "discharge"
BATTERY_ACTIONS = (SELF_USE, STORE_SOLAR, HOLD, CHARGE, DISCHARGE)
FOLLOWING_ACTIONS = frozenset({SELF_USE, STORE_SOLAR})

# Fallback period length when a forecast row has no successor to lean on.
_DEFAULT_PERIOD = timedelta(hours=1)

# The plan works in state-of-charge steps of this many percent and
# interpolates between them, so no energy is lost to rounding.
_SOC_STEP = 2.5
# An action has to be this much better (in euros) before it replaces one that
# is preferred, or the one the battery is already doing.
_TIE = 1e-6
_KEEP_RUNNING = 0.002
# Charging or discharging with less than this is the same as doing nothing.
_SMALLEST_KW = 0.05
# A switch or a mode select runs at full power until the next decision, five
# minutes later. So a fixed power starts when it fits twice before a limit, and
# goes on while it fits once. That way it neither passes the limit nor keeps
# switching around it.
_ROUND_HOURS = 5 / 60

_REASONS = {
    SELF_USE: "Following your house keeps your grid use as low as possible",
    STORE_SOLAR: "The battery stores solar energy and is saved for more expensive hours",
    HOLD: "Keeping the energy in the battery is the cheapest choice now",
    CHARGE: "Charging now is cheaper than buying this electricity later",
    DISCHARGE: "Using the battery now saves you expensive electricity",
}


@dataclass(frozen=True)
class _Hour:
    start: datetime
    end: datetime
    consumer: float
    consumer_low: float
    consumer_high: float
    feed_in: float
    feed_in_low: float
    kind: str
    confidence: float
    # Position in the raw forecast list. The solar and load series are built
    # from that list, while these periods are filtered and sorted, so they
    # must not be looked up by their position here.
    series_index: int = 0

    @property
    def duration(self) -> float:
        # The running period only counts for the time that is left of it.
        return max(1 / 60, min(2.0, (self.end - self.start).total_seconds() / 3600))


def _number(value: Any, default: float = 0.0) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return parsed if isfinite(parsed) else default


def capacity_to_kwh(value: Any, unit: Any) -> float | None:
    """Convert a positive energy value to kWh."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not isfinite(number) or number <= 0:
        return None

    normalized_unit = str(unit or "").strip().lower()
    if normalized_unit == "wh":
        return number / 1000
    if normalized_unit == "kwh":
        return number
    if normalized_unit == "mwh":
        return number * 1000
    return None


def normalize_hourly_kw(value: Any, unit: str | None) -> float | None:
    """Normalize an hourly power or energy forecast value to average kW."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not isfinite(number):
        return None
    normalized = (unit or "").strip().lower().replace(" ", "")
    if normalized in ("w", "wh"):
        number /= 1000
    elif normalized in ("mw", "mwh"):
        number *= 1000
    elif normalized not in ("kw", "kwh", ""):
        return None
    elif not normalized and abs(number) > 100:
        # Most unlabelled forecasts use watts. This prevents a 3500 W value
        # from becoming 3500 kW while retaining common small kW values.
        number /= 1000
    return max(0.0, number)


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _period_end(starts: list[datetime], index: int) -> datetime:
    """Where the period at this index ends.

    The price API sends one start per period and no end, so a period runs until
    the next one begins. The last row repeats the cadence of the row before it,
    falling back to an hour when there is nothing to compare with.
    """
    start = starts[index]
    if index + 1 < len(starts) and starts[index + 1] > start:
        return starts[index + 1]
    if index > 0 and start > starts[index - 1]:
        return start + (start - starts[index - 1])
    return start + _DEFAULT_PERIOD


def _hours(rows: list[dict[str, Any]], now: datetime, horizon: int) -> list[_Hour]:
    ordered: list[tuple[datetime, dict[str, Any], int]] = []
    for raw_index, row in enumerate(rows):
        start = _timestamp(row.get("start"))
        if start is not None:
            ordered.append((start, row, raw_index))
    ordered.sort(key=lambda item: item[0])
    starts = [item[0] for item in ordered]

    result: list[_Hour] = []
    for index, (start, row, raw_index) in enumerate(ordered):
        end = _timestamp(row.get("end"))
        if end is None or end <= start:
            end = _period_end(starts, index)
        if end <= now:
            continue
        consumer = _number(row.get("consumer"), float("nan"))
        if not isfinite(consumer):
            continue
        # Nothing is sold on a price that is not known.
        feed_in = _number(row.get("feed_in"), 0.0)
        effective_start = max(start, now)
        result.append(
            _Hour(
                start=effective_start,
                end=end,
                consumer=consumer,
                consumer_low=_number(row.get("consumer_low"), consumer),
                consumer_high=_number(row.get("consumer_high"), consumer),
                feed_in=feed_in,
                feed_in_low=_number(row.get("feed_in_low"), feed_in),
                kind=str(row.get("kind") or "confirmed"),
                confidence=max(0.0, min(1.0, _number(row.get("confidence"), 1.0))),
                series_index=raw_index,
            )
        )
    result.sort(key=lambda item: item.start)
    # The horizon is in hours, whatever the length of one period is.
    limit = now + timedelta(hours=horizon)
    return [item for item in result if item.start < limit]


def _series_value(series: list[float] | None, index: int, fallback: float) -> float:
    if not series or index >= len(series):
        return fallback
    return max(0.0, _number(series[index], fallback))


def empty_plan(status: str, reason: str) -> dict[str, Any]:
    """Return a stable payload for disabled and unavailable states."""
    return {
        "status": status,
        "recommendation": "disabled" if status == "disabled" else "unavailable",
        "target_power_w": 0,
        "target_soc": None,
        "expected_savings": 0.0,
        "confidence": 0.0,
        "reason": reason,
        "uses_predicted_prices": False,
        "timeline": [],
    }


def available_battery_actions(config: dict[str, Any]) -> tuple[str, ...]:
    """Return what the configured battery control can really carry out.

    Automatic control must never plan an action the hardware cannot do. The
    following actions are only used after the user turned them on: automations
    of their own may still know nothing but holding, charging and discharging.
    """
    fixed = (HOLD, CHARGE, DISCHARGE)
    sell = config.get("allow_grid_discharge") is not False
    everything = tuple(
        action for action in BATTERY_ACTIONS if sell or action != DISCHARGE
    )
    mode = config.get("execution_mode") or (
        "automatic" if config.get("automatic_control") else "advice"
    )
    if mode != "automatic":
        return everything if config.get("follow_house") else fixed

    kind = config.get("control_kind")
    if kind == "switch":
        # A grid-charge switch can only add charging. Off gives the battery
        # back to its own logic, which normally follows the house.
        return (SELF_USE, CHARGE)
    if kind == "number":
        return everything if config.get("follow_house") else fixed
    if kind == "select":
        self_use = config.get("self_use_option")
        idle = config.get("idle_option")
        actions = []
        if self_use:
            actions.append(SELF_USE)
        if idle and idle != self_use:
            actions.append(HOLD)
        # Never buy energy that the battery has no way to give back.
        if config.get("charge_option") and (self_use or config.get("discharge_option")):
            actions.append(CHARGE)
        # Without a self-use option, discharging is the only way to use the
        # stored energy at all, so it stays available.
        if config.get("discharge_option") and (sell or not self_use):
            actions.append(DISCHARGE)
        if not {SELF_USE, HOLD} & set(actions):
            # The plan must always be able to do nothing, or it would charge
            # at every price just because that is the only mode it knows.
            actions.insert(0, HOLD)
        return tuple(actions)
    return everything


def spares_the_car(config: dict[str, Any]) -> bool:
    """Whether a following battery can be kept from charging the car."""
    kind = config.get("control_kind")
    if kind == "number":
        return bool(config.get("follow_house"))
    idle = config.get("idle_option")
    return kind == "select" and bool(idle) and idle != config.get("self_use_option")


def runs_at_full_power(config: dict[str, Any]) -> bool:
    """Whether a fixed charge or discharge always takes the full power.

    A switch or a mode select runs at the power of the battery itself, and a
    number in percent or ampere only knows its limits and zero.
    """
    return bool(config.get("full_power_only")) or (
        config.get("execution_mode") == "automatic"
        and config.get("control_kind") in ("switch", "select")
    )


def full_power_w(config: dict[str, Any], action: Any) -> float:
    """The power set for a fixed action: positive charges, negative supplies."""
    charge_w = max(0.0, _number(config.get("charge_power"), 3000.0))
    if action == CHARGE:
        return max(charge_w, _number(config.get("seen_charge_power"), 0.0))
    if action == DISCHARGE:
        return -max(0.0, _number(config.get("max_discharge_power"), charge_w))
    return 0.0


def committed_power_w(item: dict[str, Any]) -> float:
    """Power a planned period really claims from the grid connection.

    A following battery gives way as soon as something else needs the power,
    so other planners must not treat its expected power as reserved.
    """
    if item.get("action") in FOLLOWING_ACTIONS:
        return 0.0
    return _number(item.get("running_power_w", item.get("power_w")))


@dataclass(frozen=True)
class _Battery:
    """The physical limits a plan has to respect."""

    capacity: float
    reserve: float
    charge_limit: float
    charge_kw: float
    discharge_kw: float
    charge_eff: float
    discharge_eff: float
    cycle_cost: float
    import_limit: float
    export_limit: float
    # Whether a fixed charge or discharge can run at reduced power.
    adjustable: bool
    # Whether a discharge may never exceed what the house uses.
    house_only: bool

    def power(self, action: str, level: float, net_kw: float) -> float | None:
        """Requested power for one action, or None when it does not fit."""
        if action == SELF_USE:
            return max(-self.discharge_kw, min(self.charge_kw, -net_kw))
        if action == STORE_SOLAR:
            return max(0.0, min(self.charge_kw, -net_kw))
        if action == CHARGE:
            wanted = self.charge_kw * level
            room = (
                max(0.0, self.import_limit - net_kw)
                if self.import_limit > 0
                else wanted
            )
        elif action == DISCHARGE:
            wanted = self.discharge_kw * level
            room = (
                max(0.0, self.export_limit + net_kw)
                if self.export_limit > 0
                else wanted
            )
            if self.house_only:
                room = min(room, max(0.0, net_kw))
        else:
            return 0.0
        if room < wanted - 1e-6:
            if not self.adjustable or room <= 0.01:
                return None
            wanted = room
        return wanted if action == CHARGE else -wanted

    def run(
        self, soc: float, action: str, power_kw: float, hours: float
    ) -> tuple[float, float]:
        """Return the average power and the state of charge after one period."""
        if power_kw > 0:
            ceiling = self.charge_limit if action == CHARGE else 100.0
            room = max(0.0, ceiling - soc) / 100 * self.capacity
            power_kw = min(power_kw, room / (self.charge_eff * hours))
            delta = power_kw * hours * self.charge_eff
        else:
            # Below the reserve nothing may leave the battery any more.
            stored = max(0.0, soc - self.reserve) / 100 * self.capacity
            power_kw = -min(-power_kw, stored * self.discharge_eff / hours)
            delta = power_kw * hours / self.discharge_eff
        return power_kw, min(100.0, max(0.0, soc + delta / self.capacity * 100))

    def fits(self, soc: float, action: str, running: bool) -> bool:
        """Whether a power that cannot be reduced stays within the limits."""
        if self.adjustable or action not in (CHARGE, DISCHARGE):
            return True
        if action == CHARGE:
            room = self.charge_limit - soc
            per_hour = self.charge_kw * self.charge_eff
        else:
            room = soc - self.reserve
            per_hour = self.discharge_kw / self.discharge_eff
        rounds = 1 if running else 2
        return room / 100 * self.capacity >= rounds * _ROUND_HOURS * per_hour - 1e-9

    def wear(self, power_kw: float, hours: float) -> float:
        return abs(power_kw) * hours * self.cycle_cost / 2


def _extra_cost(
    period: _Hour, net_kw: float, power_kw: float, *, cautious: bool
) -> float:
    """What the grid bill changes when the battery runs in this period.

    Predicted prices are uncertain. A cautious estimate buys at the high side
    and values avoided or sold energy at the low side, so a plan never leans
    on a price difference that may not come.
    """
    grid = net_kw + power_kw
    bought = max(0.0, grid) - max(0.0, net_kw)
    sold = max(0.0, -grid) - max(0.0, -net_kw)
    buy = period.consumer
    sell = period.feed_in
    if cautious and period.kind == "predicted":
        buy = period.consumer_high if bought > 0 else period.consumer_low
        sell = period.feed_in_low if sold > 0 else period.feed_in
    return (bought * buy - sold * sell) * period.duration


def _soc_grid(current: float, reserve: float) -> list[float]:
    # Never a single point, also when the reserve is the whole battery.
    points = {0.0, round(current, 6), round(reserve, 6), 100.0}
    value = min(current, reserve)
    while value < 100:
        points.add(round(value, 6))
        value += _SOC_STEP
    return sorted(points)


def _at(grid: list[float], values: list[float], soc: float) -> float:
    """Interpolate the future cost at one state of charge."""
    index = min(len(grid) - 2, max(0, bisect_right(grid, soc) - 1))
    low, high = grid[index], grid[index + 1]
    part = min(1.0, max(0.0, (soc - low) / (high - low)))
    return values[index] * (1 - part) + values[index + 1] * part


def build_battery_plan(
    forecast: list[dict[str, Any]],
    config: dict[str, Any],
    current_soc: float | None,
    *,
    solar_forecast: list[float | None] | None = None,
    load_forecast: list[float] | None = None,
    now: datetime | None = None,
    actions: Iterable[str] | None = None,
    running_action: str | None = None,
    solar_unknown: bool = False,
    daylight: list[bool] | None = None,
) -> dict[str, Any]:
    """Pick the cheapest battery action for every period of the horizon.

    Positive power charges the battery and negative power discharges it. For
    every period the plan compares following the house, only storing solar,
    holding, charging from the grid and selling to it. ``actions`` limits that
    choice to what the hardware can do. ``running_action`` is what the battery
    does now; it only changes for a real gain, which keeps the hardware calm.
    ``solar_unknown`` tells that this house has panels without a forecast. A
    forecast may also miss some periods: those are None. ``daylight`` tells in
    which periods the sun can give anything at all.
    """
    if not config.get("enabled"):
        return empty_plan("disabled", "The plan for your battery is turned off")

    capacity = _number(config.get("capacity_kwh"))
    if capacity <= 0:
        return empty_plan(
            "not_ready", "Fill in how much fits in your battery, under Settings"
        )
    if current_soc is None:
        return empty_plan(
            "not_ready", "The level of your battery is not known now, so there is no plan"
        )

    current_soc = max(0.0, min(100.0, _number(current_soc)))
    reserve = max(0.0, min(100.0, _number(config.get("reserve_soc"), 15.0)))
    target = max(reserve, min(100.0, _number(config.get("target_soc"), 90.0)))
    horizon = max(6, min(48, int(_number(config.get("planning_hours"), 36))))
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    periods = _hours(forecast, moment, horizon)
    if len(periods) < 2 or periods[0].start > moment + timedelta(minutes=1):
        # Without a price for this moment there is nothing to decide now.
        return empty_plan("not_ready", "There is no electricity price for this moment yet")

    charge_kw = full_power_w(config, CHARGE) / 1000
    discharge_kw = -full_power_w(config, DISCHARGE) / 1000
    if charge_kw <= 0 and discharge_kw <= 0:
        return empty_plan(
            "not_ready",
            "Fill in how fast your battery charges and supplies, under Settings",
        )

    allowed = (
        available_battery_actions(config)
        if actions is None
        else tuple(action for action in BATTERY_ACTIONS if action in set(actions))
    )
    if not allowed:
        return empty_plan(
            "not_ready", "With this way of control your battery cannot do what the plan needs"
        )
    adjustable = not runs_at_full_power(config)
    battery = _Battery(
        capacity=capacity,
        reserve=reserve,
        charge_limit=target,
        charge_kw=charge_kw,
        discharge_kw=discharge_kw,
        charge_eff=max(0.5, min(1.0, _number(config.get("charge_efficiency"), 0.95))),
        discharge_eff=max(
            0.5, min(1.0, _number(config.get("discharge_efficiency"), 0.95))
        ),
        cycle_cost=max(0.0, _number(config.get("cycle_cost"), 0.03)),
        import_limit=_number(config.get("grid_import_limit"), 0.0) / 1000,
        export_limit=_number(config.get("grid_export_limit"), 0.0) / 1000,
        adjustable=adjustable,
        # For a mode select, discharging may be the only way to use the energy.
        house_only=config.get("allow_grid_discharge") is False
        and (adjustable or config.get("control_kind") == "number"),
    )
    base_load = max(0.0, _number(config.get("assumed_load_power"), 0.0) / 1000)
    minimum_confidence = max(
        0.0, min(1.0, _number(config.get("minimum_confidence"), 0.55))
    )
    options: list[tuple[str, float]] = []
    for action in allowed:
        options.append((action, 1.0))
        if adjustable and action in (CHARGE, DISCHARGE):
            options.append((action, 0.5))
    suns = [
        _series_value(solar_forecast, period.series_index, 0.0) for period in periods
    ]
    nets = [
        _series_value(load_forecast, period.series_index, base_load) - sun
        for period, sun in zip(periods, suns, strict=True)
    ]

    # In these periods there may be solar energy that nobody announced.
    maybe_sun = [
        (
            solar_unknown
            or (
                solar_forecast is not None
                and period.series_index < len(solar_forecast)
                and solar_forecast[period.series_index] is None
            )
        )
        and (
            daylight is None
            or period.series_index >= len(daylight)
            or daylight[period.series_index]
        )
        for period in periods
    ]

    # What a stored kWh is worth after the horizon: it avoids a normal price.
    stored_value = max(
        0.0,
        median(item.consumer for item in periods) * battery.discharge_eff
        - battery.cycle_cost / 2,
    )
    if battery.house_only and not battery.adjustable:
        # It seldom has a chance to supply, so only what this plan can use
        # again is worth storing.
        stored_value = 0.0
    grid = _soc_grid(current_soc, reserve)

    def choices(
        index: int, soc: float, future: list[float]
    ) -> list[tuple[float, str, float, float]]:
        """Cost, action, average power and end level of every option."""
        period = periods[index]
        net = nets[index]
        result = []
        for action, level in options:
            wanted = battery.power(action, level, net)
            running = index == 0 and action == running_action
            if wanted is None or not battery.fits(soc, action, running):
                continue
            if (
                action == STORE_SOLAR
                and suns[index] <= 0
                and HOLD in allowed
                and not maybe_sun[index]
            ):
                # There is nothing to store at night. Holding says that better.
                continue
            power, after = battery.run(soc, action, wanted, period.duration)
            if action in (CHARGE, DISCHARGE) and abs(power) < _SMALLEST_KW:
                # At its limit the battery stands still. That is not charging
                # or selling, and it must not look like it either.
                continue
            cost = (
                _extra_cost(period, net, power, cautious=True)
                + battery.wear(power, period.duration)
                + _at(grid, future, after)
            )
            result.append((cost, action, power, after))
        return result

    # Work back from the end of the horizon: what does the rest of the plan
    # cost from every possible state of charge?
    futures: list[list[float]] = [[]] * (len(periods) + 1)
    futures[-1] = [-soc / 100 * capacity * stored_value for soc in grid]
    for index in range(len(periods) - 1, 0, -1):
        future = futures[index + 1]
        # A period without a possible action leaves the battery as it is.
        futures[index] = [
            min(
                (item[0] for item in choices(index, soc, future)),
                default=_at(grid, future, soc),
            )
            for soc in grid
        ]

    def pick(
        index: int, soc: float, keep: str | None = None
    ) -> tuple[str, float, float]:
        found = choices(index, soc, futures[index + 1])
        if not found:
            return HOLD, 0.0, soc
        best = found[0]
        for item in found[1:]:
            if item[0] < best[0] - _TIE:
                best = item
        # Following needs no gain to come back. Otherwise a battery that once
        # stood still would never follow the house again at a fixed price.
        wakes = best[1] == SELF_USE and keep in (STORE_SOLAR, HOLD)
        wakes = wakes or (best[1] == STORE_SOLAR and keep == HOLD)
        if keep is not None and best[1] != keep and not wakes:
            same = [item for item in found if item[1] == keep]
            if same:
                current = min(same, key=lambda item: item[0])
                if current[0] - best[0] < _KEEP_RUNNING:
                    best = current
        return best[1], best[2], best[3]

    # Walk forward from the real state of charge, so the plan never drifts
    # away from what the battery physically does.
    confidence = min(
        item.confidence for item in periods if item.start < moment + timedelta(hours=12)
    )
    reason = ""
    soc = current_soc
    savings = 0.0
    timeline: list[dict[str, Any]] = []
    for index, period in enumerate(periods):
        action, power, after = pick(
            index, soc, running_action if index == 0 else None
        )
        if index == 0:
            reason = _REASONS[action]
            if action == DISCHARGE and SELF_USE in allowed:
                reason = "Selling pays more now than keeping the energy for later"
            if confidence < minimum_confidence and action not in (SELF_USE, HOLD):
                # Without prices to trust, stop trading. Following the house
                # needs no price at all; holding is the only other safe choice.
                action = SELF_USE if SELF_USE in allowed else HOLD
                power, after = battery.run(
                    soc,
                    action,
                    battery.power(action, 1.0, nets[0]) or 0.0,
                    period.duration,
                )
                reason = "The prices ahead are too uncertain to buy or sell on"
        savings -= _extra_cost(
            period, nets[index], power, cautious=False
        ) + battery.wear(power, period.duration)
        item = {
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
            "action": action,
            "power_w": int(round(power * 1000)),
            "target_soc": round(after, 1),
            "consumer_price": round(period.consumer, 6),
            "feed_in_price": round(period.feed_in, 6),
            "kind": period.kind,
            "confidence": round(period.confidence, 3),
        }
        if not adjustable and action in (CHARGE, DISCHARGE):
            # It stops within the hour, but takes everything until then.
            item["running_power_w"] = round(full_power_w(config, action))
        timeline.append(item)
        soc = after
    # Energy that is still in the battery at the end keeps its value.
    savings += (soc - current_soc) / 100 * capacity * stored_value

    first = timeline[0]
    return {
        "status": "ready",
        "recommendation": first["action"],
        "target_power_w": first.get("running_power_w", first["power_w"]),
        "target_soc": first["target_soc"],
        "expected_savings": round(max(0.0, savings), 3),
        "confidence": round(confidence, 3),
        "reason": reason,
        "uses_predicted_prices": any(item.kind == "predicted" for item in periods),
        "forecast_hours": round(sum(item.duration for item in periods)),
        "available_actions": list(allowed),
        "timeline": timeline,
    }
