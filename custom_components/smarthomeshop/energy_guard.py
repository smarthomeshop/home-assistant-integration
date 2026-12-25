"""Live grid measurements and fail-safe battery target guarding."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .battery_planner import CHARGE, full_power_w, runs_at_full_power
from .const import DOMAIN
from .energy_intelligence import guard_battery_power, number, timestamp

_INVALID_STATES = {"", "none", "unknown", "unavailable"}
# The planner repeats a command every five minutes, so an older one is over.
_COMMAND_MAX_AGE = timedelta(minutes=10)
# A battery sensor needs a moment to show a new power.
_SENSOR_DELAY = timedelta(seconds=10)
# What is known of a battery and its power sensor that contradict each other.
SENSOR_UNSURE = "unsure"
SENSOR_OPPOSITE = "sensor"
BATTERY_OPPOSITE = "battery"
# Less than this is not told apart from the rest of the house.
_CLEAR_CHANGE_W = 300.0
# How old the reading of the meter may be that judges a battery.
_METER_MAX_AGE = timedelta(seconds=60)
# How long a battery that charged harder than was set is remembered.
_SEEN_POWER_MAX_AGE = timedelta(hours=24)
_DISPATCH_LOCK = "energy_dispatch_lock"
# A command needs this long before the meter shows all of its power.
DISPATCH_RESERVATION_SECONDS = 120
# A meter reads its phases a moment before it reports them.
_METER_DELAY_SECONDS = 10


def energy_dispatch_lock(hass: HomeAssistant) -> asyncio.Lock:
    """Return the shared lock for battery, EV and Smart Load start budgets."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    lock = domain_data.get(_DISPATCH_LOCK)
    if not isinstance(lock, asyncio.Lock):
        lock = asyncio.Lock()
        domain_data[_DISPATCH_LOCK] = lock
    return lock


def _power_w(state: State | None) -> float | None:
    """Read a finite power state and normalize it to watts."""
    if state is None or str(state.state).lower() in _INVALID_STATES:
        return None
    value = number(state.state)
    if value is None:
        return None
    unit = str(state.attributes.get("unit_of_measurement") or "W").strip().lower()
    if unit == "kw":
        value *= 1000
    elif unit == "mw":
        value *= 1_000_000
    elif unit not in ("w", ""):
        return None
    return value


# How the own helper for the net grid power is recognised.
_NET_POWER = ("_net_power", "_net_grid_power")


def _is_p1_helper(
    entry: er.RegistryEntry, unique_suffix: str, entity_fragment: str
) -> bool:
    """Whether a registry entry is the given helper of an own P1 kit."""
    return (
        entry.domain == "sensor"
        and entry.platform == DOMAIN
        and (
            str(entry.unique_id or "").endswith(unique_suffix)
            or entity_fragment in entry.entity_id
        )
    )


def _resolve_p1_helper(
    hass: HomeAssistant, unique_suffix: str, entity_fragment: str
) -> str | None:
    """Resolve one SmartHomeShop P1 helper through registry/device ownership."""
    store = hass.data.get(DOMAIN, {}).get("store")
    sources = store.get_energy_sources() if store else {}
    selected_device = sources.get("p1_device")
    registry = er.async_get(hass)

    def usable(entry: er.RegistryEntry) -> bool:
        return entry.disabled_by is None and _is_p1_helper(
            entry, unique_suffix, entity_fragment
        )

    if selected_device:
        matches = [
            entry.entity_id
            for entry in er.async_entries_for_device(registry, selected_device)
            if usable(entry)
        ]
        if len(matches) == 1:
            return matches[0]
        return None

    matches = [entry for entry in registry.entities.values() if usable(entry)]
    if len(matches) < 2:
        return matches[0].entity_id if matches else None
    # Nobody chose between two P1 kits. The page then shows the first one as
    # chosen, so that is the one to use here as well.
    order = {device: index for index, device in enumerate(dr.async_get(hass).devices)}
    return min(
        matches, key=lambda entry: order.get(entry.device_id, len(order))
    ).entity_id


def resolve_grid_power_entity(
    hass: HomeAssistant, config: dict[str, Any] | None = None
) -> str | None:
    """Resolve the selected P1 net-power entity without generated IDs."""
    config = config or {}
    explicit = str(config.get("grid_power_sensor") or "").strip()
    return explicit or _resolve_p1_helper(hass, *_NET_POWER)


