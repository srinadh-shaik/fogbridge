"""
Alternative routing engine.

Given a disrupted journey, enumerates substitute services from the synthetic
timetable and ranks them by total delay (ascending).

Placeholder implementation — the ranking logic and uncertainty propagation
are stubs to be replaced with a real algorithm.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .models import (
    Alternative,
    AlternativeTradeOffs,
    Confidence,
    Journey,
    Leg,
    UncertaintyEnvelope,
)
from .timetable import find_legs


def find_alternatives(
    journey: Journey,
    max_results: int = 5,
    search_window_hours: float = 2.0,
) -> list[Alternative]:
    """Return up to *max_results* alternative journeys for a disrupted *journey*.

    Searches the synthetic timetable for direct legs from the journey's origin
    to destination departing within *search_window_hours* of now.

    Returns an empty list when no alternatives exist.
    """
    now = datetime.now(tz=timezone.utc)
    earliest = now
    latest = now + timedelta(hours=search_window_hours)

    candidate_legs = find_legs(
        origin_crs=journey.origin_crs,
        destination_crs=journey.destination_crs,
        earliest_departure_at=earliest,
        latest_departure_at=latest,
    )

    alternatives: list[Alternative] = []
    for idx, leg in enumerate(candidate_legs):
        # Skip legs that are already in the journey.
        if any(existing.train_uid == leg.train_uid for existing in journey.legs):
            continue

        # Placeholder delay calculation.
        original_arrival = journey.legs[-1].arrival_scheduled_at
        alt_arrival = leg.arrival_estimated_at
        extra_minutes = max((alt_arrival - original_arrival).total_seconds() / 60.0, 0.0)

        saved_risk = max(
            0.0,
            journey.connection_risk.score - 0.1 * (idx + 1),
        )

        alt = Alternative(
            alternative_id=f"alt_{journey.journey_id}_{idx:02d}",
            journey_id=journey.journey_id,
            legs=[leg],
            total_delay_minutes=round(extra_minutes, 1),
            uncertainty=UncertaintyEnvelope(
                p10_minutes=max(0.0, extra_minutes - 10),
                p90_minutes=extra_minutes + 15,
                confidence=Confidence.LOW,
            ),
            trade_offs=AlternativeTradeOffs(
                extra_changes=0,
                extra_minutes=round(extra_minutes, 1),
                saved_connection_risk=round(saved_risk, 4),
            ),
            valid_until=now + timedelta(minutes=15),
        )
        alternatives.append(alt)

        if len(alternatives) >= max_results:
            break

    # Sort by ascending total delay.
    alternatives.sort(key=lambda a: a.total_delay_minutes)
    return alternatives
