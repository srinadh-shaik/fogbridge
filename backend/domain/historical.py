"""Descriptive evidence for a fixed transfer schedule. No live scoring or file access."""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from math import isfinite
from statistics import mean, median, pstdev
from zoneinfo import ZoneInfo

from .models import _assert_aware

IST = ZoneInfo("Asia/Kolkata")
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_EXCEPTIONAL = frozenset(
    {
        "diverted",
        "cancelled",
        "partially_cancelled",
        "rescheduled",
        "short_terminated",
        "short_originated",
    }
)


@dataclass(frozen=True)
class Schedule:
    """Exact IST clocks. day_offset counts calendar days from arrival to departure."""

    incoming: str
    onward: str
    station: str
    arrival: str
    departure: str
    day_offset: int = 0

    def __post_init__(self) -> None:
        for number in (self.incoming, self.onward):
            if not isinstance(number, str) or not re.fullmatch("[0-9]{1,6}", number):
                raise ValueError("Invalid train number")
        if self.incoming == self.onward:
            raise ValueError("Expected two distinct services")
        if not isinstance(self.station, str) or not re.fullmatch("[A-Z0-9]{1,10}", self.station):
            raise ValueError("Invalid station code")
        for clock in (self.arrival, self.departure):
            if not isinstance(clock, str) or not re.fullmatch(
                r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", clock
            ):
                raise ValueError("Expected HH:MM in IST")
        if type(self.day_offset) is not int or self.day_offset not in (0, 1):
            raise ValueError("Expected day offset 0 or 1")
        if self.scheduled_gap <= 0:
            raise ValueError(
                "Departure must follow arrival. Use day offset 1 for overnight transfers"
            )

    @property
    def scheduled_gap(self) -> int:
        """Minutes between the two scheduled events before transfer time."""

        def minutes(clock: str) -> int:
            return int(clock[:2]) * 60 + int(clock[3:])

        return self.day_offset * 1440 + minutes(self.departure) - minutes(self.arrival)


@dataclass(frozen=True)
class StopEvent:
    """One reported arrival or departure. observed_at is the actual event instant."""

    train: str
    station: str
    start_date: date
    seq: int
    status: str
    scheduled_at: datetime
    observed_at: datetime
    delay_minutes: int

    def __post_init__(self) -> None:
        for name in ("scheduled_at", "observed_at"):
            stamp = getattr(self, name)
            _assert_aware(stamp, name)
            object.__setattr__(self, name, stamp.astimezone(IST))
        if type(self.start_date) is not date or self.start_date > self.scheduled_at.date():
            raise ValueError("invalid_start_date")
        if type(self.seq) is not int or not 0 <= self.seq <= 32767:
            raise ValueError("invalid_sequence")
        if not isinstance(self.status, str) or not re.fullmatch("[a-z][a-z_]{0,63}", self.status):
            raise ValueError("invalid_status")
        if type(self.delay_minutes) is not int or not -(2**31) <= self.delay_minutes < 2**31:
            raise ValueError("invalid_delay")


@dataclass(frozen=True)
class Sample:
    """One train and event role. Each accepted scheduled date has one stop."""

    events: tuple[StopEvent, ...]
    rejected: dict[str, int]

    @property
    def counts(self) -> dict:
        """Account for every original row, including repeated copies."""
        accepted = len(self.events)
        rejected = sum(self.rejected.values())
        return {
            "rows": accepted + rejected,
            "accepted": accepted,
            "rejected": rejected,
            "reasons": self.rejected,
        }


