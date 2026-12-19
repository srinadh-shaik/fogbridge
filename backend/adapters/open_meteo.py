"""Small, synchronous Open-Meteo forecast adapter with no credentials or retries."""

import http.client
import re
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, date, datetime
from math import isfinite
from threading import Lock
from time import monotonic
from urllib.parse import urlencode

from backend.domain.models import _assert_aware
from backend.domain.weather import (
    IST,
    MATCH_WINDOW,
    Coordinates,
    ForecastSeries,
    HourlyForecast,
    StationLocation,
    WeatherAssessment,
)

from .execution import DeadlineExceeded, Execution, Outcome, provider_lock
from .provider_http import decode_json, get

_SOURCE = "Open-Meteo (https://open-meteo.com/)"
_MAX_BYTES = 256 * 1024
_CACHE_SIZE = 64


class _ForecastError(Exception):
    """Only fixed diagnostic text may cross the provider boundary."""

    def __init__(self, message: str, cause: Outcome = Outcome.INVALID_RESPONSE) -> None:
        super().__init__(message)
        self.cause = cause


def _request(
    path: str, execution: Execution | None, start: Callable[[], None]
) -> tuple[int, bytes]:
    with get("api.open-meteo.com", path, {"Accept": "application/json"}, execution, start) as (
        response,
        read,
    ):
        if response.status != 200:
            return response.status, b""
        header = response.getheader("Content-Length")
        declared = None
        if header is not None:
            if not re.fullmatch(r"[0-9]{1,20}", header.strip(" \t")):
                raise _ForecastError("Invalid forecast length")
            declared = int(header)
            if declared > _MAX_BYTES:
                raise _ForecastError("Forecast response too large")
        body = bytearray()
        while chunk := read(min(16 * 1024, _MAX_BYTES + 1 - len(body))):
            if len(body) + len(chunk) > _MAX_BYTES:
                raise _ForecastError("Forecast response too large")
            body.extend(chunk)
        if declared is not None and len(body) != declared:
            raise _ForecastError("Incomplete forecast response")
        return response.status, bytes(body)


def _local_hour(value: str) -> datetime:
    # The response timezone is validated before any unzoned timestamp is interpreted.
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:00(?::00)?(?:\+05:30)?", value):
        raise ValueError("Invalid hourly timestamp")
    return datetime.fromisoformat(value).replace(tzinfo=IST)


def _decode(body: bytes, start: date, end: date, observed_at: datetime) -> ForecastSeries:
    try:
        doc = decode_json(body)
        if not isinstance(doc, dict) or doc.get("error"):
            raise ValueError
        if (
            doc["timezone"] not in (IST.key, "Asia/Calcutta")
            or doc.get("utc_offset_seconds", 19800) != 19800
        ):
            raise ValueError
        if "hourly_units" in doc:
            units = doc["hourly_units"]
            if (
                units["visibility"] != "m"
                or units["weather_code"] != "wmo code"
                or units["time"] != "iso8601"
            ):
                raise ValueError
        grid = Coordinates(doc["latitude"], doc["longitude"])
        hourly = doc["hourly"]
        times, distances, codes = hourly["time"], hourly["visibility"], hourly["weather_code"]
        if not all(isinstance(column, list) for column in (times, distances, codes)):
            raise ValueError
        if len(times) > 24 * ((end - start).days + 1):
            raise ValueError
        hours = []
        for stamp, distance, code in zip(times, distances, codes, strict=True):
            local = _local_hour(stamp)
            if not start <= local.date() <= end:
                raise ValueError
            if isinstance(code, float) and code.is_integer():
                code = int(code)
            hours.append(HourlyForecast(local, distance, code))
        return ForecastSeries(grid, observed_at, tuple(hours))
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        raise _ForecastError("Invalid forecast response") from None


def _utc_now() -> datetime:
    return datetime.now(UTC)


class OpenMeteoClient:
    """Cache immutable station-area forecast series by coordinates and local date range."""

    def __init__(
        self,
        *,
        ttl_seconds: float = 1800,
        request: Callable[[str], tuple[int, bytes]] | None = None,
        clock: Callable[[], float] = monotonic,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        if type(ttl_seconds) not in (int, float) or not isfinite(ttl_seconds) or ttl_seconds < 0:
            raise ValueError("Invalid forecast cache TTL")
        self._ttl = ttl_seconds
        self._request = request
        self._clock = clock
        self._now = now
        self._cache: OrderedDict[str, tuple[float, ForecastSeries]] = OrderedDict()
        self._lock = Lock()
        self.calls = 0

    def _fetch(
        self, coordinates: Coordinates, start: date, end: date, execution: Execution | None
    ) -> ForecastSeries:
        path = "/v1/forecast?" + urlencode(
            {
                "latitude": coordinates.latitude,
                "longitude": coordinates.longitude,
                "hourly": "visibility,weather_code",
                "timezone": IST.key,
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
            }
        )
        with provider_lock(self._lock, execution):
            cached = self._cache.get(path)
            if cached and self._clock() < cached[0]:
                self._cache.move_to_end(path)
                if execution:
                    execution.record("weather", Outcome.CACHE_HIT)
                return cached[1]

            def start_attempt() -> None:
                if execution:
                    execution.timeout()
                    execution.weather_attempts += 1
                self.calls += 1

            try:
                if self._request is None:
                    status, body = _request(path, execution, start_attempt)
                else:
                    start_attempt()
                    status, body = self._request(path)
            except (OSError, http.client.HTTPException, ValueError):
                if execution:
                    execution.timeout()
                raise _ForecastError("Weather provider unavailable", Outcome.TRANSPORT) from None
            if execution:
                execution.timeout()
            if status != 200:
                raise _ForecastError(
                    f"Open-Meteo HTTP {status}",
                    Outcome.RATE_LIMITED if status == 429 else Outcome.UNAVAILABLE,
                )
            if not isinstance(body, bytes) or len(body) > _MAX_BYTES:
                raise _ForecastError("Forecast response too large")
            series = _decode(body, start, end, self._now())
            if execution:
                execution.timeout()
                execution.record("weather", Outcome.SUCCESS, True)
            if self._ttl and any(hour.available for hour in series.hours):
                self._cache[path] = (self._clock() + self._ttl, series)
                self._cache.move_to_end(path)
                if len(self._cache) > _CACHE_SIZE:
                    self._cache.popitem(last=False)
            return series

    def assess(
        self,
        station: StationLocation,
        arrival_estimated_at: datetime,
        *,
        execution: Execution | None = None,
    ) -> WeatherAssessment:
        """Return local forecast guidance, preserving missing data on any provider failure."""
        _assert_aware(arrival_estimated_at, "arrival_estimated_at")
        target = arrival_estimated_at.astimezone(IST)
        # At 23:30 or later, next midnight can be the nearest available hour.
        end = (target + MATCH_WINDOW).date()
        before = execution.weather_attempts if execution else 0
        try:
            series = self._fetch(station.coordinates, target.date(), end, execution)
        except (DeadlineExceeded, _ForecastError) as exc:
            if execution:
                cause = exc.cause if isinstance(exc, _ForecastError) else Outcome.DEADLINE
                execution.record("weather", cause, execution.weather_attempts > before)
            return WeatherAssessment(
                station, target, _SOURCE, error=str(exc) or "Assessment deadline exceeded"
            )
        match = series.nearest(target)
        return WeatherAssessment(
            station,
            target,
            _SOURCE,
            match,
            series.grid,
            series.observed_at,
            error=None if match else "No usable forecast near arrival",
        )
