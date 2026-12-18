"""Regression scenarios use synthetic services and an injected clock."""

import json
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from backend.domain import timetable
from backend.domain.alternatives import find_alternatives
from backend.domain.models import ConnectionRisk, Journey, JourneyStatus, Leg, LegStatus, RiskLevel
from backend.domain.risk import score_connection_risk, transfer_margin

NOW = datetime.fromisoformat("2026-01-15T06:00:00+05:30")


def _leg(uid, start, end, dep, arr):
    d = NOW + timedelta(minutes=dep)
    a = NOW + timedelta(minutes=arr)
    return Leg(uid, uid, "2026-01-15", start, end, d, a, d, a, None, None, LegStatus.ON_TIME)


def _trip(delay=0, onward_delay=0):
    first = _leg("W90001", "AAA", "BBB", 10, 180)
    second = _leg("W90002", "BBB", "CCCC", 275, 380)
    first.arrival_estimated_at += timedelta(minutes=delay)
    second.departure_estimated_at += timedelta(minutes=onward_delay)
    second.arrival_estimated_at += timedelta(minutes=onward_delay)
    return Journey(
        "jrn_demo",
        None,
        "AAA",
        "CCCC",
        [first, second],
        JourneyStatus.ON_TIME,
        ConnectionRisk(RiskLevel.LOW, 0, NOW),
        NOW,
        NOW,
    )


@pytest.mark.parametrize(
    ("delay", "out", "margin", "level"),
    [
        (0, 0, 80, "low"),
        (49, 0, 31, "low"),
        (50, 0, 30, "medium"),
        (65, 0, 15, "high"),
        (75, 0, 5, "high"),
        (80, 0, 0, "critical"),
        (81, 0, -1, "critical"),
        (90, 0, -10, "critical"),
        (90, 30, 20, "medium"),
    ],
)
def test_thresholds(delay, out, margin, level):
    j = _trip(delay, out)
    assert transfer_margin(*j.legs) == margin
    assert score_connection_risk(j, NOW).level == level


def test_rank_before_limit():
    j = _trip(90)
    early = _leg("W90003", "BBB", "CCCC", 285, 350)
    fast = _leg("W90004", "BBB", "CCCC", 660, 766)
    slow = _leg("W90005", "BBB", "CCCC", 600, 820)
    cancelled = replace(
        early,
        train_uid="W90006",
        status=LegStatus.CANCELLED,
        departure_estimated_at=NOW + timedelta(minutes=300),
    )
    wrong = replace(fast, origin_crs="AAA", train_uid="W90007")
    choices = [slow, early, cancelled, wrong, fast, fast]
    results = find_alternatives(j, 1, evaluated_at=NOW, candidates=choices)
    assert results[0].legs == [fast]
    assert results[0].total_delay_minutes == 386
    assert len(find_alternatives(j, evaluated_at=NOW, candidates=choices)) == 2
    assert len(j.legs) == 2


def test_cancellation_and_invalid_inputs():
    j = _trip()
    j.legs[0].status = LegStatus.CANCELLED
    assert score_connection_risk(j, NOW).level == "critical"
    assert find_alternatives(j, evaluated_at=NOW) == []
    with pytest.raises(ValueError):
        transfer_margin(*j.legs, transfer_minutes=-1)
    with pytest.raises(ValueError):
        transfer_margin(*reversed(j.legs))


def test_overnight(tmp_path, monkeypatch):
    monkeypatch.setattr(timetable, "_FIXTURES", tmp_path)
    stations = [{"crs": x, "timezone": "Asia/Kolkata"} for x in ("AAA", "BBB", "CCC")]
    stops = [
        {"crs": x, "scheduled_departure": d, "scheduled_arrival": a}
        for x, d, a in [("AAA", "23:40", None), ("BBB", "00:12", "00:10"), ("CCC", None, "01:15")]
    ]
    (tmp_path / "stations.json").write_text(json.dumps({"stations": stations}))
    (tmp_path / "services.json").write_text(
        json.dumps(
            {
                "operating_day": "2026-01-15",
                "services": [{"train_uid": "W90003", "calling_points": stops}],
            }
        )
    )
    for code in ("AAA", "BBB"):
        (leg,) = timetable.find_legs(code, "CCC", NOW, NOW + timedelta(days=1))
        assert leg.arrival_scheduled_at.day == 16
        assert leg.service_date == "2026-01-15"
        assert leg.departure_scheduled_at.day == (15 if code == "AAA" else 16)
