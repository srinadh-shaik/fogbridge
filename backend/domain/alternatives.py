"""Direct replacements from the transfer station, evaluated at an explicit instant."""

from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from math import isfinite

from .models import (
    Alternative,
    AlternativeTradeOffs,
    Confidence,
    Journey,
    Leg,
    LegStatus,
    UncertaintyEnvelope,
    _assert_aware,
)
from .risk import score_connection_risk, transfer_margin
from .timetable import find_legs


def find_alternatives(
    journey: Journey,
    max_results: int = 5,
    search_window_hours: float = 24.0,
    *,
    evaluated_at: datetime | None = None,
    transfer_minutes: int = 15,
    connection_index: int = 0,
    candidates: Iterable[Leg] | None = None,
) -> list[Alternative]:
    """Replace the onward suffix with one direct leg. Pass pre-screened provider candidates.

    The caller supplies the active connection and excludes confirmed departures,
    diversions and stale live estimates. Without candidates, use synthetic fixtures.
    """
    now = evaluated_at or datetime.now(UTC)
    _assert_aware(now, "evaluated_at")
    if not 0 <= connection_index < len(journey.legs) - 1:
        raise ValueError("Expected an incoming and an onward leg")
    if not 1 <= max_results <= 10 or not isfinite(search_window_hours) or search_window_hours <= 0:
        raise ValueError("Invalid search limits")
    incoming = journey.legs[connection_index]
    if incoming.status == LegStatus.CANCELLED:
        return []
    risk = score_connection_risk(journey, now, transfer_minutes=transfer_minutes)
    ready = incoming.arrival_estimated_at + timedelta(minutes=transfer_minutes)
    start = max(now, ready)
    end = start + timedelta(hours=search_window_hours)
    if candidates is None:
        candidates = find_legs(incoming.destination_crs, journey.destination_crs, start, end)
    used = {(leg.train_uid, leg.service_date) for leg in journey.legs}
    results = []
    for leg in candidates:
        run = (leg.train_uid, leg.service_date)
        if run in used or leg.status == LegStatus.CANCELLED:
            continue
        if (
            leg.origin_crs != incoming.destination_crs
            or leg.destination_crs != journey.destination_crs
        ):
            continue
        dep = leg.departure_estimated_at
        arr = leg.arrival_estimated_at
        if not start < dep <= end or arr <= dep:
            continue
        used.add(run)
        extra = max(0.0, (arr - journey.legs[-1].arrival_scheduled_at).total_seconds() / 60)
        revised = replace(journey, legs=[*journey.legs[: connection_index + 1], leg])
        new_risk = score_connection_risk(revised, now, transfer_minutes=transfer_minutes)
        results.append(
            Alternative(
                alternative_id=f"alt_{journey.journey_id}_{leg.train_uid}_{leg.service_date}",
                journey_id=journey.journey_id,
                legs=[leg],
                total_delay_minutes=extra,
                uncertainty=UncertaintyEnvelope(max(0, extra - 10), extra + 15, Confidence.LOW),
                trade_offs=AlternativeTradeOffs(
                    0, extra, round(max(0, risk.score - new_risk.score), 4)
                ),
                valid_until=min(now + timedelta(minutes=15), dep),
            )
        )
    results.sort(
        key=lambda a: (
            a.legs[0].arrival_estimated_at,
            -transfer_margin(incoming, a.legs[0], transfer_minutes),
            a.alternative_id,
        )
    )
    return results[:max_results]
