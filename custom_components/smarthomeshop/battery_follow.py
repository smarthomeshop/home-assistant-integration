"""Let a battery follow the house between two decisions of the planner.

The planner decides what the battery should do; this module carries out the
two decisions that need a hand on the wheel all the time. A battery with a
power setting is steered on the live P1 reading. A battery with its own
self-use mode steers itself and is only paused while a car charges that may
not use the home battery.
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import time
from typing import Any

from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers.event import async_track_time_interval

from .battery_follow_control import FollowController, FollowLimits
from .battery_planner import SELF_USE, STORE_SOLAR
from .const import DOMAIN, LOGGER
from .energy_guard import (
    SENSOR_OPPOSITE,
    SENSOR_UNSURE,
    battery_power_measurement,
    battery_sensor_finding,
    battery_sensor_is_opposite,
    energy_dispatch_lock,
    fuse_headroom_measurement,
    live_grid_reading,
    note_battery_sensor,
    protected_car_power_w,
    resolve_grid_power_entity,
    solar_power_w,
)
from .energy_intelligence import number

TICK = timedelta(seconds=2)
# The planner automation repeats its decision every five minutes. When it
# stops doing that, for example because it was removed, so does the following.
LEASE_SECONDS = 12 * 60
CAR_ACTIVE_W = 300.0
CAR_DONE_SECONDS = 60.0
# Following needs the meter all the time, so it accepts less than the maximum
# age of the settings. Some integrations pass on a telegram every 30 seconds,
# and then still wait up to ten seconds for the next one.
MAX_READING_AGE = 45.0
# Until the meter has shown that plus and minus are right, the battery may do
# exactly the opposite. So it stays modest, and within the main fuse both ways.
UNVERIFIED_W = 1000.0
# A battery that went the wrong way rests this long before it is tried again,
# and twice as long every next time. Changed settings are tried right away.
REVERSED_REST_SECONDS = 3600.0
MAX_REVERSED_REST_SECONDS = 24 * 3600.0
# The power sensor of the battery has to say the same this many times, a minute
# in all, before it counts as right or as the opposite.
SENSOR_READINGS = 30
# A battery in its own self-use mode does not know the reserve of the planner.
# It is paused there, until this much more is stored or solar is left over.
RESERVE_MARGIN = 1.0
LEFT_OVER_W = 100.0
RESERVE_STEP_SECONDS = 120.0
RESERVE_BLIND_SECONDS = 300.0
RETRY_SECONDS = 30.0
# A battery that never answers must not keep the car and appliances waiting.
COMMAND_SECONDS = 20.0
# Some batteries forget their power setting when it is not repeated.
REPEAT_SECONDS = 300.0
# Fuse headroom is refreshed every 30 seconds, so the maximum age of the
# settings may be too short for it. A longer one goes back further than the
# powers that are remembered below.
_HEADROOM_MAX_AGE = 90.0
# A battery needs a moment to answer. So the headroom belongs to one of the
# powers it was set to in this time before the measurement.
_HEADROOM_WINDOW_SECONDS = 40.0
_FUSE_STEP_W = 50.0


def _automatic(saved: dict[str, Any]) -> bool:
    """Whether the saved settings let the planner control the battery."""
    mode = saved.get("execution_mode") or (
        "automatic" if saved.get("automatic_control") else "advice"
    )
    return bool(saved.get("enabled")) and mode == "automatic"


def _age_seconds(reading: tuple[float, datetime]) -> float:
    return (datetime.now(UTC) - reading[1]).total_seconds()


def _unit(state: State | None) -> str:
    unit = state.attributes.get("unit_of_measurement") if state else None
    return str(unit or "W").strip().lower()


def power_factor(
    state: State | None, config: dict[str, Any] | None = None
) -> float:
    """Return how many watts one unit of a power number stands for.

    It is negative for a battery that supplies with a positive number.
    """
    factor = 1000.0 if _unit(state) == "kw" else 1.0
    return -factor if (config or {}).get("control_invert") else factor


def without_unusable_following(
    hass: HomeAssistant, config: dict[str, Any]
) -> dict[str, Any]:
    """Return the settings, without following when the number is no power.

    A percentage or a current cannot be steered on the watts of the meter, and
    none of the limits in watts would hold. Only its limits and zero are sure.
    """
    if config.get("control_kind") != "number" or not _automatic(config):
        return config
    state = hass.states.get(str(config.get("control_entity") or ""))
    if state is None or _unit(state) in ("w", "kw"):
        return config
    return {**config, "follow_house": False, "full_power_only": True}


async def async_battery_call(
    hass: HomeAssistant, domain: str, service: str, data: dict[str, Any]
) -> None:
    """Send one command to the battery and wait a limited time for it."""
    try:
        async with asyncio.timeout(COMMAND_SECONDS):
            await hass.services.async_call(domain, service, data, blocking=True)
    except TimeoutError as err:
        raise TimeoutError("The battery did not answer in time") from err


@dataclass
class _Session:
    """One decision that is being carried out."""

    action: str
    entity_id: str
    config: dict[str, Any]
    renewed_at: float
    # Set for a battery that follows by itself through a mode select.
    self_use_option: str | None = None
    idle_option: str | None = None


class BatteryFollower:
    """Carry out the following decisions of the battery planner."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._session: _Session | None = None
        self._controller = FollowController()
        self._unsubscribe = None
        self._busy = False
        self._status = "idle"
        self._grid_w: float | None = None
        self._retry_at = 0.0
        self._sent_at = time.monotonic()
        # Read back what the battery is set to before steering it again.
        self._resync = False
        # Why the battery stands still: "car", "reserve" or None.
        self._pause: str | None = None
        self._pause_changed_at = 0.0
        self._car_seen_at = 0.0
        # What the main fuse says: "fuse_unavailable", "fuse_unknown" or None.
        self._fuse_note: str | None = None
        # Why it does not supply: "paused_for_reserve", "charge_unknown" or None.
        self._charge_note: str | None = None
        self._fuse_seen = False
        self._fuse_limits: dict[str, float] = {}
        self._verified_entity: str | None = None
        # The meter that was read last: plus and minus are checked against it.
        self._meter: str | None = None
        self._reversed_until = 0.0
        self._reversed_rest = 0.0
        self._reversed_config: dict[str, Any] | None = None
        # Known to do the opposite, until a check shows that it is solved.
        self._reversed_entity: str | None = None
        # Whether plus and minus are turned around in the settings.
        self._inverted: bool | None = None
        # How often in a row the battery sensor said the opposite, or below zero
        # how often it was right.
        self._sensor_says = 0
        self._sensor_checked = False
        self._stop_pending = False
        self._setpoints: deque[tuple[float, float]] = deque(maxlen=96)

    @property
    def active(self) -> bool:
        """Whether a following decision is being carried out."""
        return self._session is not None

    @property
    def paused(self) -> bool:
        """Whether the battery is kept idle, for a car or for its reserve."""
        return self._session is not None and self._pause is not None

    @property
    def power_w(self) -> float | None:
        """What the battery is set to while it is steered on the P1 reading."""
        if self._session is None or self._session.self_use_option is not None:
            return None
        return self._controller.setpoint_w

    @property
    def unchecked(self) -> bool:
        """Whether it holds back, because its plus and minus are not checked."""
        return (
            self._session is not None
            and self._session.self_use_option is None
            and not self._controller.verified
        )

    def is_verified(self, entity_id: str | None) -> bool:
        """Whether plus and minus of this battery are known to be right."""
        return entity_id is not None and entity_id == self._verified_entity

    def is_reversed(self, entity_id: str | None) -> bool:
        """Whether this battery does the opposite, for as far as is known."""
        return entity_id is not None and entity_id == self._reversed_entity

    def snapshot(self) -> dict[str, Any]:
        """Return the live state for the panel."""
        if self._session is None:
            store = self.hass.data.get(DOMAIN, {}).get("store")
            saved = store.get_battery() if store is not None else {}
            if _automatic(saved) and self.is_reversed(saved.get("control_entity")):
                again = time.monotonic() >= self._reversed_until and (
                    without_unusable_following(self.hass, saved).get("follow_house")
                )
                return {"active": False, "status": "recheck" if again else "reversed"}
            return {"active": False}
        steering = self._session.self_use_option is None
        return {
            "active": True,
            "action": self._session.action,
            "status": self._status,
            "steering": steering,
            "power_w": round(self._controller.setpoint_w) if steering else None,
            "grid_power_w": round(self._grid_w) if self._grid_w is not None else None,
            "paused_for_car": self._pause == "car",
        }

    @callback
    def settings_saved(self, config: dict[str, Any]) -> None:
        """Try a battery that did the opposite again: the user asks for it."""
        self._look_at_direction(config)
        note_battery_sensor(self.hass, None)
        self._reversed_until = 0.0
        self._reversed_rest = 0.0
        if not without_unusable_following(self.hass, config).get("follow_house"):
            # The check on the meter only runs while it follows. Without that its
            # own power sensor has to show it again.
            self._reversed_entity = None
        if self._status == "reversed":
            self._status = "unverified"

    async def async_follow_power(
        self, action: str, entity_id: str, config: dict[str, Any]
    ) -> bool:
        """Steer a power number. Returns whether this is a new decision."""
        session = self._session
        if (
            session is not None
            and session.entity_id == entity_id
            and session.self_use_option is None
        ):
            changed = session.action != action
            session.action = action
            session.config = config
            session.renewed_at = time.monotonic()
        else:
            changed = True
            self._begin(_Session(action, entity_id, config, time.monotonic()))
        await self._async_tick()
        return changed

    async def async_follow_option(
        self,
        entity_id: str,
        config: dict[str, Any],
        *,
        self_use_option: str,
        idle_option: str | None,
    ) -> bool:
        """Watch a battery that follows by itself. Returns whether it is new."""
        session = self._session
        if (
            session is not None
            and session.entity_id == entity_id
            and session.self_use_option == self_use_option
        ):
            session.config = config
            session.renewed_at = time.monotonic()
            return False
        self._begin(
            _Session(
                SELF_USE,
                entity_id,
                config,
                time.monotonic(),
                self_use_option=self_use_option,
                idle_option=idle_option if idle_option != self_use_option else None,
            )
        )
        # A car that already charges must not get a few seconds from the battery.
        if self._session.idle_option is not None:
            pause = self._wanted_pause(self._session)
            if pause:
                self._set_pause(pause)
        return True

    def _set_pause(self, reason: str | None) -> None:
        self._pause = reason
        self._pause_changed_at = time.monotonic()
        self._show_pause()

    def _show_pause(self) -> None:
        self._status = f"paused_for_{self._pause}" if self._pause else "following"

    def _wanted_pause(self, session: _Session) -> str | None:
        """Return why a battery that follows by itself should stand still."""
        now = time.monotonic()
        if protected_car_power_w(self.hass) >= CAR_ACTIVE_W:
            self._car_seen_at = now
            return "car"
        if self._pause == "car" and now - self._car_seen_at < CAR_DONE_SECONDS:
            return "car"
        return "reserve" if self._keeps_reserve(session, now) else None

    def _keeps_reserve(self, session: _Session, now: float) -> bool:
        """Whether the battery has to stand still to protect its reserve."""
        state = self.hass.states.get(str(session.config.get("soc_sensor") or ""))
        soc = number(state.state) if state is not None else None
        reserve = number(session.config.get("reserve_soc"), 15.0) or 0.0
        resting = self._pause is not None
        if soc is None:
            return self._pause == "reserve"
        if soc > reserve + (RESERVE_MARGIN if resting else 0.0):
            return False
        since = now - self._pause_changed_at
        if resting:
            # It stands still, so the meter shows what the sun leaves over.
            reading = live_grid_reading(self.hass, session.config)
            left_over = (
                reading is not None
                and _age_seconds(reading) <= MAX_READING_AGE
                and reading[0] < -LEFT_OVER_W
            )
            return since < RESERVE_STEP_SECONDS or not left_over
        if self._pause_changed_at and since < RESERVE_STEP_SECONDS:
            return False
        battery = battery_power_measurement(self.hass, 90.0)
        if battery.get("fresh"):
            return float(battery.get("power_w") or 0.0) < -50.0
        # Nothing tells whether it is charging. Give it some time to do so.
        return not self._pause_changed_at or since >= RESERVE_BLIND_SECONDS

    @callback
    def release(self) -> None:
        """Hand the battery back without sending anything."""
        self._session = None
        self._status = "idle"
        self._pause = None
        self._pause_changed_at = 0.0
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    def hand_over(self) -> _Session | None:
        """Make way for a fixed command. Returns what was going on."""
        session = self._session
        self.release()
        return session

    def take_back(self, session: _Session | None) -> None:
        """Go on after a fixed command that the battery did not accept.

        Without this it would keep its last power, and nobody would watch it. A
        battery that follows by itself needs no help.
        """
        if (
            session is not None
            and session.self_use_option is None
            and self._session is None
        ):
            self._begin(session)

    async def async_stop(self) -> None:
        """Leave a steered battery at rest when nobody steers it any more."""
        session = self._session
        if session is None:
            return
        paused = self._pause is not None
        self.release()
        if session.self_use_option is not None and not paused:
            # A battery that follows by itself keeps doing the right thing.
            return
        try:
            async with energy_dispatch_lock(self.hass):
                if session.self_use_option is not None:
                    # Nobody would wake it up any more.
                    await self._async_write_option(
                        session.entity_id, session.self_use_option
                    )
                else:
                    await self._async_write_power(session.entity_id, 0.0)
        except Exception:  # noqa: BLE001 - shutting down must always finish.
            LOGGER.warning("Could not bring the battery to rest", exc_info=True)

    async def async_shutdown(self) -> None:
        """Leave no battery charging or supplying that nobody steers any more."""
        if self._session is not None:
            await self.async_stop()
            return
        store = self.hass.data.get(DOMAIN, {}).get("store")
        saved = store.get_battery() if store is not None else {}
        entity_id = str(saved.get("control_entity") or "")
        state = self.hass.states.get(entity_id) if _automatic(saved) else None
        if state is None or state.state == "unavailable":
            return
        kind = saved.get("control_kind")
        try:
            async with energy_dispatch_lock(self.hass):
                if kind == "number" and number(state.state):
                    await self._async_write_power(entity_id, 0.0)
                elif kind == "switch" and state.state == "on":
                    await async_battery_call(
                        self.hass,
                        entity_id.split(".", 1)[0],
                        "turn_off",
                        {"entity_id": entity_id},
                    )
                elif kind == "select" and state.state in (
                    saved.get("charge_option"),
                    saved.get("discharge_option"),
                    saved.get("idle_option"),
                ):
                    # Also out of its rest: nobody would wake it up any more.
                    option = saved.get("self_use_option") or saved.get("idle_option")
                    if option and option != state.state:
                        await self._async_write_option(entity_id, option)
        except Exception:  # noqa: BLE001 - shutting down must always finish.
            LOGGER.warning("Could not bring the battery to rest", exc_info=True)

    @callback
    def _begin(self, session: _Session) -> None:
        self._session = session
        self._status = "following"
        self._pause = None
        self._pause_changed_at = 0.0
        self._retry_at = 0.0
        self._resync = True
        if self._unsubscribe is None:
            self._unsubscribe = async_track_time_interval(
                self.hass, self._async_tick, TICK
            )

    async def _async_tick(self, _now: datetime | None = None) -> None:
        """Look at the house once and correct the battery when needed."""
        session = self._session
        if session is None or self._busy:
            return
        self._busy = True
        try:
            if not self._still_wanted(session):
                # Turned off and on again is a new try.
                self._reversed_until = 0.0
                await self.async_stop()
            elif time.monotonic() - session.renewed_at > LEASE_SECONDS:
                LOGGER.info("The battery plan is no longer applied; stopping")
                await self._async_journal(
                    session,
                    "unavailable",
                    "The planner stopped sending decisions, so the battery rests",
                )
                await self.async_stop()
            elif session.self_use_option is not None:
                await self._async_watch(session)
            else:
                await self._async_steer(session)
        finally:
            self._busy = False

    def _still_wanted(self, session: _Session) -> bool:
        """Whether the saved settings still ask for this control."""
        store = self.hass.data.get(DOMAIN, {}).get("store")
        saved = store.get_battery() if store is not None else {}
        saved = without_unusable_following(self.hass, saved)
        if (
            not _automatic(saved)
            or saved.get("control_entity") != session.entity_id
        ):
            return False
        if session.self_use_option is not None:
            wanted = saved.get("control_kind") == "select" and (
                saved.get("self_use_option") == session.self_use_option
            )
        else:
            wanted = saved.get("control_kind") == "number" and bool(
                saved.get("follow_house")
            )
        if wanted:
            # A new reserve or power limit counts right away.
            session.config = saved
            idle = saved.get("idle_option") or None
            session.idle_option = idle if idle != session.self_use_option else None
        return wanted

    async def _async_watch(self, session: _Session) -> None:
        """Pause a battery that follows by itself when it has to stand still."""
        if time.monotonic() < self._retry_at:
            return
        state = self.hass.states.get(session.entity_id)
        if state is None or state.state == "unavailable":
            # Home Assistant drops a command for it without an error.
            self._status = "battery_unavailable"
            return
        pause = self._wanted_pause(session) if session.idle_option else None
        if pause == self._pause:
            # An older problem no longer matters.
            self._show_pause()
            return
        if pause and self._pause:
            # It already stands still, only for another reason.
            self._set_pause(pause)
            return
        option = session.idle_option if pause else session.self_use_option
        async with energy_dispatch_lock(self.hass):
            if self._session is not session:
                return
            try:
                await self._async_write_option(session.entity_id, option)
            except Exception as err:  # noqa: BLE001 - report and try again.
                await self._async_failed(session, err)
                return
            self._set_pause(pause)

    async def _async_steer(self, session: _Session) -> None:
        now = time.monotonic()
        if now < self._retry_at:
            return
        config = session.config
        if self._reversed_config != config:
            # Changed settings are a new try, also when they are changed back.
            self._reversed_until = 0.0
        if now < self._reversed_until:
            await self._async_rest(session)
            return
        max_age = min(
            MAX_READING_AGE,
            max(15.0, number(config.get("grid_data_max_age"), 90.0) or 90.0),
        )
        async with energy_dispatch_lock(self.hass):
            if self._session is not session:
                return
            state = self.hass.states.get(session.entity_id)
            # A power number without a value yet simply has not been set before.
            if state is None or state.state == "unavailable":
                self._status = "battery_unavailable"
                self._resync = True
                return
            factor = power_factor(state, config)
            self._look_at_direction(config)
            self._look_at_meter(config)
            if self._resync:
                running = number(state.state, 0.0) or 0.0
                self._controller = self._new_controller(session, running * factor)
                self._resync = False
                self._forget_powers()
            # Read the meter here: waiting for the lock may have taken a while.
            reading = live_grid_reading(self.hass, config)
            if reading is None or _age_seconds(reading) > max_age:
                self._grid_w = None
                if self._status != "meter_unavailable":
                    self._status = "meter_unavailable"
                    await self._async_journal(
                        session,
                        "unavailable",
                        "The P1 meter gives no fresh reading, so the battery rests",
                    )
                if self._controller.setpoint_w:
                    await self._async_send(session, 0.0)
                    self._controller = self._new_controller(session)
                self._forget_powers()
                return
            grid_w = reading[0]
            self._grid_w = grid_w
            car_w = protected_car_power_w(self.hass)
            self._pause = "car" if car_w >= CAR_ACTIVE_W else None
            # Remember it before it changes: the headroom that is known now was
            # measured while the battery still ran at this power.
            self._setpoints.append((now, self._controller.setpoint_w))
            limits = self._limits(session, state, factor, now)
            battery = battery_power_measurement(self.hass, 30.0)
            value = self._controller.step(
                now,
                grid_w,
                reading[1].timestamp(),
                limits,
                car_w=car_w,
                solar_w=solar_power_w(self.hass),
                battery_w=battery["power_w"] if battery.get("fresh") else None,
            )
            if self._controller.checking:
                self._status = "checking"
            elif self._fuse_note == "fuse_unavailable":
                self._status = self._fuse_note
            elif self._charge_note:
                self._status = self._charge_note
            elif not self._controller.verified:
                self._status = "unverified"
            else:
                self._status = self._fuse_note or "following"
            if self._controller.verified:
                self._verified_entity = session.entity_id
                self._reversed_rest = 0.0
                if self.is_reversed(session.entity_id):
                    self._reversed_entity = None
                self._compare_sensor(battery)
            if self._controller.reversed:
                self._stop_pending = not await self._async_send(session, 0.0)
                self._controller = self._new_controller(session)
                self.found_reversed(session.entity_id, config)
                if not self._stop_pending:
                    self._status = "reversed"
                await self._async_journal(
                    session,
                    "failed",
                    "The battery seems to do the opposite of what is asked, so it rests",
                )
                return
            if value is None and now - self._sent_at >= REPEAT_SECONDS:
                value = self._controller.setpoint_w
            if value is not None:
                await self._async_send(session, value)

    async def _async_rest(self, session: _Session) -> None:
        """Keep a battery that does the opposite at 0 W."""
        async with energy_dispatch_lock(self.hass):
            if self._session is not session:
                return
            self._status = "reversed"
            state = self.hass.states.get(session.entity_id)
            if state is None or state.state == "unavailable":
                # It may come back with the power it had before.
                self._stop_pending = True
                return
            repeat = time.monotonic() - self._sent_at >= REPEAT_SECONDS
            if self._stop_pending or repeat:
                self._stop_pending = not await self._async_send(session, 0.0)

    @callback
    def found_reversed(self, entity_id: str, config: dict[str, Any]) -> None:
        """Remember a battery that does the opposite of what is asked."""
        self._verified_entity = None
        self._reversed_entity = entity_id
        self._reversed_rest = min(
            MAX_REVERSED_REST_SECONDS,
            max(REVERSED_REST_SECONDS, 2 * self._reversed_rest),
        )
        self._reversed_config = config
        self._reversed_until = time.monotonic() + self._reversed_rest
        self._resync = True
        # So its sensor was right all along.
        note_battery_sensor(self.hass, None)

    def _look_at_direction(self, config: dict[str, Any]) -> None:
        """Forget what is known when plus and minus are turned around."""
        inverted = bool(config.get("control_invert"))
        if self._inverted is not None and inverted != self._inverted:
            self._verified_entity = None
            self._reversed_entity = None
            self._resync = True
        self._inverted = inverted

    def _compare_sensor(self, battery: dict[str, Any]) -> None:
        """Notice a battery sensor that says the opposite of what was asked."""
        opposite = battery_sensor_is_opposite(
            self._controller.setpoint_w,
            battery["power_w"] if battery.get("fresh") else None,
        )
        if opposite is None:
            return
        says = self._sensor_says
        self._sensor_says = max(says, 0) + 1 if opposite else min(says, 0) - 1
        if abs(self._sensor_says) < SENSOR_READINGS:
            return
        if (
            opposite
            and not self._sensor_checked
            and battery_sensor_finding(self.hass) != SENSOR_OPPOSITE
        ):
            # Most likely the sensor is wrong. But it may also be the battery,
            # approved by accident, so the meter has to show it once more.
            note_battery_sensor(self.hass, SENSOR_UNSURE)
            self._sensor_checked = True
            self._sensor_says = 0
            self._verified_entity = None
            self._resync = True
            return
        note_battery_sensor(self.hass, SENSOR_OPPOSITE if opposite else None)

    def _look_at_meter(self, config: dict[str, Any]) -> None:
        """Check plus and minus again when another meter is chosen."""
        meter = resolve_grid_power_entity(self.hass, config)
        if not meter or meter == self._meter:
            return
        if self._meter is not None:
            self._verified_entity = None
            self._resync = True
        self._meter = meter

    def _forget_powers(self) -> None:
        """Start again: older powers say nothing about the next headroom."""
        self._setpoints.clear()
        self._fuse_limits.clear()

    def _new_controller(
        self, session: _Session, setpoint_w: float = 0.0
    ) -> FollowController:
        return FollowController(
            setpoint_w, verified=self.is_verified(session.entity_id)
        )

    def _limits(
        self, session: _Session, state: State, factor: float, now: float
    ) -> FollowLimits:
        """Combine the settings, the number itself, the fuse and the charge."""
        config = session.config
        charge = max(0.0, number(config.get("charge_power"), 0.0) or 0.0)
        discharge = max(0.0, number(config.get("max_discharge_power"), 0.0) or 0.0)
        highest = number(state.attributes.get("max"))
        lowest = number(state.attributes.get("min"))
        if factor < 0:
            highest, lowest = lowest, highest
        if highest is not None:
            charge = min(charge, max(0.0, highest * factor))
        if lowest is not None:
            discharge = min(discharge, max(0.0, -lowest * factor))
        if session.action == STORE_SOLAR:
            discharge = 0.0

        soc_state = self.hass.states.get(str(config.get("soc_sensor") or ""))
        soc = number(soc_state.state) if soc_state is not None else None
        self._charge_note = None
        # Whether the house could use the battery now.
        asked = session.action != STORE_SOLAR and self._controller.setpoint_w <= 0
        asked = asked and (self._grid_w or 0.0) > 0
        if soc is None:
            # The reserve cannot be protected without knowing the charge.
            discharge = 0.0
            self._charge_note = "charge_unknown" if asked else None
        else:
            reserve = number(config.get("reserve_soc"), 15.0) or 0.0
            # Start again a little above the reserve, so the battery does not
            # switch on and off around it.
            if soc <= reserve or (
                soc < reserve + 1 and self._controller.setpoint_w >= 0
            ):
                discharge = 0.0
                self._charge_note = "paused_for_reserve" if asked else None
            if soc >= 100:
                charge = 0.0

        if not self._controller.verified:
            charge = min(charge, UNVERIFIED_W)
            discharge = min(discharge, UNVERIFIED_W)
        self._fuse_note = None
        if config.get("grid_guard_enabled", True):
            charge_room, opposite_room = self._fuse_room(config, now)
            charge = min(charge, charge_room)
            if not self._controller.verified:
                discharge = min(discharge, opposite_room)
        step = number(state.attributes.get("step"), 1.0) or 1.0
        return FollowLimits(charge, discharge, max(1.0, step * abs(factor)))

    def _fuse_room(self, config: dict[str, Any], now: float) -> tuple[float, float]:
        """Return the power the main fuse leaves for charging.

        The second value is for a battery that may turn out to charge when it
        is asked to supply.
        """
        unlimited = (float("inf"), float("inf"))
        fuse = fuse_headroom_measurement(
            self.hass, {"grid_data_max_age": _HEADROOM_MAX_AGE}
        )
        if not fuse["entity_id"]:
            return unlimited
        if not fuse["fresh"]:
            self._fuse_limits.clear()
            if (
                self._fuse_seen
                or fuse["power_w"] is not None
                or not fuse["no_phases"]
            ):
                # The same rule as for every other command: no charging while
                # the main fuse cannot be watched.
                self._fuse_note = "fuse_unavailable"
                return 0.0, 0.0
            # A meter without phase currents never gives a value. Following only
            # stores what would go to the grid, so it can go on without one.
            self._fuse_note = "fuse_unknown"
            return unlimited
        self._fuse_seen = True
        age = float(fuse.get("age_seconds") or 0.0)
        measured = [
            value
            for moment, value in self._setpoints
            if age <= now - moment <= age + _HEADROOM_WINDOW_SECONDS
        ] or [self._setpoints[0][1]]
        margin = max(0.0, number(config.get("grid_safety_margin"), 250.0) or 0.0)
        left = float(fuse["power_w"] or 0.0) - margin
        return (
            self._fuse_limit("charge", measured, left),
            self._fuse_limit("opposite", [-value for value in measured], left),
        )

    def _fuse_limit(self, key: str, measured: list[float], left: float) -> float:
        """Return a limit that fits the headroom, whatever the battery did then.

        The lowest power is the careful answer. But right after a change the
        headroom already contains the new power, and counting from the old one
        would send the battery back to zero and up again with every reading. So
        the last limit stays for as long as the reading does not contradict it.
        """
        # Whole steps, so a few watts are not a new command every time.
        low, high = (
            max(0.0, (power + left) // _FUSE_STEP_W * _FUSE_STEP_W)
            for power in (min(measured), max(measured))
        )
        limit = min(high, max(low, self._fuse_limits.get(key, low)))
        self._fuse_limits[key] = limit
        return limit

    async def _async_send(self, session: _Session, value_w: float) -> bool:
        """Send a power. Returns whether the battery accepted it."""
        try:
            await self._async_write_power(session.entity_id, value_w, session.config)
        except Exception as err:  # noqa: BLE001 - report and try again.
            await self._async_failed(session, err)
            return False
        return True

    async def _async_write_option(self, entity_id: str, option: str) -> None:
        await async_battery_call(
            self.hass,
            "select",
            "select_option",
            {"entity_id": entity_id, "option": option},
        )

    async def _async_write_power(
        self, entity_id: str, value_w: float, config: dict[str, Any] | None = None
    ) -> None:
        factor = power_factor(self.hass.states.get(entity_id), config)
        await async_battery_call(
            self.hass,
            "number",
            "set_value",
            {
                "entity_id": entity_id,
                # Adding zero turns a negative zero into a normal one.
                "value": round(value_w / factor, 3) + 0.0,
            },
        )
        self._sent_at = time.monotonic()

    async def _async_failed(self, session: _Session, err: Exception) -> None:
        self._retry_at = time.monotonic() + RETRY_SECONDS
        self._status = "failed"
        self._resync = True
        await self._async_journal(session, "failed", str(err) or type(err).__name__)

    async def _async_journal(
        self, session: _Session, status: str, reason: str
    ) -> None:
        store = self.hass.data.get(DOMAIN, {}).get("store")
        if store is None:
            return
        try:
            await store.async_append_energy_journal(
                {
                    "kind": "execution",
                    "mode": "automatic",
                    "status": status,
                    "action": session.action,
                    "target_power_w": None,
                    "control_entity": session.entity_id,
                    "reason": reason,
                }
            )
        except Exception:  # noqa: BLE001 - a journal must never stop control.
            LOGGER.warning("Could not write the battery journal", exc_info=True)


def battery_follower(hass: HomeAssistant) -> BatteryFollower:
    """Return the one follower of this Home Assistant."""
    data = hass.data.setdefault(DOMAIN, {})
    follower = data.get("battery_follower")
    if not isinstance(follower, BatteryFollower):
        follower = data["battery_follower"] = BatteryFollower(hass)
    return follower
