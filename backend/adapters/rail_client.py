"""Small synchronous RailRadar client. No implicit retries or disk persistence."""

import http.client
import json
import re
from collections import deque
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
from backend.domain.models import Leg, LegStatus

IST = ZoneInfo("Asia/Kolkata")
_EXCEPTIONS_PATH = "/v1/trains/exceptions?type=all"
_DEFAULT_LIMIT = 2_000_000
_EXCEPTIONS_LIMIT = 10_000_000
_READ_CHUNK = 64 * 1024


class RailError(Exception):
    """Sanitized failure for the caller. Never includes response bytes or credentials."""


def _response_limit(path: str) -> int:
    return _EXCEPTIONS_LIMIT if path == _EXCEPTIONS_PATH else _DEFAULT_LIMIT


def _read_body(response: http.client.HTTPResponse, limit: int) -> bytes | RailError:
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
    while chunk := response.read(min(_READ_CHUNK, limit + 1 - body.tell())):
        if body.tell() + len(chunk) > limit:
            return RailError("Response too large")
        body.write(chunk)
    if declared is not None and body.tell() != declared:
        return RailError("Response length mismatch")
    return body.getvalue()


def _request(path: str, key: str) -> tuple[int, bytes | RailError, str | None]:
    conn = http.client.HTTPSConnection("api.railradar.in", timeout=8)
    try:
        conn.request(
            "GET", path, headers={"Authorization": "Bearer " + key, "Accept": "application/json"}
        )
        with conn.getresponse() as response:
            remaining = response.getheader("X-RateLimit-Remaining-Month")
            body = _read_body(response, _response_limit(path)) if response.status == 200 else b""
            return response.status, body, remaining
    finally:
        conn.close()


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
        request: Callable[[str, str], tuple[int, bytes | RailError, str | None]] = _request,
    ) -> None:
        if not key or not key.isascii() or not key.isprintable() or any(x.isspace() for x in key):
            raise ValueError("Invalid API key format")
        if type(budget) is not int or budget < 1:
            raise ValueError("Invalid request budget")
        self._key = key
        self._request = request
        self._clock = clock
        self._budget = budget
        self._lock = RLock()
        self._cache: dict[str, tuple[float, dict]] = {}
        self._recent: deque[float] = deque()
        self.calls = 0
        self.remaining: int | None = None
        self._blocked_until = 0.0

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

    def _get(self, path: str, ttl: int) -> dict:
        with self._lock:
            now = self._clock()
            if path in self._cache and self._cache[path][0] > now:
                return deepcopy(self._cache[path][1])
            while self._recent and now - self._recent[0] >= 60:
                self._recent.popleft()
            if self.exhausted:
                raise RailError("Request budget exhausted")
            if len(self._recent) >= 30 or now < self._blocked_until:
                raise RailError("Rate limited. Try later.")
            self.calls += 1
            self._recent.append(now)
            try:
                status, body, remaining = self._request(path, self._key)
            except (OSError, http.client.HTTPException):
                raise RailError("Provider connection unavailable") from None
            if remaining and re.fullmatch(r"[0-9]{1,10}", remaining):
                self.remaining = int(remaining)
            if status == 429:
                self._blocked_until = now + 60
            if status != 200:
                raise RailError(f"RailRadar HTTP {status}")
            if isinstance(body, RailError):
                raise body
            if len(body) > _response_limit(path):
                raise RailError("Response too large")
            try:
                doc = json.loads(body)
            except (ValueError, RecursionError):
                raise RailError("Invalid JSON") from None
            if (
                not isinstance(doc, dict)
                or doc.get("success") is not True
                or not isinstance(doc.get("data"), dict)
            ):
                raise RailError("Invalid provider envelope")
            data = doc["data"]
            if len(self._cache) >= 64:
                self._cache.pop(next(iter(self._cache)))
            self._cache[path] = (now + ttl, deepcopy(data))
            return data

    def live(self, uid: str, run: date | None = None) -> dict:
        """Fetch by origin date. Auto-detection is for the diagnostic command only."""
        query = {"haltsOnly": "true"}
        if run is not None:
            query["date"] = _day(run)
        data = self._get(f"/v1/trains/{_number(uid)}/live?" + urlencode(query), 60)
        if data.get("trainNumber") != uid or (run and data.get("startDate") != run.isoformat()):
            raise RailError("Different train run")
        return data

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
        data = self.live(uid, run)
        if data.get("exceptions") != []:
            raise RailError("Disruption status requires review")
        try:
            return read_halt(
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

    def schedule(self, uid: str) -> dict:
        """Return halts-only schedule metadata, separate from live observations."""
        data = self._get(f"/v1/trains/{_number(uid)}?haltsOnly=true", 1800)
        if (
            not isinstance(data.get("train"), dict)
            or data["train"].get("number") != uid
            or not isinstance(data.get("route"), list)
        ):
            raise RailError("Invalid schedule")
        return data

    def between(self, origin: str, destination: str, boarding: date) -> list[Leg]:
        """Get scheduled direct legs for a boarding date. No operational clearance implied."""
        a, b = _code(origin), _code(destination)
        if a == b:
            raise ValueError("Stations must differ")
        query = urlencode({"date": _day(boarding), "byCity": "false", "live": "false"})
        data = self._get(f"/v1/trains/between/{a}/{b}?" + query, 600)
        rows = data.get("trains")
        if not isinstance(rows, list):
            raise RailError("Missing train list")
        try:
            legs = [_parse_leg(r, a, b, boarding) for r in rows]
        except (KeyError, TypeError, ValueError, OverflowError):
            raise RailError("Incomplete timetable. Verify with provider.") from None
        return sorted(legs, key=lambda leg: leg.departure_scheduled_at)

    def exceptions(self) -> dict:
        """Reuse one active exceptions feed per minute per client."""
        return self._get(_EXCEPTIONS_PATH, 60)
