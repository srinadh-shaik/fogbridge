"""
Synthetic timetable loader.

Reads fixtures/services.json and resolves calling-point local times to
timezone-aware datetimes using the station timezone from fixtures/stations.json.

Placeholder implementation — exposes the interface the domain and adapter
layers depend on. Replace the fixture-file reads with a real data source
when one is available.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .models import Leg, LegStatus

# Resolve fixture paths relative to this file so imports work from any cwd.
_FIXTURES = Path(__file__).parent.parent.parent / "fixtures"


def _load_stations() -> dict[str, dict]:
    with open(_FIXTURES / "stations.json", encoding="utf-8") as f:
        data = json.load(f)
    return {s["crs"]: s for s in data["stations"]}


def _resolve_time(time_str: str, operating_day: str, timezone_name: str) -> datetime:
    """Parse 'HH:MM' into a timezone-aware datetime on *operating_day*."""
    tz = ZoneInfo(timezone_name)
    hour, minute = map(int, time_str.split(":"))
    day = date.fromisoformat(operating_day)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)


def find_legs(
    origin_crs: str,
    destination_crs: str,
    earliest_departure_at: datetime,
    latest_departure_at: datetime,
) -> list[Leg]:
    """Return Leg objects for all direct services matching the query.

    A service matches if it calls at *origin_crs* before *destination_crs*
    and its scheduled departure from *origin_crs* falls within the window.

    Returns an empty list when no service matches.
    """
    stations = _load_stations()
    with open(_FIXTURES / "services.json", encoding="utf-8") as f:
        root = json.load(f)
    for stamp in (earliest_departure_at, latest_departure_at):
        if stamp.utcoffset() is None:
            raise ValueError("Expected timezone-aware search window")
    if latest_departure_at < earliest_departure_at:
        raise ValueError("Reversed window")

    if origin_crs not in stations:
        raise ValueError(f"Unknown origin CRS: {origin_crs!r}")
    if destination_crs not in stations:
        raise ValueError(f"Unknown destination CRS: {destination_crs!r}")

    legs: list[Leg] = []

    for svc in root["services"]:
        operating_day = root["operating_day"]
        calling_points = svc["calling_points"]
        crs_list = [cp["crs"] for cp in calling_points]

        if origin_crs not in crs_list or destination_crs not in crs_list:
            continue
        if crs_list.index(origin_crs) >= crs_list.index(destination_crs):
            continue

        origin_cp = next(cp for cp in calling_points if cp["crs"] == origin_crs)
        dest_cp = next(cp for cp in calling_points if cp["crs"] == destination_crs)

        if origin_cp["scheduled_departure"] is None:
            continue  # terminus — no departure from origin

        origin_tz = stations[origin_crs]["timezone"]
        dest_tz = stations[destination_crs]["timezone"]

        dep_sched = _resolve_time(origin_cp["scheduled_departure"], operating_day, origin_tz)

        arr_time_str = dest_cp["scheduled_arrival"] or dest_cp["scheduled_departure"]
        if arr_time_str is None:
            continue

        arr_sched = _resolve_time(arr_time_str, operating_day, dest_tz)

        # A decreasing clock on a single-zone synthetic service crosses midnight.
        if origin_tz == dest_tz:
            offset = 0
            previous = ""
            for cp in calling_points:
                for key in ("scheduled_arrival", "scheduled_departure"):
                    clock = cp[key]
                    if clock is None:
                        continue
                    if clock < previous:
                        offset += 1
                    previous = clock
                    if cp is origin_cp and key == "scheduled_departure":
                        dep_sched += timedelta(days=offset)
                    if cp is dest_cp and (
                        key == "scheduled_arrival" or not cp["scheduled_arrival"]
                    ):
                        arr_sched += timedelta(days=offset)
                if cp is dest_cp:
                    break
        if not earliest_departure_at <= dep_sched <= latest_departure_at:
            continue
        if arr_sched <= dep_sched:
            raise ValueError("Invalid timetable chronology")
        leg_id = f"leg_{svc['train_uid']}_{origin_crs}_{destination_crs}"

        legs.append(
            Leg(
                leg_id=leg_id,
                train_uid=svc["train_uid"],
                service_date=operating_day,
                origin_crs=origin_crs,
                destination_crs=destination_crs,
                departure_scheduled_at=dep_sched,
                arrival_scheduled_at=arr_sched,
                departure_estimated_at=dep_sched,  # no delay yet
                arrival_estimated_at=arr_sched,
                platform=origin_cp.get("platform"),
                delay=None,
                status=LegStatus.UNKNOWN,
            )
        )

    return legs


def list_known_crs() -> list[str]:
    """Return all CRS codes present in the synthetic station list."""
    return list(_load_stations().keys())
