"""Conflicting evidence for synthetic runs across restricted assessments."""

from dataclasses import replace
from datetime import timedelta

import pytest

from backend.adapters.assessment_live import LiveProviders
from backend.adapters.execution import Execution
from backend.adapters.rail_client import RailClient
from backend.application.assessment import assess
from backend.application.reconciliation import BlockHistory
from backend.domain.assessment import Timing
from backend.domain.disruptions import Alert, Bulletin

from .test_assessment import DAY, NOW, REQUEST, _Rail
from .test_execution import _invoke
from .test_http_api import _check

CANCEL = Alert("00202", DAY, "CANCELLED")
LATER = NOW + timedelta(minutes=2)


def _updated(stamp):
    rail = _Rail(0)
    rail.bulletin["summary"]["updatedAt"] = stamp.isoformat()
    for run in rail.runs.values():
        run["lastUpdatedAt"] = stamp.isoformat()
    return rail


def _cancelled():
    rail = _updated(NOW)
    rail.bulletin["summary"]["total"] = 1
    rail.bulletin["trains"] = [
        {"trainNumber": "00202", "startDate": DAY.isoformat(), "primaryType": "CANCELLED"}
    ]
    return rail


@pytest.mark.parametrize(
    "conflict",
    [
        "incomplete",
        "stale",
        "future",
        "same",
        "old_tracking",
        "missing_stop",
        "outage",
        "rescheduled",
        "diverted",
    ],
)
def test_known_block_requires_new_complete_feed_and_fresh_corroboration(conflict):
    blocked = _cancelled()
    unclear = _updated(LATER)
    stamp = unclear.bulletin["summary"]
    if conflict == "incomplete":
        stamp["total"] = 1
    elif conflict == "stale":
        stamp["updatedAt"] = (NOW - timedelta(minutes=20)).isoformat()
    elif conflict == "future":
        stamp["updatedAt"] = (LATER + timedelta(minutes=1)).isoformat()
    elif conflict == "same":
        stamp["updatedAt"] = NOW.isoformat()
    elif conflict == "old_tracking":
        unclear.runs["00202"]["lastUpdatedAt"] = NOW.isoformat()
    elif conflict == "missing_stop":
        del unclear.runs["00202"]["route"][1]["actualArrival"]
    elif conflict == "outage":
        unclear.bulletin = TimeoutError("private")
    elif conflict == "rescheduled":
        unclear.runs["00202"]["lastUpdatedAt"] = NOW.isoformat()
        stamp["total"] = 1
        unclear.bulletin["trains"] = [
            blocked.bulletin["trains"][0] | {"primaryType": "RESCHEDULED"}
        ]
    elif conflict == "diverted":
        stamp["total"] = 1
        unclear.bulletin["trains"] = [blocked.bulletin["trains"][0] | {"primaryType": "DIVERTED"}]
    clients = iter([blocked.client, unclear.client, _updated(LATER).client])
    service = LiveProviders(railway_factory=lambda: next(clients))
    assert _check(_invoke(service))["connection"]["feasibility"] == "OPERATIONALLY_BLOCKED"
    request = replace(REQUEST, evaluated_at=LATER)
    result = service(request)
    assert result.connection.feasibility == "VERIFICATION_REQUIRED"
    assert "ONWARD_DISRUPTION_UNRESOLVED" in result.connection.reasons
    assert result.journey["onward"]["issue"] == "DISRUPTION_UNRESOLVED"
    assert service(request).connection.feasibility == "COMFORTABLE"


