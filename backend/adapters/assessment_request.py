"""Strict JSON boundary for POST /v1/assessments. No provider dependencies."""

import json
import math
import re
from datetime import date, datetime

from backend.application.simulation import SCENARIOS, scenario_request
from backend.domain.assessment import AssessmentRequest
from backend.domain.models import _assert_aware
from backend.domain.weather import IST

from .api_errors import ApiError

MAX_REQUEST_BYTES = 8192
_LIVE_FIELDS = {
    "mode",
    "incoming_train",
    "incoming_boarding_station",
    "incoming_boarding_date",
    "transfer_station",
    "onward_train",
    "onward_boarding_date",
    "destination_station",
    "transfer_minutes",
    "incoming_origin_date",
    "onward_origin_date",
}


def _unique(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _finite(token: str) -> float:
    number = float(token)
    if not math.isfinite(number):
        raise ValueError
    return number


def _decode(body: str | bytes | None) -> dict:
    if not isinstance(body, (str, bytes)) or not body:
        raise ApiError("INVALID_REQUEST")
    # Each character needs at least one UTF-8 byte. Bound work before encoding.
    if len(body) > MAX_REQUEST_BYTES:
        raise ApiError("REQUEST_TOO_LARGE")
    try:
        raw = body.encode("utf-8") if isinstance(body, str) else body
        if len(raw) > MAX_REQUEST_BYTES:
            raise ApiError("REQUEST_TOO_LARGE")
        data = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique,
            parse_float=_finite,
            parse_constant=_finite,
        )
    except (ValueError, RecursionError):
        raise ApiError("INVALID_JSON") from None
    if not isinstance(data, dict):
        raise ApiError("INVALID_REQUEST")
    return data


def _invalid(field: str, reason: str) -> ApiError:
    return ApiError("VALIDATION_ERROR", field=field, reason=reason)


def _text(data: dict, field: str) -> str:
    if field not in data:
        raise _invalid(field, "REQUIRED")
    value = data[field]
    if value is None:
        raise _invalid(field, "NULL_NOT_ALLOWED")
    if not isinstance(value, str):
        raise _invalid(field, "INVALID_TYPE")
    return value


def _train(data: dict, field: str) -> str:
    number = _text(data, field)
    if not re.fullmatch("[0-9]{1,6}", number):
        raise _invalid(field, "INVALID_TRAIN_NUMBER")
    return number


def _station(data: dict, field: str) -> str:
    code = _text(data, field)
    if not re.fullmatch("[A-Za-z0-9]{1,10}", code):
        raise _invalid(field, "INVALID_STATION_CODE")
    return code.upper()


def _day(data: dict, field: str) -> date:
    value = _text(data, field)
    try:
        day = date.fromisoformat(value)
        if day.isoformat() != value:  # Exclude compact and ISO week dates.
            raise ValueError
        return day
    except ValueError:
        raise ApiError("INVALID_JOURNEY_DATES", field=field, reason="INVALID_DATE") from None


def _dates(data: dict, leg: str, window: tuple[date, date] | None) -> tuple[date, date | None]:
    field = f"{leg}_boarding_date"
    boarding = _day(data, field)
    if window is not None and not window[0] <= boarding <= window[1]:
        raise ApiError("INVALID_JOURNEY_DATES", field=field, reason="OUTSIDE_BOARDING_WINDOW")
    field = f"{leg}_origin_date"
    origin = _day(data, field) if field in data else None
    if origin is not None and not 0 <= (boarding - origin).days <= 30:
        raise ApiError("INVALID_JOURNEY_DATES", field=field, reason="ORIGIN_OFFSET")
    return boarding, origin


def parse_assessment_request(
    body: str | bytes | None,
    *,
    evaluated_at: datetime | None = None,
    boarding_window: tuple[date, date] | None = None,
) -> AssessmentRequest:
    """Decode the original JSON body before any live dependency is constructed.

    Args:
        body: UTF-8 JSON after any transport decoding.
        evaluated_at: Optional aware server clock reading for live assessment.
        boarding_window: Optional inclusive server bounds on both IST boarding days.

    Returns:
        A validated live request or the complete fixed simulation request.
    """
    data = _decode(body)
    mode = _text(data, "mode")
    if mode == "simulation":
        if data.keys() - {"mode", "scenario"}:
            raise ApiError("UNKNOWN_FIELD")
        scenario = _text(data, "scenario")
        if scenario not in SCENARIOS:
            raise ApiError("UNKNOWN_SCENARIO")
        return scenario_request(scenario)
    if mode != "live":
        raise ApiError("UNSUPPORTED_MODE")
    if data.keys() - _LIVE_FIELDS:
        raise ApiError("UNKNOWN_FIELD")

    incoming = _train(data, "incoming_train")
    onward = _train(data, "onward_train")
    if incoming == onward:
        raise _invalid("onward_train", "SAME_TRAIN")
    start = _station(data, "incoming_boarding_station")
    transfer = _station(data, "transfer_station")
    destination = _station(data, "destination_station")
    if len({start, transfer, destination}) != 3:
        raise ApiError("INVALID_STATION_COMBINATION")

    incoming_day, incoming_origin = _dates(data, "incoming", boarding_window)
    onward_day, onward_origin = _dates(data, "onward", boarding_window)
    if onward_day < incoming_day:
        raise ApiError(
            "INVALID_JOURNEY_DATES", field="onward_boarding_date", reason="BOARDING_ORDER"
        )
    minutes = data.get("transfer_minutes", 15)
    if type(minutes) is not int or not 0 <= minutes <= 1440:
        raise _invalid("transfer_minutes", "INVALID_TRANSFER_MINUTES")

    now = evaluated_at if evaluated_at is not None else datetime.now(IST)
    _assert_aware(now, "evaluated_at")
    try:
        return AssessmentRequest(
            mode="live",
            evaluated_at=now,
            incoming=incoming,
            incoming_from=start,
            incoming_date=incoming_day,
            incoming_origin_date=incoming_origin,
            transfer=transfer,
            onward=onward,
            onward_date=onward_day,
            onward_origin_date=onward_origin,
            destination=destination,
            transfer_minutes=minutes,
        )
    except ValueError:
        # The domain also checks that the recovery window fits the calendar.
        raise ApiError("INVALID_JOURNEY_DATES") from None
