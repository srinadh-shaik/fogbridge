"""Decode selected RailRadar live fields offline. No credentials or network calls."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from backend.domain.models import _assert_aware


@dataclass(frozen=True)
class HaltEstimate:
    """Timing metadata for one stop of a specific train run."""

    scheduled_at: datetime
    estimated_at: datetime
    provenance: str
    status: str
    observed_at: datetime


def read_halt(
    data: dict,
    train_uid: str,
    service_date: str,
    station: str,
    event: str,
    *,
    now: datetime,
    sequence: int | None = None,
    max_age_minutes: int = 15,
) -> HaltEstimate:
    """Read one fresh station estimate from the inner data object or fail closed."""
    _assert_aware(now, "now")
    if event not in ("Arrival", "Departure"):
        raise ValueError("Unsupported event")
    if (data.get("trainNumber"), data.get("startDate")) != (train_uid, service_date):
        raise ValueError("Different train run")
    if data.get("isLive") is not True or data.get("status") != "running":
        raise ValueError("Live status unavailable")

    def stamp(value: object) -> datetime:
        if not isinstance(value, str):
            raise ValueError("Missing time")
        dt = datetime.fromisoformat(value)
        _assert_aware(dt, "timestamp")
        return dt

    updated = stamp(data.get("lastUpdatedAt"))
    if not timedelta(0) <= now - updated <= timedelta(minutes=max_age_minutes):
        raise ValueError("Stale or future update")
    rows = [
        r
        for r in data.get("route") or []
        if r.get("isHalt") is True
        and r.get("stationCode") == station
        and (sequence is None or r.get("sequence") == sequence)
    ]
    if len(rows) != 1:
        raise ValueError("Missing or ambiguous stop")
    row = rows[0]
    if row.get("status") != "upcoming" or row.get("provenance") != "predicted":
        raise ValueError("Expected upcoming prediction")
    estimate = stamp(row.get("actual" + event))
    if estimate <= now:
        raise ValueError("Expired prediction")
    return HaltEstimate(
        stamp(row.get("scheduled" + event)), estimate, "predicted", "upcoming", updated
    )
