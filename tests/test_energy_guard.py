"""Tests for registry-based live grid and fuse guarding."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from custom_components.smarthomeshop import energy_guard
from custom_components.smarthomeshop.const import DOMAIN


class _Store:
    def __init__(self, sources):
        self.sources = sources

    def get_energy_sources(self):
        return dict(self.sources)


class _Registry:
    def __init__(self, entries):
        self.entities = {entry.entity_id: entry for entry in entries}
        self.async_get = self.entities.get


def _entry(entity_id, unique_id, device_id):
    return SimpleNamespace(
        entity_id=entity_id,
        unique_id=unique_id,
        device_id=device_id,
        domain="sensor",
        platform=DOMAIN,
        disabled_by=None,
    )


def _hass(sources, states=None):
    return SimpleNamespace(
        data={DOMAIN: {"store": _Store(sources)}},
        states=states or {},
    )


def _install_registry(monkeypatch, entries):
    registry = _Registry(entries)
    monkeypatch.setattr(energy_guard.er, "async_get", lambda _hass: registry)
    monkeypatch.setattr(
        energy_guard.er,
        "async_entries_for_device",
        lambda _registry, device_id: [
            entry for entry in entries if entry.device_id == device_id
        ],
    )


def test_resolves_arbitrary_entity_ids_by_unique_id_and_selected_device(monkeypatch):
    entries = [
        _entry("sensor.renamed_live_grid", "entry_a_net_power", "selected"),
        _entry(
            "sensor.renamed_fuse_space",
            "entry_a_available_grid_power",
            "selected",
        ),
    ]
    _install_registry(monkeypatch, entries)
    hass = _hass({"p1_device": "selected"})
    assert energy_guard.resolve_grid_power_entity(hass) == "sensor.renamed_live_grid"
    assert (
        energy_guard.resolve_fuse_headroom_entity(hass) == "sensor.renamed_fuse_space"
    )


def test_never_falls_back_to_a_different_p1_when_one_is_selected(monkeypatch):
    entries = [_entry("sensor.other_grid", "entry_b_net_power", "other")]
    _install_registry(monkeypatch, entries)
    hass = _hass({"p1_device": "selected"})
    assert energy_guard.resolve_grid_power_entity(hass) is None


def test_fresh_main_fuse_headroom_limits_battery_charging(monkeypatch):
    entries = [
        _entry("sensor.grid_any_name", "entry_a_net_power", "selected"),
        _entry("sensor.fuse_any_name", "entry_a_available_grid_power", "selected"),
    ]
    _install_registry(monkeypatch, entries)
    now = datetime.now(UTC)
    state = lambda value: SimpleNamespace(
        state=str(value),
        attributes={"unit_of_measurement": "W"},
        last_updated=now,
    )
    hass = _hass(
        {"p1_device": "selected"},
        {
            "sensor.grid_any_name": state(500),
            "sensor.fuse_any_name": state(1000),
        },
    )
    result = energy_guard.evaluate_battery_guard(
        hass,
        {"grid_guard_enabled": True, "grid_safety_margin": 250},
        2000,
    )
    assert result["status"] == "limited"
    assert result["allowed_power_w"] == 750
    assert result["fuse_entity_id"] == "sensor.fuse_any_name"


def test_stable_value_uses_fresh_last_reported_timestamp() -> None:
    now = datetime.now(UTC)
    state = SimpleNamespace(
        state="0",
        attributes={"unit_of_measurement": "W"},
        last_updated=now - timedelta(minutes=10),
        last_reported=now,
    )
    hass = SimpleNamespace(states={"sensor.stable": state})

    result = energy_guard._measurement(hass, "sensor.stable", 90)

    assert result["fresh"] is True
    assert result["age_seconds"] < 2


def test_fresh_helper_cannot_hide_a_stale_raw_p1_source() -> None:
    now = datetime.now(UTC)
    state = SimpleNamespace(
        state="1200",
        attributes={
            "unit_of_measurement": "W",
            "source_fresh": False,
            "source_age_seconds": 240,
        },
        last_updated=now,
        last_reported=now,
    )
    hass = SimpleNamespace(states={"sensor.p1_helper": state})

    result = energy_guard._measurement(hass, "sensor.p1_helper", 90)

    assert result["fresh"] is False
    assert result["age_seconds"] >= 240


def test_raw_source_age_continues_while_helper_is_unchanged() -> None:
    now = datetime.now(UTC)
    state = SimpleNamespace(
        state="1200",
        attributes={
            "unit_of_measurement": "W",
            "source_fresh": True,
            "source_age_seconds": 75,
        },
        last_updated=now - timedelta(seconds=30),
        last_reported=now - timedelta(seconds=30),
    )
    hass = SimpleNamespace(states={"sensor.p1_helper": state})

    result = energy_guard._measurement(hass, "sensor.p1_helper", 90)

    assert result["fresh"] is False
    assert result["age_seconds"] >= 105


def test_negative_phase_headroom_reduces_existing_battery_charge(monkeypatch):
    entries = [
        _entry("sensor.grid", "entry_net_power", "selected"),
        _entry("sensor.fuse", "entry_available_grid_power", "selected"),
    ]
    _install_registry(monkeypatch, entries)
    now = datetime.now(UTC)

    def state(value):
        return SimpleNamespace(
            state=str(value),
            attributes={"unit_of_measurement": "W"},
            last_updated=now,
            last_reported=now,
        )

    hass = _hass(
        {"p1_device": "selected", "battery_power": "sensor.battery"},
        {
            "sensor.grid": state(500),
            "sensor.fuse": state(-2000),
            # Source convention is positive discharge; planner convention is
            # positive charge, hence -3000 W means charging at 3 kW.
            "sensor.battery": state(-3000),
        },
    )

    result = energy_guard.evaluate_battery_guard(
        hass,
        {"grid_guard_enabled": True, "grid_safety_margin": 250},
        3000,
    )

    assert result["status"] == "limited"
    assert result["allowed_power_w"] == 750
    # The grid limits have room, so the card must not say that it fits.
    assert result["reason"] == "There is too little room left on your main fuse"


def test_a_running_battery_without_a_sensor_does_not_stop_itself(monkeypatch):
    entries = [
        _entry("sensor.grid", "entry_net_power", "selected"),
        _entry("sensor.fuse", "entry_available_grid_power", "selected"),
    ]
    _install_registry(monkeypatch, entries)
    now = datetime.now(UTC)
    # One phase of 25 A with a house of 600 W and a battery of 2500 W.
    states = {
        name: SimpleNamespace(
            state=str(value),
            attributes={"unit_of_measurement": "W"},
            last_updated=now,
            last_reported=now,
        )
        for name, value in {"sensor.grid": 3100, "sensor.fuse": 2650}.items()
    }
    hass = _hass({"p1_device": "selected"}, states)
    config = {"grid_guard_enabled": True, "grid_safety_margin": 250}

    def allowed(minutes_ago=5, shows="on", state="on", changed=0, **attributes):
        states["control.battery"] = SimpleNamespace(
            state=state,
            attributes=attributes,
            last_changed=now - timedelta(minutes=changed),
        )
        hass.data[DOMAIN]["battery_fixed_command"] = {
            "power_w": 2500,
            "sent_w": 2500,
            "entity_id": "control.battery",
            "shows": shows,
            "at": (now - timedelta(minutes=minutes_ago)).isoformat(),
        }
        result = energy_guard.evaluate_battery_guard(hass, config, 2500)
        return result["allowed_power_w"]

    assert allowed() == 2500
    # A command that is no longer repeated says nothing about now.
    assert allowed(30) == 2400
    # Somebody turned it off.
    assert allowed(state="off") == 2400
    # Or it did not tell its new setting yet, or it never does.
    assert allowed(state="off", changed=6) == 2500
    assert allowed(state="unknown") == 2500
    assert allowed(shows=2500, state="0", changed=6) == 2500
    assert allowed(state="unavailable") == 2400
    assert allowed(shows="Charge", state="Charge") == 2500
    assert allowed(shows="Charge", state="Self-use") == 2400
    # A number may be rounded by the battery, but not changed by somebody.
    assert allowed(shows=2500, state="2400") == 2500
    assert allowed(shows=2.5, state="2.0", step=0.5) == 2500
    assert allowed(shows=2500, state="500") == 2400
    assert allowed(shows=2500, state="unavailable") == 2400
    del states["control.battery"]
    result = energy_guard.evaluate_battery_guard(hass, config, 2500)
    assert result["allowed_power_w"] == 2400
    hass.data[DOMAIN]["battery_fixed_command"] = None
    result = energy_guard.evaluate_battery_guard(hass, config, 2500)
    assert result["allowed_power_w"] == 2400

    # While it follows the house, the power it was set to counts.
    hass.data[DOMAIN]["battery_follower"] = SimpleNamespace(power_w=-1500)
    result = energy_guard.evaluate_battery_guard(hass, config, 2500)
    assert result["allowed_power_w"] == 900


def test_a_sensor_that_is_behind_does_not_count_yet(monkeypatch):
    """A cloud sensor may tell for minutes that the battery stands still."""
    _install_registry(monkeypatch, [])
    now = datetime.now(UTC)

    def running(since, reported, finding=None, shows=0):
        moment = now - timedelta(seconds=reported)
        states = {
            "sensor.battery": SimpleNamespace(
                state=str(-shows),
                attributes={"unit_of_measurement": "W"},
                last_updated=moment,
                last_reported=moment,
            ),
            "control.battery": SimpleNamespace(state="on", attributes={}),
        }
        hass = _hass({"battery_power": "sensor.battery"}, states)
        hass.data[DOMAIN]["battery_fixed_command"] = {
            "sent_w": 3000,
            "entity_id": "control.battery",
            "shows": "on",
            "at": now.isoformat(),
            "since": (now - timedelta(seconds=since)).isoformat(),
        }
        energy_guard.note_battery_sensor(hass, finding)
        return energy_guard.running_battery_power_w(hass)

    assert running(45, 200) == 3000
    # What it says in the first seconds is not its new power either.
    assert running(45, 40) == 3000
    assert running(45, 20) == 0
    # It has nothing new to tell, so it really stands still.
    assert running(700, 900) == 0
    # A sensor that is not trusted does not count at all.
    assert running(45, 20, "unsure") == 3000
    assert running(45, 20, "sensor") == 3000
    assert running(45, 20, "battery") == 0
    # One that says the opposite does not count from the first moment on, or
    # the battery would seem to feed the house and charge less and less.
    assert running(45, 20, shows=-3000) == 3000
    assert running(45, 20, shows=2900) == 2900
    assert running(45, 20, shows=-1000) == -1000


def test_an_old_meter_is_no_fault_that_goes_away(monkeypatch):
    entries = [
        _entry("sensor.grid", "entry_net_power", "selected"),
        _entry("sensor.fuse", "entry_available_grid_power", "selected"),
    ]
    _install_registry(monkeypatch, entries)
    now = datetime.now(UTC)
    states = {
        name: SimpleNamespace(
            state=value,
            attributes={"unit_of_measurement": "W"},
            last_updated=now,
            last_reported=now,
        )
        for name, value in {"sensor.grid": "400", "sensor.fuse": "unknown"}.items()
    }
    states["sensor.fuse"].attributes["observed_phase_count"] = 0
    hass = _hass({"p1_device": "selected"}, states)
    config = {"grid_guard_enabled": True}

    def reason():
        result = energy_guard.evaluate_battery_guard(hass, config, 2500)
        assert result["allowed_power_w"] == 0
        return result["reason"]

    never = "Your P1 meter does not tell how busy your main fuse is"
    assert reason() == never
    assert energy_guard.meter_hides_fuse(hass)
    # Right after a start a good meter may still wait for its other phases.
    for phases in (1, None):
        states["sensor.fuse"].attributes["observed_phase_count"] = phases
        assert "so charging waits" in reason()
        assert not energy_guard.meter_hides_fuse(hass)
    states["sensor.fuse"].attributes["observed_phase_count"] = 0
    # Without any reading nothing is known about the meter.
    states["sensor.grid"].state = "unavailable"
    assert not energy_guard.meter_hides_fuse(hass)
    states["sensor.grid"].state = "400"
    # A meter that did tell it before has a problem of this moment.
    states["sensor.fuse"].state = "5000"
    energy_guard.evaluate_battery_guard(hass, config, 2500)
    states["sensor.fuse"].state = "unknown"
    assert "so charging waits" in reason()


def test_the_meter_and_the_sensor_are_read_together(monkeypatch):
    _install_registry(monkeypatch, [])
    now = datetime.now(UTC)
    states = {
        name: SimpleNamespace(
            state=value,
            attributes={"unit_of_measurement": "W"},
            last_updated=now,
            last_reported=now,
        )
        for name, value in {"sensor.grid": "900", "sensor.battery": "-500"}.items()
    }
    hass = _hass({"battery_power": "sensor.battery"}, states)
    config = {"grid_power_sensor": "sensor.grid"}
    assert energy_guard.meter_and_battery_w(hass, config) == (900, 500)
    # An old reading of the meter proves nothing.
    old = now - timedelta(minutes=5)
    states["sensor.grid"].last_updated = states["sensor.grid"].last_reported = old
    assert energy_guard.meter_and_battery_w(hass, config) == (None, 500)
    # And one from before the command is about something else.
    states["sensor.grid"].last_updated = states["sensor.grid"].last_reported = now
    before, after = (now + timedelta(seconds=seconds) for seconds in (-1, 1))
    assert energy_guard.meter_and_battery_w(hass, config, before) == (900, 500)
    assert energy_guard.meter_and_battery_w(hass, config, after) == (None, 500)


def test_the_guard_can_leave_out_what_would_stop(monkeypatch):
    entries = [
        _entry("sensor.grid", "entry_net_power", "selected"),
        _entry("sensor.fuse", "entry_available_grid_power", "selected"),
    ]
    _install_registry(monkeypatch, entries)
    now = datetime.now(UTC)
    # A car of 11 kW on three phases.
    states = {
        name: SimpleNamespace(
            state=str(value),
            attributes={"unit_of_measurement": "W"},
            last_updated=now,
            last_reported=now,
        )
        for name, value in {"sensor.grid": 11500, "sensor.fuse": 1610}.items()
    }
    hass = _hass({"p1_device": "selected"}, states)
    config = {"grid_guard_enabled": True, "grid_safety_margin": 250}

    def allowed(**running):
        result = energy_guard.evaluate_battery_guard(
            hass, {**config, **running.pop("config", {})}, 6000, **running
        )
        return result["allowed_power_w"]

    assert allowed() == 1360
    assert allowed(without_w=11040, without_phase_w=3680) == 5040
    limit = {"config": {"grid_import_limit": 5000}}
    assert allowed(**limit) == 0
    limit = {"config": {"grid_import_limit": 5000}}
    assert allowed(without_w=11040, without_phase_w=3680, **limit) == 4290


def test_a_car_that_was_just_started_is_named(monkeypatch):
    entries = [
        _entry("sensor.grid", "entry_net_power", "selected"),
        _entry("sensor.fuse", "entry_available_grid_power", "selected"),
    ]
    _install_registry(monkeypatch, entries)
    now = datetime.now(UTC)
    states = {
        name: SimpleNamespace(
            state="5000",
            attributes={"unit_of_measurement": "W"},
            last_updated=now,
            last_reported=now,
        )
        for name in ("sensor.grid", "sensor.fuse")
    }
    hass = _hass({"p1_device": "selected"}, states)

    def guard(waiting, asked=3000):
        return energy_guard.evaluate_battery_guard(
            hass, {}, asked, without_w=-waiting, without_phase_w=-waiting
        )

    assert guard(1000)["allowed_power_w"] == 3000
    result = guard(2000)
    assert result["allowed_power_w"] == 2750
    assert result["reason"].startswith("Your car or an appliance just started")
    # It would not fit without that car either.
    assert "room left on your main fuse" in guard(2000, asked=6000)["reason"]


def test_clamped_headroom_state_still_feeds_the_signed_overload_to_the_guard(
    monkeypatch,
):
    entries = [
        _entry("sensor.grid", "entry_net_power", "selected"),
        _entry("sensor.fuse", "entry_available_grid_power", "selected"),
    ]
    _install_registry(monkeypatch, entries)
    now = datetime.now(UTC)

    def state(value, **attributes):
        return SimpleNamespace(
            state=str(value),
            attributes={"unit_of_measurement": "W", **attributes},
            last_updated=now,
            last_reported=now,
        )

    hass = _hass(
        {"p1_device": "selected", "battery_power": "sensor.battery"},
        {
            "sensor.grid": state(500),
            # User automations keep seeing 0 W, the guard sees -2000 W.
            "sensor.fuse": state(0, signed_headroom_w=-2000, source_fresh=True),
            "sensor.battery": state(-3000),
        },
    )

    fuse = energy_guard.fuse_headroom_measurement(hass)
    result = energy_guard.evaluate_battery_guard(
        hass,
        {"grid_guard_enabled": True, "grid_safety_margin": 250},
        3000,
    )

    assert fuse["power_w"] == -2000
    assert result["status"] == "limited"
    assert result["allowed_power_w"] == 750


def test_selling_stays_below_the_main_fuse(monkeypatch):
    entries = [
        _entry("sensor.grid", "entry_net_power", "selected"),
        _entry("sensor.fuse", "entry_available_grid_power", "selected"),
    ]
    _install_registry(monkeypatch, entries)
    now = datetime.now(UTC)

    def sells(export_w, asked=-2500, battery=0, fresh=True, lost=False, **config):
        def state(value, **attributes):
            return SimpleNamespace(
                state=str(value),
                attributes={"unit_of_measurement": "W", **attributes},
                last_updated=now,
                last_reported=now,
            )

        fuse = {"signed_headroom_w": 1500, "source_fresh": fresh}
        if export_w is not None:
            fuse["export_headroom_w"] = export_w
        hass = _hass(
            {"p1_device": "selected", "battery_power": "sensor.battery"},
            {
                "sensor.grid": state(-4000),
                "sensor.fuse": state(1500, **fuse),
                "sensor.battery": state(-battery),
            },
        )
        if lost:
            hass.states.get("sensor.grid").state = "unavailable"
            hass.states.get("sensor.fuse").state = "unavailable"
            hass.states.get("sensor.fuse").attributes = {}
        result = energy_guard.evaluate_battery_guard(
            hass,
            {"grid_guard_enabled": True, "grid_safety_margin": 250, **config},
            asked,
        )
        return result["allowed_power_w"], result["status"]

    # Solar already feeds back a lot on this phase.
    assert sells(1750) == (-1500, "limited")
    assert sells(5000) == (-2500, "safe")
    assert sells(200) == (0, "blocked")
    # What the battery sells now is part of what the meter shows.
    assert sells(-300, battery=-2500) == (-1950, "limited")
    assert sells(250, battery=-2500) == (-2500, "safe")
    # An own limit for feeding back still counts when that is lower.
    assert sells(5000, grid_export_limit=5250) == (-1000, "limited")
    # Old numbers do not tell what fits now, and some meters never tell it.
    assert sells(5000, fresh=False) == (0, "blocked")
    assert sells(None) == (-2500, "safe")
    assert sells(None, fresh=False) == (-2500, "safe")
    # A meter that is gone tells nothing at all.
    assert sells(5000, lost=True) == (0, "blocked")
    assert sells(200, grid_guard_enabled=False) == (-2500, "disabled")
    # Charging has nothing to do with it.
    assert sells(200, asked=1000) == (1000, "safe")


def test_the_live_reading_skips_the_slow_helper_of_our_own_meter(monkeypatch):
    now = datetime.now(UTC)
    helper = _entry("sensor.own_net", "p1_net_power", "p1")
    helper.config_entry_id = "entry"
    _install_registry(monkeypatch, [helper])
    registry = energy_guard.er.async_get(None)
    registry.async_get = registry.entities.get
    slow = SimpleNamespace(
        state="900",
        attributes={"unit_of_measurement": "W"},
        last_updated=now - timedelta(seconds=30),
    )
    hass = _hass({"p1_device": "p1"}, {"sensor.own_net": slow, "sensor.other": slow})
    tracker = SimpleNamespace(live_net_power=lambda: (120.0, now))
    hass.config_entries = SimpleNamespace(
        async_get_entry=lambda _entry_id: SimpleNamespace(
            runtime_data=SimpleNamespace(energy_tracker=tracker)
        )
    )

    assert energy_guard.live_grid_reading(hass) == (120.0, now)
    # Picking our own helper by hand does not make it any faster.
    assert energy_guard.live_grid_reading(
        hass, {"grid_power_sensor": "sensor.own_net"}
    ) == (120.0, now)
    # A sensor of another brand is taken as it is, with its own time.
    assert energy_guard.live_grid_reading(
        hass, {"grid_power_sensor": "sensor.other"}
    ) == (900.0, now - timedelta(seconds=30))


def test_a_false_peak_of_the_battery_sensor_does_not_last_a_day(monkeypatch):
    config = {
        "execution_mode": "automatic",
        "control_kind": "switch",
        "control_entity": "switch.battery",
        "charge_power": 2500,
    }
    monkeypatch.setattr(energy_guard, "fixed_command", lambda _hass: {"power_w": 2500})

    def seen(power, grid, solar=None, fresh=True):
        monkeypatch.setattr(
            energy_guard, "current_battery_power_w", lambda _hass: power
        )
        monkeypatch.setattr(energy_guard, "solar_power_w", lambda _hass: solar)
        monkeypatch.setattr(
            energy_guard,
            "grid_measurement",
            lambda *_args: {"power_w": grid, "fresh": fresh},
        )
        return energy_guard.with_real_charge_power(_hass({}, {}), config).get(
            "seen_charge_power"
        )

    # The whole house takes less than this one sensor says.
    assert seen(9000, grid=2800) is None
    assert seen(4000, grid=4300) == 4000
    # The sun may feed the battery as well.
    assert seen(4000, grid=1200) is None
    assert seen(4000, grid=1200, solar=3000) == 4000
    # The two sensors never report at exactly the same moment.
    assert seen(4000, grid=3600) == 4000
    # Without the meter the higher power counts, to be safe.
    assert seen(9000, grid=None, fresh=False) == 9000


def test_two_kits_without_a_choice_use_the_first_one_of_the_page(monkeypatch):
    entries = [
        _entry("sensor.shed_grid", "entry_b_net_power", "shed"),
        _entry("sensor.shed_fuse", "entry_b_available_grid_power", "shed"),
        _entry("sensor.home_grid", "entry_a_net_power", "home"),
        _entry("sensor.home_fuse", "entry_a_available_grid_power", "home"),
    ]
    _install_registry(monkeypatch, entries)
    monkeypatch.setattr(
        energy_guard.dr,
        "async_get",
        lambda _hass: SimpleNamespace(devices={"home": 1, "shed": 2}),
    )
    hass = _hass({})
    assert energy_guard.resolve_grid_power_entity(hass) == "sensor.home_grid"
    assert energy_guard.resolve_fuse_headroom_entity(hass) == "sensor.home_fuse"


def test_a_meter_that_cannot_watch_the_main_fuse_says_so(monkeypatch):
    _install_registry(monkeypatch, [])
    state = SimpleNamespace(
        state="500",
        attributes={"unit_of_measurement": "W"},
        last_updated=datetime.now(UTC),
    )
    hass = _hass({}, {"sensor.other_brand": state})
    config = {"grid_power_sensor": "sensor.other_brand"}

    def reason(power, **more):
        return energy_guard.evaluate_battery_guard(hass, {**config, **more}, power)[
            "reason"
        ]

    assert reason(2000) == "Nothing watches your main fuse"
    # Below its own limit it is watched after all, and selling is another matter.
    assert reason(2000, grid_import_limit=5000).startswith("There is enough room")
    assert reason(-2000).startswith("There is enough room")


def test_the_size_of_the_main_fuse_is_known(monkeypatch):
    entries = [_entry("sensor.fuse", "entry_a_available_grid_power", "home")]
    _install_registry(monkeypatch, entries)
    state = SimpleNamespace(state="500", attributes={"main_fuse_a": 35.0})
    hass = _hass({}, {"sensor.fuse": state})
    assert energy_guard.main_fuse(hass) == {"amps": 35.0, "phases": None}
    state.attributes["phase_count"] = 3
    assert energy_guard.main_fuse(hass) == {"amps": 35.0, "phases": 3}
    del hass.states["sensor.fuse"]
    assert energy_guard.main_fuse(hass) == {}


def test_only_a_clear_command_tells_which_way_the_sensor_counts():
    opposite = energy_guard.battery_sensor_is_opposite
    assert opposite(3000, -2900) is True
    assert opposite(-3000, 2900) is True
    assert opposite(3000, 2900) is False
    # On its way, limited by itself, or without a reading.
    for measured in (0, 1200, -1200, None):
        assert opposite(3000, measured) is None
    # Supplying 800 W at most, it does that when it takes a charge the wrong way.
    assert opposite(2400, -800, 800) is True
    assert opposite(2400, -1500, 800) is None
    assert opposite(2400, 800, 800) is None
    # So close to zero both would be right.
    assert opposite(200, -100) is None
    assert opposite(0, 0) is None


def test_a_battery_that_is_still_on_its_way_proves_nothing():
    hass = _hass({"battery_power": "sensor.battery"})
    decide = energy_guard.meter_has_to_decide
    compare = energy_guard.compare_battery_sensor
    # Asked for 2500 W, and the sensor says the opposite: the meter has to help.
    assert decide(hass, 2500, -2500)
    for shows in (2500, 0, -1000, None):
        assert not decide(hass, 2500, shows)
    assert compare(hass, 2500, (400, 0), (-2100, -2500)) == "unsure"
    # From here on every command helps, once the battery did what was asked.
    assert decide(hass, 0, 0)
    assert not decide(hass, 0, -1000)
    assert compare(hass, 0, (-2100, -2500), (-100, -1000)) == "unsure"
    assert compare(hass, 0, (-2100, -2500), (400, 0)) == "battery"
    assert not decide(hass, 2500, -2500)
    # Twice the same while they disagree may still be a sensor that is late.
    energy_guard.note_battery_sensor(hass, "unsure", "sensor")
    assert compare(hass, 2500, (400, 0), (2900, -2500)) == "unsure"
    assert compare(hass, 0, (2900, -2500), (400, 0)) == "sensor"
    # Something else has to start with a real disagreement.
    energy_guard.note_battery_sensor(hass, "unsure")
    for _ in range(2):
        assert compare(hass, 0, (-2100, -2500), (400, 0)) == "unsure"
    # A doubt is over once it does what was asked, also when nothing moves.
    assert not decide(hass, 2500, 2500)
    assert compare(hass, 2500, (2900, 2500), (2900, 2500)) is None
    # A verdict holds, until the same command shows that nothing contradicts.
    for finding in ("sensor", "battery"):
        energy_guard.note_battery_sensor(hass, finding)
        steady = (2900, 2500), (2900, 2500)
        assert compare(hass, 2500, *steady) == finding
        assert compare(hass, 2500, (400, 0), (400, 0), repeated=True) == finding
        late = (-2100, -2500), (2900, 2400)
        energy_guard.note_battery_sensor(hass, finding)
        assert compare(hass, 2500, *steady, repeated=True) is None
        assert compare(hass, 2500, *late) is None
    # In its own mode a battery may choose any power.
    energy_guard.note_battery_sensor(hass, "unsure")
    assert decide(hass, None, -700) and not decide(hass, None, None)
