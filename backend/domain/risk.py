"""
Connection risk scoring.

Placeholder implementation — returns deterministic dummy values so the
frontend and infrastructure teams can integrate against a stable interface
before the real algorithm is built.

Replace the body of `score_connection_risk` with the real probabilistic model.
"""

from __future__ import annotations

from datetime import datetime, timezone

from .models import (
    Confidence,
    ConnectionRisk,
    Journey,
    RiskLevel,
    UncertaintyEnvelope,
)


def score_connection_risk(journey: Journey, evaluated_at: datetime | None = None) -> ConnectionRisk:
    """Return a ConnectionRisk for the worst connection in *journey*.

    Args:
        journey: The journey to evaluate.
        evaluated_at: Point in time to evaluate as-of (defaults to now UTC).

    Returns:
        A ConnectionRisk with level, score, and timestamp.
    """
    if evaluated_at is None:
        evaluated_at = datetime.now(tz=timezone.utc)

    # Placeholder: derive a naive score from the latest leg delay.
    # TODO: replace with a proper probabilistic buffer-time model.
    max_delay = 0.0
    for leg in journey.legs:
        if leg.delay is not None:
            max_delay = max(max_delay, leg.delay.delay_minutes)

    score = min(max_delay / 60.0, 1.0)
    level = _level_from_score(score)

    return ConnectionRisk(level=level, score=round(score, 4), updated_at=evaluated_at)


def compute_uncertainty(observations_count: int) -> UncertaintyEnvelope:
    """Return assumed uncertainty bounds calibrated to the number of observations.

    The p10/p90 values are placeholder bounds, not statistically validated
    percentiles. They must be replaced once historical railway delay data is
    available to fit a real distribution.
    """
    if observations_count == 0:
        return UncertaintyEnvelope(p10_minutes=0.0, p90_minutes=30.0, confidence=Confidence.LOW)
    if observations_count < 3:
        return UncertaintyEnvelope(p10_minutes=2.0, p90_minutes=20.0, confidence=Confidence.LOW)
    if observations_count < 6:
        return UncertaintyEnvelope(p10_minutes=3.0, p90_minutes=12.0, confidence=Confidence.MEDIUM)
    return UncertaintyEnvelope(p10_minutes=4.0, p90_minutes=8.0, confidence=Confidence.HIGH)


def _level_from_score(score: float) -> RiskLevel:
    if score < 0.25:
        return RiskLevel.LOW
    if score < 0.50:
        return RiskLevel.MEDIUM
    if score < 0.75:
        return RiskLevel.HIGH
    return RiskLevel.CRITICAL
