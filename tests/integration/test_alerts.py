"""One fake HTTP response screens several legs."""

import json
from datetime import datetime
from unittest.mock import Mock

import pytest

from backend.adapters import check_disruptions
from backend.adapters.rail_alerts import parse_bulletin
from backend.adapters.rail_client import IST, RailClient, RailError
from backend.domain.disruptions import screen


def test_cli(monkeypatch, capsys):
    stamp = datetime.now(IST)
    day = stamp.date().isoformat()
    row = {
        "trainNumber": "00123",
        "startDate": day,
        "primaryType": "MULTIPLE",
        "exceptions": [
            {
                "type": "MULTIPLE",
                "multipleExceptions": [{"type": "CANCELLED"}, {"type": "RESCHEDULED"}],
            }
        ],
    }
    data = {"trains": [row], "summary": {"total": 1, "updatedAt": stamp.isoformat()}}
    req = Mock(return_value=(200, json.dumps({"success": True, "data": data}).encode(), "20"))
    monkeypatch.setenv("RAILRADAR_API_KEY", "example_only")
    monkeypatch.setattr(
        check_disruptions,
        "RailClient",
        lambda key, budget: RailClient(key, budget=budget, request=req),
    )
    monkeypatch.setattr(
        "sys.argv",
        ["cli", "--leg", "00123", day, "AAA", "BBB", "--leg", "00124", day, "BBB", "CCCC"],
    )
    check_disruptions.main()
    result = json.loads(capsys.readouterr().out)
    assert req.call_count == result["calls"] == 1
    assert req.call_args.args[0] == "/v1/trains/exceptions?type=all"
    assert [r["impact"] for r in result["results"]] == ["cancelled", "no_matching_alert"]
    assert result["results"][0]["kinds"] == ["CANCELLED", "RESCHEDULED"]


def test_partial_snapshot():
    now = datetime.now(IST)
    feed = parse_bulletin({"trains": [], "summary": {"total": 1, "updatedAt": now.isoformat()}})
    assert screen(feed, "00123", now.date(), "AAA", "BBB", now=now)[0] == "unknown"


def test_malformed():
    with pytest.raises(RailError):
        parse_bulletin({"summary": {}, "trains": []})
