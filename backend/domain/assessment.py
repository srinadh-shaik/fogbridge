"""Two-train transfer decisions. Only timetable, station events and operations affect feasibility."""

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Literal

from .disruptions import Bulletin, screen
from .models import (
    ConnectionRisk,
    Journey,
    JourneyStatus,
    Leg,
    LegStatus,
    RiskLevel,
    _assert_aware,
)
from .risk import score_connection_risk, transfer_margin
from .weather import IST, Coordinates

Source = Literal["scheduled", "predicted", "confirmed", "simulated"]


@dataclass(frozen=True, kw_only=True)
class AssessmentRequest:
    """Passenger boarding dates are local to the boarding stations, distinct from run starts."""

    incoming: str
    incoming_from: str
    incoming_date: date
    transfer: str
    onward: str
    onward_date: date
    destination: str
    transfer_minutes: int
    evaluated_at: datetime
    mode: Literal["live", "simulation"]
    coordinates: Coordinates | None = None
    incoming_origin_date: date | None = None
    onward_origin_date: date | None = None
    search_hours: int = 24
    max_results: int = 3
    budget: int = 8
    scenario: str | None = None

    def __post_init__(self) -> None:
        if self.mode not in ("simulation", "live") or (self.mode == "simulation") != bool(
            self.scenario
        ):
            raise ValueError("Select live mode or an explicit simulation")
        if self.coordinates is not None and not isinstance(self.coordinates, Coordinates):
            raise ValueError("Expected validated coordinates")
        for name in ("incoming_from", "transfer", "destination"):
            value = getattr(self, name)
            if not isinstance(value, str) or not re.fullmatch("[A-Za-z0-9]{1,10}", value):
                raise ValueError("Invalid station code")
            object.__setattr__(self, name, value.upper())
        if len({self.incoming_from, self.transfer, self.destination}) != 3:
            raise ValueError("Expected three distinct stations")
        for number, boarding, origin in (
            (self.incoming, self.incoming_date, self.incoming_origin_date),
            (self.onward, self.onward_date, self.onward_origin_date),
        ):
            if not isinstance(number, str) or not re.fullmatch("[0-9]{1,6}", number):
                raise ValueError("Expected a numeric train identifier as text")
            if type(boarding) is not date or (
                origin is not None
                and (type(origin) is not date or not 0 <= (boarding - origin).days < 31)
            ):
                raise ValueError("Invalid boarding or origin date")
        if self.incoming == self.onward or self.onward_date < self.incoming_date:
            raise ValueError("Invalid train pair or boarding order")
        if not isinstance(self.evaluated_at, datetime):
            raise ValueError("Missing evaluation time")
        _assert_aware(self.evaluated_at, "evaluated_at")
        for number_value in (
            self.transfer_minutes,
            self.search_hours,
            self.max_results,
            self.budget,
        ):
            if type(number_value) is not int or number_value < 0:
                raise ValueError("Expected nonnegative integer settings")
        if not 1 <= self.search_hours <= 24 or not 1 <= self.max_results <= 10:
            raise ValueError("Expected 1–24 search hours and 1–10 results")
        try:
            self.onward_date + timedelta(minutes=self.transfer_minutes, hours=self.search_hours)
        except OverflowError:
            raise ValueError("Unrepresentable transfer or search duration") from None


def valid_leg(leg: Leg, src: str, dst: str, boarding: date) -> bool:
    """Validate a timetable leg including the provider's one-based service-day bounds."""
    try:
        start = date.fromisoformat(leg.service_date)
    except (ValueError, TypeError):
        return False
    departure = leg.departure_scheduled_at.astimezone(IST)
    arrival = leg.arrival_scheduled_at.astimezone(IST)
    return bool(
        isinstance(leg.train_uid, str)
        and re.fullmatch("[0-9]{1,6}", leg.train_uid)
        and start.isoformat() == leg.service_date
        and (leg.origin_crs, leg.destination_crs) == (src, dst)
        and departure.date() == boarding
        and departure < arrival
        and 0 <= (boarding - start).days <= (arrival.date() - start).days < 31
    )


def resolve(
    legs: list[Leg], number: str, src: str, dst: str, boarding: date, origin: date | None
) -> Leg | None:
    """Require exactly one timetable visit matching the requested service."""
    matches = [
        leg
        for leg in legs
        if leg.train_uid == number and (origin is None or leg.service_date == origin.isoformat())
    ]
    if len(matches) != 1 or not valid_leg(matches[0], src, dst, boarding):
        return None
    return matches[0]


