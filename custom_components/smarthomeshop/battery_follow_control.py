"""Pure control logic that makes a battery follow the house on a P1 reading.

The controller has no Home Assistant imports. It receives grid readings and
returns the next battery power, so its stability can be tested against a
simulated house, meter and battery.

A meter and a battery both answer with a delay, and that delay is different in
every home. A controller that corrects again before the last command shows up
on the meter corrects twice, and the battery starts swinging between charging
and discharging. So every command is followed on the meter until it has
arrived, and only then does the next correction count.

Some houses never come to rest: an induction hob switches every ten seconds.
Chasing every pulse means hundreds of commands an hour, and the battery is
always a moment late, so much of its energy ends up on the grid. After a busy
spell the controller follows the steady part of the house until it is quiet.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from .battery_follow_check import SignCheck

# Part of the measured error that is corrected in one step.
GAIN = 0.8
# A command has arrived when this part of it is visible on the meter.
ARRIVED = 0.7
# How long a command may take to arrive before the controller stops waiting
# for it. It starts careful and learns how fast this battery really answers.
MAX_WAIT_SECONDS = 60.0
MIN_WAIT_SECONDS = 15.0
# Grid power within this band is good enough. Correcting it would only wear
# the battery electronics and fill the bus with commands.
DEADBAND_W = 40.0
# A battery switches a relay or inverter bridge when it changes direction.
# It rests this long at zero first, so a passing cloud does not make it flap.
REVERSE_SECONDS = 20.0
# Every recent change of direction makes the next rest longer, up to this
# long. A small power is never worth a quick change of direction.
MAX_REVERSE_SECONDS = 120.0
REVERSE_WINDOW_SECONDS = 1800.0
SMALL_POWER_W = 150.0
# This many commands in ten minutes is a restless house. From then on the
# battery only follows what the house needs, or has left over, for three
# quarters of the last minute. That ends after two minutes with little change.
BUSY_WINDOW_SECONDS = 600.0
BUSY_COMMANDS = 40
STEADY_SECONDS = 60.0
STEADY_STEP_SECONDS = 20.0
STEADY_DEADBAND_W = 100.0
QUIET_SPREAD_W = 300.0
# When the battery measurably does something else for this long, the next step
# starts from what it really does instead of from the last command.
MISMATCH_SECONDS = 60.0


@dataclass(frozen=True)
class FollowLimits:
    """What the battery may do at this moment."""

    max_charge_w: float
    max_discharge_w: float
    step_w: float = 1.0


class FollowController:
    """Steer the battery so the meter stays close to the wanted grid power."""

    def __init__(self, setpoint_w: float = 0.0, *, verified: bool = False) -> None:
        self.setpoint_w = float(setpoint_w)
        self._check = SignCheck(verified=verified)
        self._reading_at: float | None = None
        # The part of earlier commands that the meter does not show yet.
        self._pending_w = 0.0
        self._pending_grid_w = 0.0
        self._pending_since = 0.0
        self._answer_seconds: float | None = None
        self._resting_since: float | None = None
        self._last_direction = _sign(setpoint_w)
        self._mismatch_since: float | None = None
        self._commands: deque[float] = deque()
        self._reversals: deque[float] = deque()
        self._loads: deque[tuple[float, float]] = deque()
        self._restless = False
        self._changed_at = 0.0
        self._solar_w = 0.0

    @property
    def verified(self) -> bool:
        """Whether the meter has shown that positive really charges."""
        return self._check.verified

    @property
    def checking(self) -> bool:
        """Whether the battery rests to check its plus and minus."""
        return self._check.resting

    @property
    def reversed(self) -> bool:
        """Whether the battery does the opposite of what is asked."""
        return self._check.reversed

    def step(
        self,
        now: float,
        grid_w: float,
        reading_at: float,
        limits: FollowLimits,
        *,
        car_w: float = 0.0,
        solar_w: float | None = None,
        battery_w: float | None = None,
    ) -> float | None:
        """Return a new battery power in watts, or None to leave it alone.

        Grid power is positive for import, battery power is positive for
        charging. ``car_w`` is the power of a car that may not be charged from
        the battery. Whatever the sun does not cover of it stays on the grid.
        ``solar_w`` helps to check plus and minus while clouds pass.
        """
        low, high = -max(0.0, limits.max_discharge_w), max(0.0, limits.max_charge_w)
        clamped = min(high, max(low, self.setpoint_w))
        if abs(clamped - self.setpoint_w) >= 1:
            # A limit moved below the running power. That never waits.
            return self._command(now, clamped, grid_w)

        if self._reading_at is not None and reading_at <= self._reading_at:
            return None
        self._reading_at = reading_at
        if solar_w is not None:
            # A sensor that is gone for a moment is not a cloud.
            self._solar_w = solar_w
        if not self.verified:
            rested = self.checking
            if self._check.step(now, grid_w - car_w + self._solar_w, self.setpoint_w):
                return self._command(now, 0.0, grid_w) if self.setpoint_w else None
            if rested:
                self._pending_w = 0.0
        waiting = self._still_waiting(now, grid_w)

        # What the meter will show once everything that was sent has arrived.
        settled = grid_w + self._pending_w
        error = settled - min(car_w, max(0.0, settled - self.setpoint_w))
        self._loads.append((now, error - self.setpoint_w))
        while now - self._loads[0][0] > STEADY_SECONDS:
            self._loads.popleft()
        if waiting:
            return None
        deadband = DEADBAND_W
        if self._is_restless(now):
            if now - self._pending_since < STEADY_STEP_SECONDS:
                return None
            error = self.setpoint_w + self._steady_load()
            deadband = STEADY_DEADBAND_W
        if abs(error) <= deadband:
            self._mismatch_since = None
            return None

        step = max(1.0, limits.step_w)
        target = self._base(now, battery_w) - GAIN * error
        target = round(min(high, max(low, target)) / step) * step
        target = min(high, max(low, target))
        direction = _sign(target)
        if direction and direction == -self._last_direction:
            if self._resting_since is None:
                return self._command(now, 0.0, grid_w)
            if now - self._resting_since < self._rest_seconds(now, target):
                return None
        if target == self.setpoint_w or (
            target and abs(target - self.setpoint_w) < max(step, 10.0)
        ):
            return None
        return self._command(now, target, grid_w)

    def _is_restless(self, now: float) -> bool:
        """Whether the house changes too often to follow every change."""
        while self._commands and now - self._commands[0] > BUSY_WINDOW_SECONDS:
            self._commands.popleft()
        if max(self._last_loads) - min(self._last_loads) > QUIET_SPREAD_W:
            self._changed_at = now
        if not self._restless:
            self._restless = len(self._commands) >= BUSY_COMMANDS
        elif now - self._changed_at >= STEADY_SECONDS:
            self._restless = False
            self._commands.clear()
        return self._restless

    @property
    def _last_loads(self) -> list[float]:
        return [load for _at, load in self._loads]

    def _steady_load(self) -> float:
        """Return the part of the house that is there most of the time."""
        loads = sorted(self._last_loads)
        quarter = (len(loads) - 1) // 4
        low, high = loads[quarter], loads[-1 - quarter]
        return low if low > 0 else min(0.0, high)

    def _rest_seconds(self, now: float, target: float) -> float:
        """How long to stay at zero before changing direction."""
        while (
            self._reversals and now - self._reversals[0] > REVERSE_WINDOW_SECONDS
        ):
            self._reversals.popleft()
        if abs(target) < SMALL_POWER_W:
            return MAX_REVERSE_SECONDS
        return min(MAX_REVERSE_SECONDS, REVERSE_SECONDS * (1 + len(self._reversals)))

    def _still_waiting(self, now: float, grid_w: float) -> bool:
        """Follow the last command on the meter until it has arrived."""
        if not self._pending_w:
            return False
        moved = grid_w - self._pending_grid_w
        waited = now - self._pending_since
        answer = moved / self._pending_w
        part = min(1.0, max(0.0, answer))
        if part >= ARRIVED:
            if self._answer_seconds is None:
                self._answer_seconds = waited
            elif waited > self._answer_seconds:
                self._answer_seconds += 0.5 * (waited - self._answer_seconds)
            elif answer <= 1.3:
                # A load that happens to change along looks like a quick
                # answer, so getting faster is learned slowly.
                self._answer_seconds += 0.1 * (waited - self._answer_seconds)
            # The battery is still ramping: count the rest as on its way.
            rest = self._pending_w * (1 - part)
            self._pending_w = rest if abs(rest) > DEADBAND_W else 0.0
            self._pending_grid_w = grid_w
            return False
        patience = (
            MAX_WAIT_SECONDS
            if self._answer_seconds is None
            else min(
                MAX_WAIT_SECONDS, max(MIN_WAIT_SECONDS, 2.5 * self._answer_seconds)
            )
        )
        if waited >= patience:
            # The battery is full, empty or does not answer. The measured grid
            # power is all there is to go on.
            self._pending_w = 0.0
            return False
        # A change that the command cannot explain is the house itself. It is
        # corrected right away, on top of what is still on its way.
        low, high = min(0.0, self._pending_w), max(0.0, self._pending_w)
        unexplained = max(low - moved, moved - high, 0.0)
        return unexplained <= max(200.0, 1.5 * abs(self._pending_w))

    def _base(self, now: float, battery_w: float | None) -> float:
        """Return the power the next correction starts from."""
        if (
            battery_w is None
            or abs(battery_w - self.setpoint_w)
            <= max(150.0, abs(self.setpoint_w) * 0.25)
            # A sensor with plus and minus swapped would make it swing.
            or (battery_w * self.setpoint_w < 0 and abs(battery_w) > DEADBAND_W)
        ):
            self._mismatch_since = None
            return self.setpoint_w
        if self._mismatch_since is None:
            self._mismatch_since = now
        if now - self._mismatch_since < MISMATCH_SECONDS:
            return self.setpoint_w
        return battery_w

    def _command(self, now: float, value: float, grid_w: float) -> float:
        self._pending_w += value - self.setpoint_w
        self._pending_grid_w = grid_w
        self._pending_since = now
        self.setpoint_w = value
        self._commands.append(now)
        if value:
            if _sign(value) == -self._last_direction:
                self._reversals.append(now)
            self._last_direction = _sign(value)
            self._resting_since = None
        elif self._resting_since is None:
            self._resting_since = now
        return value


def _sign(value: float) -> int:
    return (value > 0) - (value < 0)
