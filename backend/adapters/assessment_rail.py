"""Translate one validated RailRadar run into station evidence for both endpoints."""

from dataclasses import replace
from datetime import date, datetime, timedelta

from backend.domain.assessment import Source, Timing
from backend.domain.disruptions import Bulletin
from backend.domain.models import Leg, LegStatus, _assert_aware

from .execution import Execution, Outcome
from .rail_alerts import exception_kinds
from .rail_client import IST, RailClient, RailError
from .railradar import read_halt


def _stamp(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    _assert_aware(stamp, "station timestamp")
    return stamp.astimezone(IST)


def _confirmed(row: dict, event: str, scheduled: datetime, updated: datetime) -> datetime | None:
    # An actual* field alone is also used for upcoming predictions.
    statuses = ("departed",) if event == "Departure" else ("arrived", "departed")
    if (
        row.get("provenance") not in ("confirmed", "reported", "observed")
        or row.get("status") not in statuses
    ):
        return None
    try:
        if _stamp(row["scheduled" + event]) != scheduled:
            return None
        actual = _stamp(row["actual" + event])
    except (TypeError, ValueError, KeyError, OverflowError):
        return None
    return actual if actual <= updated else None


def station_timing(leg: Leg, data: dict, now: datetime) -> Timing:
    """Require a unique, ordered passenger segment and exact scheduled event identities."""
    _assert_aware(now, "now")
    if (data.get("trainNumber"), data.get("startDate")) != (leg.train_uid, leg.service_date):
        return Timing(leg, issue="RUN_MISMATCH")
    try:
        updated = _stamp(data["lastUpdatedAt"])
        if not timedelta(0) <= now - updated <= timedelta(minutes=15):
            return Timing(leg, observed_at=updated, issue="STALE_OR_FUTURE")
        if data.get("status") == "cancelled" or "CANCELLED" in exception_kinds(data):
            return Timing(replace(leg, status=LegStatus.CANCELLED), observed_at=updated)
        if data.get("isLive") is not True or data.get("status") not in ("running", "completed"):
            return Timing(leg, observed_at=updated, issue="LIVE_UNAVAILABLE")
        rows = data["route"]
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ValueError
        route = tuple(row["stationCode"] for row in rows)
        if not all(isinstance(code, str) and code for code in route):
            raise ValueError
        src, dst = leg.origin_crs, leg.destination_crs
        # A verified departure at this exact scheduled call vetoes even a second,
        # conflicting upcoming prediction. Never use duplicate rows for a prediction.
        departures = {
            stamp
            for row in rows
            if row["stationCode"] == src
            and row.get("isHalt") is True
            and (stamp := _confirmed(row, "Departure", leg.departure_scheduled_at, updated))
            is not None
        }
        if len(departures) == 1:
            actual = next(iter(departures))
            baseline = Timing(
                replace(leg, departure_estimated_at=actual), "confirmed", observed_at=updated
            )
        else:
            baseline = Timing(leg, observed_at=updated)
        if route.count(src) != 1 or route.count(dst) != 1 or route.index(src) >= route.index(dst):
            return replace(baseline, issue="AMBIGUOUS_ROUTE")
        start, end = rows[route.index(src)], rows[route.index(dst)]
        for row, event, scheduled in (
            (start, "Departure", leg.departure_scheduled_at),
            (end, "Arrival", leg.arrival_scheduled_at),
        ):
            if row.get("status") == "skipped":
                if (
                    row.get("provenance") in ("confirmed", "reported", "observed")
                    and _stamp(row["scheduled" + event]) == scheduled
                ):
                    return replace(baseline, issue="CONFIRMED_SKIPPED_STOP")
                return replace(baseline, issue="UNVERIFIED_STOPS")
        if start.get("isHalt") is not True or end.get("isHalt") is not True:
            return replace(baseline, issue="UNVERIFIED_STOPS")
        if any("sequence" in row for row in rows):
            seq = [row.get("sequence") for row in rows]
            if not all(type(n) is int and n >= 0 for n in seq) or seq != sorted(set(seq)):
                return replace(baseline, issue="AMBIGUOUS_SEQUENCE")
        if data.get("exceptions") != []:
            return replace(baseline, issue="RUN_EXCEPTION", route=route)

        def event(row: dict, name: str, planned: datetime) -> tuple[datetime, Source]:
            confirmed = _confirmed(row, name, planned, updated)
            if confirmed is not None:
                return confirmed, "confirmed"
            if row.get("status") == "upcoming" and row.get("provenance") == "predicted":
                try:
                    estimate = read_halt(
                        data, leg.train_uid, leg.service_date, row["stationCode"], name, now=now
                    )
                except (TypeError, ValueError, OverflowError):
                    return planned, "scheduled"
                if estimate.scheduled_at == planned:
                    return estimate.estimated_at.astimezone(IST), "predicted"
            return planned, "scheduled"

        dep, dep_source = event(start, "Departure", leg.departure_scheduled_at)
        arr, arr_source = event(end, "Arrival", leg.arrival_scheduled_at)
        if arr <= dep and arr_source != "scheduled" and dep_source != "scheduled":
            return replace(baseline, issue="INVALID_CHRONOLOGY")
        return Timing(
            replace(leg, departure_estimated_at=dep, arrival_estimated_at=arr),
            dep_source,
            arr_source,
            updated,
            issue="INVALID_CHRONOLOGY" if arr <= dep else None,
            route=route,
        )
    except (ValueError, TypeError, KeyError, OverflowError, AttributeError):
        return Timing(leg, issue="INVALID_STATION_DATA")


class LiveRail:
    """One assessment's railway reads, sharing the caller's quota and validated client cache."""

    def __init__(
        self, client: RailClient, now: datetime, execution: Execution, *, detailed: bool
    ) -> None:
        self.client = client
        self.now = now
        self.execution = execution
        self.detailed = detailed

    def between(self, src: str, dst: str, boarding: date) -> list[Leg]:
        """Fetch scheduled direct segments on the passenger boarding day."""
        return self.client.between(src, dst, boarding, execution=self.execution)

    def bulletin(self) -> Bulletin:
        """Fetch and decode one shared active exceptions bulletin."""
        return self.client.bulletin(self.execution, self.now)

    def timing(self, leg: Leg) -> Timing:
        """Fetch the resolved run exactly once, retaining a labelled fallback on failure."""
        timing = Timing(leg, issue="LIVE_UNAVAILABLE")

        def validate(data: dict) -> bool:
            nonlocal timing
            timing = station_timing(leg, data, self.now)
            if timing.leg.status == LegStatus.CANCELLED or timing.issue == "CONFIRMED_SKIPPED_STOP":
                return True
            return (
                timing.issue is None
                and timing.departure_source != "scheduled"
                and timing.arrival_source != "scheduled"
            )

        try:
            self.client.live(
                leg.train_uid,
                date.fromisoformat(leg.service_date),
                execution=self.execution,
                validate=validate,
            )
        except RailError as exc:
            if self.detailed:
                if exc.attempted:
                    issue = "PROVIDER_UNAVAILABLE"
                else:
                    issue = {
                        Outcome.BUDGET: "CHECK_SKIPPED_BUDGET",
                        Outcome.MONTHLY: "PROVIDER_QUOTA_EXHAUSTED",
                        Outcome.DEADLINE: "CHECK_SKIPPED_DEADLINE",
                    }.get(exc.cause, "CHECK_SKIPPED_POLICY")
                return Timing(leg, issue=issue)
            return Timing(leg, issue="LIVE_UNAVAILABLE")
        except (OSError, ValueError):
            return Timing(leg, issue="LIVE_UNAVAILABLE")
        return timing