def select_sample(
    events: Iterable[StopEvent],
    schedule: Schedule,
    as_of: datetime,
    *,
    incoming: bool,
    rejected: dict[str, int] | None = None,
) -> Sample:
    """Filter reported events before matching. Quarantine conflicts instead of picking a winner."""
    _assert_aware(as_of, "as_of")
    number = schedule.incoming if incoming else schedule.onward
    clock = time.fromisoformat(schedule.arrival if incoming else schedule.departure)
    reasons = Counter(rejected or {})
    stops: dict[tuple[date, int], list[StopEvent]] = defaultdict(list)
    for event in events:
        if (event.train, event.station) != (number, schedule.station):
            reasons["wrong_service"] += 1
        elif event.observed_at > as_of or event.scheduled_at > as_of:
            reasons["after_cutoff"] += 1
        else:
            stops[event.start_date, event.seq].append(event)

    days: dict[date, list[StopEvent]] = defaultdict(list)
    for copies in stops.values():
        if len(set(copies)) != 1:
            reasons["conflicting_stop"] += len(copies)
            continue
        event = copies[0]
        if len(copies) > 1:
            reasons["duplicate"] += len(copies) - 1
        if event.scheduled_at.time() != clock:
            reasons["other_schedule"] += 1
            continue
        # The provider's integer minute column may omit sub-minute precision.
        elapsed = (event.observed_at - event.scheduled_at).total_seconds()
        if abs(elapsed - event.delay_minutes * 60) >= 60:
            reasons["inconsistent_delay"] += 1
            continue
        days[event.scheduled_at.date()].append(event)

    accepted = []
    for _, visits in sorted(days.items()):
        if len(visits) == 1:
            accepted.append(visits[0])
        else:
            reasons["ambiguous_service_date"] += len(visits)
    return Sample(tuple(accepted), dict(reasons))


def quantile(ordered: Sequence[int], fraction: float) -> float | None:
    """Linearly interpolate sorted values at zero-based rank (n - 1) * fraction."""
    if not 0 <= fraction <= 1:
        raise ValueError("Invalid quantile")
    if not ordered:
        return None
    rank = (len(ordered) - 1) * fraction
    index = int(rank)
    if index == rank:
        return ordered[index]
    return ordered[index] + (rank - index) * (ordered[index + 1] - ordered[index])


def coverage(days: Sequence[date], *, incomplete: bool = False) -> dict:
    """Describe sample size and calendar coverage without implying statistical confidence."""
    n = len(days)
    weekdays = sorted({day.weekday() for day in days})
    warnings = []
    if not n:
        band = "UNAVAILABLE"
        warnings.append("No comparable observations.")
    elif n < 10:
        band = "LIMITED"
        warnings.append("Fewer than ten observations.")
    elif n < 30:
        band = "MODERATE"
    else:
        band = "LARGER_SAMPLE"
    if n and len(weekdays) < 7:
        warnings.append("Only some weekdays are represented.")
    if incomplete:
        warnings.append("Some source observations are missing, excluded or unmatched.")
    return {
        "count": n,
        "band": band,
        "incomplete": incomplete,
        "first_date": min(days).isoformat() if days else None,
        "last_date": max(days).isoformat() if days else None,
        "weekdays": [_WEEKDAYS[i] for i in weekdays],
        "warnings": warnings,
    }


def delay_summary(
    events: Sequence[StopEvent], threshold: float, *, incomplete: bool = False
) -> dict:
    """Summarize reported delays. Exceedance excludes equality and uses the entire sample."""
    if type(threshold) not in (int, float) or not isfinite(threshold):
        raise ValueError("Invalid threshold")
    delays = sorted(e.delay_minutes for e in events)
    starts = [e.start_date for e in events]
    exceeded = sum(d > threshold for d in delays)
    return {
        "count": len(delays),
        "coverage": coverage([e.scheduled_at.date() for e in events], incomplete=incomplete),
        "earliest_run": min(starts).isoformat() if starts else None,
        "latest_run": max(starts).isoformat() if starts else None,
        "minimum": min(delays, default=None),
        "maximum": max(delays, default=None),
        "mean": mean(delays) if delays else None,
        "median": median(delays) if delays else None,
        **{f"p{p}": quantile(delays, p / 100) for p in (50, 75, 90, 95)},
        "population_stddev": pstdev(delays) if delays else None,
        "threshold_minutes": threshold,
        "exceedances": exceeded,
        "exceedance_frequency": exceeded / len(delays) if delays else None,
        "equal_threshold": delays.count(threshold),
        "early": sum(d < 0 for d in delays),
        "on_time": delays.count(0),
        "delayed": sum(d > 0 for d in delays),
    }