def resolve_fuse_headroom_entity(hass: HomeAssistant) -> str | None:
    """Resolve P1 headroom on the most heavily loaded phase."""
    return _resolve_p1_helper(hass, "_available_grid_power", "_available_grid_power")


def main_fuse(hass: HomeAssistant) -> dict[str, Any]:
    """Return the size of the main fuse the P1 kit calculates with."""
    entity_id = resolve_fuse_headroom_entity(hass)
    state = hass.states.get(entity_id) if entity_id else None
    amps = number(state.attributes.get("main_fuse_a")) if state else None
    if not amps:
        return {}
    phases = int(number(state.attributes.get("phase_count"), 0) or 0)
    return {"amps": amps, "phases": phases or None}


def _measurement(
    hass: HomeAssistant, entity_id: str | None, max_age: float
) -> dict[str, Any]:
    state = hass.states.get(entity_id) if entity_id else None
    value = _power_w(state)
    age: float | None = None
    if state is not None:
        # Home Assistant only advances ``last_updated`` when the value or its
        # attributes change.  P1 helpers can legitimately report the same
        # rounded value for minutes, while ``last_reported`` still proves that
        # the source is alive.  Using the newest timestamp prevents stable
        # night-time loads from being mistaken for stale telemetry.
        reported_at = max(
            state.last_updated,
            getattr(state, "last_reported", state.last_updated),
        )
        age = max(
            0.0,
            (datetime.now(UTC) - reported_at).total_seconds(),
        )
    # SmartHomeShop P1 helpers publish the freshness of their underlying
    # ESPHome sources.  The helper itself updates every coordinator cycle, so
    # its own timestamp must never hide a stale or unavailable raw meter.
    source_fresh = state.attributes.get("source_fresh") if state else None
    source_age = number(state.attributes.get("source_age_seconds")) if state else None
    if source_age is not None:
        # ``source_age`` was measured when the helper last updated.  Time has
        # continued to pass since then, so the current raw-source age is the
        # helper age plus that recorded age (not merely the larger of both).
        age = (age or 0.0) + source_age
    fresh = value is not None and age is not None and age <= max_age
    if source_fresh is False:
        fresh = False
    return {
        "entity_id": entity_id,
        "power_w": value,
        "age_seconds": round(age, 1) if age is not None else None,
        "fresh": fresh,
        "max_age_seconds": round(max_age),
        "phase_count": int(number(state.attributes.get("phase_count"), 0) or 0)
        if state
        else 0,
    }


