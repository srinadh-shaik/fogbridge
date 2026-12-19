"""Request-local scheduling and safe diagnostics for synchronous live assessments."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum, auto
from math import isfinite
from threading import Event, Lock, RLock
from time import monotonic
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .quota import Quota

_LOG = logging.getLogger(__name__)


class Outcome(StrEnum):
    """Fixed internal causes. Only selected causes have passenger mappings."""

    NOT_REQUESTED = auto()
    NOT_CONFIGURED = auto()
    DISABLED = auto()
    CACHE_HIT = auto()
    SUCCESS = auto()
    BUDGET = auto()
    RATE_LIMITED = auto()
    MONTHLY = auto()
    SHARED_EXHAUSTED = auto()
    COORDINATOR_UNAVAILABLE = auto()
    DEADLINE = auto()
    TRANSPORT = auto()
    INVALID_RESPONSE = auto()
    UNAVAILABLE = auto()
    UNRESOLVED = auto()


class DeadlineExceeded(Exception):
    """Insufficient time to start or continue provider work."""


@dataclass(frozen=True)
class Operation:
    """One decision or retrieval, without journey or provider payload data."""

    name: str
    outcome: Outcome
    attempted: bool = False


class Execution:
    """One assessment's monotonic work window and network counters.

    The response reserve is deducted from the smaller of the configured total
    and the runtime allowance. No state from this object belongs in a warm cache.
    """

    def __init__(
        self,
        *,
        budget: int = 8,
        clock: Callable[[], float] = monotonic,
        seconds: float = 28,
        reserve: float = 4,
        optional_minimum: float = 0.25,
        runtime: object = None,
        quota: Quota | None = None,
        coordinator_failed: Event | None = None,
    ) -> None:
        if type(budget) is not int or budget < 0:
            raise ValueError("Invalid attempt budget")
        for value in (seconds, reserve, optional_minimum):
            if type(value) not in (int, float) or not isfinite(value) or value < 0:
                raise ValueError("Invalid execution window")
        self.clock = clock
        self.started = clock()
        remaining = getattr(runtime, "get_remaining_time_in_millis", None)
        if callable(remaining):
            try:
                millis = remaining()
                if type(millis) not in (int, float) or not isfinite(millis):
                    raise ValueError
                seconds = min(seconds, millis / 1000)
            except Exception:
                seconds = 0
        self.reserve = reserve
        self.optional_minimum = optional_minimum
        self.deadline = self.started + max(0, seconds - reserve)
        self.budget = budget
        self.railway_attempts = 0
        self.weather_attempts = 0
        self.operations: list[Operation] = []
        self.quota = quota
        self.coordinator_failed = coordinator_failed or Event()

    @property
    def remaining(self) -> float:
        """Return the remaining provider window in seconds."""
        return max(0.0, self.deadline - self.clock())

    @property
    def can_start_optional(self) -> bool:
        """Keep the final slice of work time for processing evidence already obtained."""
        return self.remaining > self.optional_minimum

    def timeout(self, ceiling: float = 8) -> float:
        """Check for expiry before each potentially blocking step."""
        seconds = min(ceiling, self.remaining)
        if seconds <= 0:
            raise DeadlineExceeded
        return seconds

    def record(self, name: str, outcome: Outcome, attempted: bool = False) -> None:
        """Record an operation using fixed labels only."""
        self.operations.append(Operation(name, outcome, attempted))

    def report(self) -> None:
        """Emit only aggregate metadata. Logging failures must leave the result intact."""
        try:
            _LOG.info(
                "Live assessment",
                extra={
                    "duration_ms": round((self.clock() - self.started) * 1000),
                    "railway_attempts": self.railway_attempts,
                    "weather_attempts": self.weather_attempts,
                    "operations": dict(Counter(op.name for op in self.operations)),
                    "outcomes": dict(Counter(op.outcome.value for op in self.operations)),
                    "failed_attempts": sum(
                        op.attempted and op.outcome not in (Outcome.SUCCESS, Outcome.UNRESOLVED)
                        for op in self.operations
                    ),
                },
            )
        except Exception:
            pass


@contextmanager
def provider_lock(lock: Lock | RLock, execution: Execution | None) -> Iterator[None]:
    """Include contention for a shared client in the work window."""
    if execution is None:
        with lock:
            yield
        return
    if not lock.acquire(timeout=execution.timeout()):
        raise DeadlineExceeded
    try:
        execution.timeout()
        yield
    finally:
        lock.release()
