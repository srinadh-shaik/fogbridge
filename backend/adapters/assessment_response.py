"""Allowlisted passenger projection of one assessment, separate from CLI diagnostics."""

from datetime import datetime
from math import isfinite

from backend.domain.assessment import Assessment, Impact
from backend.domain.models import _assert_aware
from backend.domain.weather import Fog, Visibility

from .api_errors import ApiError
from .execution import Outcome
from .historical_store import DATASET

_SIMULATION = "FogBridge simulation"
_ISSUES = {
    "STALE_OBSERVATION": "the latest update was too old",
    "FUTURE_OBSERVATION": "the update was dated after this assessment",
    "LIVE_UNAVAILABLE": "current train information was unavailable",
    "RUN_MISMATCH": "the update was for a different train run",
    "AMBIGUOUS_ROUTE": "the route could not be matched to your stops",
    "AMBIGUOUS_SEQUENCE": "the order of stops was unclear",
    "UNVERIFIED_STOPS": "service at your stops was unconfirmed",
    "CONFIRMED_SKIPPED_STOP": "the train skips a required stop",
    "RUN_EXCEPTION": "a service change needs checking",
    "INVALID_CHRONOLOGY": "the reported timings were inconsistent",
    "INVALID_STATION_DATA": "the station update could not be verified",
    "DISRUPTION_UNRESOLVED": "a previous disruption has not been resolved",
    "PROVIDER_UNAVAILABLE": "the update request failed",
    "CHECK_SKIPPED_BUDGET": "the assessment reached its check limit",
    "CHECK_SKIPPED_DEADLINE": "there was no time left to check",
    "CHECK_SKIPPED_POLICY": "this check was outside the assessment scope",
    "PROVIDER_QUOTA_EXHAUSTED": "the railway data service reached its monthly limit",
}
_KINDS = {
    "CANCELLED",
    "SKIPPED_STOP",
    "DIVERTED",
    "RESCHEDULED",
    "PARTIAL_SOURCE",
    "PARTIAL_DESTINATION",
    "PARTIALLY_CANCELLED",
    "UNKNOWN",
}
_HISTORY_GAPS = {
    "NO_AGGREGATE": "No historical sample is available for this timetable.",
    "SCHEDULE_MISMATCH": "The historical sample does not match this timetable.",
    "HISTORY_CUTOFF": "The historical sample could not be verified for this assessment date.",
    "HISTORY_UNAVAILABLE": "No comparable historical observations are available.",
}


def _instant(value: datetime | str | None) -> str | None:
    if value is None:
        return None
    stamp = datetime.fromisoformat(value) if isinstance(value, str) else value
    _assert_aware(stamp, "assessment timestamp")
    return stamp.isoformat()


def _number(value: float | None) -> float | None:
    if value is not None and (type(value) not in (float, int) or not isfinite(value)):
        raise ApiError("INTERNAL_ERROR")
    return value


def _issue(row: dict, now: datetime) -> str | None:
    issue = row["issue"]
    if issue is None:
        return None
    if issue == "STALE_OR_FUTURE" and row["observed_at"] is not None:
        return "FUTURE_OBSERVATION" if row["observed_at"] > now else "STALE_OBSERVATION"
    return issue if issue in _ISSUES else "LIVE_UNAVAILABLE"


def _identity(row: dict) -> dict:
    return {
        "train": row["train"],
        "boarding_date": row["boarding_date"].isoformat(),
        "origin_date": row["origin_date"],
        "observed_at": _instant(row["observed_at"]),
    }


def _event(row: dict, event: str) -> dict:
    return {
        f"{event}_scheduled_at": _instant(row[f"{event}_scheduled_at"]),
        f"{event}_estimated_at": _instant(row[f"{event}_estimated_at"]),
        f"{event}_source": row[f"{event}_source"],
    }


def _segment(row: dict | None, event: str, now: datetime) -> dict | None:
    if row is None:
        return None
    return {
        **_identity(row),
        "boarding_station": row["from"],
        **_event(row, event),
        "issue": _issue(row, now),
    }


def _kinds(impact: Impact) -> list[str]:
    return [kind if kind in _KINDS else "UNKNOWN" for kind in impact.kinds]


def _stop_concern(impact: Impact) -> str:
    if impact.action == "unknown":
        return "disruption information could not be verified"
    if "DIVERTED" in impact.kinds:
        return "a diversion may affect your stops"
    if any(kind.startswith("PARTIAL") for kind in impact.kinds):
        return "a partial cancellation may affect your stops"
    return "service through both stops needs confirmation"


def _older_than_notice(row: dict, result: Assessment) -> bool:
    notice = result.data_quality.get("bulletin_observed_at")
    return notice is None or row["observed_at"] is None or row["observed_at"] < notice


