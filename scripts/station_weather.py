"""Local station guidance. Never used for ranking or prediction."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from functools import lru_cache
from http.client import HTTPException, HTTPSConnection
from math import isfinite
from pathlib import Path
from time import monotonic
from urllib.parse import urlencode

from backend.domain.weather import IST, classify_fog, classify_visibility

HOSTS = {
    "current": "api.open-meteo.com",
    "archive": "historical-forecast-api.open-meteo.com",
    "forecast": "api.open-meteo.com",
}


@lru_cache(maxsize=1)
def locations():
    path = Path(__file__).resolve().parents[1] / "web/public/fog-stations.json"
    return json.loads(path.read_text(encoding="utf8"))["stations"]


def number(value):
    if type(value) in (int, float) and isfinite(value):
        return value
    return None


@lru_cache(maxsize=128)
def fetch(mode, lat, lon, day, bucket):
    """Cache successful station days in 30-minute buckets."""
    fields = "visibility,weather_code,temperature_2m,relative_humidity_2m"
    params = urlencode(
        {
            "latitude": lat,
            "longitude": lon,
            "timezone": "Asia/Kolkata",
            "start_date": day,
            "end_date": day,
            "hourly": fields,
        }
    )
    if mode == "current":
        params = urlencode(
            {"latitude": lat, "longitude": lon, "timezone": "Asia/Kolkata", "current": fields}
        )
    client = HTTPSConnection(HOSTS[mode], timeout=5)
    try:
        client.request("GET", "/v1/forecast?" + params)
        response = client.getresponse()
        if response.status != 200:
            raise ValueError("Weather unavailable")
        body = response.read(131073)
        if len(body) > 131072:
            raise ValueError("Unexpected response size")
        data = json.loads(body)
        if data.get("utc_offset_seconds") != 19800:
            raise ValueError("Unexpected time zone")
        return data, datetime.now(IST).isoformat()
    finally:
        client.close()


def decode(data, hour):
    hourly = data["hourly"]
    idx = hourly["time"].index(hour.strftime("%Y-%m-%dT%H:%M"))

    def field(key, unit):
        values = hourly.get(key)
        if data["hourly_units"].get(key) == unit and isinstance(values, list) and idx < len(values):
            return number(values[idx])
        return None

    visibility = field("visibility", "m")
    code = field("weather_code", "wmo code")
    humidity = field("relative_humidity_2m", "%")
    return {
        "visibility": visibility if visibility is not None and visibility >= 0 else None,
        "code": code if type(code) is int and 0 <= code <= 99 else None,
        "humidity": humidity if humidity is not None and 0 <= humidity <= 100 else None,
        "temperature": field("temperature_2m", "°C"),
    }


def current_readings(data, now):
    current = data["current"]
    instant = datetime.fromisoformat(current["time"])
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=IST)
    instant = instant.astimezone(IST)
    if not -300 <= (now - instant).total_seconds() <= 3600:
        raise ValueError("Stale conditions")
    wrapped = {
        "hourly": {k: [v] for k, v in current.items()},
        "hourly_units": data["current_units"],
    }
    wrapped["hourly"]["time"] = [instant.strftime("%Y-%m-%dT%H:%M")]
    return decode(wrapped, instant), instant.isoformat()


# Only the single HTTP handler accesses this bounded job table.
_pool = ThreadPoolExecutor(max_workers=3)
_jobs = {}


def lookup(mode, geo, hour, asynchronous):
    period = 300 if mode == "current" else 1800
    key = (mode, geo["lat"], geo["lon"], hour.date().isoformat(), int(monotonic() // period))
    if not asynchronous:
        return fetch(*key)
    job = _jobs.get(key)
    if job is None:
        if len(_jobs) >= 64:
            for old, future in list(_jobs.items()):
                if future.done():
                    del _jobs[old]
                    break
            else:
                raise ValueError("Busy")
        job = _jobs[key] = _pool.submit(fetch, *key)
    if not job.done():
        return None
    try:
        return job.result()
    except Exception:
        del _jobs[key]
        raise


def station_weather(params):
    mode = params["weather"][0]
    code = params["station"][0].upper()
    at = datetime.fromisoformat(params["at"][0].replace("Z", "+00:00"))
    if mode not in (*HOSTS, "demo") or at.tzinfo is None:
        raise ValueError("Invalid weather request")
    now = datetime.now(IST)
    target = now + timedelta(hours=1) if mode == "forecast" else at.astimezone(IST)
    hour = (target + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
    if mode == "current":
        hour = now
    base = {"mode": mode, "station": code, "time": hour.isoformat(), "available": False}
    if mode == "demo":
        readings = {"visibility": 150, "code": 45, "humidity": None, "temperature": None}
    else:
        if mode == "archive" and hour.date() >= now.date():
            return dict(base, message="Archived forecasts are only shown for past days.")
        try:
            geo = locations().get(code, {}).get("weather_location")
            if not geo:
                return dict(base, message="No reliable location for this station.")
            response = lookup(mode, geo, hour, params.get("background") == ["1"])
            if response is None:
                return dict(base, pending=True)
            data, timestamp = response
            if mode == "current":
                readings, base["time"] = current_readings(data, now)
            else:
                readings = decode(data, hour)
            if all(v is None for v in readings.values()):
                raise ValueError("No readings")
            base["retrieved"] = timestamp
        except (OSError, HTTPException, ValueError, TypeError, KeyError, AttributeError):
            return dict(base, message="Weather unavailable for this hour. Try again later.")
    return {
        **base,
        **readings,
        "available": True,
        "category": classify_visibility(readings["visibility"]),
        "fog": classify_fog(readings["code"]),
    }