@dataclass(frozen=True)
class Timing:
    """Validated station-specific times with independent provenance for each endpoint."""

    leg: Leg
    departure_source: Source = "scheduled"
    arrival_source: Source = "scheduled"
    observed_at: datetime | None = None
    issue: str | None = None
    route: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.observed_at is not None:
            _assert_aware(self.observed_at, "observed_at")

    def details(self) -> dict:
        """Expose normalized timetable and evidence fields without raw provider records."""
        leg = self.leg
        return {
            "train": leg.train_uid,
            "origin_date": leg.service_date,
            "from": leg.origin_crs,
            "to": leg.destination_crs,
            "boarding_date": leg.departure_scheduled_at.astimezone(IST).date(),
            "departure_scheduled_at": leg.departure_scheduled_at,
            "arrival_scheduled_at": leg.arrival_scheduled_at,
            "departure_estimated_at": leg.departure_estimated_at,
            "arrival_estimated_at": leg.arrival_estimated_at,
            "departure_source": self.departure_source,
            "arrival_source": self.arrival_source,
            "observed_at": self.observed_at,
            "issue": self.issue,
        }


@dataclass(frozen=True)
class Impact:
    """Operational bulletin outcome for one exact run and passenger segment."""

    action: str
    kinds: tuple[str, ...] = ()

    @property
    def blocked(self) -> bool:
        """A confirmed disruption prevents use of this segment."""
        return self.action in ("cancelled", "segment_blocked")

    @property
    def unresolved(self) -> bool:
        """The bulletin does not establish segment impact."""
        return self.action in ("unknown", "verify_segment")


def disruption(timing: Timing, bulletin: Bulletin | None, now: datetime) -> Impact:
    """Apply the existing conservative run and segment screening rules."""
    leg = timing.leg
    if leg.status == LegStatus.CANCELLED:
        return Impact("cancelled", ("CANCELLED",))
    if timing.issue == "CONFIRMED_SKIPPED_STOP":
        return Impact("segment_blocked", ("SKIPPED_STOP",))
    if bulletin is None:
        return Impact("unknown")
    action, kinds = screen(
        bulletin,
        leg.train_uid,
        date.fromisoformat(leg.service_date),
        leg.origin_crs,
        leg.destination_crs,
        now=now,
        route=timing.route,
    )
    return Impact(action, tuple(kinds))


def needs_review(timing: Timing, impact: Impact, source: Source, feed: Bulletin | None) -> bool:
    """Rescheduled services need relevant timing at least as recent as the bulletin."""
    if impact.unresolved or timing.issue or source == "scheduled":
        return True
    return impact.action == "refresh_times" and (
        feed is None or timing.observed_at is None or timing.observed_at < feed.observed_at
    )


@dataclass(frozen=True)
class Connection:
    """A signed timing assessment and a separate operational disposition."""

    feasibility: str
    reasons: tuple[str, ...]
    explanation: str
    transfer_minutes: int
    level: RiskLevel | None = None
    timing_outcome: str | None = None
    timing_basis: str = "unavailable"
    scheduled_gap_minutes: float | None = None
    scheduled_margin_minutes: float | None = None
    arrival_estimated_at: datetime | None = None
    departure_estimated_at: datetime | None = None
    ready_at: datetime | None = None
    remaining_margin_minutes: float | None = None

    @property
    def search_needed(self) -> bool:
        """Search when the time band or operational evidence warrants a backup."""
        return self.feasibility not in ("COMFORTABLE", "WATCH", "INSUFFICIENT_DATA")


def journey(first: Leg, second: Leg, now: datetime, minutes: int) -> Journey:
    """Adapt the two resolved legs to the existing risk and alternative engines."""
    trip = Journey(
        "assessment",
        None,
        first.origin_crs,
        second.destination_crs,
        [first, second],
        JourneyStatus.ON_TIME,
        ConnectionRisk(RiskLevel.LOW, 0, now),
        now,
        now,
    )
    trip.connection_risk = score_connection_risk(trip, now, transfer_minutes=minutes)
    return trip