def _reasons(result: Assessment, journey: dict) -> list[str]:
    # Keep the engine's order and translate only recognized, normalized evidence.
    reasons = []
    for reason in result.connection.reasons:
        if reason == result.connection.timing_outcome:
            reasons.append(reason)
            continue
        label, _, cause = reason.partition("_")
        if label not in ("INCOMING", "ONWARD"):
            continue
        leg = label.lower()
        row = result.journey[leg]
        if row and cause == row["issue"]:
            reasons.append(f"{label}_{journey[leg]['issue']}")
        elif cause in ("RUN_UNRESOLVED", "SCHEDULE_ONLY", "DEPARTED") or (
            cause == result.disruptions[leg].action.upper()
        ):
            reasons.append(reason)
    return reasons


def _explanation(result: Assessment, journey: dict, reasons: list[str]) -> str:
    decision = result.connection.feasibility
    if decision == "INSUFFICIENT_DATA":
        legs = " and ".join(
            leg for leg in ("incoming", "onward") if f"{leg.upper()}_RUN_UNRESOLVED" in reasons
        )
        return (
            f"We could not identify a unique run for the {legs} train. "
            "Check the boarding details and confirm the train’s origin date."
        )
    if decision == "OPERATIONALLY_BLOCKED":
        if "ONWARD_DEPARTED" in reasons and not result.disruptions["incoming"].blocked:
            return "The onward train has departed. Check replacement services."
        leg = "incoming" if result.disruptions["incoming"].blocked else "onward"
        action = result.disruptions[leg].action
        cause = "is cancelled" if action == "cancelled" else "cannot serve both required stops"
        next_step = (
            "Replan from your starting station."
            if leg == "incoming"
            else "Check replacement services."
        )
        return f"The {leg} train {cause}. {next_step}"
    if decision == "VERIFICATION_REQUIRED":
        details = []
        for leg, event in (("incoming", "arrival"), ("onward", "departure")):
            segment = journey[leg]
            impact = result.disruptions[leg]
            causes = []
            if impact.unresolved:
                causes.append(_stop_concern(impact))
            if impact.action == "refresh_times" and _older_than_notice(result.journey[leg], result):
                causes.append("the latest timing does not cover a rescheduling notice")
            if segment["issue"]:
                causes.append(_ISSUES[segment["issue"]])
            if segment[f"{event}_source"] == "scheduled":
                causes.append(f"we used the scheduled {event}")
            if causes:
                details.append(f"For {leg} train {segment['train']}, " + " and ".join(causes) + ".")
        details.append("Verify the timings and stops before relying on this connection.")
        if result.connection.timing_outcome == "PROJECTED_INFEASIBLE":
            details.append("Departure is projected before you would be ready. Check alternatives.")
        return " ".join(details)
    # Use the domain's timing guidance and add a next step where it gives only the margin.
    guidance = result.connection.explanation
    if decision in ("ZERO_MARGIN", "PROJECTED_INFEASIBLE"):
        if result.recovery.recommended:
            return guidance + " Check the direct alternatives and confirm seats."
        if result.recovery.requires_verification:
            return guidance + " Verify the listed alternatives before changing trains."
        return guidance + " Ask railway staff about other routes."
    return guidance


def _connection(result: Assessment, journey: dict) -> dict:
    decision = result.connection
    reasons = _reasons(result, journey)
    return {
        "transfer_minutes": decision.transfer_minutes,
        "scheduled_gap_minutes": _number(decision.scheduled_gap_minutes),
        "scheduled_margin_minutes": _number(decision.scheduled_margin_minutes),
        "remaining_margin_minutes": _number(decision.remaining_margin_minutes),
        "ready_estimated_at": _instant(decision.ready_at),
        "timing_outcome": decision.timing_outcome,
        "timing_basis": decision.timing_basis,
        "feasibility": decision.feasibility,
        "risk_level": decision.level.value if decision.level is not None else None,
        "verification_required": decision.feasibility == "VERIFICATION_REQUIRED",
        "reasons": reasons,
        "explanation": _explanation(result, journey, reasons),
    }


