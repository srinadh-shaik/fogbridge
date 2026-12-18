"""Open-Meteo adapter and CLI with generated responses and no network access."""

import json
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import MagicMock, Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from backend.adapters import check_weather
from backend.adapters.open_meteo import OpenMeteoClient
from backend.domain.weather import IST, Coordinates, StationLocation

BZA = StationLocation("BZA", Coordinates(16.5184, 80.6195))
ARRIVAL = datetime(2026, 12, 19, 10, 10, tzinfo=IST)
NOW = datetime(2026, 12, 18, 6, tzinfo=UTC)
CLI_ARGS = [
    "check_weather",
    "--station",
    "BZA",
    "--latitude",
    "16.5184",
    "--longitude",
    "80.6195",
    "--at",
    ARRIVAL.isoformat(),
]


def _response(**changes):
    doc = {
        "latitude": 16.5,
        "longitude": 80.625,
        "timezone": "Asia/Kolkata",
        "utc_offset_seconds": 19800,
        "hourly_units": {"time": "iso8601", "visibility": "m", "weather_code": "wmo code"},
        "hourly": {
            "time": ["2026-12-19T10:00", "2026-12-19T11:00"],
            "visibility": [0, 5100],
            "weather_code": [48, 3],
        },
    }
    return 200, json.dumps(doc | changes).encode()


def test_request_and_grid_metadata():
    request = Mock(return_value=_response())
    client = OpenMeteoClient(request=request, now=lambda: NOW)
    result = client.assess(BZA, ARRIVAL.astimezone(UTC))
    path = urlsplit(request.call_args.args[0])
    assert path.path == "/v1/forecast"
    assert parse_qs(path.query) == {
        "latitude": ["16.5184"],
        "longitude": ["80.6195"],
        "hourly": ["visibility,weather_code"],
        "timezone": ["Asia/Kolkata"],
        "start_date": ["2026-12-19"],
        "end_date": ["2026-12-19"],
    }
    assert result.station == BZA and result.grid == Coordinates(16.5, 80.625)
    assert result.arrival_estimated_at.tzinfo == IST
    assert result.forecast.forecast_estimated_at == ARRIVAL.replace(minute=0)
    assert result.observed_at == NOW and result.forecast.visibility_metres == 0
    assert "Open-Meteo" in result.source and result.available and not result.simulated
    assert result.fog_indication == "DEPOSITING_RIME_FOG"
    assert result.visibility_category == "EXTREMELY_LOW"


@pytest.mark.parametrize(
    ("target", "start", "expected"),
    [
        ("2026-12-19T23:30:00+05:30", "2026-12-19", 23),
        ("2026-12-19T23:59:00+05:30", "2026-12-19", 0),
        ("2026-12-19T18:35:00Z", "2026-12-20", 0),
    ],
)
def test_midnight_uses_local_dates_and_one_request(target, start, expected):
    times = ["2026-12-20T00:00+05:30"]
    if start == "2026-12-19":
        times.append("2026-12-19T23:00")
    hourly = {"time": times, "visibility": [500] * len(times), "weather_code": [None] * len(times)}
    request = Mock(return_value=_response(hourly=hourly, timezone="Asia/Calcutta"))
    result = OpenMeteoClient(request=request).assess(BZA, datetime.fromisoformat(target))
    query = parse_qs(urlsplit(request.call_args.args[0]).query)
    assert query["start_date"] == [start] and query["end_date"] == ["2026-12-20"]
    assert request.call_count == 1
    assert result.forecast.forecast_estimated_at.hour == expected
    assert result.forecast.forecast_estimated_at.day == (20 if expected == 0 else 19)
    assert result.visibility_category == "LOW" and result.fog_indication == "UNKNOWN"


@pytest.mark.parametrize(
    "change",
    [
        {"timezone": "UTC"},
        {"timezone": None},
        {"utc_offset_seconds": 0},
        {"latitude": True},
        {"longitude": -181},
        {"hourly_units": {"time": "iso8601", "visibility": "km", "weather_code": "wmo code"}},
        {"error": True, "reason": "private"},
        {"hourly": {}},
        {"hourly": {"time": "bad", "visibility": [], "weather_code": []}},
        {"hourly": {"time": ["2026-12-19T10:00"], "visibility": [], "weather_code": [45]}},
        {"hourly": {"time": ["2026-12-19T10:00"], "visibility": [100], "weather_code": []}},
        {
            "hourly": {
                "time": ["2026-12-19T10:00", "2026-12-19T10:00+05:30"],
                "visibility": [100, 200],
                "weather_code": [45, 48],
            }
        },
    ],
)
def test_reject_malformed_schema_without_caching(change):
    request = Mock(side_effect=[_response(**change), _response()])
    client = OpenMeteoClient(request=request)
    failed = client.assess(BZA, ARRIVAL)
    assert not failed.available and not failed.simulated
    assert failed.error == "Invalid forecast response"
    assert client.assess(BZA, ARRIVAL).available and client.calls == 2


