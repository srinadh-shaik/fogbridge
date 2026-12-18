"""Deterministic transfer margins. Scores are severity bands, never probabilities."""

from datetime import UTC, datetime

from .models import (
    Confidence,
    ConnectionRisk,
    Journey,
    Leg,
    LegStatus,
    RiskLevel,
    UncertaintyEnvelope,
    _assert_aware,
)


def transfer_margin(incoming: Leg, onward: Leg, transfer_minutes: int = 15) -> float:
    """Minutes remaining after walking, using both station-specific estimates."""
    if type(transfer_minutes) is not int or transfer_minutes < 0:
        raise ValueError("Invalid transfer minutes")
    if incoming.destination_crs != onward.origin_crs:
        raise ValueError("Disconnected stations")
    return (
        onward.departure_estimated_at - incoming.arrival_estimated_at
    ).total_seconds() / 60 - transfer_minutes


def score_connection_risk(
    journey: Journey, evaluated_at: datetime | None = None, *, transfer_minutes: int = 15
) -> ConnectionRisk:
    """Map the worst planned transfer to existing v1 levels. Use only for relevant legs."""
    at = evaluated_at or datetime.now(UTC)
    _assert_aware(at, "evaluated_at")
    if not journey.legs:
        raise ValueError("Empty journey")
    margins = [
        transfer_margin(a, b, transfer_minutes)
        for a, b in zip(journey.legs, journey.legs[1:], strict=False)
    ]
    margin = min(margins, default=float("inf"))
    if margin <= 0 or any(leg.status == LegStatus.CANCELLED for leg in journey.legs):
        return ConnectionRisk(RiskLevel.CRITICAL, 1.0, at)
    if margin <= 15:
        return ConnectionRisk(RiskLevel.HIGH, 0.65, at)
    if margin <= 30:
        return ConnectionRisk(RiskLevel.MEDIUM, 0.35, at)
    return ConnectionRisk(RiskLevel.LOW, 0.0, at)


def compute_uncertainty(observations_count: int) -> UncertaintyEnvelope:
    """Conservative demo bounds. Counts alone cannot establish confidence."""
    if observations_count < 0:
        raise ValueError("Invalid observation count")
    return UncertaintyEnvelope(0, 30, Confidence.LOW)