def _option(row: dict, result: Assessment) -> dict:
    reasons: list[str] = []
    explanation = "This direct service leaves after your transfer. Check seats and railway updates."
    if row["verification_status"] == "VERIFICATION_REQUIRED":
        impact = row["disruption"]
        details = []
        if impact.unresolved:
            reasons.extend(_kinds(impact))
            reasons.append("SEGMENT_UNVERIFIED")
            details.append(_stop_concern(impact))
        if impact.action == "refresh_times" and _older_than_notice(row, result):
            reasons.append("RESCHEDULED")
            details.append("the latest timing does not cover a rescheduling notice")
        if issue := _issue(row, result.evaluated_at):
            reasons.append(issue)
            details.append(_ISSUES[issue])
        if row.get("shortlisted") is False and not impact.unresolved:
            reasons.append("CHECK_SKIPPED_POLICY")
            details.append("this option was outside the shortlist for timing checks")
        scheduled = [
            event for event in ("departure", "arrival") if row[f"{event}_source"] == "scheduled"
        ]
        if scheduled:
            reasons.append("SCHEDULE_ONLY")
            details.append("we used the scheduled " + " and ".join(scheduled))
        explanation = ". ".join(detail.capitalize() for detail in details)
        if explanation:
            explanation += ". "
        explanation += "Confirm the departure, both stops and seat availability."
    return {
        **_identity(row),
        **_event(row, "departure"),
        **_event(row, "arrival"),
        "remaining_margin_minutes": _number(row["remaining_margin_minutes"]),
        "additional_destination_minutes": _number(row["additional_destination_minutes"]),
        "verification_status": row["verification_status"],
        "verification_reasons": reasons,
        "seat_availability": "UNKNOWN",
        "explanation": explanation,
    }


def _weather(data: dict, station: str, simulated: bool) -> dict:
    available = data["available"]
    source = None
    if simulated:
        source = _SIMULATION
    elif data.get("source") in ("Open-Meteo", "Open-Meteo (https://open-meteo.com/)"):
        source = "Open-Meteo"
    reason = None
    if available:
        # weather_report builds this from normalized station and forecast measurements.
        advisory = data["advisory"]
    elif data.get("reason") == "CHECK_SKIPPED_DEADLINE":
        reason = "CHECK_SKIPPED_DEADLINE"
        advisory = "There was no time to retrieve the forecast. Monitor railway updates."
    elif data.get("reason") == "NO_COORDINATES":
        reason = "NO_COORDINATES"
        advisory = "The station location is unavailable for a local forecast."
    else:
        reason = "WEATHER_UNAVAILABLE"
        advisory = "No usable forecast is available near arrival. Monitor railway updates."
    return {
        "available": available,
        "simulated": simulated,
        "source": source,
        "station": station,
        "forecast_estimated_at": _instant(data.get("forecast_time")),
        "observed_at": _instant(data.get("retrieved_at")),
        "visibility_metres": _number(data.get("visibility_metres")),
        "visibility_category": Visibility(data.get("visibility_category", "UNKNOWN")).value,
        "fog_indication": Fog(data.get("fog_indication", "UNKNOWN")).value,
        "advisory": advisory,
        "reason": reason,
    }


def _historical(data: dict, simulated: bool) -> dict:
    source = None
    if simulated:
        source = _SIMULATION
    elif isinstance(data.get("source"), dict) and data["source"].get("dataset") == DATASET:
        source = DATASET
    incoming = paired = reason = None
    if data["available"]:
        sample = data["incoming"]["all"]
        pairs = data["paired"]
        incoming = {
            "accepted_observations": sample["count"],
            "median_delay_minutes": _number(sample["median"]),
            "threshold_minutes": _number(sample["threshold_minutes"]),
            "exceedances": sample["exceedances"],
            "coverage": sample["coverage"]["band"],
            "incomplete": sample["coverage"]["incomplete"],
        }
        paired = {
            "available": pairs["available"],
            "matched_observations": pairs["count"],
            "positive_margins": pairs["positive"],
            "zero_margins": pairs["zero"],
            "negative_margins": pairs["negative"],
            "coverage": pairs["coverage"]["band"],
            "incomplete": pairs["coverage"]["incomplete"],
        }
        label = "fictional" if simulated else "historical"
        advisory = (
            f"In this {label} sample, {sample['exceedances']} of {sample['count']} incoming delays "
            f"exceeded {sample['threshold_minutes']} minutes. "
            f"Both trains had records on {pairs['count']} matching dates. "
            "These observations cannot predict this connection."
        )
    else:
        reason = data.get("reason")
        if reason not in _HISTORY_GAPS:
            reason = "HISTORY_UNAVAILABLE"
        advisory = _HISTORY_GAPS[reason]
    return {
        "available": data["available"],
        "simulated": simulated,
        "source": source,
        "incoming": incoming,
        "paired": paired,
        "advisory": advisory,
        "reason": reason,
    }


