"""Offline HTTP API v2 invocations through the native Lambda entry point."""

import base64
import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from backend.adapters.api_errors import ApiError
from backend.adapters.assessment_live import LiveProviders
from backend.adapters.assessment_response import assessment_response
from backend.adapters.handlers.http_api import handler
from backend.adapters.open_meteo import OpenMeteoClient
from backend.adapters.rail_client import RailError
from backend.application.assessment import assess
from backend.application.simulation import SCENARIOS, scenario_request, synthetic_history

from .test_assessment import NOW, PLAN, REQUEST, _Rail

PATH = "/v1/assessments"
SIM = {"mode": "simulation", "scenario": "comfortable"}
LIVE = {
    "mode": "live",
    "incoming_train": "00101",
    "incoming_boarding_station": "aaaa",
    "incoming_boarding_date": "2026-01-09",
    "transfer_station": "bbbb",
    "onward_train": "00202",
    "onward_boarding_date": "2026-01-10",
    "destination_station": "cccc",
}


def _event(method="POST", path=PATH, *, request_id="gateway_1=", **changes):
    route = f"{method} {path}"
    event = {
        "version": "2.0",
        "routeKey": route,
        "rawPath": path,
        "rawQueryString": "",
        "headers": {"content-type": "application/json", "origin": "https://private.invalid"},
        "requestContext": {
            "requestId": request_id,
            "routeKey": route,
            "http": {"method": method, "path": path, "protocol": "HTTP/1.1"},
        },
        "isBase64Encoded": False,
    }
    if method == "POST":
        event["body"] = json.dumps(SIM)
    return event | changes


def _encoded(data):
    return base64.b64encode(data).decode("ascii")


def _check(response, status=200, code=None):
    assert set(response) == {"statusCode", "headers", "isBase64Encoded", "body"}
    assert response["statusCode"] == status
    expected = {"Content-Type": "application/json", "Cache-Control": "no-store"}
    if status == 405:
        expected["Allow"] = response["headers"]["Allow"]
    assert response["headers"] == expected
    assert response["isBase64Encoded"] is False
    assert isinstance(response["body"], str)
    assert "private" not in response["body"]
    data = json.loads(response["body"])
    json.dumps(data, allow_nan=False)
    if code:
        assert set(data) == {"error"}
        error = data["error"]
        assert error["code"] == code
        assert isinstance(error["message"], str) and error["message"]
        assert isinstance(error["request_id"], str) and error["request_id"]
        assert set(error) <= {"code", "request_id", "message", "fields"}
    return data


def test_cold_import_health_and_simulation_without_environment_or_network():
    script = """
import json
import sys

def offline(name, args):
    if name in ('socket.getaddrinfo', 'socket.connect', 'socket.sendto'):
        raise AssertionError(name)

sys.addaudithook(offline)
from backend.adapters.handlers.http_api import handler

for event in json.load(sys.stdin):
    assert handler(event, None)['statusCode'] == 200
"""
    subprocess.run(
        [sys.executable, "-c", script],
        env={},
        cwd=Path(__file__).resolve().parents[2],
        input=json.dumps([_event("GET", "/health", headers={}), _event()]),
        text=True,
        check=True,
        timeout=10,
    )


def test_health_is_local_deterministic_and_has_no_configuration():
    event = _event("GET", "/health")
    del event["headers"]
    with patch("backend.adapters.handlers.http_api.assess") as service:
        response = handler(event, object())
        assert _check(response) == {"status": "ok", "service": "fogbridge", "api_version": "v1"}
        assert response == handler(_event("GET", "/health", request_id="other", body=""))
        service.assert_not_called()


def test_no_client_initialization_on_health_simulation_invalid_or_disabled_live(monkeypatch):
    forbidden = Mock(side_effect=AssertionError("Unexpected provider activity"))
    for name in (
        "backend.adapters.rail_client.RailClient.__init__",
        "backend.adapters.open_meteo.OpenMeteoClient.__init__",
        "backend.adapters.historical_store.HistoricalStore.__init__",
        "backend.adapters.historical_store.HistoricalStore.load",
        "http.client.HTTPSConnection",
    ):
        monkeypatch.setattr(name, forbidden)
    live = LiveProviders(
        railway_factory=forbidden, weather_factory=forbidden, history_factory=forbidden
    )
    _check(handler(_event("GET", "/health"), live=live))
    _check(handler(_event(), live=live))
    _check(handler(_event(body='{"mode":"live"}'), live=live), 422, "VALIDATION_ERROR")
    _check(handler(_event(body=json.dumps(LIVE), live=True)), 503, "LIVE_DISABLED")
    forbidden.assert_not_called()


