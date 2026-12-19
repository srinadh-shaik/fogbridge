"""Synthetic HTTP v2 invocations, client reuse and monotonic deadline checks."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from unittest.mock import MagicMock, Mock, call, patch

import pytest

from backend.adapters.assessment_live import LiveProviders
from backend.adapters.execution import Execution, Operation, Outcome
from backend.adapters.handlers.http_api import handler
from backend.adapters.open_meteo import OpenMeteoClient
from backend.adapters.quota import LocalQuota
from backend.adapters.rail_client import RailClient, RailError
from backend.application.assessment import assess
from backend.application.simulation import SCENARIOS

from .test_assessment import NOW, REQUEST, _Rail
from .test_http_api import LIVE, _check, _event
from .test_open_meteo import ARRIVAL, BZA, _response
from .test_rail_client import DAY, _ok
from .test_rail_client import LIVE as RUN


def _invoke(service, runtime=None):
    return handler(_event(body=json.dumps(LIVE)), runtime, live=service, evaluated_at=NOW)


def _runtime(ms):
    runtime = Mock()
    runtime.get_remaining_time_in_millis.return_value = ms
    return runtime


@pytest.mark.parametrize(
    ("ms", "seconds"), [(None, 24), (4500, 0.5), (28000, 24), (60000, 24), (4000, 0), (1, 0)]
)
def test_lambda_and_server_deadline_use_smaller_window(ms, seconds):
    ticks = [2]
    execution = Execution(clock=lambda: ticks[0], runtime=_runtime(ms) if ms is not None else None)
    assert execution.remaining == seconds
    ticks[0] += 2
    assert execution.remaining == max(0, seconds - 2)
    local = Execution(clock=lambda: ticks[0], seconds=9, reserve=2)
    assert local.timeout() == 7


def test_expired_invocation_skips_even_factory():
    factory = Mock()
    service = LiveProviders(railway_factory=factory)
    _check(_invoke(service, _runtime(4000)), 504, "ASSESSMENT_DEADLINE_EXCEEDED")
    _check(_invoke(replace(service, seconds=4)), 504, "ASSESSMENT_DEADLINE_EXCEEDED")
    factory.assert_not_called()


@pytest.mark.parametrize("provider", ["railway", "weather"])
@pytest.mark.parametrize("expire", ["connect", "headers", "stream"])
def test_socket_clamps_and_streaming_deadlines(provider, expire):
    ticks = [0]
    execution = Execution(clock=lambda: ticks[0], runtime=_runtime(8000))
    connection = MagicMock()
    response = connection.getresponse.return_value
    response.__enter__.return_value = response
    response.status = 200
    response.getheader.side_effect = {"X-RateLimit-Remaining-Month": "0"}.get

    def step(phase):
        ticks[0] = 4 if expire == phase else ticks[0] + 0.5
        return response

    connection.connect.side_effect = lambda: step("connect")
    connection.request.side_effect = lambda *args, **kwargs: step("send")
    connection.getresponse.side_effect = lambda: step("headers")

    def read(size):
        assert 0 < size <= 65536
        step("stream")
        return b"abc"

    response.read.side_effect = read
    with patch("http.client.HTTPSConnection", return_value=connection) as factory:
        if provider == "railway":
            client = RailClient("mock")
            with pytest.raises(RailError) as caught:
                client.live("00123", DAY, execution=execution)
            assert caught.value.cause == Outcome.DEADLINE
            if expire != "connect":
                assert client.remaining == 0
        else:
            assert not OpenMeteoClient().assess(BZA, ARRIVAL, execution=execution).available
        assert factory.call_args.kwargs["timeout"] == 4
        assert execution.operations[-1].outcome == Outcome.DEADLINE
        assert execution.operations[-1].attempted
        assert execution.weather_attempts + execution.railway_attempts == 1
        connection.close.assert_called_once()
        if expire == "connect":
            connection.request.assert_not_called()
        else:
            assert connection.sock.settimeout.call_args_list[:2] == [call(3.5), call(3)]
        if expire == "stream":
            assert connection.sock.settimeout.call_args_list[-1] == call(2.5)
            assert response.read.call_count == 1
        else:
            response.read.assert_not_called()


def test_server_window_never_increases_socket_timeout():
    with patch("http.client.HTTPSConnection") as factory:
        factory.return_value.connect.side_effect = TimeoutError
        with pytest.raises(RailError) as caught:
            RailClient("mock").live("00123", execution=Execution())
        assert caught.value.cause == Outcome.TRANSPORT
        factory.assert_called_once_with("api.railradar.in", timeout=8)


@pytest.mark.parametrize("expire_on", [1, 2, 3, 4, 5, 6])
def test_expiry_during_essential_or_optional_operation(expire_on):
    ticks = [0]
    rail = _Rail()

    def fetch(path, key):
        result = rail.request(path, key)
        if len(rail.paths) == expire_on:
            ticks[0] = 1
        return result

    client = RailClient("mock", request=fetch)
    optional = Mock()
    service = LiveProviders(
        railway_factory=lambda: client,
        clock=lambda: ticks[0],
        stations={"BBBB": REQUEST.coordinates},
        weather_factory=optional,
        history_factory=optional,
    )
    response = _invoke(service, _runtime(5000))
    assert len(rail.paths) == expire_on
    optional.assert_not_called()
    if expire_on <= 2:
        _check(response, 504, "ASSESSMENT_DEADLINE_EXCEEDED")
    else:
        doc = _check(response)
        assert doc["mode"] == "live"
        assert doc["weather"]["reason"] == "CHECK_SKIPPED_DEADLINE"
        assert doc["recovery"]["status"] == "PARTIAL_SEARCH"
        if expire_on <= 4:
            assert doc["journey"]["onward"]["issue"] == "CHECK_SKIPPED_DEADLINE"
            assert doc["connection"]["verification_required"]
        if expire_on >= 5:
            assert doc["journey"]["incoming"]["arrival_source"] == "predicted"
        if expire_on == 5:
            assert doc["journey"]["onward"]["issue"] == "PROVIDER_UNAVAILABLE"


def test_attempt_boundary_is_distinct_from_actually_skipped_work():
    rail = _Rail()
    execution = Execution()
    result = assess(REQUEST, railway=rail.client, execution=execution)
    assert result.provider_usage["railway_attempts"] == 8
    assert not any(op.outcome == Outcome.BUDGET for op in execution.operations)
    assert not any("allowance" in warning for warning in result.warnings)
    assert len(set(rail.paths)) == 8
    assert all("between" in path for path in rail.paths[:2])
    assert "exceptions?" in rail.paths[2] and sum("exceptions?" in path for path in rail.paths) == 1
    assert all("/live?" in p for p in rail.paths[3:5])
    cached = Execution(budget=0, quota=LocalQuota(0))
    assert assess(REQUEST, railway=rail.client, execution=cached).connection == result.connection
    assert sum(op.outcome == Outcome.CACHE_HIT for op in cached.operations) == 8
    assert cached.railway_attempts == 0
    doc = _check(_invoke(LiveProviders(railway_factory=lambda: _Rail().client, budget=4)))
    assert doc["journey"]["onward"]["issue"] == "CHECK_SKIPPED_BUDGET"
    assert doc["recovery"]["status"] == "PARTIAL_SEARCH"


def test_warm_client_retry_after_failed_refresh_uses_independent_allowance():
    rail = _Rail()
    ticks = [0]
    client = RailClient("private", clock=lambda: ticks[0], request=rail.request)
    service = LiveProviders(railway_factory=lambda: client, clock=lambda: ticks[0])
    first = _check(_invoke(service))
    assert client.calls == 8
    ticks[0] = 59
    assert _check(_invoke(service)) == first
    assert client.calls == 8
    ticks[0] = 60
    saved = rail.runs["00101"]
    rail.runs["00101"] = TimeoutError("private")
    doc = _check(_invoke(service))
    assert doc["connection"]["verification_required"]
    assert doc["journey"]["incoming"]["issue"] == "PROVIDER_UNAVAILABLE"
    assert client.calls == 11
    rail.runs["00101"] = saved
    assert _check(_invoke(service)) == first
    assert client.calls == 14
    ticks[0] = 600
    assert _check(_invoke(service)) == first
    assert client.calls == 22
    assert all("private" not in path for path in client._cache)
    _check(_invoke(None), 503, "LIVE_DISABLED")


def test_concurrent_warm_assessments_have_independent_counters_and_free_weather_hits():
    rail = _Rail(0)
    weather = OpenMeteoClient(
        request=Mock(
            return_value=_response(
                hourly={"time": ["2026-01-10T10:00"], "visibility": [200], "weather_code": [45]}
            )
        ),
        now=lambda: NOW,
    )
    quota = LocalQuota(5)

    def run(_):
        execution = Execution(quota=quota)
        result = assess(REQUEST, railway=rail.client, execution=execution, weather=weather)
        assert result.weather["available"]
        return execution

    with ThreadPoolExecutor(max_workers=6) as pool:
        executions = list(pool.map(run, range(12)))
    assert sum(e.railway_attempts for e in executions) == rail.client.calls == 5
    assert sum(e.weather_attempts for e in executions) == weather.calls == 1
    assert sum(Operation("weather", Outcome.CACHE_HIT) in e.operations for e in executions) == 11


def test_disabled_simulation_health_validation_and_server_policy_have_no_accounting():
    quota = Mock()
    factory = Mock()
    service = LiveProviders(railway_factory=factory, quota=quota)
    _check(handler(_event("GET", "/health"), live=service))
    _check(_invoke(None), 503, "LIVE_DISABLED")
    for name in SCENARIOS:
        event = _event(body=json.dumps({"mode": "simulation", "scenario": name}))
        assert _check(handler(event, _runtime(0), live=service))["scenario"] == name
    for field in (
        "quota",
        "clock",
        "reserve",
        "budget",
        "deadline",
        "cache",
        "live",
        "authorization",
        "api_key",
        "history_path",
    ):
        event = _event(body=json.dumps(LIVE | {field: "private"}))
        _check(handler(event, live=service), 400, "UNKNOWN_FIELD")
    factory.assert_not_called()
    quota.reserve.assert_not_called()


def test_http_monthly_restriction_is_not_rate_budget_or_coordinator_failure():
    rail = _Rail()
    rail.quota = "0"
    service = LiveProviders(railway_factory=lambda: rail.client)
    _check(_invoke(service), 503, "PROVIDER_QUOTA_EXHAUSTED")
    assert len(rail.paths) == 1
    other = _Rail()
    _check(
        _invoke(replace(service, railway_factory=lambda: other.client)),
        503,
        "PROVIDER_QUOTA_EXHAUSTED",
    )
    assert not other.paths
    failed = Mock()
    failed.reserve.side_effect = OSError("private")
    for quota in (LocalQuota(0), failed):
        _check(
            _invoke(LiveProviders(railway_factory=lambda: other.client, quota=quota)),
            503,
            "RAILWAY_UNAVAILABLE",
        )
    assert not other.paths
    limited = RailClient("mock", request=Mock(return_value=(429, b"private", None)))
    _check(_invoke(LiveProviders(railway_factory=lambda: limited)), 503, "RAILWAY_UNAVAILABLE")
    _check(
        _invoke(LiveProviders(railway_factory=Mock(side_effect=ValueError("private")))),
        503,
        "RAILWAY_UNAVAILABLE",
    )


def test_optional_monthly_failure_and_sanitized_logging(caplog):
    rail = _Rail()

    def fetch(path, key):
        rail.quota = "0" if rail.paths else "1"
        return rail.request(path, key)

    client = RailClient("fake_only", request=fetch)
    service = LiveProviders(railway_factory=lambda: client)
    with caplog.at_level("INFO", logger="backend.adapters.execution"):
        response = _invoke(service)
    doc = _check(response)
    assert doc["connection"]["verification_required"]
    assert doc["journey"]["incoming"]["issue"] == "PROVIDER_QUOTA_EXHAUSTED"
    assert doc["recovery"]["status"] == "PARTIAL_SEARCH"
    assert len(rail.paths) == 2
    record = caplog.records[-1]
    assert record.railway_attempts == 2 and record.outcomes["monthly"] >= 1
    assert record.failed_attempts == 0
    for forbidden in ("private", "00101", "BBBB", "fake_only", "/v1/", "authorization"):
        assert forbidden not in str(record.__dict__)
    assert "railway_attempts" not in response["body"] and "outcomes" not in response["body"]
    with patch("backend.adapters.execution._LOG.info", side_effect=RuntimeError("private")):
        assert _invoke(service) == response


def test_cache_capacity_direction_date_run_and_configuration_isolation():
    ticks = [0]
    transport = Mock(return_value=(200, _ok({"trains": []})[1], None))
    client = RailClient("mock", budget=100, request=transport, clock=lambda: ticks[0])
    for index in range(65):
        ticks[0] += 3
        client.between("AAA", "BBB", DAY + timedelta(days=index))
    assert client.calls == 65 and len(client._cache) == 64
    client.between("AAA", "BBB", DAY)
    client.between("BBB", "AAA", DAY)
    assert client.calls == 67
    RailClient("other", request=transport).between("AAA", "BBB", DAY)
    assert transport.call_count == 68
    live = Mock(side_effect=[_ok(RUN), _ok(RUN | {"startDate": "2026-01-06"})])
    client = RailClient("mock", request=live)
    assert client.live("00123", DAY) != client.live("00123", DAY + timedelta(days=1))
    assert live.call_count == 2


@pytest.mark.parametrize("part", ["table", "run", "route", "bulletin", "duplicate", "nan"])
def test_bad_evidence_cannot_poison_next_assessment(part):
    rail = _Rail(0)

    def fetch(path, key):
        status, body, remaining = rail.request(path, key)
        if part == "table" and "AAAA/BBBB" in path:
            return _ok({"trains": [{}]})
        if part == "run" and "/00101/live" in path:
            return _ok(rail.runs["00101"] | {"trainNumber": "101"})
        if part == "route" and "/00101/live" in path:
            return _ok(rail.runs["00101"] | {"route": [{}]})
        if part == "bulletin" and "exceptions?" in path:
            return _ok({"trains": []})
        if part in ("duplicate", "nan") and "AAAA/BBBB" in path:
            extra = b'"success":true,' if part == "duplicate" else b'"extra":NaN,'
            return status, b"{" + extra + body[1:], remaining
        return status, body, remaining

    client = RailClient("mock", request=fetch)
    service = LiveProviders(railway_factory=lambda: client)
    if part in ("table", "duplicate", "nan"):
        _check(_invoke(service), 503, "RAILWAY_UNAVAILABLE")
    else:
        assert _check(_invoke(service))["connection"]["verification_required"]
    part = "recovered"
    assert _check(_invoke(service))["connection"]["feasibility"] == "COMFORTABLE"


@pytest.mark.parametrize("provider", ["weather", "railway"])
def test_expiry_in_tls_setup_does_not_charge_an_attempt(provider):
    ticks = [0]
    quota = LocalQuota(1)
    execution = Execution(clock=lambda: ticks[0], seconds=5, quota=quota)
    conn = MagicMock()

    def setup(*args, **kwargs):
        ticks[0] = 1
        return conn

    with patch("http.client.HTTPSConnection", side_effect=setup):
        if provider == "railway":
            with pytest.raises(RailError) as caught:
                RailClient("mock").live("00123", DAY, execution=execution)
            assert caught.value.cause == Outcome.DEADLINE
        else:
            assert not OpenMeteoClient().assess(BZA, ARRIVAL, execution=execution).available
    conn.connect.assert_not_called()
    assert execution.railway_attempts == execution.weather_attempts == 0
    assert not execution.operations[-1].attempted
    assert quota.reserve(timeout=1)


def test_optional_admission_leaves_time_for_processing_and_skips_factories():
    rail = _Rail()
    optional = Mock()
    service = LiveProviders(
        railway_factory=lambda: rail.client,
        clock=lambda: 0,
        stations={"BBBB": REQUEST.coordinates},
        weather_factory=optional,
        history_factory=optional,
    )
    doc = _check(_invoke(service, _runtime(4200)))
    assert len(rail.paths) == 5
    assert doc["connection"]["remaining_margin_minutes"] == -10
    assert doc["recovery"]["status"] == "PARTIAL_SEARCH"
    assert doc["weather"]["reason"] == "CHECK_SKIPPED_DEADLINE"
    optional.assert_not_called()


def test_optional_failures_and_configuration_are_distinct_from_attempts():
    rail = _Rail(0)
    execution = Execution()
    missing = Mock(side_effect=KeyError("private"))
    result = assess(
        REQUEST,
        railway=rail.client,
        weather_factory=missing,
        history_factory=missing,
        execution=execution,
    )
    assert (
        missing.call_count == 2
        and not result.weather["available"]
        and not result.historical["available"]
    )
    assert execution.weather_attempts == 0
    assert Operation("history_factory", Outcome.UNAVAILABLE) in execution.operations
    assert Operation("weather_factory", Outcome.UNAVAILABLE) in execution.operations
    assert Operation("recovery", Outcome.NOT_REQUESTED) in execution.operations
    assert "private" not in json.dumps(result.to_dict())


def test_failed_finalization_fences_service_even_if_factory_replaces_clients():
    coordinator = Mock()
    coordinator.reserve.return_value.finalize.side_effect = OSError("private")
    first, other = _Rail(), _Rail()
    service = LiveProviders(
        railway_factory=Mock(side_effect=[first.client, other.client]), quota=coordinator
    )
    _check(_invoke(service), 503, "RAILWAY_UNAVAILABLE")
    _check(_invoke(service), 503, "RAILWAY_UNAVAILABLE")
    assert len(first.paths) == 1 and not other.paths
    coordinator.reserve.assert_called_once()


def test_weather_deadline_prevents_history_and_preserves_decision():
    ticks = [0]
    rail = _Rail(0)

    def forecast(path):
        ticks[0] = 24
        raise TimeoutError("private")

    weather = OpenMeteoClient(request=forecast)
    history = Mock()
    execution = Execution(clock=lambda: ticks[0])
    result = assess(
        REQUEST, railway=rail.client, weather=weather, history_factory=history, execution=execution
    )
    history.assert_not_called()
    assert execution.weather_attempts == 1
    assert Operation("weather", Outcome.DEADLINE, True) in execution.operations
    assert Operation("history", Outcome.DEADLINE) in execution.operations
    assert result.connection.feasibility == "COMFORTABLE"


def test_real_http_response_eof_never_reclamps_closed_socket():
    from http.client import HTTPResponse
    from io import BytesIO

    body = _ok(RUN)[1]
    stream = BytesIO(
        b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: "
        + str(len(body)).encode()
        + b"\r\n\r\n"
        + body
    )
    conn = MagicMock()
    sock = conn.sock
    sock.makefile.return_value = stream

    def set_timeout(seconds):
        assert 0 < seconds <= 8
        assert not stream.closed

    def headers():
        response = HTTPResponse(sock)
        response.begin()
        conn.sock = None
        return response

    sock.settimeout.side_effect = set_timeout
    conn.getresponse.side_effect = headers
    with patch("http.client.HTTPSConnection", return_value=conn):
        assert RailClient("mock").live("00123", DAY, execution=Execution()) == RUN
    assert stream.closed


def test_estimated_consumption_is_not_public_confirmation_of_monthly_exhaustion():
    rail = _Rail()
    rail.quota = "1"
    service = LiveProviders(railway_factory=lambda: rail.client)
    response = _invoke(service)
    doc = _check(response)
    assert len(rail.paths) == 2
    assert doc["journey"]["incoming"]["issue"] == "CHECK_SKIPPED_POLICY"
    assert "PROVIDER_QUOTA_EXHAUSTED" not in response["body"]
