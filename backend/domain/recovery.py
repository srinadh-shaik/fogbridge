"""Conservative direct-service screening around the existing transfer recovery algorithm."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

from .alternatives import find_alternatives
from .assessment import (
    AssessmentRequest,
    Impact,
    Recovery,
    Timing,
    disruption,
    journey,
    needs_review,
    valid_leg,
)
from .disruptions import Bulletin
from .models import Leg
from .risk import transfer_margin
from .weather import IST


@dataclass(frozen=True)
class Search:
    """Readiness window and operational evidence shared across all replacement services."""

    request: AssessmentRequest
    first: Timing
    second: Timing
    inbound: Impact
    bulletin: Bulletin | None
    start: datetime
    end: datetime

    @property
    def dates(self) -> tuple[date, ...]:
        """Include both local calendar dates when the window crosses midnight."""
        first = self.start.astimezone(IST).date()
        last = self.end.astimezone(IST).date()
        return (first,) if first == last else (first, last)

    def _rank(self, options: list[Timing], limit: int) -> list[tuple[Timing, float]]:
        req = self.request
        trip = journey(self.first.leg, self.second.leg, req.evaluated_at, req.transfer_minutes)
        by_id = {(t.leg.train_uid, t.leg.service_date): t for t in options}
        ranked = find_alternatives(
            trip,
            max_results=limit,
            search_window_hours=req.search_hours,
            evaluated_at=req.evaluated_at,
            transfer_minutes=req.transfer_minutes,
            candidates=[t.leg for t in options],
        )
        return [
            (by_id[a.legs[0].train_uid, a.legs[0].service_date], a.total_delay_minutes)
            for a in ranked
        ]

    def _exclude(self, timing: Timing, impact: Impact) -> str | None:
        leg = timing.leg
        if impact.blocked:
            return impact.action.upper()
        if timing.departure_source == "confirmed":
            return "DEPARTED"
        if (
            leg.arrival_estimated_at <= leg.departure_estimated_at
            or timing.issue == "INVALID_CHRONOLOGY"
        ):
            return "INVALID_CHRONOLOGY"
        if leg.departure_estimated_at <= self.request.evaluated_at:
            return "DEPARTURE_NOT_FUTURE"
        if leg.departure_estimated_at <= self.start:
            return "NON_POSITIVE_MARGIN"
        if leg.departure_estimated_at > self.end:
            return "OUTSIDE_WINDOW"
        return None

    def screen_candidates(self, rows: Iterable[tuple[date, Leg]], result: Recovery) -> list[Timing]:
        """Reject invalid, duplicate, previously used and ineligible scheduled runs."""
        req = self.request
        rows = list(rows)
        used = {(t.leg.train_uid, t.leg.service_date) for t in (self.first, self.second)}
        counts = Counter((leg.train_uid, leg.service_date) for _, leg in rows)
        options = []
        for day, leg in rows:
            key = leg.train_uid, leg.service_date
            timing = Timing(leg)
            if not valid_leg(leg, req.transfer, req.destination, day):
                result.excluded.append({"reason": "INVALID_SERVICE"})
                continue
            impact = disruption(timing, self.bulletin, req.evaluated_at)
            if key in used:
                reason = "ORIGINAL_RUN"
            elif counts[key] != 1:
                reason = "DUPLICATE_RUN"
            else:
                reason = self._exclude(timing, impact)
            if reason:
                result.excluded.append({"train": key[0], "origin_date": key[1], "reason": reason})
            else:
                options.append(timing)
        return options

    def shortlist(self, options: list[Timing]) -> list[Leg]:
        """Limit costly live validation to the best plausible direct replacements."""
        if (
            self.bulletin is None
            or not self.bulletin.complete
            or needs_review(self.first, self.inbound, self.first.arrival_source, self.bulletin)
        ):
            return []
        plausible = [
            t
            for t in options
            if disruption(t, self.bulletin, self.request.evaluated_at).action
            not in ("unknown", "verify_segment")
        ]
        return [t.leg for t, _ in self._rank(plausible, min(3, self.request.max_results))]

    def finish(self, options: list[Timing], result: Recovery) -> None:
        """Recheck after timing updates, then rank confirmed and provisional options separately."""
        req = self.request
        inbound_review = needs_review(
            self.first, self.inbound, self.first.arrival_source, self.bulletin
        )
        verified, provisional = [], []
        for timing in options:
            impact = disruption(timing, self.bulletin, req.evaluated_at)
            reason = self._exclude(timing, impact)
            if reason:
                result.excluded.append(
                    {
                        "train": timing.leg.train_uid,
                        "origin_date": timing.leg.service_date,
                        "reason": reason,
                    }
                )
            elif (
                inbound_review
                or timing.arrival_source == "scheduled"
                or needs_review(timing, impact, timing.departure_source, self.bulletin)
            ):
                provisional.append(timing)
            else:
                verified.append(timing)
        for group, target, status in (
            (verified, result.recommended, "ELIGIBLE"),
            (provisional, result.requires_verification, "VERIFICATION_REQUIRED"),
        ):
            for timing, additional in self._rank(group, req.max_results):
                impact = disruption(timing, self.bulletin, req.evaluated_at)
                target.append(
                    timing.details()
                    | {
                        "remaining_margin_minutes": transfer_margin(
                            self.first.leg, timing.leg, req.transfer_minutes
                        ),
                        "additional_destination_minutes": additional,
                        "disruption": impact,
                        "verification_status": status,
                        "seat_availability": "UNKNOWN",
                        "explanation": (
                            "Direct service after transfer readiness. Check seats and railway updates."
                            if status == "ELIGIBLE"
                            else "Verify station timings and service through both stops before use."
                        ),
                    }
                )
        if result.status == "PARTIAL_SEARCH":
            return
        if result.recommended:
            result.status = "OPTIONS_FOUND"
        elif result.requires_verification:
            result.status = "VERIFY_OPTIONS"
        else:
            result.status = "NO_ELIGIBLE_ALTERNATIVES"
