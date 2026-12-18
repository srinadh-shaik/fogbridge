"""No network. All dates, trains and stations below are synthetic."""

import json
from datetime import date, datetime, timedelta
from unittest.mock import Mock

import pytest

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