@dataclass(frozen=True)
class Evidence:
    """Validated schedule-specific samples evaluated at one inclusive cutoff."""

    schedule: Schedule
    as_of: datetime
    incoming: Sample
    onward: Sample

    def __post_init__(self) -> None:
        _assert_aware(self.as_of, "as_of")
        for sample, incoming in ((self.incoming, True), (self.onward, False)):
            checked = select_sample(sample.events, self.schedule, self.as_of, incoming=incoming)
            if checked.events != sample.events or checked.rejected:
                raise ValueError("Invalid historical sample")

    def gaps(self) -> list[tuple[date, float]]:
        """Match by scheduled IST arrival date plus the declared day offset, never origin date."""
        offset = timedelta(days=self.schedule.day_offset)
        departures = {e.scheduled_at.date(): e.observed_at for e in self.onward.events}
        gaps = []
        for event in self.incoming.events:
            day = event.scheduled_at.date()
            departure = departures.get(day + offset)
            if departure is not None:
                gaps.append((day, (departure - event.observed_at).total_seconds() / 60))
        return gaps

    def report(self, transfer_minutes: int, threshold: float | None = None) -> dict:
        """Recompute baseline and paired descriptive statistics for a transfer requirement."""
        if type(transfer_minutes) is not int or transfer_minutes < 0:
            raise ValueError("Expected nonnegative transfer minutes")
        margin = self.schedule.scheduled_gap - transfer_minutes
        limit = margin if threshold is None else threshold
        events = self.incoming.events
        groups = {
            "all": events,
            "completed": tuple(e for e in events if e.status == "completed"),
            "exceptional": tuple(e for e in events if e.status in _EXCEPTIONAL),
        }
        gaps = self.gaps()
        margins = [gap - transfer_minutes for _, gap in gaps]
        n = len(margins)
        negative = sum(m < 0 for m in margins)
        zero = margins.count(0)
        incomplete = bool(self.incoming.rejected)
        missing_pairs = n != len(events) or n != len(self.onward.events)
        return {
            "available": bool(events),
            "transfer_minutes": transfer_minutes,
            "scheduled_margin_minutes": margin,
            "incoming_counts": self.incoming.counts,
            "onward_counts": self.onward.counts,
            "status_counts": dict(Counter(e.status for e in events)),
            "incoming": {
                name: delay_summary(rows, limit, incomplete=incomplete)
                for name, rows in groups.items()
            },
            "paired": {
                "available": bool(n),
                "count": n,
                "coverage": coverage(
                    [day for day, _ in gaps],
                    incomplete=(incomplete or bool(self.onward.rejected) or missing_pairs),
                ),
                "unmatched_arrivals": len(events) - n,
                "unmatched_departures": len(self.onward.events) - n,
                "margins_minutes": margins,
                "positive": n - zero - negative,
                "zero": zero,
                "negative": negative,
                "minimum": min(margins, default=None),
                "maximum": max(margins, default=None),
                "mean": mean(margins) if n else None,
                "median": median(margins) if n else None,
                "infeasibility_frequency": (negative + zero) / n if n else None,
            },
            "limitations": [
                "Historical frequencies describe this sample only. They do not predict a live connection.",
                "Nonpositive margins are critical. Only matched scheduled dates enter the denominator.",
                "Completed is a source status and cannot rule out disruptions.",
                "Actual event times approximate data availability. Publication times are absent.",
            ],
        }

    def assessment_report(self, transfer_minutes: int, threshold: float | None = None) -> dict:
        """Distinguish negative, zero and non-positive outcomes without changing v1 storage."""
        result = self.report(transfer_minutes, threshold)
        paired = result["paired"]
        paired["non_positive"] = paired["negative"] + paired["zero"]
        for key in ("negative", "zero", "non_positive"):
            paired[key + "_frequency"] = paired[key] / paired["count"] if paired["count"] else None
        return result
