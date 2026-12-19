"""Small synchronous RailRadar client. No implicit retries or disk persistence."""

import http.client
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime, time, timedelta
from io import BytesIO
from threading import RLock
from time import monotonic
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from backend.adapters.railradar import HaltEstimate, read_halt
from backend.application.reconciliation import BlockHistory
from backend.domain.disruptions import Bulletin
from backend.domain.models import Leg, LegStatus

from .execution import DeadlineExceeded, Execution, Outcome, provider_lock
from .provider_http import decode_json, get
from .quota import LocalQuota, Quota, QuotaDenied, Reservation

IST = ZoneInfo("Asia/Kolkata")
_EXCEPTIONS_PATH = "/v1/trains/exceptions?type=all"
_DEFAULT_LIMIT = 2_000_000
_EXCEPTIONS_LIMIT = 10_000_000
_READ_CHUNK = 64 * 1024


class RailError(Exception):
    """Sanitized failure for the caller. Never includes response bytes or credentials."""

    def __init__(
        self, message: str, cause: Outcome = Outcome.INVALID_RESPONSE, *, attempted: bool = False
    ) -> None:
        super().__init__(message)
        self.cause = cause
        self.attempted = attempted


def _response_limit(path: str) -> int:
    return _EXCEPTIONS_LIMIT if path == _EXCEPTIONS_PATH else _DEFAULT_LIMIT


def _read_body(
    response: http.client.HTTPResponse, limit: int, read: Callable[[int], bytes]
) -> bytes | RailError:
    """Defer body errors until the client has recorded the provider quota."""
    header = response.getheader("Content-Length")
    declared = None
    if header is not None:
        digits = header.strip(" \t")
        if not re.fullmatch(r"[0-9]{1,20}", digits):
            return RailError("Invalid Content-Length")
        declared = int(digits)
        if declared > limit:
            return RailError("Response too large")

    # Probe one byte past the limit to distinguish an exact fit from overflow.
    body = BytesIO()
    while chunk := read(min(_READ_CHUNK, limit + 1 - body.tell())):
        if body.tell() + len(chunk) > limit:
            return RailError("Response too large")
        body.write(chunk)
    if declared is not None and body.tell() != declared:
        return RailError("Response length mismatch")
    return body.getvalue()


def _request(
    path: str, key: str, execution: Execution | None, start: Callable[[], None]
) -> tuple[int, bytes | RailError, str | None]:
    headers = {"Authorization": "Bearer " + key, "Accept": "application/json"}
    with get("api.railradar.in", path, headers, execution, start) as (response, read):
        remaining = response.getheader("X-RateLimit-Remaining-Month")
        try:
            body = (
                _read_body(response, _response_limit(path), read) if response.status == 200 else b""
            )
        except DeadlineExceeded:
            body = RailError("Assessment deadline exceeded", Outcome.DEADLINE)
        except (OSError, http.client.HTTPException):
            body = RailError("Provider connection unavailable", Outcome.TRANSPORT)
        return response.status, body, remaining