@pytest.mark.parametrize("name", SCENARIOS)
def test_simulations_match_passenger_mapper_in_both_encodings(name):
    raw = json.dumps({"mode": "simulation", "scenario": name})
    live = Mock(side_effect=AssertionError("Simulation reached live service"))
    first = handler(_event(body=raw), live=live)
    second = handler(_event(body=_encoded(raw.encode()), isBase64Encoded=True), live=live)
    assert first == second
    doc = _check(first)
    assert doc == assessment_response(assess(scenario_request(name)), "gateway_1=")
    assert doc["mode"] == "simulation" and doc["scenario"] == name
    assert doc["weather"]["simulated"] and doc["historical"]["simulated"]
    assert "Simulation only" in doc["warnings"][0]
    live.assert_not_called()


@pytest.mark.parametrize(
    "media",
    [
        "application/json",
        "APPLICATION/JSON",
        " application/json; charset=UTF-8 ",
        'Application/Json ; CHARSET = "utf-8"',
        "application/json;charset=utf-8",
    ],
)
def test_json_media_type_and_mixed_case_headers(media):
    headers = {"ConTent-TYpe": media, "CONTENT-ENCODING": "Identity", "Content-Length": "90000"}
    assert _check(handler(_event(headers=headers)))["scenario"] == "comfortable"


@pytest.mark.parametrize(
    "headers",
    [
        None,
        {},
        {"content-type": "text/plain"},
        {"content-type": "application/problem+json"},
        {"content-type": "application/json; charset=utf-16"},
        {"content-type": "application/json; charset=utf-8; charset=utf-8"},
        {"content-type": "application/json; charset="},
        {"content-type": "application/json; bogus"},
        {"content-type": "application/json,application/json"},
        {"content-type": "application/json", "Content-Type": "text/plain"},
        {"content-type": "application/json", "content-Encoding": "gzip"},
        {"content-type": "application/json", "Content-Encoding": "base64"},
    ],
)
def test_reject_unsupported_or_ambiguous_media(headers):
    _check(handler(_event(headers=headers)), 415, "UNSUPPORTED_MEDIA_TYPE")


@pytest.mark.parametrize("body", [None, "", {}, 0, False, ["private"], "[]", "null"])
def test_body_must_be_one_json_object_in_a_string(body):
    _check(handler(_event(body=body)), 400, "INVALID_REQUEST")


def test_missing_body():
    event = _event()
    del event["body"]
    _check(handler(event), 400, "INVALID_REQUEST")


@pytest.mark.parametrize(
    "body",
    [
        "????",
        "é",
        "Zg",
        "e30=\n",
        "e30==",
        "e31=",
        _encoded(b'{"mode":"\xff"}'),
        _encoded(b'{"mode":"live","mode":"simulation"}'),
    ],
)
def test_invalid_base64_utf8_or_duplicate_keys(body):
    _check(handler(_event(body=body, isBase64Encoded=True)), 400, "INVALID_JSON")


@pytest.mark.parametrize("encoded", [False, True])
@pytest.mark.parametrize("size", [8192, 8193, 8194])
def test_exact_decoded_size_independent_of_content_length(size, encoded):
    data = json.dumps(SIM).ljust(size)
    event = _event(body=_encoded(data.encode()) if encoded else data, isBase64Encoded=encoded)
    event["headers"]["content-length"] = "1"
    if size == 8192:
        _check(handler(event))
    else:
        _check(handler(event), 413, "REQUEST_TOO_LARGE")


def test_multibyte_length_and_predecode_bounds():
    _check(handler(_event(body='"' + "é" * 4096 + '"')), 413, "REQUEST_TOO_LARGE")
    with patch("base64.b64decode") as decode:
        _check(handler(_event(body="A" * 20000, isBase64Encoded=True)), 413, "REQUEST_TOO_LARGE")
        decode.assert_not_called()


