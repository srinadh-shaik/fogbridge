"""No network. All dates, trains and stations below are synthetic."""

import json
from datetime import date, datetime, timedelta
from io import BytesIO
from unittest.mock import MagicMock, Mock

import pytest

from backend.adapters.rail_alerts import parse_bulletin
from backend.adapters.rail_client import RailClient, RailError

DAY = date(2026, 1, 5)
NOW = datetime.fromisoformat("2026-01-06T08:00:00+05:30")
ROW = {
    "train": {"number": "00123"},
    "from": {"code": "AAA", "departure": "23:10", "day": 2},
    "to": {"code": "BBBB", "arrival": "02:10", "day": 3},
}
STOP = {
    "stationCode": "AAA",
    "isHalt": True,
    "status": "upcoming",
    "provenance": "predicted",
    "scheduledArrival": "2026-01-06T08:45:00+05:30",
    "actualArrival": "2026-01-06T09:15:00+05:30",
}
LIVE = {
    "trainNumber": "00123",
    "startDate": DAY.isoformat(),
    "route": [STOP],
    "status": "running",
    "lastUpdatedAt": NOW.isoformat(),
    "isLive": True,
    "exceptions": [],
}


def _ok(data):
    return 200, json.dumps({"success": True, "data": data}).encode(), "48"


def _http_response(monkeypatch, length=None, *, status=200, remaining="48"):
    connection = MagicMock()
    monkeypatch.setattr("http.client.HTTPSConnection", Mock(return_value=connection))
    response = connection.getresponse.return_value
    response.__enter__.return_value = response
    response.status = status
    headers = {"Content-Length": length, "X-RateLimit-Remaining-Month": remaining}
    response.getheader.side_effect = headers.get
    return response


@pytest.mark.parametrize("length", [None, "10000000"])
def test_large_bulletin_at_limit_is_valid_and_cached(monkeypatch, length):
    row = {"trainNumber": "00123", "startDate": DAY.isoformat(), "primaryType": "CANCELLED"}
    data = {"summary": {"updatedAt": NOW.isoformat(), "total": 1}, "trains": [row]}
    stream = BytesIO(_ok(data)[1].rjust(10_000_000))
    response = _http_response(monkeypatch, length)
    response.read.side_effect = lambda size: stream.read(min(size, 32_000))
    client = RailClient("mock", budget=1)
    result = client.exceptions()
    assert stream.tell() == 10_000_000
    assert parse_bulletin(result).alerts[0].kind == "CANCELLED"
    result["trains"].clear()
    assert client.exceptions() == data
    assert client.calls == 1 and client.remaining == 48


def test_oversized_bulletin_header_skips_body_and_records_quota(monkeypatch):
    response = _http_response(monkeypatch, "10000001", remaining="0")
    client = RailClient("mock")
    with pytest.raises(RailError, match="^Response too large$"):
        client.exceptions()
    response.read.assert_not_called()
    with pytest.raises(RailError, match="budget exhausted"):
        client.exceptions()
    assert client.calls == 1


@pytest.mark.parametrize("length", [None, "1"])
@pytest.mark.parametrize(
    ("method", "args", "limit"),
    [
        ("exceptions", (), 10_000_000),
        ("live", ("00123",), 2_000_000),
        ("schedule", ("00123",), 2_000_000),
        ("between", ("AAA", "BBBB", DAY), 2_000_000),
    ],
)
def test_stream_limit_even_with_unreliable_length(monkeypatch, length, method, args, limit):
    response = _http_response(monkeypatch, length)
    consumed = 0

    def read(size):
        nonlocal consumed
        assert 0 < size <= 64 * 1024
        consumed += size
        assert consumed <= limit + 1
        return b" " * size

    response.read.side_effect = read
    with pytest.raises(RailError, match="^Response too large$"):
        getattr(RailClient("mock"), method)(*args)
    assert consumed == limit + 1


@pytest.mark.parametrize("length", ["-1", "private", "10, 20", pytest.param("9" * 5000, id="huge")])
def test_invalid_content_length_is_sanitized(monkeypatch, length):
    response = _http_response(monkeypatch, length, remaining="0")
    client = RailClient("mock")
    with pytest.raises(RailError, match="^Invalid Content-Length$"):
        client.exceptions()
    response.read.assert_not_called()
    assert client.remaining == 0


def test_incomplete_bulletin_is_not_cached(monkeypatch):
    body = _ok({"trains": []})[1]
    response = _http_response(monkeypatch, str(len(body) + 1))
    response.read.side_effect = [body, b"", body + b" ", b""]
    client = RailClient("mock")
    with pytest.raises(RailError, match="^Response length mismatch$"):
        client.exceptions()
    assert client.remaining == 48
    assert client.exceptions() == {"trains": []}
    assert client.calls == 2


@pytest.mark.parametrize(
    ("chunks", "message"),
    [
        ([b"{", TimeoutError("private")], "Provider connection unavailable"),
        ([b"private", b""], "Invalid JSON"),
        ([b'{"data":"private"}', b""], "Invalid provider envelope"),
    ],
)
def test_bulletin_stream_errors_are_sanitized(monkeypatch, chunks, message):
    response = _http_response(monkeypatch)
    response.read.side_effect = chunks
    client = RailClient("mock")
    with pytest.raises(RailError) as exc:
        client.exceptions()
    assert str(exc.value) == message
    assert client.calls == 1