@pytest.mark.parametrize("kind", ["PARTIAL_SOURCE", "PARTIAL_DESTINATION", "DIVERTED"])
def test_exact_segment_and_origin_preserve_leading_zeroes(kind):
    leg = _Rail(0).client.between("BBBB", "CCCC", DAY)[0]
    memory = BlockHistory()
    alert = Alert("00202", DAY, kind, boundary="MID", skipped=("CCCC",))
    original = Timing(leg, "predicted", "predicted", NOW, route=("BBBB", "MID", "CCCC"))
    memory.reconcile(original, Bulletin(NOW, (alert,)), NOW)
    omitted = Bulletin(LATER, ())
    assert memory.reconcile(original, omitted, LATER).issue == "DISRUPTION_UNRESOLVED"
    for different in (
        replace(leg, train_uid="202"),
        replace(leg, service_date=(DAY + timedelta(days=1)).isoformat()),
        replace(leg, origin_crs="MID"),
        replace(leg, destination_crs="MID"),
    ):
        assert memory.reconcile(replace(original, leg=different), omitted, LATER).issue is None
    assert memory.reconcile(replace(original, observed_at=LATER), omitted, LATER).issue is None
    assert memory.reconcile(original, omitted, LATER).issue is None


def test_cache_invalidation_and_stale_block_becomes_uncertain_until_verified():
    ticks = [0]
    rail = _Rail(0)
    client = RailClient("mock", clock=lambda: ticks[0], request=rail.request)
    assert (
        assess(REQUEST, railway=client, bulletin=Bulletin(NOW, ())).connection.feasibility
        == "COMFORTABLE"
    )
    blocked = assess(REQUEST, railway=client, bulletin=Bulletin(NOW, (CANCEL,)))
    assert blocked.connection.feasibility == "OPERATIONALLY_BLOCKED"
    stale = NOW + timedelta(minutes=16)
    request = replace(REQUEST, evaluated_at=stale)
    result = assess(request, railway=client, bulletin=Bulletin(NOW, (CANCEL,)))
    assert result.connection.feasibility == "VERIFICATION_REQUIRED"
    assert result.journey["onward"]["issue"] == "DISRUPTION_UNRESOLVED"
    assert sum("/00202/live" in path for path in rail.paths) == 2
    rail.runs = _updated(stale).runs
    fresh = assess(request, railway=client, bulletin=Bulletin(stale, ()))
    assert fresh.connection.feasibility == "COMFORTABLE"


def test_inline_cancellation_survives_missing_feed_and_applies_to_whole_run():
    memory = BlockHistory()
    rail = _Rail(0)
    rail.runs["00202"]["exceptions"] = [{"type": "CANCELLED"}]
    result = assess(REQUEST, railway=rail.client, blocks=memory)
    assert result.connection.feasibility == "OPERATIONALLY_BLOCKED"
    leg = rail.client.between("BBBB", "CCCC", DAY)[0]
    different_segment = Timing(replace(leg, destination_crs="DDDD"))
    assert memory.reconcile(different_segment, None, LATER).issue == "DISRUPTION_UNRESOLVED"
    assert BlockHistory().reconcile(different_segment, None, LATER).issue is None


def test_excluded_alternative_is_not_promoted_by_omission_alone():
    memory = BlockHistory()

    def search(feed, stamp):
        rail = _updated(stamp)
        rail.runs["00101"]["route"][-1]["actualArrival"] = (
            NOW + timedelta(hours=3, minutes=30)
        ).isoformat()
        result = assess(
            replace(REQUEST, evaluated_at=LATER),
            railway=rail.client,
            blocks=memory,
            bulletin=feed,
            execution=Execution(),
        )
        return result.recovery

    cancelled = Alert("00303", DAY - timedelta(days=1), "CANCELLED")
    first = search(Bulletin(NOW, (cancelled,)), NOW)
    assert [r["train"] for r in first.recommended] == ["00404"]
    second = search(Bulletin(LATER, ()), NOW)
    assert [r["train"] for r in second.recommended] == ["00404"]
    assert second.requires_verification[0]["issue"] == "DISRUPTION_UNRESOLVED"
    third = search(Bulletin(LATER, ()), LATER)
    assert [r["train"] for r in third.recommended] == ["00303", "00404"]