@pytest.mark.parametrize(
    ("method", "path", "allowed"),
    [
        ("POST", "/health", "GET"),
        ("GET", PATH, "POST"),
        ("OPTIONS", PATH, "POST"),
        ("DELETE", PATH, "POST"),
        ("HEAD", "/health", "GET"),
    ],
)
def test_wrong_method_includes_allow_and_no_cors(method, path, allowed):
    response = handler(_event(method, path))
    _check(response, 405, "METHOD_NOT_ALLOWED")
    assert response["headers"]["Allow"] == allowed


@pytest.mark.parametrize("path", ["/", "/private", "/v1/assessments/", "/v1/journeys", "/HEALTH"])
def test_unknown_path(path):
    _check(handler(_event(path=path)), 404, "ROUTE_NOT_FOUND")


@pytest.mark.parametrize(
    "event",
    [
        None,
        [],
        {},
        "private",
        _event(version="1.0"),
        _event(requestContext=None),
        _event(requestContext={"http": []}),
        _event(requestContext={"http": {}}),
        _event(requestContext={"http": {"method": ["POST"]}}),
        _event(rawPath=None),
        _event(rawPath=[]),
        _event(routeKey="GET /health"),
        _event(routeKey=42),
        _event(headers=[]),
        _event(headers={"content-type": 3}),
        _event(isBase64Encoded=1),
        _event(isBase64Encoded="false"),
        _event("GET", "/health", body="private"),
    ],
)
def test_malformed_event_returns_safe_error(event):
    _check(handler(event), 400, "INVALID_REQUEST")


@pytest.mark.parametrize(
    "changes",
    [
        {"rawQueryString": "private=1"},
        {"queryStringParameters": {"private": ""}},
        {"queryStringParameters": []},
        {"rawQueryString": False},
    ],
)
@pytest.mark.parametrize(("method", "path"), [("GET", "/health"), ("POST", PATH)])
def test_query_parameters_are_never_accepted(method, path, changes):
    _check(handler(_event(method, path, **changes)), 400, "INVALID_REQUEST")


@pytest.mark.parametrize("request_id", [None, [], "", 1, "private\n", "/private/file", "X" * 129])
def test_invalid_request_ids_get_fresh_opaque_correlations(request_id):
    event = _event(request_id=request_id)
    event["headers"]["X-Request-Id"] = "private"
    context = Mock(aws_request_id="private")
    first = _check(handler(event, context))["request_id"]
    second = _check(handler(event, context))["request_id"]
    assert first != second and first != request_id
    del event["requestContext"]["requestId"]
    error = _check(handler(event | {"body": "{"}, context), 400, "INVALID_JSON")
    assert error["error"]["request_id"] not in (first, second)


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ("{private", 400, "INVALID_JSON"),
        ('{"mode":"live","mode":"simulation"}', 400, "INVALID_JSON"),
        ('{"transfer_minutes":NaN}', 400, "INVALID_JSON"),
        (b'"\\ud800"'.decode("unicode_escape"), 400, "INVALID_JSON"),
        (json.dumps(LIVE | {"api_key": "private"}), 400, "UNKNOWN_FIELD"),
        (json.dumps(LIVE | {"endpoint": "private"}), 400, "UNKNOWN_FIELD"),
        (json.dumps(LIVE | {"historical_aggregate": "/private/file"}), 400, "UNKNOWN_FIELD"),
        ('{"mode":"private"}', 422, "UNSUPPORTED_MODE"),
        ('{"mode":"simulation","scenario":"private"}', 422, "UNKNOWN_SCENARIO"),
        ('{"mode":"live"}', 422, "VALIDATION_ERROR"),
        (json.dumps(LIVE | {"transfer_minutes": False}), 422, "VALIDATION_ERROR"),
        (json.dumps(LIVE | {"transfer_station": "AAAA"}), 422, "INVALID_STATION_COMBINATION"),
        (json.dumps(LIVE | {"onward_boarding_date": "2026-02-30"}), 422, "INVALID_JOURNEY_DATES"),
    ],
)
def test_validation_precedes_any_live_work(body, status, code):
    live = Mock()
    error = _check(handler(_event(body=body), live=live), status, code)["error"]
    assert error["request_id"] == "gateway_1="
    live.assert_not_called()