def grid_measurement(
    hass: HomeAssistant, config: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Return the signed grid measurement and freshness metadata."""
    config = config or {}
    max_age = max(
        15.0,
        float(number(config.get("grid_data_max_age"), 90.0) or 90.0),
    )
    return _measurement(hass, resolve_grid_power_entity(hass, config), max_age)


def live_grid_reading(
    hass: HomeAssistant, config: dict[str, Any] | None = None
) -> tuple[float, datetime] | None:
    """Return the newest signed grid power in W with its report time.

    The own net-power helper is refreshed every 30 seconds, so a P1 kit is
    read at its source, also when the user picked that helper. A sensor of
    another brand is read as it is.
    """
    config = config or {}
    entity_id = resolve_grid_power_entity(hass, config)
    if not entity_id:
        return None
    entry = er.async_get(hass).async_get(entity_id)
    if entry is not None and _is_p1_helper(entry, *_NET_POWER):
        owner = (
            hass.config_entries.async_get_entry(entry.config_entry_id)
            if entry.config_entry_id
            else None
        )
        tracker = getattr(
            getattr(owner, "runtime_data", None), "energy_tracker", None
        )
        if tracker is not None:
            return tracker.live_net_power()
    state = hass.states.get(entity_id)
    value = _power_w(state)
    if state is None or value is None or state.attributes.get("source_fresh") is False:
        return None
    return value, max(
        state.last_updated, getattr(state, "last_reported", state.last_updated)
    )


def fresh_power_w(
    hass: HomeAssistant, entity_id: Any, max_age: float
) -> float | None:
    """Read a recent, non-negative power entity in watts."""
    state = hass.states.get(str(entity_id or ""))
    value = _power_w(state)
    if state is None or value is None:
        return None
    reported = max(
        state.last_updated, getattr(state, "last_reported", state.last_updated)
    )
    if (datetime.now(UTC) - reported).total_seconds() > max_age:
        return None
    return max(0.0, value)


def vehicle_phases(vehicle: dict[str, Any]) -> float:
    """Return over how many phases a car spreads its power."""
    return max(1.0, min(3.0, number(vehicle.get("phases"), 3.0) or 3.0))


def vehicle_power_w(
    hass: HomeAssistant, vehicle: dict[str, Any], owners: dict[str, Any]
) -> float:
    """Return what a car charges with now, measured or as it was told to."""
    # Many chargers only report a change, so a steady value stays valid.
    power = fresh_power_w(hass, vehicle.get("power_entity"), 1800)
    if power is not None:
        return power
    # No usable sensor: rely on what Smart EV told the charger to do.
    owner = owners.get(str(vehicle.get("id") or "")) or owners.get(
        str(vehicle.get("control_entity") or "")
    )
    if not isinstance(owner, dict):
        return 0.0
    power = max(0.0, number(owner.get("expected_power_w"), 0.0) or 0.0)
    return power * 1000 if 0 < power < 100 else power


def waiting_power_w(
    hass: HomeAssistant, *, staying: bool = False
) -> tuple[float, float]:
    """Return what Smart Loads and Smart EV may still start to use.

    First all of it, then the part that can end up on one phase. An appliance
    can be on any phase, and a car spreads its power over its own phases. With
    ``staying`` it leaves out what makes way for the battery.
    """
    store = hass.data.get(DOMAIN, {}).get("store")
    if store is None:
        return 0.0, 0.0
    now = datetime.now(UTC)
    total = 0.0
    phase = 0.0
    loads = store.get_smart_loads()
    loads_by_id = {str(item.get("id") or ""): item for item in loads.get("loads", [])}
    for load_id, owner in (loads.get("control_owners") or {}).items():
        if not isinstance(owner, dict) or (staying and owner.get("interruptible")):
            continue
        load = loads_by_id.get(str(load_id)) or dict(owner.get("load_snapshot") or {})
        expected = max(
            0.0,
            number(owner.get("expected_power_w"), load.get("power_w")) or 0.0,
        )
        reserve_until_raw = owner.get("reservation_until")
        try:
            reserve_until = datetime.fromisoformat(str(reserve_until_raw))
        except (TypeError, ValueError):
            reserve_until = None
        if reserve_until is not None and now > reserve_until.astimezone(UTC):
            running = fresh_power_w(hass, load.get("power_entity"), 90) or 0.0
            expected = max(0.0, expected - running)
        total += expected
        phase += expected
    if staying:
        return total, phase
    ev = store.get_smart_ev()
    vehicles: dict[str, dict[str, Any]] = {}
    for item in ev.get("vehicles", []):
        for key in (item.get("id"), item.get("control_entity")):
            if key:
                vehicles[str(key)] = item
    for owner_id, owner in (ev.get("control_owners") or {}).items():
        if not isinstance(owner, dict):
            continue
        vehicle = vehicles.get(str(owner_id)) or dict(owner.get("config") or {})
        expected = max(
            0.0,
            number(owner.get("expected_power_w"), vehicle.get("charge_power_kw"))
            or 0.0,
        )
        if 0 < expected < 100:
            expected *= 1000
        try:
            commanded_at = datetime.fromisoformat(str(owner.get("commanded_at")))
        except (TypeError, ValueError):
            commanded_at = None
        recent = (
            commanded_at is None
            or (now - commanded_at.astimezone(UTC)).total_seconds()
            <= DISPATCH_RESERVATION_SECONDS
        )
        # Many chargers only report a change, so a steady value stays valid.
        running = fresh_power_w(hass, vehicle.get("power_entity"), 1800) or 0.0
        if recent:
            if not _on_the_meter(hass, store.get_battery(), vehicle):
                # Only what the car already took when it got this command is on
                # the meter for certain.
                before = number(owner.get("power_before_w"), 0.0) or 0.0
                running = min(running, before)
            expected = min(
                expected, number(owner.get("set_power_w"), expected) or expected
            )
        else:
            # It cannot take more than the current that is set, and that was
            # rounded down to what the charger accepts.
            expected = min(expected, _charger_setting_w(hass, vehicle, expected))
        expected = max(0.0, expected - running)
        total += expected
        phase += expected / vehicle_phases(vehicle)
    return total, phase


def _on_the_meter(
    hass: HomeAssistant, config: dict[str, Any], vehicle: dict[str, Any]
) -> bool:
    """Whether the meter was read after the sensor of this car last changed."""
    state = hass.states.get(str(vehicle.get("power_entity") or ""))
    age = grid_measurement(hass, config)["age_seconds"]
    if state is None or age is None:
        return False
    changed = (datetime.now(UTC) - state.last_updated).total_seconds()
    return changed >= age + _METER_DELAY_SECONDS


def _charger_setting_w(
    hass: HomeAssistant, vehicle: dict[str, Any], default: float
) -> float:
    """Return what a charger with an adjustable current is set to."""
    state = hass.states.get(str(vehicle.get("control_entity") or ""))
    current = number(state.state) if state else None
    if vehicle.get("control_kind") != "number" or current is None:
        return default
    voltage = max(100.0, number(vehicle.get("voltage"), 230.0) or 230.0)
    return max(0.0, current) * vehicle_phases(vehicle) * voltage


def protected_car_power_w(hass: HomeAssistant) -> float:
    """Return the charging power of cars that may not use the home battery."""
    store = hass.data.get(DOMAIN, {}).get("store")
    ev = store.get_smart_ev() if store else {}
    owners = ev.get("control_owners") or {}
    total = 0.0
    seen: set[str] = set()
    for vehicle in ev.get("vehicles", []):
        if vehicle.get("allow_home_battery_support"):
            continue
        source = str(
            vehicle.get("power_entity") or vehicle.get("control_entity") or ""
        )
        if not source or source in seen:
            continue
        seen.add(source)
        total += vehicle_power_w(hass, vehicle, owners)
    return total


def fuse_headroom_measurement(
    hass: HomeAssistant, config: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Return main-fuse headroom derived from the selected P1 phase loads."""
    config = config or {}
    max_age = max(
        15.0,
        float(number(config.get("grid_data_max_age"), 90.0) or 90.0),
    )
    result = _measurement(hass, resolve_fuse_headroom_entity(hass), max_age)
    state = hass.states.get(result["entity_id"]) if result["entity_id"] else None
    signed = number(state.attributes.get("signed_headroom_w")) if state else None
    if signed is not None and result["power_w"] is not None:
        # The sensor state never drops below 0 W for user automations. Use the
        # signed value so an existing overload still reduces running loads.
        result["power_w"] = signed
    # How much more may flow back to the grid. A meter that does not tell the
    # direction on each phase does not have this.
    result["export_w"] = (
        number(state.attributes.get("export_headroom_w")) if state else None
    )
    phases = number(state.attributes.get("observed_phase_count")) if state else None
    result["no_phases"] = phases == 0
    return result


def meter_hides_fuse(
    hass: HomeAssistant, config: dict[str, Any] | None = None
) -> bool:
    """Whether a P1 meter that works never tells how busy the main fuse is.

    An old meter has no phase currents. A good one may still wait for a phase
    right after a start, but by then it has shown another one.
    """
    return (
        fuse_headroom_measurement(hass, config)["no_phases"]
        and not hass.data.get(DOMAIN, {}).get("fuse_seen")
        and bool(grid_measurement(hass, config)["fresh"])
    )


def source_power_w(hass: HomeAssistant, key: str) -> float | None:
    """Read a mapped solar or battery source with its configured direction."""
    store = hass.data.get(DOMAIN, {}).get("store")
    sources = store.get_energy_sources() if store else {}
    entity_id = sources.get(key)
    value = _power_w(hass.states.get(entity_id)) if entity_id else None
    if value is not None and sources.get(f"{key.removesuffix('_power')}_invert"):
        value = -value
    return value


def current_battery_power_w(hass: HomeAssistant) -> float | None:
    """Return battery power using planner convention: +charge, -discharge."""
    source_value = source_power_w(hass, "battery_power")
    return -source_value if source_value is not None else None


def _sensor_tolerance(asked_w: float) -> float:
    return max(150.0, abs(asked_w) * 0.25)


def battery_sensor_is_opposite(
    asked_w: float, measured_w: float | None, other_w: float = 0.0
) -> bool | None:
    """Whether the battery sensor says the opposite of a clear command.

    None when it tells neither: the battery is off, on its way or limits itself.
    ``other_w`` is what the battery can do in the other direction. Many supply a
    lot less than they charge with.
    """
    tolerance = _sensor_tolerance(asked_w)
    if measured_w is None or abs(asked_w) < 2 * tolerance:
        return None
    if abs(measured_w + asked_w) <= tolerance:
        return True
    if other_w and measured_w * asked_w < 0:
        if abs(abs(measured_w) - other_w) <= _sensor_tolerance(other_w):
            return True
    return False if abs(measured_w - asked_w) <= tolerance else None


def _battery_sensor(hass: HomeAssistant) -> list[Any]:
    store = hass.data.get(DOMAIN, {}).get("store")
    sources = store.get_energy_sources() if store else {}
    return [sources.get("battery_power"), bool(sources.get("battery_invert"))]


def note_battery_sensor(
    hass: HomeAssistant, finding: str | None, meter_says: str | None = None
) -> None:
    """Remember what is known of a sensor that contradicts its battery."""
    hass.data.setdefault(DOMAIN, {})["battery_sensor_finding"] = (
        {
            "sensor": _battery_sensor(hass),
            "finding": finding,
            "meter_says": meter_says,
        }
        if finding
        else None
    )


def _battery_sensor_note(hass: HomeAssistant) -> dict[str, Any]:
    known = hass.data.get(DOMAIN, {}).get("battery_sensor_finding") or {}
    # Another sensor, or one that was turned around, starts with a clean sheet.
    return known if known.get("sensor") == _battery_sensor(hass) else {}


def battery_sensor_finding(hass: HomeAssistant) -> str | None:
    """Tell which of the two is wrong when battery and sensor disagree."""
    return _battery_sensor_note(hass).get("finding")


def meter_and_battery_w(
    hass: HomeAssistant, config: dict[str, Any], since: datetime | None = None
) -> tuple[float | None, float | None]:
    """Return what the P1 meter and the battery sensor say at this moment.

    The meter is read at its source, because the own net-power helper is up to
    30 seconds behind. What it said before ``since`` does not count.
    """
    grid_w = None
    reading = live_grid_reading(hass, config)
    if reading is not None:
        value, reported = reading
        recent = datetime.now(UTC) - reported <= _METER_MAX_AGE
        if recent and (since is None or reported >= since):
            grid_w = value
    return grid_w, current_battery_power_w(hass)


def battery_sensor_shows(
    asked_w: float | None, measured_w: float | None, other_w: float = 0.0
) -> bool:
    """Whether the battery sensor already tells about this command.

    Plus and minus do not matter here. ``None`` is asked of a battery that
    chooses its own power.
    """
    if measured_w is None or asked_w is None:
        return measured_w is not None
    if battery_sensor_is_opposite(asked_w, measured_w, other_w):
        return True
    return abs(abs(measured_w) - abs(asked_w)) <= _sensor_tolerance(asked_w)


def meter_has_to_decide(
    hass: HomeAssistant,
    asked_w: float | None,
    measured_w: float | None,
    other_w: float = 0.0,
) -> bool:
    """Whether battery and sensor disagree now, and nobody knows who is right."""
    known = battery_sensor_finding(hass)
    opposite = battery_sensor_is_opposite(asked_w or 0.0, measured_w, other_w)
    return (
        known in (None, SENSOR_UNSURE)
        and battery_sensor_shows(asked_w, measured_w, other_w)
        and (opposite if opposite is not None else bool(known))
    )


def meter_blames(
    before: tuple[float | None, float | None],
    after: tuple[float | None, float | None],
) -> str | None:
    """Tell which of the two is wrong when both readings show the same step."""
    if None in (*before, *after):
        return None
    moved = after[1] - before[1]
    if abs(moved) < _CLEAR_CHANGE_W:
        return None
    share = (after[0] - before[0]) / moved
    if not 0.5 <= abs(share) <= 1.5:
        return None
    return SENSOR_OPPOSITE if share < 0 else BATTERY_OPPOSITE


def compare_battery_sensor(
    hass: HomeAssistant,
    asked_w: float | None,
    before: tuple[float | None, float | None],
    after: tuple[float | None, float | None],
    *,
    other_w: float = 0.0,
    repeated: bool = False,
) -> str | None:
    """Judge a battery and its sensor on what a command changed.

    Whatever goes into the battery comes from the grid. So when the two
    disagree, the P1 meter tells which one is right. It has to say the same
    twice, because the rest of the house may change at the same moment: once
    while they disagree, and once when the battery rests or follows the house.
    A sensor that is only late does not say the same both times, or at most when
    the house plays along twice. Then it gets its good name back at a ``repeated``
    command, when it shows what was asked.
    """
    note = _battery_sensor_note(hass)
    known = note.get("finding")
    opposite = battery_sensor_is_opposite(asked_w or 0.0, after[1], other_w)
    moved = (
        None not in (before[1], after[1])
        and abs(after[1] - before[1]) >= _CLEAR_CHANGE_W
    )
    if opposite is False and (moved or repeated or known == SENSOR_UNSURE):
        # It does what was asked, so a doubt came from a sensor that was late.
        note_battery_sensor(hass, None)
        return None
    if not moved or known not in (None, SENSOR_UNSURE) or not (opposite or known):
        # Nothing new. A slow sensor may still show what was before.
        return known
    says = note.get("meter_says")
    blamed = meter_blames(before, after)
    if blamed and battery_sensor_shows(asked_w, after[1], other_w):
        if blamed == says and not opposite:
            note_battery_sensor(hass, blamed)
            return blamed
        says = blamed if opposite else None
    note_battery_sensor(hass, SENSOR_UNSURE, says)
    return SENSOR_UNSURE


def fixed_command(
    hass: HomeAssistant, *, max_age: timedelta | None = _COMMAND_MAX_AGE
) -> dict[str, Any]:
    """Return the fixed power the battery was just told to run at, if any."""
    command = hass.data.get(DOMAIN, {}).get("battery_fixed_command") or {}
    # The watch over a running battery confirms its command every few seconds.
    known = timestamp(command.get("seen_at")) or timestamp(command.get("at"))
    if known is None or (
        max_age is not None and datetime.now(UTC) - known > max_age
    ):
        return {}
    return command if _still_set(hass, command) else {}


def battery_is_away(hass: HomeAssistant) -> bool:
    """Whether the control that got the last command does not answer now."""
    command = hass.data.get(DOMAIN, {}).get("battery_fixed_command") or {}
    state = hass.states.get(str(command.get("entity_id") or ""))
    return state is not None and state.state == "unavailable"


def _still_set(hass: HomeAssistant, command: dict[str, Any]) -> bool:
    """Whether nobody changed the control since the command was sent to it."""
    state = hass.states.get(str(command.get("entity_id") or ""))
    if state is None or state.state == "unavailable":
        return False
    sent = command.get("shows")
    shown = number(state.state)
    if state.state == sent or state.state == "unknown":
        # Many batteries never tell what was set last.
        return True
    if isinstance(sent, (int, float)) and shown is not None:
        # The battery may round it to its own steps.
        step = number(state.attributes.get("step"), 0.0) or 0.0
        if abs(shown - sent) <= max(step, abs(sent) * 0.05):
            return True
    # Some batteries are slow to tell their new value. What they still show was
    # there before the command.
    changed, at = getattr(state, "last_changed", None), timestamp(command.get("at"))
    return changed is not None and at is not None and changed < at


def running_battery_power_w(hass: HomeAssistant) -> float:
    """Return the battery power, or else what it was told to do.

    Without a sensor a charging battery would seem to be part of the house, so
    the guard would stop it and start it again in turns.
    """
    command = fixed_command(hass)
    measured = current_battery_power_w(hass)
    asked = number(command.get("sent_w"), 0.0) or 0.0
    if (
        measured is not None
        # One of the two is wrong. It takes a while to find out which one.
        and not battery_sensor_is_opposite(asked, measured)
        and battery_sensor_finding(hass) not in (SENSOR_UNSURE, SENSOR_OPPOSITE)
        and not _sensor_is_behind(hass, command)
    ):
        return measured
    follower = hass.data.get(DOMAIN, {}).get("battery_follower")
    steered = getattr(follower, "power_w", None)
    if steered is not None:
        return steered
    return asked


def _sensor_is_behind(hass: HomeAssistant, command: dict[str, Any]) -> bool:
    """Whether the battery sensor still tells about before this command.

    Some report once a minute, or even less. One that stays silent for longer
    has nothing new to tell, so it is believed again.
    """
    since = timestamp(command.get("since"))
    state = hass.states.get(str(_battery_sensor(hass)[0] or ""))
    if since is None or state is None:
        return False
    reported = max(
        state.last_updated, getattr(state, "last_reported", state.last_updated)
    )
    return (
        reported < since + _SENSOR_DELAY
        and datetime.now(UTC) - since < _COMMAND_MAX_AGE
    )


def _meter_agrees(hass: HomeAssistant, config: dict[str, Any], power: float) -> bool:
    """Whether the grid and the sun together can feed this charging power.

    One false reading of the battery sensor would otherwise count for a day.
    """
    grid = grid_measurement(hass, config)
    if not grid["fresh"] or grid["power_w"] is None:
        return True
    available = grid["power_w"] + (solar_power_w(hass) or 0.0)
    # The two sensors never report at exactly the same moment.
    return power <= available + max(500.0, 0.1 * power)


def with_real_charge_power(
    hass: HomeAssistant, config: dict[str, Any]
) -> dict[str, Any]:
    """Return the settings with the power the battery was seen to charge at.

    A switch, a mode select and a percentage run at the power of the battery
    itself. If that is more than was set, the main fuse has to carry it too. It
    is remembered for a day: once the battery is off, nothing shows it. Only a
    power close to it starts that day again, so one false peak does not last.
    """
    if not runs_at_full_power(config):
        return config
    domain_data = hass.data.setdefault(DOMAIN, {})
    configured = full_power_w(config, CHARGE)
    store = domain_data.get("store")
    sources = store.get_energy_sources() if store else {}
    # Another battery, power or sensor makes what was seen worthless.
    control = [
        config.get("control_entity"),
        configured,
        sources.get("battery_power"),
        bool(sources.get("battery_invert")),
    ]
    now = datetime.now(UTC)
    seen = domain_data.get("battery_seen_charge") or {}
    if seen.get("control") != control or now - seen["at"] > _SEEN_POWER_MAX_AGE:
        seen = {}
    charging = (number(fixed_command(hass).get("power_w"), 0.0) or 0.0) > 0
    power = current_battery_power_w(hass) if charging else None
    highest = seen.get("power_w", 0.0)
    if (
        power is not None
        and power > configured
        and power >= 0.9 * highest
        and _meter_agrees(hass, config, power)
    ):
        seen = {"control": control, "power_w": max(power, highest), "at": now}
    domain_data["battery_seen_charge"] = seen
    return {**config, "seen_charge_power": seen["power_w"]} if seen else config


def battery_power_measurement(
    hass: HomeAssistant, max_age: float = 90.0
) -> dict[str, Any]:
    """Return fresh battery power using planner convention (+charge)."""
    store = hass.data.get(DOMAIN, {}).get("store")
    sources = store.get_energy_sources() if store else {}
    result = _measurement(hass, sources.get("battery_power"), max(15.0, max_age))
    value = result.get("power_w")
    if value is not None:
        if sources.get("battery_invert"):
            value = -value
        result["power_w"] = -value
    return result


def solar_power_w(hass: HomeAssistant) -> float | None:
    """Return non-negative mapped solar production in watts."""
    source_value = source_power_w(hass, "solar_power")
    return max(0.0, source_value) if source_value is not None else None


def evaluate_battery_guard(
    hass: HomeAssistant,
    config: dict[str, Any],
    requested_power_w: float,
    *,
    capacity_limit_w: float | None = None,
    without_w: float = 0.0,
    without_phase_w: float = 0.0,
) -> dict[str, Any]:
    """Apply configured live limits to one requested battery target.

    ``without_w`` is running power to leave out, and ``without_phase_w`` how
    much of it is on one phase: that tells what fits when it would stop. Below
    zero it is power that the meter does not show yet.
    """
    measurement = grid_measurement(hass, config)
    fuse = fuse_headroom_measurement(hass, config)
    if fuse["fresh"]:
        hass.data.setdefault(DOMAIN, {})["fuse_seen"] = True
    if measurement["power_w"] is not None:
        measurement["power_w"] -= without_w
    if fuse["power_w"] is not None:
        fuse["power_w"] += without_phase_w
    current = running_battery_power_w(hass)
    if not config.get("grid_guard_enabled", True):
        return {
            "status": "disabled",
            "reason": "The live check of your grid connection is off",
            "requested_power_w": round(requested_power_w),
            "allowed_power_w": round(requested_power_w),
            "grid_power_w": measurement["power_w"],
            "grid_entity_id": measurement["entity_id"],
            "data_fresh": measurement["fresh"],
            "fuse_headroom_w": fuse["power_w"],
            "fuse_entity_id": fuse["entity_id"],
        }
    result = guard_battery_power(
        requested_power_w,
        grid_power_w=measurement["power_w"],
        current_battery_power_w=current,
        import_limit_w=number(config.get("grid_import_limit")),
        export_limit_w=number(config.get("grid_export_limit")),
        capacity_limit_w=capacity_limit_w,
        safety_margin_w=number(config.get("grid_safety_margin"), 250.0) or 0.0,
        data_fresh=bool(measurement["fresh"]),
    )
    result.update(
        grid_entity_id=measurement["entity_id"],
        data_age_seconds=measurement["age_seconds"],
        max_age_seconds=measurement["max_age_seconds"],
        fuse_headroom_w=fuse["power_w"],
        fuse_entity_id=fuse["entity_id"],
        fuse_data_fresh=fuse["fresh"],
    )
    if (
        requested_power_w > 0
        and not fuse["entity_id"]
        and not number(config.get("grid_import_limit"))
        and result.get("status") == "safe"
    ):
        result["reason"] = "Nothing watches your main fuse"
    # Without any reading of the meter it is not known what still fits. A meter
    # that works but does not tell this is no reason to stop.
    unread = fuse["entity_id"] and not fuse["fresh"] and not measurement["fresh"]
    selling = requested_power_w < 0 and (fuse.get("export_w") is not None or unread)
    if (requested_power_w > 0 and fuse["entity_id"]) or selling:
        if not fuse["fresh"]:
            result.update(
                status="blocked",
                allowed_power_w=0,
                reason=(
                    "The P1 meter gives no fresh reading of your main fuse, so selling waits"
                    if selling
                    else "Your P1 meter does not tell how busy your main fuse is"
                    if meter_hides_fuse(hass, config)
                    else "The P1 meter gives no fresh reading of your main fuse, so charging waits"
                ),
            )
        else:
            margin = max(0.0, number(config.get("grid_safety_margin"), 250.0) or 0.0)
            previous = float(
                number(result.get("allowed_power_w"), requested_power_w) or 0.0
            )
            # Headroom may be negative while a phase is already overloaded.
            # Preserve that negative signal so the requested battery target is
            # reduced far enough instead of keeping the current power.
            if selling:
                room = current - float(fuse["export_w"]) + margin
                allowed = max(previous, min(0.0, room))
            else:
                room = current + float(fuse["power_w"] or 0.0) - margin
                allowed = min(previous, max(0.0, room))
            if abs(allowed) < abs(previous) - 1:
                # That it fits the grid limits is no news when the fuse says no.
                safe = result.get("status") == "safe"
                reason = "" if safe else str(result.get("reason") or "")
                fuse_reason = "There is too little room left on your main fuse"
                projected = None
                if measurement["power_w"] is not None:
                    projected = round(float(measurement["power_w"]) - current + allowed)
                result.update(
                    status="blocked" if abs(allowed) < 1 else "limited",
                    reason=f"{reason}; {fuse_reason}" if reason else fuse_reason,
                    allowed_power_w=round(allowed),
                    projected_grid_power_w=projected,
                )
    if without_w < 0 and (result["allowed_power_w"] or 0) < requested_power_w - 1:
        alone = evaluate_battery_guard(
            hass, config, requested_power_w, capacity_limit_w=capacity_limit_w
        )
        if (alone["allowed_power_w"] or 0) >= requested_power_w - 1:
            result["reason"] = (
                "Your car or an appliance just started, so its power is kept free"
            )
    return result