@pytest.mark.parametrize(
    "stamp",
    [
        None,
        "2026-12-19",
        "2026-12-19T10:01",
        "2026-12-19T10:00Z",
        "2026-12-18T10:00",
        "2026-12-19T24:00",
    ],
)
def test_invalid_hour(stamp):
    hourly = {"time": [stamp], "visibility": [500], "weather_code": [45]}
    result = OpenMeteoClient(request=Mock(return_value=_response(hourly=hourly))).assess(
        BZA, ARRIVAL
    )
    assert result.error == "Invalid forecast response" and not result.available


@pytest.mark.parametrize(
    "hourly",
    [
        {"time": [], "visibility": [], "weather_code": []},
        {"time": ["2026-12-19T11:00"], "visibility": [100], "weather_code": [45]},
        {"time": ["2026-12-19T10:00"], "visibility": [None], "weather_code": [None]},
        {"time": ["2026-12-19T10:00"], "visibility": [-1], "weather_code": [True]},
    ],
)
def test_no_usable_hour_preserves_retrieval_metadata(hourly):
    client = OpenMeteoClient(request=Mock(return_value=_response(hourly=hourly)), now=lambda: NOW)
    result = client.assess(BZA, ARRIVAL)
    assert result.observed_at == NOW and result.grid is not None
    assert not result.available and result.forecast is None
    assert result.fog_indication == result.visibility_category == "UNKNOWN"
    assert "unavailable" in result.advisory


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (TimeoutError("private"), "Weather provider unavailable"),
        (OSError("private"), "Weather provider unavailable"),
        ((429, b"private"), "Open-Meteo HTTP 429"),
        ((503, b"private"), "Open-Meteo HTTP 503"),
        ((200, b"private"), "Invalid forecast response"),
        ((200, b"[]"), "Invalid forecast response"),
        ((200, b" " * 262145), "Forecast response too large"),
    ],
)
def test_failures_are_sanitized_and_do_not_retry(response, error):
    request = Mock(side_effect=[response])
    client = OpenMeteoClient(request=request)
    result = client.assess(BZA, ARRIVAL)
    assert result.error == error and "private" not in repr(result)
    assert not result.available and not result.simulated
    assert result.forecast is result.grid is result.observed_at is None
    assert request.call_count == client.calls == 1


def test_cache_reselects_hour_and_expires_at_default_ttl():
    ticks = [0.0]
    request = Mock(return_value=_response())
    now = Mock(side_effect=[NOW, NOW + timedelta(minutes=30)])
    client = OpenMeteoClient(request=request, clock=lambda: ticks[0], now=now)
    first = client.assess(BZA, ARRIVAL)
    with pytest.raises(FrozenInstanceError):
        first.forecast.weather_code = 0
    ticks[0] = 1799.9
    later = client.assess(BZA, ARRIVAL.replace(hour=11))
    assert later.visibility_category == "GOOD" and later.observed_at == NOW
    assert client.assess(BZA, ARRIVAL).forecast.weather_code == 48
    assert client.calls == 1
    ticks[0] = 1800
    assert client.assess(BZA, ARRIVAL).observed_at == NOW + timedelta(minutes=30)
    assert client.calls == 2


def test_missing_feed_recovers_and_expired_data_is_never_used_on_failure():
    hourly = {"time": ["2026-12-19T10:00"], "visibility": [None], "weather_code": [None]}
    fog = hourly | {"weather_code": [45.0]}
    request = Mock(side_effect=[_response(hourly=hourly), _response(hourly=fog), TimeoutError()])
    ticks = [0]
    client = OpenMeteoClient(request=request, ttl_seconds=10, clock=lambda: ticks[0])
    assert not client.assess(BZA, ARRIVAL).available
    partial = client.assess(BZA, ARRIVAL)
    assert partial.available and partial.fog_indication == "FOG"
    assert partial.visibility_category == "UNKNOWN"
    ticks[0] = 9
    assert client.assess(BZA, ARRIVAL) == partial
    ticks[0] = 10
    failed = client.assess(BZA, ARRIVAL)
    assert not failed.available and not failed.simulated
    assert client.calls == 3


def test_cache_bound_and_distinct_coordinate_requests():
    request = Mock(return_value=_response())
    client = OpenMeteoClient(request=request, clock=lambda: 0)
    client.assess(BZA, ARRIVAL)
    for index in range(64):
        # Exercise cache keys with synthetic grid inputs, without a station lookup table.
        client.assess(StationLocation("TEST", Coordinates(index, 0)), ARRIVAL)
    assert "latitude=63&longitude=0" in request.call_args.args[0]
    client.assess(BZA, ARRIVAL)
    assert request.call_count == 66