def decide(
    req: AssessmentRequest,
    first: Timing,
    second: Timing,
    inbound: Impact,
    outbound: Impact,
    feed: Bulletin | None,
) -> Connection:
    """Give confirmed operational blocks priority over forecasts and nominal margins."""
    a, b = first.leg, second.leg
    gap = (b.departure_scheduled_at - a.arrival_scheduled_at).total_seconds() / 60
    if gap <= 0:
        raise ValueError("Scheduled departure must follow the scheduled transfer arrival")
    margin = transfer_margin(a, b, req.transfer_minutes)
    level = journey(a, b, req.evaluated_at, req.transfer_minutes).connection_risk.level
    if margin <= 0:
        timing = "ZERO_MARGIN" if margin == 0 else "PROJECTED_INFEASIBLE"
    else:
        timing = {
            RiskLevel.LOW: "COMFORTABLE",
            RiskLevel.MEDIUM: "WATCH",
            RiskLevel.HIGH: "TIGHT",
            RiskLevel.CRITICAL: "OPERATIONALLY_BLOCKED",
        }[level]
    sources = (first.arrival_source, second.departure_source)
    if sources == ("scheduled", "scheduled"):
        basis = "schedule_only"
    elif "scheduled" in sources:
        basis = "mixed"
    else:
        basis = "simulated" if req.mode == "simulation" else "station_events"
    reasons = [timing]
    for label, evidence, impact, source in (
        ("INCOMING", first, inbound, first.arrival_source),
        ("ONWARD", second, outbound, second.departure_source),
    ):
        if impact.action != "no_matching_alert":
            reasons.append(f"{label}_{impact.action.upper()}")
        if evidence.issue:
            reasons.append(f"{label}_{evidence.issue}")
        if source == "scheduled":
            reasons.append(f"{label}_SCHEDULE_ONLY")
    departed = second.departure_source == "confirmed"
    if departed:
        reasons.append("ONWARD_DEPARTED")
    if inbound.blocked or outbound.blocked or departed:
        outcome = "OPERATIONALLY_BLOCKED"
        level = RiskLevel.CRITICAL
        text = (
            "The incoming segment is blocked. Replan from the journey origin."
            if inbound.blocked
            else "The onward train has departed. Verify your travel status."
            if departed
            else "The onward segment is blocked. Check replacement services."
        )
    elif needs_review(first, inbound, first.arrival_source, feed) or needs_review(
        second, outbound, second.departure_source, feed
    ):
        outcome = "VERIFICATION_REQUIRED"
        text = "Verify the train timings and affected stops before relying on this connection."
    else:
        outcome = timing
        text = {
            "COMFORTABLE": "The estimated transfer has more than 30 minutes to spare.",
            "WATCH": "Monitor the connection as station timings change.",
            "TIGHT": "Transfer time is tight. Check backup trains.",
            "ZERO_MARGIN": "No time remains beyond the required transfer duration.",
            "PROJECTED_INFEASIBLE": "The projected departure is before you would be ready.",
        }[timing]
    return Connection(
        outcome,
        tuple(reasons),
        text,
        req.transfer_minutes,
        level,
        timing,
        basis,
        gap,
        gap - req.transfer_minutes,
        a.arrival_estimated_at,
        b.departure_estimated_at,
        a.arrival_estimated_at + timedelta(minutes=req.transfer_minutes),
        margin,
    )


@dataclass
class Recovery:
    """Keep unresolved options and rejected trains separate from recommendations."""

    status: str = "NOT_NEEDED"
    recommended: list[dict] = field(default_factory=list)
    requires_verification: list[dict] = field(default_factory=list)
    excluded: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class Assessment:
    """Internal assessment boundary for diagnostics and future application consumers."""

    mode: str
    evaluated_at: datetime
    journey: dict
    connection: Connection
    disruptions: dict[str, Impact]
    weather: dict
    historical: dict
    recovery: Recovery
    data_quality: dict
    explanations: list[str]
    warnings: list[str]
    provider_usage: dict

    def to_dict(self) -> dict:
        """Encode dates explicitly, rejecting non-finite numbers and naive datetimes."""

        def encode(value: object) -> str:
            if isinstance(value, datetime):
                _assert_aware(value, "assessment timestamp")
            if isinstance(value, date):
                return value.isoformat()
            raise TypeError("Unsupported assessment value")

        return json.loads(json.dumps(asdict(self), default=encode, allow_nan=False))
