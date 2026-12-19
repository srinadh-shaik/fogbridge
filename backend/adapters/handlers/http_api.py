"""Native HTTP API payload 2.0 handler. API Gateway owns CORS and preflight."""

import base64
import binascii
import json
import re
from collections.abc import Callable
from datetime import date, datetime
from uuid import uuid4

from backend.adapters.api_errors import ApiError
from backend.adapters.assessment_live import LiveProviders
from backend.adapters.assessment_request import MAX_REQUEST_BYTES, parse_assessment_request
from backend.adapters.assessment_response import assessment_response
from backend.adapters.rail_client import RailError
from backend.application.assessment import assess
from backend.domain.assessment import Assessment, AssessmentRequest

_ROUTES = {"/health": "GET", "/v1/assessments": "POST"}
_ERROR_STATUS = {
    "INVALID_JSON": 400,
    "INVALID_REQUEST": 400,
    "UNKNOWN_FIELD": 400,
    "ROUTE_NOT_FOUND": 404,
    "METHOD_NOT_ALLOWED": 405,
    "REQUEST_TOO_LARGE": 413,
    "UNSUPPORTED_MEDIA_TYPE": 415,
    "VALIDATION_ERROR": 422,
    "UNSUPPORTED_MODE": 422,
    "UNKNOWN_SCENARIO": 422,
    "INVALID_JOURNEY_DATES": 422,
    "INVALID_STATION_COMBINATION": 422,
    "INVALID_CONNECTION_CHRONOLOGY": 422,
    "RATE_LIMITED": 429,
    "LIVE_DISABLED": 503,
    "RAILWAY_UNAVAILABLE": 503,
    "PROVIDER_QUOTA_EXHAUSTED": 503,
    "ASSESSMENT_DEADLINE_EXCEEDED": 504,
    "INTERNAL_ERROR": 500,
}
_MAX_BASE64 = 4 * ((MAX_REQUEST_BYTES + 2) // 3)
_JSON_TYPE = re.compile(
    r'application/json(?:[ \t]*;[ \t]*charset[ \t]*=[ \t]*(?:utf-8|"utf-8"))?',
    re.IGNORECASE | re.ASCII,
)


def _request_id(event: dict) -> str:
    # Only the gateway correlation field is public. Ignore client headers and Lambda IDs.
    context = event.get("requestContext")
    value = context.get("requestId") if isinstance(context, dict) else None
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_+=-]{1,128}", value):
        return value
    return uuid4().hex


def _route(event: dict) -> str:
    context = event.get("requestContext")
    if event.get("version") != "2.0" or not isinstance(context, dict):
        raise ApiError("INVALID_REQUEST")
    http = context.get("http")
    if not isinstance(http, dict):
        raise ApiError("INVALID_REQUEST")
    method = http.get("method")
    path = event.get("rawPath")
    if (
        not isinstance(method, str)
        or not re.fullmatch("[A-Z]+", method)
        or not isinstance(path, str)
        or not path.startswith("/")
    ):
        raise ApiError("INVALID_REQUEST")
    if path not in _ROUTES:
        raise ApiError("ROUTE_NOT_FOUND")
    if method != _ROUTES[path]:
        raise ApiError("METHOD_NOT_ALLOWED")
    for source in (event, context):
        if source.get("routeKey", "$default") not in ("$default", f"{method} {path}"):
            raise ApiError("INVALID_REQUEST")
    params = event.get("queryStringParameters")
    if event.get("rawQueryString") not in (None, "") or params not in (None, {}):
        raise ApiError("INVALID_REQUEST")
    if type(event.get("isBase64Encoded", False)) is not bool:
        raise ApiError("INVALID_REQUEST")
    return path


def _media_headers(headers: object) -> dict[str, str]:
    if headers is None:
        return {}
    if not isinstance(headers, dict):
        raise ApiError("INVALID_REQUEST")
    media = {}
    for key, value in headers.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise ApiError("INVALID_REQUEST")
        name = key.lower()
        if name in ("content-type", "content-encoding"):
            if name in media:
                raise ApiError("UNSUPPORTED_MEDIA_TYPE")
            media[name] = value.strip(" \t")
    return media


def _body(event: dict) -> str | bytes:
    body = event.get("body")
    if not isinstance(body, str) or not body:
        raise ApiError("INVALID_REQUEST")
    if not event.get("isBase64Encoded"):
        return body
    if len(body) > _MAX_BASE64:
        raise ApiError("REQUEST_TOO_LARGE")
    try:
        decoded = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError):
        raise ApiError("INVALID_JSON") from None
    # Strict decoding alone permits excess padding and nonzero unused bits.
    if base64.b64encode(decoded).decode("ascii") != body:
        raise ApiError("INVALID_JSON")
    return decoded


def _response(status: int, payload: dict, *, allow: str | None = None) -> dict:
    headers = {"Content-Type": "application/json", "Cache-Control": "no-store"}
    if allow:
        headers["Allow"] = allow
    return {
        "statusCode": status,
        "headers": headers,
        "body": json.dumps(payload, allow_nan=False, separators=(",", ":")),
        "isBase64Encoded": False,
    }


def handler(
    event: object,
    context: object = None,
    *,
    live: Callable[[AssessmentRequest], Assessment] | None = None,
    evaluated_at: datetime | None = None,
    boarding_window: tuple[date, date] | None = None,
) -> dict:
    """Handle one HTTP API v2 invocation with live access disabled by default.

    Args:
        event: API Gateway event.
        context: Lambda runtime context, never included in public responses.
        live: Trusted live service, such as LiveProviders, injected only by a
            restricted server entry point. The standard two-argument call disables live.
        evaluated_at: Optional per-invocation clock reading for live requests.
        boarding_window: Optional server limits on live boarding dates.

    Returns:
        A JSON proxy response containing either the public result or a safe error.
    """
    if not isinstance(event, dict):
        event = {}
    request_id = _request_id(event)
    try:
        path = _route(event)
        media = _media_headers(event.get("headers"))
        if path == "/health":
            if event.get("body") not in (None, ""):
                raise ApiError("INVALID_REQUEST")
            return _response(200, {"status": "ok", "service": "fogbridge", "api_version": "v1"})

        if not _JSON_TYPE.fullmatch(media.get("content-type", "")) or (
            media.get("content-encoding", "identity").lower() != "identity"
        ):
            raise ApiError("UNSUPPORTED_MEDIA_TYPE")
        request = parse_assessment_request(
            _body(event), evaluated_at=evaluated_at, boarding_window=boarding_window
        )
        if request.mode == "simulation":
            result = assess(request)
        else:
            if not callable(live):
                raise ApiError("LIVE_DISABLED")
            try:
                result = (
                    live(request, runtime=context)
                    if isinstance(live, LiveProviders)
                    else live(request)
                )
            except RailError:
                raise ApiError("RAILWAY_UNAVAILABLE") from None
            if result.mode != "live":
                raise ApiError("INTERNAL_ERROR")
        return _response(200, assessment_response(result, request_id))
    except ApiError as exc:
        allow = _ROUTES[event["rawPath"]] if exc.code == "METHOD_NOT_ALLOWED" else None
        return _response(_ERROR_STATUS[exc.code], exc.to_dict(request_id), allow=allow)
    except Exception:
        # Exceptions and request data may contain private provider details.
        return _response(500, ApiError("INTERNAL_ERROR").to_dict(request_id))
