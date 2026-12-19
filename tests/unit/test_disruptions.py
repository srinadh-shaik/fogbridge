"""Synthetic transfer cases with deterministic bulletin timestamps."""

from datetime import datetime, timedelta

import pytest

from backend.domain.disruptions import Alert, Bulletin, screen

NOW = datetime.fromisoformat("2026-01-02T10:00:00+05:30")
DAY = NOW.date()
RUN = "00123"
ROUTE = ("AAA", "BBB", "CCCC", "DDD")


@pytest.mark.parametrize(
    ("kind", "boundary", "expected"),
    [
        ("CANCELLED", None, "cancelled"),
        ("RESCHEDULED", None, "refresh_times"),
        ("PARTIALLY_CANCELLED", None, "verify_segment"),
        ("DIVERTED", None, "verify_segment"),
        ("PARTIAL_SOURCE", "BBB", "outside_segment"),
        ("PARTIAL_SOURCE", "CCCC", "segment_blocked"),
        ("PARTIAL_DESTINATION", "CCCC", "outside_segment"),
        ("PARTIAL_DESTINATION", "BBB", "segment_blocked"),
        ("PARTIAL_SOURCE", "ZZZ", "verify_segment"),
        ("UNKNOWN", None, "verify_segment"),
    ],
)
def test_screen(kind, boundary, expected):
    feed = Bulletin(NOW, (Alert(RUN, DAY, kind, boundary),))
    assert screen(feed, RUN, DAY, "BBB", "CCCC", route=ROUTE, now=NOW) == (expected, [kind])


def test_skipped():
    feed = Bulletin(NOW, (Alert(RUN, DAY, "DIVERTED", skipped=("CCCC",)),))
    assert screen(feed, RUN, DAY, "BBB", "CCCC", now=NOW)[0] == "segment_blocked"


def test_different_runs():
    feed = Bulletin(NOW, (Alert(RUN, DAY, "CANCELLED"),))
    assert screen(feed, RUN, DAY + timedelta(days=1), "BBB", "CCCC", now=NOW) == (
        "no_matching_alert",
        [],
    )
    assert screen(feed, "123", DAY, "BBB", "CCCC", now=NOW) == ("no_matching_alert", [])


@pytest.mark.parametrize("delta", [-1, 16])
def test_freshness(delta):
    feed = Bulletin(NOW, ())
    assert screen(feed, RUN, DAY, "BBB", "CCCC", now=NOW + timedelta(minutes=delta))[0] == "unknown"
