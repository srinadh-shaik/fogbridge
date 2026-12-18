"""Small, synchronous Open-Meteo forecast adapter with no credentials or retries."""

import http.client
import json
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

_SOURCE = "Open-Meteo (https://open-meteo.com/)"
_MAX_BYTES = 256 * 1024
_CACHE_SIZE = 64


class _ForecastError(Exception):
    """Only fixed diagnostic text may cross the provider boundary."""


def _request(path: str) -> tuple[int, bytes]:
    conn = http.client.HTTPSConnection("api.open-meteo.com", timeout=8)
    try:
        conn.request("GET", path, headers={"Accept": "application/json"})
        with conn.getresponse() as response:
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
            while chunk := response.read(min(16 * 1024, _MAX_BYTES + 1 - len(body))):
                if len(body) + len(chunk) > _MAX_BYTES:
                    raise _ForecastError("Forecast response too large")
                body.extend(chunk)
            if declared is not None and len(body) != declared:
                raise _ForecastError("Incomplete forecast response")
            return response.status, bytes(body)
    finally:
        conn.close()


def _local_hour(value: str) -> datetime:
    # The response timezone is validated before any unzoned timestamp is interpreted.
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:00(?::00)?(?:\+05:30)?", value):
        raise ValueError("Invalid hourly timestamp")
    return datetime.fromisoformat(value).replace(tzinfo=IST)


def _decode(body: bytes, start: date, end: date, observed_at: datetime) -> ForecastSeries:
    try:
        doc = json.loads(body)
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
        request: Callable[[str], tuple[int, bytes]] = _request,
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

    def _fetch(self, coordinates: Coordinates, start: date, end: date) -> ForecastSeries:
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
        with self._lock:
            cached = self._cache.get(path)
            if cached and self._clock() < cached[0]:
                self._cache.move_to_end(path)
                return cached[1]
            self.calls += 1
            try:
                status, body = self._request(path)
            except (OSError, http.client.HTTPException, ValueError):
                raise _ForecastError("Weather provider unavailable") from None
            if status != 200:
                raise _ForecastError(f"Open-Meteo HTTP {status}")
            if len(body) > _MAX_BYTES:
                raise _ForecastError("Forecast response too large")
            series = _decode(body, start, end, self._now())
            if self._ttl and any(hour.available for hour in series.hours):
                self._cache[path] = (self._clock() + self._ttl, series)
                self._cache.move_to_end(path)
                if len(self._cache) > _CACHE_SIZE:
                    self._cache.popitem(last=False)
            return series

    def assess(self, station: StationLocation, arrival_estimated_at: datetime) -> WeatherAssessment:
        """Return local forecast guidance, preserving missing data on any provider failure."""
        _assert_aware(arrival_estimated_at, "arrival_estimated_at")
        target = arrival_estimated_at.astimezone(IST)
        # At 23:30 or later, next midnight can be the nearest available hour.
        end = (target + MATCH_WINDOW).date()
        try:
            series = self._fetch(station.coordinates, target.date(), end)
        except _ForecastError as exc:
            return WeatherAssessment(station, target, _SOURCE, error=str(exc))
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
