"""Offline adapter checks using synthetic provider responses."""

from datetime import datetime

import pytest

from backend.adapters.handlers.demo import handler
from backend.adapters.railradar import read_halt


def test_demo():
    response = handler({})
    assert response["margin_minutes"] == -10
    assert response["alternatives"][0]["extra_minutes"] == 386
    assert response["alternatives"][1]["arrival_estimated_at"].startswith("2026-12-20")
    assert handler({"onward_delay": 30})["margin_minutes"] == 20
    assert handler({"incoming_delay": 0})["alternatives"] == []
    with pytest.raises(ValueError):
        handler({"incoming_delay": True})


def test_prediction():
    now = datetime.fromisoformat("2026-01-10T10:00:00+05:30")
    row = {
        "stationCode": "BBBB",
        "sequence": 2,
        "isHalt": True,
        "scheduledDeparture": "2026-01-10T10:25:00+05:30",
        "actualDeparture": "2026-01-10T10:45:00+05:30",
        "status": "upcoming",
        "provenance": "predicted",
    }
    data = {
        "trainNumber": "00123",
        "startDate": "2026-01-09",
        "isLive": True,
        "status": "running",
        "lastUpdatedAt": now.isoformat(),
        "route": [row],
    }

    def read(payload):
        return read_halt(payload, "00123", "2026-01-09", "BBBB", "Departure", now=now)

    result = read(data)
    assert result.estimated_at.minute == 45 and result.provenance == "predicted"
    for change in [
        {"startDate": "2026-01-10"},
        {"route": [row, row]},
        {"route": [row | {"status": "departed"}]},
        {"lastUpdatedAt": "2026-01-10T09:44:00+05:30"},
        {"isLive": False},
        {"trainNumber": "123"},
    ]:
        with pytest.raises(ValueError):
            read(data | change)
