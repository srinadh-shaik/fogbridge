"""Offline reservation, cooldown and transport accounting checks."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import pytest

from backend.adapters.execution import Execution, Operation, Outcome
from backend.adapters.quota import LocalQuota, QuotaDenied
from backend.adapters.rail_client import RailClient, RailError

from .test_rail_client import DAY, LIVE, _ok


def test_atomic_reservations_and_idempotent_settlement():
    quota = LocalQuota(3)
    barrier = Barrier(12)

    def reserve(_):
        barrier.wait(timeout=5)
        try:
            return quota.reserve(timeout=1)
        except QuotaDenied as exc:
            assert exc.cause == Outcome.SHARED_EXHAUSTED
            return None

    with ThreadPoolExecutor(max_workers=12) as pool:
        holds = [hold for hold in pool.map(reserve, range(12)) if hold]
    assert len(holds) == 3
    for hold in holds:
        hold.finalize(attempted=True, remaining=None, limited=False)
        hold.finalize(attempted=False, remaining=None, limited=False)
    with pytest.raises(QuotaDenied) as denied:
        quota.reserve(timeout=1)
    assert denied.value.cause == Outcome.SHARED_EXHAUSTED


def test_older_observations_cannot_restore_allowance_or_ignore_inflight_attempts():
    quota = LocalQuota(100)
    older, newer = [quota.reserve(timeout=1) for _ in range(2)]
    newer.finalize(attempted=True, remaining=1, limited=False)
    with pytest.raises(QuotaDenied) as pending:
        quota.reserve(timeout=1)
    assert pending.value.cause == Outcome.SHARED_EXHAUSTED
    older.finalize(attempted=True, remaining=99, limited=False)
    with pytest.raises(QuotaDenied) as settled:
        quota.reserve(timeout=1)
    assert settled.value.cause == Outcome.SHARED_EXHAUSTED


@pytest.mark.parametrize("header", [None, "", " ", "-2", "1.2", "0, 100", "9" * 11, True])
def test_missing_or_malformed_monthly_header_cannot_erase_known_bound(header):
    quota = LocalQuota(50)
    request = Mock(side_effect=[(200, _ok(LIVE)[1], "1"), (503, b"", header)])
    client = RailClient("mock", request=request)
    client.live("00123", DAY, execution=Execution(quota=quota))
    with pytest.raises(RailError) as failed:
        client.live("2", execution=Execution(quota=quota))
    assert failed.value.attempted and failed.value.cause == Outcome.UNAVAILABLE
    assert client.remaining == 1
    another = RailClient("mock", request=request)
    with pytest.raises(RailError) as denied:
        another.live("3", execution=Execution(quota=quota))
    assert denied.value.cause == Outcome.SHARED_EXHAUSTED and not denied.value.attempted
    assert request.call_count == 2


def test_hold_released_after_deadline_between_authorization_and_attempt():
    clock = [0]
    quota = LocalQuota(1)
    coordinator = Mock()

    def authorize(*, timeout):
        assert timeout == 1
        clock[0] = 1
        return quota.reserve(timeout=timeout)

    coordinator.reserve.side_effect = authorize
    client = RailClient("mock", request=Mock(return_value=_ok(LIVE)))
    execution = Execution(clock=lambda: clock[0], seconds=5, quota=coordinator)
    with pytest.raises(RailError) as caught:
        client.live("00123", execution=execution)
    assert caught.value.cause == Outcome.DEADLINE
    assert execution.railway_attempts == client.calls == 0
    assert execution.operations == [Operation("tracking", Outcome.DEADLINE)]
    assert client.live("00123", execution=Execution(quota=quota)) == LIVE
    assert client.calls == 1


def test_failure_charged_and_cache_hit_needs_no_reservation():
    quota = LocalQuota(2)
    transport = Mock(side_effect=[TimeoutError("private"), _ok(LIVE)])
    client = RailClient("mock", request=transport)
    first = Execution(budget=1, quota=quota)
    with pytest.raises(RailError) as failed:
        client.live("00123", execution=first)
    assert failed.value.cause == Outcome.TRANSPORT and failed.value.attempted
    with pytest.raises(RailError) as denied:
        client.live("00123", execution=first)
    assert denied.value.cause == Outcome.BUDGET and not denied.value.attempted
    assert client.live("00123", execution=Execution(quota=quota)) == LIVE
    cached = Execution(budget=0, quota=quota)
    assert client.live("00123", execution=cached) == LIVE
    assert cached.operations == [Operation("tracking", Outcome.CACHE_HIT)]
    assert cached.railway_attempts == 0
    with pytest.raises(RailError) as shared:
        client.live("2", execution=Execution(quota=quota))
    assert shared.value.cause == Outcome.SHARED_EXHAUSTED and not shared.value.attempted
    assert transport.call_count == 2


def test_429_cooldown_begins_at_response_shared_across_clients():
    ticks = [0]
    quota = LocalQuota(2, clock=lambda: ticks[0])

    def limited(*args):
        ticks[0] = 4
        return 429, b"private", None

    first = Execution(quota=quota)
    with pytest.raises(RailError):
        RailClient("mock", request=limited).live("00123", execution=first)
    assert first.operations == [Operation("tracking", Outcome.RATE_LIMITED, True)]
    ticks[0] = 63
    second = Execution(quota=quota)
    other = RailClient("mock", request=Mock(return_value=_ok(LIVE)))
    with pytest.raises(RailError):
        other.live("00123", execution=second)
    assert second.operations == [Operation("tracking", Outcome.RATE_LIMITED)]
    ticks[0] = 64
    assert other.live("00123", execution=second) == LIVE
    assert other.calls == 1
    with pytest.raises(QuotaDenied):
        quota.reserve(timeout=1)


@pytest.mark.parametrize("invalid", [None, False, object(), OSError("private")])
def test_missing_authorization_fails_closed(invalid):
    quota = Mock()
    quota.reserve.side_effect = [invalid]
    client = RailClient("mock", request=Mock(return_value=_ok(LIVE)))
    request = Execution(quota=quota)
    with pytest.raises(RailError) as caught:
        client.live("00123", execution=request)
    assert caught.value.cause == Outcome.COORDINATOR_UNAVAILABLE
    assert "private" not in str(caught.value)
    assert request.railway_attempts == client.calls == 0


def test_uncertain_finalization_keeps_evidence_and_fences_new_attempts():
    quota = Mock()
    hold = quota.reserve.return_value
    hold.finalize.side_effect = OSError("private")
    client = RailClient("mock", request=Mock(return_value=_ok(LIVE)))
    execution = Execution(quota=quota)
    assert client.live("00123", execution=execution) == LIVE
    hold.finalize.assert_called_once_with(attempted=True, remaining=48, limited=False)
    assert client.live("00123", execution=execution) == LIVE
    with pytest.raises(RailError) as exc:
        client.live("00202", execution=Execution(quota=quota))
    assert exc.value.cause == Outcome.COORDINATOR_UNAVAILABLE
    assert execution.railway_attempts == client.calls == 1
    assert Operation("quota", Outcome.COORDINATOR_UNAVAILABLE) in execution.operations


def test_reported_zero_survives_late_higher_observation_and_elapsed_time():
    ticks = [0]
    quota = LocalQuota(100, clock=lambda: ticks[0])
    older, newer = [quota.reserve(timeout=1) for _ in range(2)]
    newer.finalize(attempted=True, remaining=0, limited=False)
    older.finalize(attempted=True, remaining=20, limited=False)
    ticks[0] += 60 * 60 * 24 * 40
    with pytest.raises(QuotaDenied) as denied:
        quota.reserve(timeout=1)
    assert denied.value.cause == Outcome.MONTHLY