def test_cache_can_be_disabled_and_invalid_inputs_fail_before_network():
    request = Mock(return_value=_response())
    client = OpenMeteoClient(request=request, ttl_seconds=0)
    with pytest.raises(ValueError):
        client.assess(BZA, ARRIVAL.replace(tzinfo=None))
    for ttl in (-1, True, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            OpenMeteoClient(request=request, ttl_seconds=ttl)
    request.assert_not_called()
    client.assess(BZA, ARRIVAL)
    client.assess(BZA, ARRIVAL)
    assert client.calls == 2


def _http(monkeypatch, length, body):
    factory = MagicMock()
    monkeypatch.setattr("http.client.HTTPSConnection", factory)
    response = factory.return_value.getresponse.return_value.__enter__.return_value
    response.status = 200
    response.getheader.return_value = length
    stream = BytesIO(body)
    response.read.side_effect = lambda size: stream.read(min(size, 8192))
    return factory, response, stream


@pytest.mark.parametrize("length", [None, "1"])
def test_transport_enforces_actual_stream_size(monkeypatch, length):
    factory, response, stream = _http(monkeypatch, length, b" " * 300000)
    result = OpenMeteoClient().assess(BZA, ARRIVAL)
    assert result.error == "Forecast response too large"
    assert stream.tell() == 262145
    assert all(0 < call.args[0] <= 16384 for call in response.read.call_args_list)
    factory.return_value.close.assert_called_once()


@pytest.mark.parametrize("length", ["262145", "private", "-1"])
def test_transport_rejects_bad_header_before_read(monkeypatch, length):
    _, response, _ = _http(monkeypatch, length, b"private")
    result = OpenMeteoClient().assess(BZA, ARRIVAL)
    assert not result.available and "private" not in repr(result)
    response.read.assert_not_called()


def test_transport_rejects_truncated_body(monkeypatch):
    body = _response()[1]
    _http(monkeypatch, str(len(body) + 1), body)
    result = OpenMeteoClient().assess(BZA, ARRIVAL)
    assert result.error == "Incomplete forecast response"


def test_cli_real_transport_with_fake_https_response(monkeypatch, capsys):
    body = _response()[1].rjust(262144)
    factory, _, stream = _http(monkeypatch, str(len(body)), body)
    monkeypatch.setattr("sys.argv", CLI_ARGS)
    check_weather.main()
    result = json.loads(capsys.readouterr().out)
    factory.assert_called_once_with("api.open-meteo.com", timeout=8)
    factory.return_value.close.assert_called_once()
    assert stream.tell() == len(body)
    assert result["station"] == "BZA" and result["calls"] == 1
    assert result["available"] and not result["simulated"] and result["error"] is None
    assert result["arrival_estimated_at"] == ARRIVAL.isoformat()
    assert result["forecast_time"] == "2026-12-19T10:00:00+05:30"
    assert datetime.fromisoformat(result["retrieved_at"]).utcoffset() is not None
    assert result["requested_coordinates"] == {"latitude": 16.5184, "longitude": 80.6195}
    assert result["grid_coordinates"] == {"latitude": 16.5, "longitude": 80.625}
    assert result["weather_code"] == 48 and result["visibility_metres"] == 0
    assert result["visibility_category"] == "EXTREMELY_LOW"
    assert result["fog_indication"] == "DEPOSITING_RIME_FOG"
    assert "Open-Meteo" in result["source"] and "0 m" in result["advisory"]


def test_cli_failure_does_not_simulate_or_expose_response(monkeypatch, capsys):
    factory, response, _ = _http(monkeypatch, None, b"private")
    response.status = 503
    monkeypatch.setattr("sys.argv", CLI_ARGS)
    check_weather.main()
    output = capsys.readouterr().out
    assert "private" not in output
    result = json.loads(output)
    assert result["error"] == "Open-Meteo HTTP 503"
    assert not result["available"] and not result["simulated"]
    assert result["visibility_metres"] is result["weather_code"] is None
    assert result["calls"] == 1
    response.read.assert_not_called()
    factory.return_value.close.assert_called_once()


def test_cli_simulation_never_constructs_client(monkeypatch, capsys):
    client = Mock(side_effect=AssertionError("Unexpected provider access"))
    monkeypatch.setattr(check_weather, "OpenMeteoClient", client)
    monkeypatch.setattr("sys.argv", [*CLI_ARGS, "--simulate-fog"])
    check_weather.main()
    result = json.loads(capsys.readouterr().out)
    assert result["simulated"] and result["available"] and result["calls"] == 0
    assert result["fog_indication"] == "FOG" and "Simulated" in result["advisory"]
    assert result["grid_coordinates"] is result["retrieved_at"] is None
    client.assert_not_called()


def test_cli_rejects_naive_input_before_request(monkeypatch):
    client = Mock(side_effect=AssertionError("Unexpected provider access"))
    monkeypatch.setattr(check_weather, "OpenMeteoClient", client)
    monkeypatch.setattr("sys.argv", [*CLI_ARGS[:-1], "2026-12-19T10:10:00"])
    with pytest.raises(SystemExit) as exc:
        check_weather.main()
    assert exc.value.code == 2
    client.assert_not_called()