def test_http_rate_limit_takes_priority_over_error_body(monkeypatch):
    response = _http_response(monkeypatch, "10000001", status=429)
    client = RailClient("mock")
    with pytest.raises(RailError, match="HTTP 429"):
        client.exceptions()
    with pytest.raises(RailError, match="Rate limited"):
        client.exceptions()
    response.read.assert_not_called()
    assert client.calls == 1


def test_injected_transport_still_checks_size_before_parsing():
    body = _ok(LIVE)[1].ljust(2_000_001)
    client = RailClient("mock", request=Mock(return_value=(200, body, None)))
    with pytest.raises(RailError, match="^Response too large$"):
        client.live("00123")


def test_boarding_and_overnight():
    req = Mock(return_value=_ok({"trains": [ROW]}))
    c = RailClient("mock", request=req)
    (leg,) = c.between("aaa", "BBBB", DAY)
    assert leg.service_date == "2026-01-04" and leg.train_uid == "00123"
    assert leg.arrival_scheduled_at.isoformat() == "2026-01-06T02:10:00+05:30"
    assert (
        req.call_args.args[0]
        == "/v1/trains/between/AAA/BBBB?date=2026-01-05&byCity=false&live=false"
    )
    assert c.remaining == 48


def test_cached_prediction_rechecks_age():
    req = Mock(return_value=_ok(LIVE))
    c = RailClient("mock", request=req)
    assert c.prediction("00123", DAY, "AAA", "Arrival", now=NOW).estimated_at.hour == 9
    with pytest.raises(RailError):
        c.prediction("00123", DAY, "AAA", "Arrival", now=NOW + timedelta(minutes=16))
    assert req.call_count == 1 and "date=2026-01-05" in req.call_args.args[0]


@pytest.mark.parametrize(
    "change",
    [
        {"startDate": "2026-01-06"},
        {"trainNumber": "123"},
        {"exceptions": [{"type": "DIVERTED"}]},
        {"route": [STOP, STOP]},
        {"isLive": False},
    ],
)
def test_ambiguous(change):
    with pytest.raises(RailError):
        RailClient("mock", request=Mock(return_value=_ok(LIVE | change))).prediction(
            "00123", DAY, "AAA", "Arrival", now=NOW
        )


def test_cache_and_quota():
    stamp = [0]
    req = Mock(return_value=_ok(LIVE))
    c = RailClient("mock", budget=2, request=req, clock=lambda: stamp[0])
    c.live("00123")["route"].clear()
    assert c.live("00123")["route"]
    stamp[0] = 61
    c.live("00123")
    with pytest.raises(RailError):
        c.schedule("00123")
    assert req.call_count == 2


@pytest.mark.parametrize(
    "response",
    [
        (401, b"private", None),
        (200, b"private", None),
        (200, b"{}", None),
        (200, b"0" * 2000001, None),
        TimeoutError("private"),
    ],
)
def test_redacted(response):
    req = Mock(side_effect=[response])
    with pytest.raises(RailError) as error:
        RailClient("mock", request=req).live("00123")
    assert "private" not in str(error.value)
    assert req.call_count == 1


def test_block():
    req = Mock(return_value=(429, b"", None))
    c = RailClient("mock", request=req)
    for _ in range(2):
        with pytest.raises(RailError):
            c.live("00123")
    assert req.call_count == 1


def test_schedule():
    req = Mock(return_value=_ok({"train": {"number": "00123"}, "route": [{}]}))
    c = RailClient("mock", request=req)
    with pytest.raises(ValueError):
        c.schedule("ABC?secret")
    assert len(c.schedule("00123")["route"]) == 1
    assert req.call_count == 1


def test_invalid_day():
    row = ROW | {"from": ROW["from"] | {"day": False}}
    with pytest.raises(RailError):
        RailClient("mock", request=Mock(return_value=_ok({"trains": [row]}))).between(
            "AAA", "BBBB", DAY
        )


def test_provider_zero():
    _, raw, _ = _ok(LIVE)
    req = Mock(return_value=(200, raw, "0"))
    c = RailClient("mock", request=req)
    c.live("00123")
    with pytest.raises(RailError):
        c.live("00124")
    assert req.call_count == 1


def test_minute_limit():
    clock = [0]
    req = Mock(return_value=(503, b"", None))
    c = RailClient("mock", budget=50, request=req, clock=lambda: clock[0])
    for _ in range(31):
        with pytest.raises(RailError):
            c.live("00123")
    assert req.call_count == 30
    clock[0] = 60
    with pytest.raises(RailError):
        c.live("00123")
    assert req.call_count == 31


def test_cli(monkeypatch, capsys):
    from backend.adapters import check_rail

    req = Mock(return_value=_ok(LIVE))
    monkeypatch.setattr(
        check_rail, "RailClient", lambda key, budget: RailClient(key, budget=budget, request=req)
    )
    monkeypatch.setenv("RAILRADAR_API_KEY", "fake_cli_secret")
    monkeypatch.setattr("sys.argv", ["check_rail", "--live", "00123"])
    check_rail.main()
    output = capsys.readouterr().out
    assert json.loads(output)["calls"] == 1
    assert "fake_cli_secret" not in output and "route" not in output