def _live(service, request_id="live-1", **changes):
    event = _event(body=json.dumps(LIVE | changes), request_id=request_id)
    return handler(event, None, live=service, evaluated_at=NOW)


def test_valid_live_disabled_and_client_overrides_have_no_effect():
    event = _event(body=json.dumps(LIVE))
    event["headers"].update({"X-Live-Enabled": "true", "Authorization": "private"})
    assert _check(handler(event, None), 503, "LIVE_DISABLED") == {
        "error": {
            "code": "LIVE_DISABLED",
            "message": "Live assessments are currently disabled.",
            "request_id": "gateway_1=",
        }
    }
    error = _check(_live(None, onward_train="private"), 422, "VALIDATION_ERROR")["error"]
    assert error["fields"][0]["field"] == "onward_train"
    assert error["fields"][0]["code"] == "INVALID_TRAIN_NUMBER"


def test_server_boarding_window_is_applied_before_factory_calls():
    factory = Mock()
    event = _event(body=json.dumps(LIVE))
    response = handler(
        event, live=LiveProviders(railway_factory=factory), boarding_window=(NOW.date(), NOW.date())
    )
    _check(response, 422, "INVALID_JOURNEY_DATES")
    factory.assert_not_called()


def test_missing_station_and_history_are_degraded_success():
    weather = Mock()
    live = LiveProviders(railway_factory=lambda: _Rail(0).client, weather_factory=weather)
    doc = _check(_live(live))
    weather.assert_not_called()
    assert doc["request_id"] == "live-1" and doc["observed_at"] == NOW.isoformat()
    assert doc["mode"] == "live" and doc["scenario"] is None
    assert doc["connection"]["feasibility"] == "COMFORTABLE"
    assert doc["journey"]["incoming"]["train"] == "00101"
    assert doc["weather"]["reason"] == "NO_COORDINATES"
    assert doc["historical"]["reason"] == "NO_AGGREGATE"
    for section in ("weather", "historical"):
        assert doc[section]["available"] is doc[section]["simulated"] is False


def test_approved_station_and_exact_history_through_injected_factories():
    payload = {
        "timezone": "Asia/Kolkata",
        "latitude": 20,
        "longitude": 80,
        "hourly": {"time": ["2026-01-10T10:00"], "visibility": [0], "weather_code": [45]},
    }
    transport = Mock(return_value=(200, json.dumps(payload).encode()))
    history = Mock()
    sample = synthetic_history(PLAN)
    history.load.return_value = sample, sample.as_of
    live = LiveProviders(
        railway_factory=lambda: _Rail(0).client,
        stations={"BBBB": REQUEST.coordinates},
        weather_factory=lambda: OpenMeteoClient(request=transport, now=lambda: NOW),
        history_factory=lambda: history,
    )
    doc = _check(_live(live))
    history.load.assert_called_once_with(PLAN)
    transport.assert_called_once()
    assert doc["weather"]["visibility_metres"] == 0
    assert doc["weather"]["fog_indication"] == "FOG"
    assert doc["historical"]["incoming"]["accepted_observations"] == 3
    assert "coordinates" not in json.dumps(doc)


def test_optional_outages_preserve_railway_result_and_redact_diagnostics():
    history = Mock()
    history.load.side_effect = FileNotFoundError("/private/file")
    live = LiveProviders(
        railway_factory=lambda: _Rail(0).client,
        stations={"BBBB": REQUEST.coordinates},
        weather_factory=lambda: OpenMeteoClient(request=Mock(side_effect=TimeoutError("private"))),
        history_factory=lambda: history,
    )
    doc = _check(_live(live))
    assert doc["weather"]["reason"] == "WEATHER_UNAVAILABLE"
    assert doc["historical"]["reason"] == "HISTORY_UNAVAILABLE"
    assert doc["connection"]["remaining_margin_minutes"] == 80