def _code(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch("[A-Za-z0-9]{1,10}", value):
        raise ValueError("Invalid station code")
    return value.upper()


def _number(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch("[0-9]{1,6}", value):
        raise ValueError("Expected numeric train identifier as text")
    return value


def _day(value: date) -> str:
    if type(value) is not date:
        raise ValueError("Expected a calendar date")
    return value.isoformat()


def _parse_leg(row: dict, origin: str, destination: str, boarding: date) -> Leg:
    a, b = row["from"], row["to"]
    if a["code"] != origin or b["code"] != destination:
        raise ValueError("Wrong station pair")
    if "sequence" in a or "sequence" in b:
        first, last = a.get("sequence"), b.get("sequence")
        if type(first) is not int or type(last) is not int or not 0 <= first < last:
            raise ValueError("Invalid station order")
    uid = _number(row["train"]["number"])
    start_day, end_day = a["day"], b["day"]
    if (
        type(start_day) is not int
        or type(end_day) is not int
        or not 1 <= start_day <= end_day <= 31
    ):
        raise ValueError("Invalid service days")
    start = boarding - timedelta(days=start_day - 1)
    dep = datetime.combine(boarding, time.fromisoformat(a["departure"]), IST)
    arr = datetime.combine(
        start + timedelta(days=end_day - 1), time.fromisoformat(b["arrival"]), IST
    )
    if arr <= dep:
        raise ValueError("Invalid timetable")
    return Leg(
        f"leg_{uid}_{start}_{origin}_{destination}",
        uid,
        start.isoformat(),
        origin,
        destination,
        dep,
        arr,
        dep,
        arr,
        None,
        None,
        LegStatus.UNKNOWN,
    )


class RailClient:
    """Reuse one instance per process. The local budget is not a distributed quota."""

    def __init__(
        self,
        key: str,
        *,
        budget: int = 10,
        clock: Callable[[], float] = monotonic,
        request: Callable[[str, str], tuple[int, bytes | RailError, str | None]] | None = None,
    ) -> None:
        if not key or not key.isascii() or not key.isprintable() or any(x.isspace() for x in key):
            raise ValueError("Invalid API key format")
        if type(budget) is not int or budget < 1:
            raise ValueError("Invalid request budget")
        self._key = key
        self._request = request
        self._clock = clock
        self._budget = budget
        self.attempt_limit = budget
        self._lock = RLock()
        self._cache: dict[str, tuple[float, dict]] = {}
        self.blocks = BlockHistory()
        self._quota = LocalQuota(clock=clock)
        self.calls = 0
        self.remaining: int | None = None
        self._coordinator_failed = False

    @contextmanager
    def assessment_budget(self, limit: int) -> Iterator[int]:
        """Cap additional attempts under the existing client quota. Yield the starting count."""
        if type(limit) is not int or limit < 0:
            raise ValueError("Invalid assessment budget")
        with self._lock:
            original = self._budget
            self._budget = min(original, self.calls + limit)
            try:
                yield self.calls
            finally:
                self._budget = original

    @property
    def exhausted(self) -> bool:
        """Whether another uncached request would exceed a request allowance."""
        with self._lock:
            return self.calls >= self._budget or self.remaining == 0

    def invalidate_run(self, leg: Leg, execution: Execution) -> None:
        """Discard cached tracking which conflicts with a disruption observation."""
        path = f"/v1/trains/{leg.train_uid}/live?haltsOnly=true&date={leg.service_date}"
        try:
            with provider_lock(self._lock, execution):
                self._cache.pop(path, None)
        except DeadlineExceeded:
            # History still requires reconciliation on every subsequent cache hit.
            pass

    def _fetch(self, path: str, execution: Execution | None) -> dict:
        if execution is None:
            exhausted = self.calls >= self._budget
        else:
            exhausted = execution.railway_attempts >= min(execution.budget, self.attempt_limit)
        if exhausted:
            raise RailError("Request budget exhausted", Outcome.BUDGET)
        if self._coordinator_failed or (execution and execution.coordinator_failed.is_set()):
            raise RailError("Quota authorization unavailable", Outcome.COORDINATOR_UNAVAILABLE)

        holds: list[Reservation] = []
        attempted = False
        observed = None
        limited = False
        try:
            coordinators: list[Quota] = [self._quota]
            if execution and execution.quota is not None:
                coordinators.append(execution.quota)
            for coordinator in coordinators:
                try:
                    hold = coordinator.reserve(timeout=execution.timeout() if execution else 8)
                    if not callable(getattr(hold, "finalize", None)):
                        raise ValueError
                    holds.append(hold)
                except QuotaDenied as exc:
                    message = (
                        "Rate limited. Try later."
                        if exc.cause == Outcome.RATE_LIMITED
                        else "Request budget exhausted"
                    )
                    raise RailError(message, exc.cause) from None
                except DeadlineExceeded:
                    raise
                except Exception:
                    if execution:
                        execution.timeout()
                    raise RailError(
                        "Quota authorization unavailable", Outcome.COORDINATOR_UNAVAILABLE
                    ) from None

            def start_attempt() -> None:
                nonlocal attempted
                if execution:
                    execution.timeout()
                    execution.railway_attempts += 1
                attempted = True
                self.calls += 1

            try:
                if self._request is None:
                    status, body, remaining = _request(path, self._key, execution, start_attempt)
                else:
                    start_attempt()
                    status, body, remaining = self._request(path, self._key)
            except (ValueError, TypeError):
                raise RailError("Invalid provider response") from None
            except (OSError, http.client.HTTPException):
                if execution:
                    execution.timeout()
                raise RailError("Provider connection unavailable", Outcome.TRANSPORT) from None
            if type(status) is not int or not 100 <= status <= 599:
                raise RailError("Invalid provider status")
            if isinstance(remaining, str) and re.fullmatch(r"[0-9]{1,10}", remaining):
                observed = int(remaining)
                self.remaining = (
                    observed if self.remaining is None else min(self.remaining, observed)
                )
            limited = status == 429
        finally:
            for hold in holds:
                try:
                    hold.finalize(attempted=attempted, remaining=observed, limited=limited)
                except Exception:
                    # Never retry or refund an uncertain charge. Fail closed on further misses.
                    self._coordinator_failed = True
                    if execution:
                        execution.coordinator_failed.set()
                        execution.record("quota", Outcome.COORDINATOR_UNAVAILABLE)
        if execution:
            execution.timeout()
        if status != 200:
            raise RailError(
                f"RailRadar HTTP {status}", Outcome.RATE_LIMITED if limited else Outcome.UNAVAILABLE
            )
        if isinstance(body, RailError):
            raise body
        if not isinstance(body, bytes) or len(body) > _response_limit(path):
            raise RailError("Response too large")
        try:
            doc = decode_json(body)
        except (ValueError, RecursionError):
            raise RailError("Invalid JSON") from None
        if (
            not isinstance(doc, dict)
            or doc.get("success") is not True
            or not isinstance(doc.get("data"), dict)
        ):
            raise RailError("Invalid provider envelope")
        return doc["data"]

    def _get(
        self,
        path: str,
        ttl: int,
        operation: str,
        validate: Callable[[dict], bool],
        execution: Execution | None = None,
    ) -> dict:
        before = execution.railway_attempts if execution else 0
        try:
            with provider_lock(self._lock, execution):
                now = self._clock()
                cached = self._cache.get(path)
                hit = cached is not None and cached[0] > now
                data = cached[1] if cached and hit else self._fetch(path, execution)
                # Return a private copy on hits. Cache a private copy only after validation.
                if hit:
                    data = deepcopy(data)
                try:
                    valid = validate(data)
                except RailError:
                    self._cache.pop(path, None)
                    raise
                if execution:
                    execution.timeout()
                if not valid:
                    self._cache.pop(path, None)
                elif not hit:
                    if len(self._cache) >= 64 and path not in self._cache:
                        self._cache.pop(next(iter(self._cache)))
                    try:
                        snapshot = deepcopy(data)
                    except RecursionError:
                        raise RailError("Invalid provider nesting") from None
                    if execution:
                        execution.timeout()
                    self._cache[path] = (now + ttl, snapshot)
                if execution:
                    outcome = Outcome.CACHE_HIT if hit else Outcome.SUCCESS
                    if not valid:
                        outcome = Outcome.UNRESOLVED
                    execution.record(operation, outcome, not hit)
                return data
        except (RailError, DeadlineExceeded) as exc:
            attempted = execution is not None and execution.railway_attempts > before
            error = (
                exc
                if isinstance(exc, RailError)
                else RailError("Assessment deadline exceeded", Outcome.DEADLINE)
            )
            error.attempted = attempted
            if execution:
                execution.record(operation, error.cause, attempted)
            raise error from None

    def live(
        self,
        uid: str,
        run: date | None = None,
        *,
        execution: Execution | None = None,
        validate: Callable[[dict], bool] | None = None,
    ) -> dict:
        """Fetch by origin date. Auto-detection is for the diagnostic command only."""
        query = {"haltsOnly": "true"}
        if run is not None:
            query["date"] = _day(run)

        def valid(data: dict) -> bool:
            if data.get("trainNumber") != uid or (run and data.get("startDate") != run.isoformat()):
                raise RailError("Different train run")
            if validate is not None:
                return validate(data)
            try:
                stamp = datetime.fromisoformat(data["lastUpdatedAt"])
                _day(date.fromisoformat(data["startDate"]))
                rows = data["route"]
                return (
                    stamp.utcoffset() is not None
                    and isinstance(rows, list)
                    and bool(rows)
                    and all(isinstance(row, dict) and row.get("stationCode") for row in rows)
                    and data.get("exceptions") == []
                    and data.get("isLive") is True
                )
            except (KeyError, ValueError, TypeError):
                return False

        return self._get(
            f"/v1/trains/{_number(uid)}/live?" + urlencode(query), 60, "tracking", valid, execution
        )

    def prediction(
        self,
        uid: str,
        run: date,
        station: str,
        event: str,
        *,
        sequence: int | None = None,
        now: datetime | None = None,
    ) -> HaltEstimate:
        """Require a fresh upcoming prediction. Refer any run exception to review."""
        _day(run)
        code = _code(station)
        if event not in ("Arrival", "Departure"):
            raise ValueError("Invalid event")

        estimate = None

        def valid(data: dict) -> bool:
            nonlocal estimate
            if data.get("exceptions") != []:
                raise RailError("Disruption status requires review")
            try:
                estimate = read_halt(
                    data,
                    uid,
                    run.isoformat(),
                    code,
                    event,
                    now=now or datetime.now(IST),
                    sequence=sequence,
                )
            except (TypeError, ValueError, AttributeError, OverflowError):
                raise RailError("No usable current station prediction") from None
            return True

        self.live(uid, run, validate=valid)
        assert estimate is not None
        return estimate

    def schedule(self, uid: str) -> dict:
        """Return halts-only schedule metadata, separate from live observations."""

        def valid(data: dict) -> bool:
            if (
                not isinstance(data.get("train"), dict)
                or data["train"].get("number") != uid
                or not isinstance(data.get("route"), list)
            ):
                raise RailError("Invalid schedule")
            return bool(data["route"]) and all(
                isinstance(row, dict) and row.get("stationCode") for row in data["route"]
            )

        return self._get(f"/v1/trains/{_number(uid)}?haltsOnly=true", 1800, "schedule", valid)

    def between(
        self, origin: str, destination: str, boarding: date, *, execution: Execution | None = None
    ) -> list[Leg]:
        """Get scheduled direct legs for a boarding date. No operational clearance implied."""
        a, b = _code(origin), _code(destination)
        if a == b:
            raise ValueError("Stations must differ")
        query = urlencode({"date": _day(boarding), "byCity": "false", "live": "false"})
        legs: list[Leg] = []

        def valid(data: dict) -> bool:
            rows = data.get("trains")
            if not isinstance(rows, list):
                raise RailError("Missing train list")
            try:
                legs.extend(_parse_leg(r, a, b, boarding) for r in rows)
            except (KeyError, TypeError, ValueError, OverflowError):
                raise RailError("Incomplete timetable. Verify with provider.") from None
            return True

        self._get(f"/v1/trains/between/{a}/{b}?" + query, 600, "timetable", valid, execution)
        return sorted(legs, key=lambda leg: leg.departure_scheduled_at)

    def _bulletin(
        self, execution: Execution | None, now: datetime | None
    ) -> tuple[dict, Bulletin | None]:
        from .rail_alerts import parse_bulletin

        feed = None

        def valid(data: dict) -> bool:
            nonlocal feed
            try:
                feed = parse_bulletin(data)
            except RailError:
                if execution:
                    raise
                return False
            return feed.complete and (
                now is None or timedelta(0) <= now - feed.observed_at <= timedelta(minutes=15)
            )

        data = self._get(_EXCEPTIONS_PATH, 60, "bulletin", valid, execution)
        return data, feed

    def exceptions(self) -> dict:
        """Return raw diagnostic data. Only complete, validated snapshots enter the cache."""
        return self._bulletin(None, None)[0]

    def bulletin(self, execution: Execution, now: datetime) -> Bulletin:
        """Decode once, rechecking freshness for each assessment."""
        _, feed = self._bulletin(execution, now)
        assert feed is not None
        return feed
