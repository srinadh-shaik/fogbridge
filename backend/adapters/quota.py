"""Railway authorization for one provider account. No implicit monthly reset."""

from collections import deque
from collections.abc import Callable
from threading import Lock
from time import monotonic
from typing import Protocol

from .execution import Outcome


class QuotaDenied(Exception):
    """A definitive restriction, separate from inability to reach the coordinator."""

    def __init__(self, cause: Outcome) -> None:
        super().__init__(cause.value)
        self.cause = cause


class Reservation(Protocol):
    """An atomic hold. A lost finalization must never imply a refund."""

    def finalize(self, *, attempted: bool, remaining: int | None, limited: bool) -> None:
        """Release only an unused hold, otherwise settle it and reconcile observations."""
        ...


class Quota(Protocol):
    """Inject one coordinator per account, shared across its restricted invocations."""

    def reserve(self, *, timeout: float) -> Reservation:
        """Atomically hold one attempt or raise QuotaDenied or a coordinator error."""
        ...


class LocalQuota:
    """Thread-safe, process-local reference implementation for one quota period.

    An optional server cap is independent of the provider's monthly observation.
    Outstanding holds count against both. Missing metadata never replenishes either.
    Replace the coordinator only on an independently authorized period change.
    """

    def __init__(
        self, allowance: int | None = None, *, clock: Callable[[], float] = monotonic
    ) -> None:
        if allowance is not None and (type(allowance) is not int or allowance < 0):
            raise ValueError("Invalid shared allowance")
        self._clock = clock
        self._lock = Lock()
        self._allowance = allowance
        self._monthly: int | None = None
        self._reported_zero = False
        self._pending = 0
        self._recent: deque[float] = deque()
        self._blocked_until = float("-inf")

    def reserve(self, *, timeout: float) -> Reservation:
        """Reserve without sleeping for a cooldown or holding a lock during I/O."""
        if timeout <= 0 or not self._lock.acquire(timeout=timeout):
            raise TimeoutError
        try:
            now = self._clock()
            while self._recent and now - self._recent[0] >= 60:
                self._recent.popleft()
            if self._reported_zero:
                raise QuotaDenied(Outcome.MONTHLY)
            if self._monthly is not None and self._monthly <= self._pending:
                # Pending/estimated consumption cannot prove the account reached zero.
                raise QuotaDenied(Outcome.SHARED_EXHAUSTED)
            if self._allowance is not None and self._allowance <= self._pending:
                raise QuotaDenied(Outcome.SHARED_EXHAUSTED)
            if now < self._blocked_until or len(self._recent) + self._pending >= 30:
                raise QuotaDenied(Outcome.RATE_LIMITED)
            self._pending += 1
            return _Hold(self, now)
        finally:
            self._lock.release()


class _Hold:
    def __init__(self, owner: LocalQuota, start: float) -> None:
        self.owner = owner
        self.start = start
        self.done = False

    def finalize(self, *, attempted: bool, remaining: int | None, limited: bool) -> None:
        """Settle exactly once, even if two callers finalize the same reservation."""
        owner = self.owner
        with owner._lock:
            if self.done:
                return
            self.done = True
            owner._pending -= 1
            if not attempted:
                return
            if owner._allowance is not None:
                owner._allowance -= 1
            if owner._monthly is not None:
                owner._monthly = max(0, owner._monthly - 1)
            if remaining == 0:
                owner._reported_zero = True
            if remaining is not None:
                owner._monthly = (
                    remaining if owner._monthly is None else min(owner._monthly, remaining)
                )
            # Completions may be out of order. Keep the rolling window ordered.
            owner._recent.append(self.start)
            if len(owner._recent) > 1 and owner._recent[-2] > self.start:
                owner._recent = deque(sorted(owner._recent))
            if limited:
                owner._blocked_until = owner._clock() + 60