def test_distinguish_timetable_outage_unresolved_run_and_invalid_chronology():
    failed = _Rail()
    failed.client.between = Mock(side_effect=RailError("/private/file"))
    ambiguous = _Rail()
    ambiguous.onward.append(ambiguous.onward[0])
    invalid = _Rail()
    invalid.onward[0]["from"]["departure"] = "10:00"
    service = LiveProviders(
        railway_factory=Mock(side_effect=[failed.client, ambiguous.client, invalid.client])
    )
    _check(_live(service), 503, "RAILWAY_UNAVAILABLE")
    assert _check(_live(service))["connection"]["feasibility"] == "INSUFFICIENT_DATA"
    _check(_live(service), 422, "INVALID_CONNECTION_CHRONOLOGY")


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    [
        (RailError("private"), 503, "RAILWAY_UNAVAILABLE"),
        (ApiError("PROVIDER_QUOTA_EXHAUSTED"), 503, "PROVIDER_QUOTA_EXHAUSTED"),
        (ApiError("ASSESSMENT_DEADLINE_EXCEEDED"), 504, "ASSESSMENT_DEADLINE_EXCEEDED"),
        (ApiError("RATE_LIMITED"), 429, "RATE_LIMITED"),
        (RuntimeError("private /private/file"), 500, "INTERNAL_ERROR"),
        (ValueError("private"), 500, "INTERNAL_ERROR"),
    ],
)
def test_live_failures_never_trigger_simulation_or_expose_exception(failure, status, code, capsys):
    with patch("backend.adapters.handlers.http_api.assess") as simulation:
        error = _check(_live(Mock(side_effect=failure)), status, code)["error"]
        simulation.assert_not_called()
    assert error["request_id"] == "live-1"
    assert "Traceback" not in error["message"]
    assert capsys.readouterr() == ("", "")


def test_reject_injected_simulation_as_live():
    _check(_live(Mock(return_value=assess(scenario_request("comfortable")))), 500, "INTERNAL_ERROR")


@pytest.mark.parametrize("unsafe", [float("nan"), float("inf"), object()])
def test_serialization_fails_closed(unsafe):
    with patch(
        "backend.adapters.handlers.http_api.assessment_response", return_value={"private": unsafe}
    ):
        _check(handler(_event()), 500, "INTERNAL_ERROR")


def test_repeated_invocations_have_independent_clients_budgets_and_decisions():
    clients = []

    def factory():
        client = _Rail().client
        clients.append(client)
        return client

    service = LiveProviders(railway_factory=factory)
    first = _check(_live(service, "first"))
    assert first["connection"]["remaining_margin_minutes"] == -10
    assert len(first["recovery"]["recommended"]) == 2
    assert _check(handler(_event()))["mode"] == "simulation"
    _check(_live(None), 503, "LIVE_DISABLED")
    second = _check(_live(service, "second", transfer_minutes=20))
    assert second["connection"]["remaining_margin_minutes"] == -15
    assert second["request_id"] == "second" and first["request_id"] == "first"
    assert [client.calls for client in clients] == [8, 8]
    assert clients[0] is not clients[1]
    assert "provider_usage" not in second


def test_warm_invocations_cannot_mutate_event_or_share_headers_and_errors():
    event = _event(request_id="first")
    original = deepcopy(event)
    response = handler(event)
    response["headers"]["private"] = "private"
    assert event == original
    invalid = _event(body="{}", request_id="next")
    error = _check(handler(invalid), 422, "VALIDATION_ERROR")["error"]
    assert error["request_id"] == "next"
    assert _check(handler(event))["request_id"] == "first"


def test_missing_optional_resources_at_construction_do_not_mask_railway_result():
    live = LiveProviders(
        railway_factory=lambda: _Rail(0).client,
        stations={"BBBB": REQUEST.coordinates},
        weather_factory=Mock(side_effect=OSError("private")),
        history_factory=Mock(side_effect=FileNotFoundError("/private/file")),
    )
    doc = _check(_live(live))
    assert doc["weather"]["reason"] == "WEATHER_UNAVAILABLE"
    assert doc["historical"]["reason"] == "NO_AGGREGATE"
    assert doc["connection"]["feasibility"] == "COMFORTABLE"


def test_gateway_default_route_uses_raw_path_and_method():
    event = _event(routeKey="$default")
    event["requestContext"]["routeKey"] = "$default"
    assert _check(handler(event))["scenario"] == "comfortable"
    event["requestContext"]["routeKey"] = "GET /health"
    _check(handler(event), 400, "INVALID_REQUEST")
    _check(handler(_event("GET", "/health", headers=[])), 400, "INVALID_REQUEST")