def _quality(
    result: Assessment, journey: dict, weather: dict, history: dict
) -> tuple[dict, list[str]]:
    quality = result.data_quality
    limitations = []
    warnings = []
    if result.mode == "simulation":
        warnings.append("Simulation only. All journey evidence is fictional.")
    if not quality["timetable_resolved"]:
        limitations.extend(
            reason
            for reason in result.connection.reasons
            if reason in ("INCOMING_RUN_UNRESOLVED", "ONWARD_RUN_UNRESOLVED")
        )
    else:
        for leg in ("incoming", "onward"):
            if issue := journey[leg]["issue"]:
                limitations.append(f"{leg.upper()}_{issue}")
        if result.connection.timing_basis in ("mixed", "schedule_only"):
            warnings.append("Timetable values are provisional. Verify current train timings.")
        if not quality["bulletin_fresh"] or not quality["bulletin_complete"]:
            if quality["bulletin_observed_at"] is None:
                limitations.append("BULLETIN_UNAVAILABLE")
            else:
                if not quality["bulletin_fresh"]:
                    limitations.append("BULLETIN_NOT_CURRENT")
                if not quality["bulletin_complete"]:
                    limitations.append("BULLETIN_INCOMPLETE")
            warnings.append("Disruption information is incomplete or outdated. Verify both trains.")
        if any(i.action == "no_matching_alert" for i in result.disruptions.values()):
            warnings.append("A missing alert does not guarantee normal service.")
        if result.recovery.status == "PARTIAL_SEARCH":
            limitations.append("PARTIAL_SEARCH")
            warnings.append("Some timetables were unavailable. Other direct trains may exist.")
        if history["available"]:
            incoming, paired = history["incoming"], history["paired"]
            if incoming["coverage"] == "LIMITED":
                limitations.append("LIMITED_HISTORICAL_SAMPLE")
            elif paired["coverage"] == "LIMITED":
                limitations.append("LIMITED_PAIRED_SAMPLE")
            if incoming["incomplete"] or paired["incomplete"]:
                limitations.append("INCOMPLETE_HISTORY")
        else:
            limitations.append(history["reason"])
            warnings.append("No applicable historical sample.")
        if not weather["available"]:
            limitations.append(weather["reason"])
            warnings.append("No usable transfer weather forecast.")
    return {
        "timetable_resolved": quality["timetable_resolved"],
        "incoming_fresh": quality.get("incoming_fresh"),
        "onward_fresh": quality.get("onward_fresh"),
        "bulletin_fresh": quality.get("bulletin_fresh"),
        "bulletin_complete": quality.get("bulletin_complete"),
        "bulletin_observed_at": _instant(quality.get("bulletin_observed_at")),
        "limitations": limitations,
    }, warnings


def assessment_response(result: Assessment, request_id: str) -> dict:
    """Project one application result into the passenger contract.

    Args:
        result: The normalized assessment, before diagnostic serialization.
        request_id: Opaque server correlation ID.

    Returns:
        A JSON-ready v1 response. Raises ApiError for an essential timetable
        failure or invalid resolved chronology.
    """
    if result.data_quality.get("timetable_unavailable"):
        cause = result.data_quality.get("timetable_failure")
        if cause == Outcome.MONTHLY:
            raise ApiError("PROVIDER_QUOTA_EXHAUSTED")
        if cause == Outcome.DEADLINE:
            raise ApiError("ASSESSMENT_DEADLINE_EXCEEDED")
        raise ApiError("RAILWAY_UNAVAILABLE")
    if "INVALID_CONNECTION_CHRONOLOGY" in result.connection.reasons:
        raise ApiError("INVALID_CONNECTION_CHRONOLOGY")
    simulated = result.mode == "simulation"
    query = result.journey["request"]
    journey = {
        "transfer_station": query["transfer"],
        "destination_station": query["destination"],
        "incoming": _segment(result.journey["incoming"], "arrival", result.evaluated_at),
        "onward": _segment(result.journey["onward"], "departure", result.evaluated_at),
    }
    weather = _weather(result.weather, query["transfer"], simulated)
    history = _historical(result.historical, simulated)
    quality, warnings = _quality(result, journey, weather, history)
    return {
        "api_version": "v1",
        "request_id": request_id,
        "mode": result.mode,
        "scenario": query["scenario"] if simulated else None,
        "observed_at": _instant(result.evaluated_at),
        "journey": journey,
        "connection": _connection(result, journey),
        "disruptions": {
            leg: {
                "action": result.disruptions[leg].action,
                "kinds": _kinds(result.disruptions[leg]),
            }
            for leg in ("incoming", "onward")
        },
        "weather": weather,
        "historical": history,
        "recovery": {
            "status": result.recovery.status,
            "recommended": [_option(row, result) for row in result.recovery.recommended],
            "requires_verification": [
                _option(row, result) for row in result.recovery.requires_verification
            ],
        },
        "data_quality": quality,
        "warnings": warnings,
    }
