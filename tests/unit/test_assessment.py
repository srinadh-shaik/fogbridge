"""Pure two-leg assessment rules with synthetic service dates and passenger segments."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from backend.domain.assessment import (
    AssessmentRequest,
    Impact,
    Recovery,
    Timing,
    decide,
    disruption,
    resolve,
)
from backend.domain.disruptions import Alert, Bulletin
from backend.domain.historical import Evidence, Sample, Schedule, StopEvent
from backend.domain.models import Leg, LegStatus
from backend.domain.recovery import Search
from backend.domain.weather import IST

AT = datetime(2026, 1, 10, 8, tzinfo=IST)
DAY = AT.date()
REQ = AssessmentRequest(
    incoming="001",
    incoming_from="AAAA",
    incoming_date=DAY,
    transfer="bbbb",
    onward="002",
    onward_date=DAY,
    destination="CCCC",
    transfer_minutes=15,
    mode="live",
    evaluated_at=AT,
)
CLEAR = Impact("no_matching_alert")
FEED = Bulletin(AT, ())


def _leg(uid, dep, arr):
    a = AT + timedelta(minutes=dep)
    b = AT + timedelta(minutes=arr)
    src, dst = ("AAAA", "BBBB") if uid == "001" else ("BBBB", "CCCC")
    return Leg(
        "leg_" + uid, uid, a.date().isoformat(), src, dst, a, b, a, b, None, None, LegStatus.UNKNOWN
    )


def _times(leg):
    return Timing(
        leg, "predicted", "predicted", AT, route=(leg.origin_crs, "MID", leg.destination_crs)
    )


FIRST = _times(_leg("001", 5, 60))
SECOND = _times(_leg("002", 120, 210))


def test_request_preserves_identifiers_and_rejects_invalid_input():
    assert REQ.incoming == "001" and REQ.transfer == "BBBB"
    for changes in (
        {"incoming": 1},
        {"onward": "001"},
        {"transfer": "aaaa"},
        {"destination": "Bad!"},
        {"incoming_date": AT},
        {"incoming_origin_date": DAY + timedelta(days=1)},
        {"onward_date": DAY - timedelta(days=1)},
        {"evaluated_at": AT.replace(tzinfo=None)},
        {"transfer_minutes": True},
        {"transfer_minutes": -1},
        {"search_hours": 0},
        {"search_hours": 25},
        {"max_results": True},
        {"budget": False},
        {"budget": -1},
        {"mode": "simulation"},
        {"mode": "other"},
        {"coordinates": (0, 0)},
    ):
        with pytest.raises(ValueError):
            replace(REQ, **changes)


def test_resolve_requires_unambiguous_station_visit_and_exact_origin():
    leg = FIRST.leg
    earlier = replace(leg, service_date="2026-01-09")

    def choose(rows, origin=None):
        return resolve(rows, "001", "AAAA", "BBBB", DAY, origin)

    assert choose([leg, earlier]) is None
    assert choose([leg, earlier], date(2026, 1, 9)) == earlier
    assert choose([leg, leg], DAY) is None
    assert choose([replace(leg, service_date="2026-01-11")]) is None
    assert choose([replace(leg, destination_crs="AAAA")]) is None
    assert choose([replace(leg, arrival_scheduled_at=AT)]) is None
    with pytest.raises(ValueError):
        decide(REQ, FIRST, _times(_leg("002", 60, 100)), CLEAR, CLEAR, FEED)


@pytest.mark.parametrize(
    ("margin", "level", "state"),
    [
        (31, "low", "COMFORTABLE"),
        (30, "medium", "WATCH"),
        (16, "medium", "WATCH"),
        (15, "high", "TIGHT"),
        (1, "high", "TIGHT"),
        (0, "critical", "ZERO_MARGIN"),
        (-1, "critical", "PROJECTED_INFEASIBLE"),
    ],
)
def test_signed_margin_and_existing_bands(margin, level, state):
    first = _times(replace(FIRST.leg, arrival_estimated_at=AT + timedelta(minutes=105 - margin)))
    decision = decide(REQ, first, SECOND, CLEAR, CLEAR, FEED)
    assert decision.scheduled_gap_minutes == 60 and decision.scheduled_margin_minutes == 45
    assert decision.remaining_margin_minutes == margin and decision.level == level
    assert decision.feasibility == state
    assert decision.search_needed == (margin <= 15)


def test_verified_boundary_skipped_stop_and_origin_date_matching():
    def impact(kind, **fields):
        bulletin = Bulletin(AT, (Alert("002", DAY, kind, **fields),))
        return disruption(SECOND, bulletin, AT)

    assert impact("PARTIAL_SOURCE", boundary="MID").action == "segment_blocked"
    assert impact("PARTIAL_SOURCE", boundary="BBBB").action == "outside_segment"
    assert impact("PARTIAL_DESTINATION", boundary="MISSING").action == "verify_segment"
    assert impact("DIVERTED", skipped=("CCCC",)).blocked
    assert impact("DIVERTED").unresolved
    other = Bulletin(AT, (Alert("002", DAY - timedelta(days=1), "CANCELLED"),))
    assert disruption(SECOND, other, AT) == CLEAR
    assert disruption(SECOND, other, AT + timedelta(minutes=16)).unresolved


def test_reschedule_requires_relevant_update_and_confirmed_departure_wins():
    refresh = Impact("refresh_times", ("RESCHEDULED",))
    stale = replace(SECOND, observed_at=AT - timedelta(minutes=1))
    assert decide(REQ, FIRST, stale, CLEAR, refresh, FEED).feasibility == "VERIFICATION_REQUIRED"
    assert decide(REQ, FIRST, SECOND, CLEAR, refresh, FEED).feasibility == "COMFORTABLE"
    departed = Timing(replace(SECOND.leg, departure_estimated_at=AT), "confirmed", observed_at=AT)
    decision = decide(REQ, FIRST, departed, CLEAR, refresh, FEED)
    assert decision.feasibility == "OPERATIONALLY_BLOCKED"
    assert "ONWARD_DEPARTED" in decision.reasons and "missed" not in decision.explanation


def test_recovery_exclusions_and_ranking():
    feed = Bulletin(
        AT, (Alert("005", DAY, "CANCELLED"), Alert("006", DAY, "DIVERTED", skipped=("BBBB",)))
    )
    search = Search(
        REQ, FIRST, SECOND, CLEAR, feed, AT + timedelta(minutes=75), AT + timedelta(minutes=1515)
    )
    result = Recovery()
    rows = [
        SECOND.leg,
        _leg("003", 0, 160),
        _leg("004", 75, 140),
        _leg("005", 110, 140),
        _leg("006", 95, 140),
        _leg("007", 100, 200),
        _leg("007", 105, 180),
        _leg("008", 120, 195),
        _leg("009", 130, 195),
        _leg("010", 130, 195),
        _leg("011", 110, 185),
        replace(_leg("012", 120, 195), service_date="invalid"),
    ]
    screened = search.screen_candidates(((DAY, leg) for leg in rows), result)
    assert {r["reason"] for r in result.excluded} == {
        "ORIGINAL_RUN",
        "DEPARTURE_NOT_FUTURE",
        "NON_POSITIVE_MARGIN",
        "CANCELLED",
        "SEGMENT_BLOCKED",
        "DUPLICATE_RUN",
        "INVALID_SERVICE",
    }
    assert [leg.train_uid for leg in search.shortlist(screened)] == ["011", "009", "010"]
    search.finish([_times(t.leg) for t in screened], result)
    assert [r["train"] for r in result.recommended] == ["011", "009", "010"]
    assert result.recommended[1]["remaining_margin_minutes"] == 55
    assert all(r["seat_availability"] == "UNKNOWN" for r in result.recommended)


def test_recovery_rescreens_updated_events_and_requires_inbound_evidence():
    search = Search(
        REQ, FIRST, SECOND, CLEAR, FEED, AT + timedelta(minutes=75), AT + timedelta(minutes=1515)
    )
    options = [
        Timing(_leg("003", 100, 200), "confirmed"),
        _times(_leg("004", 76, 70)),
        _times(_leg("005", 75, 170)),
        _times(_leg("006", 1600, 1800)),
        Timing(_leg("007", 100, 160)),
    ]
    result = Recovery()
    search.finish(options, result)
    assert {r["reason"] for r in result.excluded} == {
        "DEPARTED",
        "INVALID_CHRONOLOGY",
        "NON_POSITIVE_MARGIN",
        "OUTSIDE_WINDOW",
    }
    assert not result.recommended and result.requires_verification[0]["train"] == "007"
    uncertain = Recovery()
    replace(search, inbound=Impact("verify_segment")).finish(
        [_times(_leg("008", 120, 220))], uncertain
    )
    assert not uncertain.recommended and uncertain.requires_verification


def test_pair_rates_legacy_compatibility_and_no_artificial_zeroes():
    plan = Schedule("001", "002", "BBBB", "09:00", "10:00")

    def sample(number, hour, delays):
        rows = []
        for index, delay in enumerate(delays):
            stamp = AT.replace(hour=hour) + timedelta(days=index)
            rows.append(
                StopEvent(
                    number,
                    "BBBB",
                    stamp.date(),
                    1,
                    "completed",
                    stamp,
                    stamp + timedelta(minutes=delay),
                    delay,
                )
            )
        return Sample(tuple(rows), {})

    evidence = Evidence(
        plan,
        AT.astimezone(UTC) + timedelta(days=10),
        sample("001", 9, [0, 45, 50, 0]),
        sample("002", 10, [0, 0, 0, 0]),
    )
    old = evidence.report(15)["paired"]
    assert old["infeasibility_frequency"] == 0.5 and "non_positive" not in old
    paired = evidence.assessment_report(15)["paired"]
    assert paired["negative"] == paired["zero"] == 1 and paired["non_positive"] == 2
    assert paired["negative_frequency"] == paired["zero_frequency"] == 0.25
    assert paired["non_positive_frequency"] == paired["infeasibility_frequency"] == 0.5
    empty = replace(evidence, onward=Sample((), {})).assessment_report(15)["paired"]
    assert (
        empty["negative_frequency"]
        is empty["zero_frequency"]
        is empty["non_positive_frequency"]
        is None
    )
