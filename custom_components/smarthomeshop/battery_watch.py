"""Keep an eye on a battery that charges or sells at a fixed power.

The planner decides once every five minutes. In between somebody can turn on
the oven, or turn off the automation that repeats the decision. So the main
fuse is checked every few seconds while the battery runs, and a charge or a
sale from the plan never outlives that plan.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import time

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval

from .const import DOMAIN, LOGGER
from .energy_guard import battery_is_away, fixed_command

TICK = timedelta(seconds=5)
# A battery needs a moment to reach a new power, and the room on the main fuse
# is refreshed every 30 seconds. Before that the meter tells nothing new.
SETTLE_SECONDS = 45.0
# A few watts too much is not worth a new command.
SMALLEST_W = 100.0
SMALLEST_PART = 0.05


@dataclass
class _Command:
    """One fixed command that the battery is carrying out."""

    power_w: float
    sent_at: float
    # Until then the meter does not show the whole command.
    settled_at: float
    # What fits now, with the same sign as the command.
    allowed_w: Callable[[], float]
    # Decide again, with less power or none at all.
    again: Callable[[], Awaitable[None]]
    # Whether the plan stopped asking for it, and what to do then.
    outdated: Callable[[float], bool]
    finish: Callable[[], Awaitable[None]]


class FixedPowerWatch:
    """Look every few seconds whether a fixed command still fits."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._command: _Command | None = None
        self._unsubscribe = None
        self._busy = False

    @callback
    def start(
        self,
        power_w: float,
        *,
        allowed_w: Callable[[], float],
        again: Callable[[], Awaitable[None]],
        outdated: Callable[[float], bool],
        finish: Callable[[], Awaitable[None]],
    ) -> None:
        """Watch a command from now on. Repeating it does not start over."""
        now = time.monotonic()
        settled_at = now + SETTLE_SECONDS
        running = self._command
        if running is not None and abs(running.power_w - power_w) < 1:
            settled_at = min(settled_at, max(running.settled_at, now))
        self._command = _Command(
            power_w, now, settled_at, allowed_w, again, outdated, finish
        )
        if self._unsubscribe is None:
            self._unsubscribe = async_track_time_interval(
                self.hass, self._async_tick, TICK
            )

    @callback
    def stop(self) -> None:
        """There is no fixed command any more."""
        self._command = None
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    async def _async_tick(self, _now: datetime | None = None) -> None:
        command = self._command
        now = time.monotonic()
        if command is None or self._busy or now < command.settled_at:
            return
        if battery_is_away(self.hass):
            # Nothing can be sent now, and the command goes on when it is back.
            return
        running = fixed_command(self.hass, max_age=None)
        if not running:
            # Somebody set the battery to something else.
            self.stop()
            return
        # Without this an old command would count as over, and the battery as a
        # part of the house.
        running["seen_at"] = datetime.now(UTC).isoformat()
        self._busy = True
        try:
            if command.outdated(now - command.sent_at):
                await command.finish()
                return
            room = abs(command.power_w) - abs(command.allowed_w())
            if room > max(SMALLEST_W, SMALLEST_PART * abs(command.power_w)):
                # Tried again a little later when the battery refuses it.
                command.settled_at = now + SETTLE_SECONDS
                await command.again()
        except Exception:  # noqa: BLE001 - the next round tries again.
            command.settled_at = now + SETTLE_SECONDS
            LOGGER.warning("Could not turn down the battery", exc_info=True)
        finally:
            self._busy = False


def fixed_power_watch(hass: HomeAssistant) -> FixedPowerWatch:
    """Return the one watch of this Home Assistant."""
    data = hass.data.setdefault(DOMAIN, {})
    watch = data.get("battery_watch")
    if not isinstance(watch, FixedPowerWatch):
        watch = data["battery_watch"] = FixedPowerWatch(hass)
    return watch
