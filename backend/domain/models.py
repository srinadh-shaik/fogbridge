"""
FogBridge domain models.

All datetime fields are timezone-aware. Naive datetimes are rejected
at construction time. Three timestamp roles are enforced:

  *_scheduled_at  – immutable timetable value
  *_estimated_at  – mutable best estimate (updated as observations arrive)
  observed_at     – wall-clock recording time for an observation event
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


# ── Enumerations ──────────────────────────────────────────────────────────────


class JourneyStatus(str, Enum):
    ON_TIME = "on_time"
    DELAYED = "delayed"
    DISRUPTED = "disrupted"
    COMPLETED = "completed"


class LegStatus(str, Enum):
    ON_TIME = "on_time"
    DELAYED = "delayed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Confidence(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class EventType(str, Enum):
    DEPARTURE = "departure"
    ARRIVAL = "arrival"
    CANCELLATION = "cancellation"
    PLATFORM_CHANGE = "platform_change"


class ObservationSource(str, Enum):
    MANUAL = "manual"
    SENSOR = "sensor"
    OPERATOR_FEED = "operator_feed"


# ── Value objects ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class UncertaintyEnvelope:
    """Uncertainty bounds around a delay point estimate (all values in minutes)."""

    p10_minutes: float  # assumed optimistic bound (not a calibrated percentile)
    p90_minutes: float  # assumed pessimistic bound (not a calibrated percentile)
    confidence: Confidence

    def __post_init__(self) -> None:
        if self.p10_minutes > self.p90_minutes:
            raise ValueError("p10_minutes must be <= p90_minutes")


@dataclass(frozen=True)
class DelayEstimate:
    delay_minutes: float
    uncertainty: UncertaintyEnvelope


@dataclass(frozen=True)
class ConnectionRisk:
    level: RiskLevel
    score: float  # 0.0–1.0
    updated_at: datetime

    def __post_init__(self) -> None:
        if not (0.0 <= self.score <= 1.0):
            raise ValueError("score must be between 0.0 and 1.0")
        _assert_aware(self.updated_at, "updated_at")


# ── Entities ──────────────────────────────────────────────────────────────────


@dataclass
class Leg:
    leg_id: str
    train_uid: str
    service_date: str  # YYYY-MM-DD local operating day
    origin_crs: str
    destination_crs: str
    departure_scheduled_at: datetime
    arrival_scheduled_at: datetime
    departure_estimated_at: datetime
    arrival_estimated_at: datetime
    platform: Optional[str]
    delay: Optional[DelayEstimate]
    status: LegStatus

    def __post_init__(self) -> None:
        for name, value in [
            ("departure_scheduled_at", self.departure_scheduled_at),
            ("arrival_scheduled_at", self.arrival_scheduled_at),
            ("departure_estimated_at", self.departure_estimated_at),
            ("arrival_estimated_at", self.arrival_estimated_at),
        ]:
            _assert_aware(value, name)


@dataclass
class Journey:
    journey_id: str
    passenger_ref: Optional[str]
    origin_crs: str
    destination_crs: str
    legs: list[Leg]
    status: JourneyStatus
    connection_risk: ConnectionRisk
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        _assert_aware(self.created_at, "created_at")
        _assert_aware(self.updated_at, "updated_at")


@dataclass
class Observation:
    observation_id: str
    journey_id: str
    leg_id: str
    event_type: EventType
    station_crs: str
    actual_time: datetime    # timezone-aware; what actually happened
    observed_at: datetime    # timezone-aware; when it was recorded
    source: ObservationSource
    reporter_token: Optional[str] = None

    def __post_init__(self) -> None:
        _assert_aware(self.actual_time, "actual_time")
        _assert_aware(self.observed_at, "observed_at")


@dataclass
class AlternativeTradeOffs:
    extra_changes: int
    extra_minutes: float
    saved_connection_risk: float


@dataclass
class Alternative:
    alternative_id: str
    journey_id: str
    legs: list[Leg]
    total_delay_minutes: float
    uncertainty: UncertaintyEnvelope
    trade_offs: AlternativeTradeOffs
    valid_until: datetime

    def __post_init__(self) -> None:
        _assert_aware(self.valid_until, "valid_until")


# ── Helpers ───────────────────────────────────────────────────────────────────


def _assert_aware(dt: datetime, field_name: str) -> None:
    """Raise ValueError if *dt* is naive (no tzinfo)."""
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        raise ValueError(
            f"Field '{field_name}' must be a timezone-aware datetime, got: {dt!r}"
        )
