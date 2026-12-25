"""Checks on the P1 meter whether a positive power really charges the battery.

The battery rests for a minute a few times. Two explanations are compared: with
the right sign the house itself stays calm, with the wrong sign the house seems
to jump along with the battery, twice as far. An oven, a kettle or a cloud makes
the house jump in both explanations, so then nothing is decided and the check
starts again later.
"""

from __future__ import annotations

from collections import deque
import random

from .const import LOGGER

# Only the last observations count, one every half a minute while the battery
# runs. A check starts after the house was calm for that long.
OBSERVATIONS = 6
OBSERVE_SECONDS = 30.0
# What the meter shows is averaged, so an induction hob does not matter. A slow
# battery on a slow meter needs the rest of the minute to get there.
AVERAGE_SECONDS = 25.0
SETTLE_SECONDS = 60.0
# Every rest and every run gets a random extra time, or an oven that switches in
# the same rhythm would look like the battery.
REST_SECONDS = (60.0, 90.0)
RUN_SECONDS = (90.0, 150.0)
# One explanation has to leave the house this much calmer than the other. These
# are squares, so eight means almost three times as calm.
CLEAR_FACTOR = 8.0
# Stopping and starting both count as a change. Stopping a good battery for
# nothing is worse than finding a swapped one a few minutes later. Approving a
# swapped one is worse still, but needs both a swapped battery and a house that
# switches all the time. Eight for that too would make every evening wait longer.
CHANGES_TO_APPROVE = 6
CHANGES_TO_REJECT = 8
LEAST_POWER_W = 150.0
# After every check without a decision the next one waits twice as long.
RETRY_SECONDS = 240.0
MAX_RETRY_SECONDS = 1800.0
# After a longer time without the battery the house itself is different.
MAX_GAP_SECONDS = 300.0


class SignCheck:
    """Find out whether the battery does what is asked, or the opposite."""

    def __init__(self, *, verified: bool = False) -> None:
        self.verified = verified
        self.reversed = False
        self._recent: deque[tuple[float, float, float]] = deque()
        self._running_since: float | None = None
        self._resting_since: float | None = None
        self._observe_at = 0.0
        self._next_check_at = 0.0
        self._retries = 0
        self._rest_seconds = random.uniform(*REST_SECONDS)
        self._run_seconds = random.uniform(*RUN_SECONDS)
        self._start_again()

    def _start_again(self) -> None:
        # How much the house changed between two observations, squared: when
        # positive charges, and when it is the other way around.
        self._house: deque[tuple[float, float]] = deque(maxlen=OBSERVATIONS)
        self._last: tuple[float, float, float] | None = None
        self._changes = 0

    @property
    def resting(self) -> bool:
        """Whether the battery has to rest for the check now."""
        return self._resting_since is not None

    def step(self, now: float, grid_w: float, power_w: float) -> bool:
        """Look at a new reading. Returns whether the battery has to rest.

        Grid power is positive for import, battery power is what was asked and
        positive for charging.
        """
        self._recent.append((now, grid_w, power_w))
        while now - self._recent[0][0] > AVERAGE_SECONDS:
            self._recent.popleft()
        if self._resting_since is not None:
            if now - self._resting_since < self._rest_seconds:
                return True
            self._resting_since = None
            self._running_since = None
            self._rest_seconds = random.uniform(*REST_SECONDS)
            self._run_seconds = random.uniform(*RUN_SECONDS)
            self._changes += 1
            self._observe(now)
            self._decide(now)
            return False
        if not power_w:
            self._running_since = None
            return False
        if self._running_since is None:
            self._running_since = now
            self._observe_at = now + SETTLE_SECONDS
        if now < self._observe_at:
            return False
        self._observe_at = now + OBSERVE_SECONDS
        started = self._changes > 0
        if started and self._changes % 2:
            # Running again after the rest is a change too.
            self._changes += 1
        self._observe(now)
        if started:
            self._decide(now)
            if self.verified or self.reversed:
                return False
        if (
            now >= self._next_check_at
            and now - self._running_since >= self._run_seconds
            and (self._changes > 0 or self._is_calm())
        ):
            self._resting_since = now
        return self.resting

    def _average(self) -> tuple[float, float]:
        count = len(self._recent)
        return (
            sum(item[1] for item in self._recent) / count,
            sum(item[2] for item in self._recent) / count,
        )

    def _observe(self, now: float) -> None:
        if self._last is not None and now - self._last[0] > MAX_GAP_SECONDS:
            self._start_again()
        grid, power = self._average()
        if self._last is not None:
            grid_change, power_change = grid - self._last[1], power - self._last[2]
            self._house.append(
                (
                    (grid_change - power_change) ** 2,
                    (grid_change + power_change) ** 2,
                )
            )
        self._last = (now, grid, power)

    def _totals(self) -> tuple[float, float]:
        return sum(item[0] for item in self._house), sum(
            item[1] for item in self._house
        )

    def _is_calm(self) -> bool:
        """Whether a rest of the battery would stand out in this house."""
        _grid, power = self._average()
        return (
            len(self._house) == OBSERVATIONS
            and abs(power) >= LEAST_POWER_W
            and min(self._totals()) * CLEAR_FACTOR <= power**2
        )

    def _decide(self, now: float) -> None:
        right, wrong = self._totals()
        if max(right, wrong) < CLEAR_FACTOR * min(right, wrong):
            # The house changed, or the battery is full, empty or silent.
            wait = min(MAX_RETRY_SECONDS, RETRY_SECONDS * 2**self._retries)
            LOGGER.debug(
                "Check of plus and minus is unclear after %d changes: the house "
                "changed %.0f W if they are right and %.0f W if they are swapped. "
                "Trying again after %.0f s",
                self._changes,
                right**0.5,
                wrong**0.5,
                wait,
            )
            self._start_again()
            self._next_check_at = now + wait
            self._retries = min(self._retries + 1, 10)
        elif right < wrong:
            self.verified = self._changes >= CHANGES_TO_APPROVE
        else:
            self.reversed = self._changes >= CHANGES_TO_REJECT
