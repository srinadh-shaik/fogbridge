"""Synthetic transfer histories with independent run and scheduled station dates."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from backend.domain.historical import (
    IST,
    Evidence,
    Schedule,
    StopEvent,
    coverage,
    delay_summary,
    quantile,
    select_sample,
)

PLAN = Schedule("00111", "00222", "AAA", "09:00", "10:00")
BASE = datetime(2025, 1, 4, 9, tzinfo=IST)
CUTOFF = BASE + timedelta(days=60)


def _event(delay=0, day=0, *, onward=False, status="completed", seq=2):
    scheduled = BASE + timedelta(days=day, hours=int(onward))
    start = scheduled.date() - timedelta(days=0 if onward else 1)
    return StopEvent(
        PLAN.onward if onward else PLAN.incoming,
        PLAN.station,
        start,
        seq,
        status,
        scheduled,
        scheduled + timedelta(minutes=delay),
        delay,
    )


def _history(arrivals, departures=(), *, schedule=PLAN, cutoff=CUTOFF):
    return Evidence(
        schedule,
        cutoff,
        select_sample(arrivals, schedule, cutoff, incoming=True),
        select_sample(departures, schedule, cutoff, incoming=False),
    )


def test_no_history_has_no_rates():
    result = _history([]).report(15)
    assert not result["available"] and not result["paired"]["available"]
    assert result["paired"]["infeasibility_frequency"] is None
    for group in result["incoming"].values():
        assert group["count"] == 0 and group["coverage"]["band"] == "UNAVAILABLE"
        assert all(
            group[k] is None
            for k in (
                "mean",
                "median",
                "p95",
                "population_stddev",
                "maximum",
                "minimum",
                "exceedance_frequency",
            )
        )


def test_single_observation():
    result = delay_summary([_event(-9)], -9)
    assert result["minimum"] == result["p50"] == result["p95"] == result["maximum"] == -9
    assert result["early"] == result["equal_threshold"] == 1
    assert result["population_stddev"] == result["exceedance_frequency"] == 0
    assert result["earliest_run"] == result["latest_run"] == "2025-01-03"
    assert result["coverage"]["first_date"] == "2025-01-04"


def test_interpolation_population_stddev_and_thresholds():
    events = [_event(delay, index) for index, delay in enumerate([20, -10, 0, 10])]
    stats = delay_summary(events, 10)
    assert stats["median"] == stats["p50"] == stats["mean"] == 5
    assert stats["p75"] == 12.5
    assert stats["p90"] == pytest.approx(17)
    assert stats["p95"] == pytest.approx(18.5)
    assert stats["population_stddev"] == pytest.approx(125**0.5)
    assert (stats["early"], stats["on_time"], stats["delayed"]) == (1, 1, 2)
    assert stats["exceedances"] == stats["equal_threshold"] == 1
    assert stats["exceedance_frequency"] == 0.25
    assert delay_summary(events, -5)["exceedance_frequency"] == 0.75
    assert quantile([0, 10], 1) == 10
    with pytest.raises(ValueError):
        quantile([1], 1.2)


def test_extreme_delay_retained_and_status_subgroups_explicit():
    events = [_event(3000, status="diverted"), _event(15, 1), _event(12, 2, status="unknown")]
    result = _history(events).report(15)
    assert result["status_counts"] == {"diverted": 1, "completed": 1, "unknown": 1}
    groups = result["incoming"]
    assert groups["all"]["count"] == 3 and groups["all"]["maximum"] == 3000
    assert groups["completed"]["mean"] == 15
    assert groups["exceptional"]["mean"] == 3000


def test_deduplication_and_conflicting_stop_quarantine_are_order_independent():
    a = _event(10)
    b = _event(11)
    assert _history([a, a]).incoming.counts == {
        "accepted": 1,
        "rows": 2,
        "rejected": 1,
        "reasons": {"duplicate": 1},
    }
    for events in ([a, a, b], [b, a, a]):
        result = _history(events, [_event(onward=True)])
        assert result.incoming.rejected == {"conflicting_stop": 3}
        assert not result.gaps()


def test_repeated_station_clock_filter_and_ambiguity():
    later = replace(
        _event(seq=3), scheduled_at=BASE + timedelta(hours=2), observed_at=BASE + timedelta(hours=2)
    )
    result = _history([_event(), later], [_event(onward=True)])
    assert result.incoming.rejected == {"other_schedule": 1}
    assert result.gaps() == [(BASE.date(), 60)]
    collision = _history([_event(), _event(seq=3)], [_event(onward=True)])
    assert collision.incoming.rejected == {"ambiguous_service_date": 2}
    assert not collision.gaps()


def test_wrong_station_service_and_clock_cannot_pair():
    departure = _event(onward=True)
    result = _history(
        [_event()],
        [
            replace(departure, station="ZZZ"),
            replace(departure, train="222"),
            replace(departure, scheduled_at=BASE),
        ],
    )
    assert result.onward.rejected == {"wrong_service": 2, "other_schedule": 1}
    assert not result.gaps()


def test_unmatched_dates_do_not_distort_rates():
    # Both services start on Jan 4, but the arrival at the transfer station is Jan 5.
    result = _history([_event(day=1)], [_event(onward=True)]).report(15)["paired"]
    assert result["count"] == 0 and result["infeasibility_frequency"] is None
    assert result["unmatched_arrivals"] == result["unmatched_departures"] == 1


def test_origin_dates_can_differ_and_zero_is_critical():
    arrivals = [_event(delay, day) for day, delay in enumerate([30, 45, 60, 90])]
    departures = [_event(day=day, onward=True) for day in range(3)]
    history = _history(arrivals, departures)
    result = history.report(15)
    assert result["scheduled_margin_minutes"] == 45
    paired = result["paired"]
    assert paired["margins_minutes"] == [15, 0, -15]
    assert paired["negative"] == paired["positive"] == paired["zero"] == 1
    assert paired["median"] == paired["mean"] == 0
    assert paired["minimum"] == -15 and paired["maximum"] == 15
    assert paired["infeasibility_frequency"] == 2 / 3
    assert paired["unmatched_arrivals"] == 1
    assert history.report(0)["paired"]["margins_minutes"] == [30, 15, 0]
    assert history.report(30)["incoming"]["all"]["threshold_minutes"] == 30
    assert history.report(30, 90)["incoming"]["all"]["exceedances"] == 0


def test_overnight_offset_uses_next_scheduled_day_even_when_actual_arrival_crosses_midnight():
    plan = replace(PLAN, arrival="23:50", departure="00:35", day_offset=1)
    arrival = BASE.replace(hour=23, minute=50)
    departure = arrival + timedelta(minutes=45)
    a = replace(_event(20), scheduled_at=arrival, observed_at=arrival + timedelta(minutes=20))
    d = replace(_event(onward=True, day=1), scheduled_at=departure, observed_at=departure)
    other = replace(
        d,
        scheduled_at=departure + timedelta(days=1),
        observed_at=departure + timedelta(days=1),
        start_date=departure.date() + timedelta(days=1),
    )
    history = _history([a], [other, d], schedule=plan)
    assert plan.scheduled_gap == 45
    assert history.report(15)["paired"]["margins_minutes"] == [10]
    assert not _history([a], [other], schedule=plan).gaps()
    with pytest.raises(ValueError):
        replace(plan, day_offset=0)


def test_cutoff_applies_to_actual_and_scheduled_instants_in_both_directions():
    cutoff = (BASE + timedelta(hours=1)).astimezone(UTC)
    delayed = _event(61)
    early = _event(-1440, day=1)
    history = _history([delayed, early], [_event(1, onward=True)], cutoff=cutoff)
    assert history.incoming.rejected == {"after_cutoff": 2}
    assert history.onward.rejected == {"after_cutoff": 1}
    exact = _history([_event(60)], [_event(onward=True)], cutoff=cutoff)
    assert exact.gaps() == [(BASE.date(), 0)]
    with pytest.raises(ValueError):
        replace(exact, as_of=BASE)
    with pytest.raises(ValueError):
        _history([], cutoff=BASE.replace(tzinfo=None))


def test_seven_saturdays_are_limited_evidence():
    history = _history(
        [_event(day=i * 7) for i in range(7)], [_event(day=i * 7, onward=True) for i in range(7)]
    )
    paired = history.report(15)["paired"]
    assert paired["count"] == paired["positive"] == 7
    assert paired["coverage"]["weekdays"] == ["Saturday"]
    assert paired["coverage"]["band"] == "LIMITED"
    assert paired["coverage"]["warnings"] and paired["infeasibility_frequency"] == 0


@pytest.mark.parametrize(
    ("n", "band"),
    [(1, "LIMITED"), (9, "LIMITED"), (10, "MODERATE"), (29, "MODERATE"), (30, "LARGER_SAMPLE")],
)
def test_bands(n, band):
    assert coverage([BASE.date() + timedelta(days=i) for i in range(n)])["band"] == band


@pytest.mark.parametrize("bad", [True, -1, 0.5])
def test_invalid_transfer(bad):
    with pytest.raises(ValueError):
        _history([]).report(bad)


@pytest.mark.parametrize("bad", [True, float("inf"), float("nan")])
def test_invalid_threshold(bad):
    with pytest.raises(ValueError):
        _history([]).report(15, bad)
