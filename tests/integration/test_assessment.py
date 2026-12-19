"""Unified assessments using only local synthetic provider responses."""

import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from backend.adapters import check_assessment
from backend.adapters.historical_store import HistoricalStore
from backend.adapters.open_meteo import OpenMeteoClient
from backend.adapters.rail_client import RailClient
from backend.application.assessment import assess
from backend.application.simulation import SCENARIOS, scenario_request, synthetic_history
from backend.domain.assessment import AssessmentRequest
from backend.domain.historical import Schedule
from backend.domain.weather import IST, Coordinates

NOW = datetime(2026, 1, 10, 8, tzinfo=IST)
DAY = NOW.date()
REQUEST = AssessmentRequest(
    mode="live",
    incoming="00101",
    incoming_from="AAAA",
    incoming_date=date(2026, 1, 9),
    transfer="BBBB",
    onward="00202",
    onward_date=DAY,
    destination="CCCC",
    transfer_minutes=15,
    evaluated_at=NOW,
    coordinates=Coordinates(20, 80),
)
PLAN = Schedule("00101", "00202", "BBBB", "10:00", "11:35")


def _table(number, dep, arr, day=1):
    inbound = number == REQUEST.incoming
    return {
        "train": {"number": number},
        "from": {"code": "AAAA" if inbound else "BBBB", "departure": dep, "day": day},
        "to": {"code": "BBBB" if inbound else "CCCC", "arrival": arr, "day": day + int(inbound)},
    }


def _run(table, delay=0):
    a, b = table["from"], table["to"]
    number = table["train"]["number"]
    boarding = REQUEST.incoming_date if number == REQUEST.incoming else DAY
    origin = boarding - timedelta(days=a["day"] - 1)
    rows = []
    for i, (row, event) in enumerate(((a, "Departure"), (b, "Arrival"))):
        stamp = datetime.fromisoformat(
            f"{origin + timedelta(days=row['day'] - 1)}T{row[event.lower()]}+05:30"
        )
        actual = stamp + timedelta(minutes=delay if stamp > NOW else 0)
        rows.append(
            {
                "stationCode": row["code"],
                "isHalt": True,
                "sequence": i + 1,
                "scheduled" + event: stamp.isoformat(),
                "actual" + event: actual.isoformat(),
                "status": "upcoming" if actual > NOW else "departed",
                "provenance": "predicted" if actual > NOW else "confirmed",
            }
        )
    return {
        "trainNumber": number,
        "startDate": origin.isoformat(),
        "isLive": True,
        "status": "running",
        "lastUpdatedAt": NOW.isoformat(),
        "exceptions": [],
        "route": rows,
        "delay": 5000,
    }


class _Rail:
    def __init__(self, delay=90):
        self.incoming = [_table("00101", "21:00", "10:00", 2)]
        self.onward = [
            _table("00202", "11:35", "13:25"),
            _table("00303", "12:30", "14:00", 2),
            _table("00404", "13:00", "14:30"),
        ]
        self.runs = {
            r["train"]["number"]: _run(r, delay if r in self.incoming else 0)
            for r in self.incoming + self.onward
        }
        self.bulletin = {"trains": [], "summary": {"updatedAt": NOW.isoformat(), "total": 0}}
        self.paths = []
        self.quota = "42"
        self.client = RailClient("fake_only", request=self.request, budget=50, clock=lambda: 0)

    def request(self, path, key):
        self.paths.append(path)
        url = urlsplit(path)
        query = parse_qs(url.query)
        if url.path == "/v1/trains/exceptions":
            data = self.bulletin
        elif url.path.endswith("/live"):
            number = url.path.split("/")[3]
            data = self.runs[number]
        elif url.path == "/v1/trains/between/AAAA/BBBB":
            assert query["date"] == ["2026-01-09"]
            data = {"trains": self.incoming}
        else:
            assert url.path == "/v1/trains/between/BBBB/CCCC"
            data = {"trains": self.onward if query["date"] == [DAY.isoformat()] else []}
        if isinstance(data, Exception):
            raise data
        return 200, json.dumps({"success": True, "data": data}).encode(), self.quota


def test_network_boundaries_reuse_budget_and_strict_serialization():
    fake = _Rail()
    result = assess(REQUEST, railway=fake.client)
    doc = result.to_dict()
    assert doc["provider_usage"]["railway_attempts"] == 8
    assert doc["provider_usage"]["railway_remaining"] == 42
    assert len(fake.paths) == len(set(fake.paths)) == 8
    assert sum("exceptions?" in p for p in fake.paths) == 1
    assert any("/00101/live?" in p and "date=2026-01-08" in p for p in fake.paths)
    assert any("/00303/live?" in p and "date=2026-01-09" in p for p in fake.paths)
    assert any("BBBB/CCCC?date=2026-01-11" in p for p in fake.paths)
    incoming = doc["journey"]["incoming"]
    assert incoming["origin_date"] == "2026-01-08" and incoming["boarding_date"] == "2026-01-09"
    assert incoming["arrival_source"] == "predicted" and incoming["departure_source"] == "confirmed"
    assert doc["connection"]["remaining_margin_minutes"] == -10
    assert doc["connection"]["ready_at"] == "2026-01-10T11:45:00+05:30"
    assert [x["train"] for x in doc["recovery"]["recommended"]] == ["00303", "00404"]
    assert doc["recovery"]["recommended"][0]["additional_destination_minutes"] == 35
    serialized = json.dumps(doc, allow_nan=False)
    assert "fake_only" not in serialized and "actualArrival" not in serialized
    # Cache hits remain available even when no new request is permitted.
    cached = assess(replace(REQUEST, budget=0), railway=fake.client)
    assert cached.provider_usage["railway_attempts"] == 0 and cached.connection == result.connection
    assert cached.recovery == result.recovery
    with pytest.raises(ValueError):
        replace(result, weather={"bad": float("inf")}).to_dict()
    with pytest.raises(ValueError):
        replace(result, data_quality={"bad": float("nan")}).to_dict()


def test_failed_attempts_consume_budget_and_scope_is_restored():
    fake = _Rail()
    fake.runs["00101"] = TimeoutError("private")
    result = assess(replace(REQUEST, budget=4), railway=fake.client)
    assert len(fake.paths) == 4 and result.provider_usage["railway_exhausted"]
    assert result.connection.timing_basis == "schedule_only"
    assert result.connection.feasibility == "VERIFICATION_REQUIRED"
    assert not result.recovery.recommended and result.recovery.requires_verification
    assert "private" not in json.dumps(result.to_dict())
    fake.runs["00101"] = _run(fake.incoming[0], 0)
    next_result = assess(REQUEST, railway=fake.client)
    assert next_result.provider_usage["railway_attempts"] == 2
    assert next_result.connection.feasibility == "COMFORTABLE"


def test_provider_quota_zero_stops_all_further_attempts():
    fake = _Rail()
    fake.quota = "0"
    result = assess(REQUEST, railway=fake.client)
    assert len(fake.paths) == 1 and result.provider_usage["railway_remaining"] == 0
    assert result.connection.feasibility == "INSUFFICIENT_DATA"
    assert not result.recovery.recommended


def test_explicit_origin_and_ambiguous_timetable_do_not_guess():
    fake = _Rail()
    result = assess(
        replace(REQUEST, incoming_origin_date=REQUEST.incoming_date), railway=fake.client
    )
    assert result.connection.reasons == ("INCOMING_RUN_UNRESOLVED",)
    assert len(fake.paths) == 2
    fake = _Rail()
    fake.onward.append(fake.onward[0])
    assert assess(REQUEST, railway=fake.client).connection.reasons == ("ONWARD_RUN_UNRESOLVED",)
    fake = _Rail()
    fake.onward[0]["from"]["departure"] = "09:00"
    assert assess(REQUEST, railway=fake.client).connection.reasons == (
        "INVALID_CONNECTION_CHRONOLOGY",
    )


def test_run_mismatch_stale_and_ambiguous_route_safely_degrade():
    for failure in ("run", "stale", "duplicate", "reversed", "sequence", "exception", "unverified"):
        fake = _Rail()
        data = fake.runs["00101"]
        if failure == "run":
            data["startDate"] = "2026-01-09"
        elif failure == "stale":
            data["lastUpdatedAt"] = (NOW - timedelta(minutes=16)).isoformat()
        elif failure == "duplicate":
            data["route"].append(data["route"][-1])
        elif failure == "reversed":
            data["route"].reverse()
        elif failure == "sequence":
            data["route"][0]["sequence"] = True
        elif failure == "exception":
            data["exceptions"] = [{"type": "DIVERTED"}]
        else:
            data["route"][1]["provenance"] = "unknown"
        result = assess(REQUEST, railway=fake.client)
        assert result.connection.feasibility == "VERIFICATION_REQUIRED", failure
        assert result.journey["incoming"]["arrival_source"] == "scheduled"
        assert not result.recovery.recommended


def test_confirmed_departure_vetoes_conflicting_prediction_and_prevents_recommendation():
    fake = _Rail(0)
    for number in ("00202", "00303"):
        rows = fake.runs[number]["route"]
        rows.insert(
            0,
            rows[0]
            | {
                "provenance": "confirmed",
                "status": "departed",
                "actualDeparture": (NOW - timedelta(minutes=1)).isoformat(),
            },
        )
    result = assess(REQUEST, railway=fake.client)
    assert result.connection.feasibility == "OPERATIONALLY_BLOCKED"
    assert "ONWARD_DEPARTED" in result.connection.reasons
    assert result.connection.departure_estimated_at < NOW
    assert any(
        r["reason"] == "DEPARTED" and r["train"] == "00303" for r in result.recovery.excluded
    )
    assert [r["train"] for r in result.recovery.recommended] == ["00404"]


def test_alerts_apply_to_exact_run_and_are_shared_even_with_multiple_candidates():
    fake = _Rail(0)
    fake.bulletin["trains"] = [
        {"trainNumber": "00101", "startDate": "2026-01-09", "primaryType": "CANCELLED"},
        {"trainNumber": "00202", "startDate": "2026-01-10", "primaryType": "PARTIALLY_CANCELLED"},
        {"trainNumber": "00303", "startDate": "2026-01-09", "primaryType": "DIVERTED"},
        {"trainNumber": "00404", "startDate": "2026-01-10", "primaryType": "CANCELLED"},
    ]
    fake.bulletin["summary"]["total"] = 4
    result = assess(REQUEST, railway=fake.client)
    assert result.disruptions["incoming"].action == "no_matching_alert"
    assert result.disruptions["onward"].action == "verify_segment"
    assert not result.recovery.recommended
    assert result.recovery.requires_verification[0]["train"] == "00303"
    assert any(r["reason"] == "CANCELLED" for r in result.recovery.excluded)
    assert not any("/00303/live" in p or "/00404/live" in p for p in fake.paths)


def test_missing_stale_and_incomplete_bulletins_never_clear_alternatives():
    for issue in ("outage", "stale", "partial"):
        fake = _Rail()
        if issue == "outage":
            fake.bulletin = TimeoutError("private")
        elif issue == "stale":
            fake.bulletin["summary"]["updatedAt"] = (NOW - timedelta(minutes=20)).isoformat()
        else:
            fake.bulletin["summary"]["total"] = 1
        result = assess(REQUEST, railway=fake.client)
        assert result.disruptions["onward"].action == "unknown"
        assert not result.recovery.recommended and result.recovery.requires_verification
        assert sum("exceptions?" in p for p in fake.paths) == 1
        assert "private" not in json.dumps(result.to_dict())


def test_weather_at_adjusted_arrival_and_independent_history_failure(tmp_path):
    weather_data = {
        "timezone": "Asia/Kolkata",
        "latitude": 20.1,
        "longitude": 80.1,
        "hourly": {
            "time": ["2026-01-10T10:00", "2026-01-10T11:00"],
            "visibility": [10000, 0],
            "weather_code": [0, 48],
        },
    }
    client = OpenMeteoClient(
        request=Mock(return_value=(200, json.dumps(weather_data).encode())), now=lambda: NOW
    )
    result = assess(
        REQUEST,
        railway=_Rail().client,
        weather=client,
        history=HistoricalStore(tmp_path / "missing.json"),
    )
    assert (
        result.weather["visibility_metres"] == 0
        and result.weather["fog_indication"] == "DEPOSITING_RIME_FOG"
    )
    assert result.weather["forecast_time"] == "2026-01-10T11:00:00+05:30"
    assert result.weather["requested_coordinates"] != result.weather["grid_coordinates"]
    assert not result.historical["available"]
    assert result.connection.remaining_margin_minutes == -10
    no_location = assess(replace(REQUEST, coordinates=None), railway=_Rail().client, weather=client)
    assert no_location.weather["reason"] == "NO_COORDINATES" and client.calls == 1


def test_historical_cutoff_exact_schedule_and_transfer_recomputation():
    evidence = synthetic_history(PLAN)
    history = Mock()
    history.load.return_value = evidence, evidence.as_of
    weather = OpenMeteoClient(request=Mock(side_effect=TimeoutError("private")))
    result = assess(
        replace(REQUEST, transfer_minutes=20),
        railway=_Rail().client,
        history=history,
        weather=weather,
    )
    history.load.assert_called_once_with(PLAN)
    assert result.connection.remaining_margin_minutes == -15
    assert not result.weather["available"] and result.historical["available"]
    stats = result.historical["incoming"]["all"]
    assert stats["threshold_minutes"] == 75 and stats["exceedances"] == 1
    assert result.historical["paired"]["margins_minutes"] == [80, 95, -25]
    assert result.historical["paired"]["coverage"]["band"] == "LIMITED"
    for bad in (
        replace(PLAN, onward="999"),
        replace(PLAN, station="ABC"),
        replace(PLAN, arrival="10:01"),
        replace(PLAN, day_offset=1),
    ):
        history.load.return_value = synthetic_history(bad), evidence.as_of
        assert (
            assess(REQUEST, railway=_Rail().client, history=history).historical["reason"]
            == "SCHEDULE_MISMATCH"
        )
    history.load.return_value = evidence, NOW + timedelta(seconds=1)
    assert (
        assess(REQUEST, railway=_Rail().client, history=history).historical["reason"]
        == "HISTORY_CUTOFF"
    )


def test_simulation_isolation_and_scenario_behaviour(monkeypatch):
    forbidden = Mock(side_effect=AssertionError("Unexpected external access"))
    monkeypatch.setattr("http.client.HTTPSConnection", forbidden)
    results = {}
    for name in SCENARIOS:
        result = assess(
            scenario_request(name), railway=forbidden, weather=forbidden, history=forbidden
        )
        assert result.provider_usage["railway_attempts"] == 0 and result.mode == "simulation"
        assert "Open-Meteo" not in json.dumps(result.to_dict(), allow_nan=False)
        assert result.to_dict() == assess(scenario_request(name)).to_dict()
        results[name] = result
    assert not forbidden.mock_calls
    assert results["comfortable"].connection == results["severe-fog"].connection
    assert results["severe-fog"].weather["simulated"]
    assert results["delayed-onward"].connection.remaining_margin_minutes == 20
    assert results["stale-live"].connection.timing_basis == "schedule_only"
    assert results["cancelled-incoming"].recovery.status == "REPLAN_FROM_ORIGIN"
    assert results["cancelled-onward"].recovery.recommended
    assert results["partial-cancellation"].connection.feasibility == "VERIFICATION_REQUIRED"
    assert not results["history-unavailable"].historical["available"]
    assert not results["weather-unavailable"].weather["available"]
    assert results["overnight-recovery"].recovery.recommended[0]["boarding_date"] == date(
        2026, 1, 11
    )
    assert results["no-alternatives"].recovery.status == "NO_ELIGIBLE_ALTERNATIVES"
    assert results["winter-disruption"].weather["visibility_category"] == "EXTREMELY_LOW"
    assert results["winter-disruption"].recovery.requires_verification[0]["train"] == "00303"


def test_cli_requires_explicit_activation_and_simulates_without_key(monkeypatch, capsys):
    forbidden = Mock(side_effect=AssertionError("Unexpected live activation"))
    monkeypatch.setattr(check_assessment, "RailClient", forbidden)
    monkeypatch.setattr(check_assessment, "OpenMeteoClient", forbidden)
    monkeypatch.setattr(check_assessment.getpass, "getpass", forbidden)
    monkeypatch.setattr("sys.argv", ["check_assessment"])
    with pytest.raises(SystemExit):
        check_assessment.main()
    monkeypatch.setattr("sys.argv", ["check_assessment", "--simulate", "missed-connection"])
    check_assessment.main()
    doc = json.loads(capsys.readouterr().out)
    assert doc["connection"]["feasibility"] == "PROJECTED_INFEASIBLE"
    assert doc["recovery"]["recommended"][0]["train"] == "00303"
    assert not forbidden.mock_calls


def test_verified_stop_evidence_and_fresh_inline_cancellation_take_precedence():
    from backend.domain.disruptions import Alert, Bulletin

    fake = _Rail(0)
    fake.runs["00202"]["route"].insert(1, {"stationCode": "MID", "sequence": 2})
    fake.runs["00202"]["route"][-1]["sequence"] = 3
    bulletin = Bulletin(
        NOW,
        (
            Alert("00202", DAY, "PARTIAL_DESTINATION", boundary="MID"),
            Alert("00303", DAY - timedelta(days=1), "DIVERTED", skipped=("CCCC",)),
        ),
    )
    result = assess(REQUEST, railway=fake.client, bulletin=bulletin)
    assert result.disruptions["onward"].action == "segment_blocked"
    assert result.connection.feasibility == "OPERATIONALLY_BLOCKED"
    assert [r["train"] for r in result.recovery.recommended] == ["00404"]
    assert not any("exceptions?" in path for path in fake.paths)
    fake = _Rail(0)
    fake.runs["00101"]["exceptions"] = [{"type": "CANCELLED"}]
    result = assess(REQUEST, railway=fake.client)
    assert result.recovery.status == "REPLAN_FROM_ORIGIN"
    assert not result.recovery.recommended and not result.recovery.requires_verification


def test_relevant_station_event_survives_missing_other_endpoint():
    fake = _Rail()
    fake.runs["00202"] = _run(fake.onward[0], 30)
    del fake.runs["00202"]["route"][1]["actualArrival"]
    del fake.runs["00101"]["route"][0]["actualDeparture"]
    result = assess(REQUEST, railway=fake.client)
    assert result.connection.remaining_margin_minutes == 20
    assert result.connection.feasibility == "WATCH"
    assert result.journey["incoming"]["arrival_source"] == "predicted"
    assert result.journey["onward"]["arrival_source"] == "scheduled"
    fake = _Rail()
    fake.runs["00202"]["route"][0].update(
        status="departed", provenance="reported", actualDeparture=NOW.isoformat()
    )
    fake.runs["00202"]["route"][1]["actualArrival"] = "invalid"
    result = assess(REQUEST, railway=fake.client)
    assert result.connection.feasibility == "OPERATIONALLY_BLOCKED"
    assert "ONWARD_DEPARTED" in result.connection.reasons


def test_confirmed_arrival_and_transfer_readiness_use_current_instant():
    fake = _Rail(0)
    now = NOW + timedelta(hours=3, minutes=20)
    for run in fake.runs.values():
        run["lastUpdatedAt"] = now.isoformat()
    fake.bulletin["summary"]["updatedAt"] = now.isoformat()
    fake.runs["00101"]["route"][1].update(
        status="arrived", provenance="reported", actualArrival=now.isoformat()
    )
    result = assess(replace(REQUEST, evaluated_at=now), railway=fake.client)
    assert result.connection.feasibility == "ZERO_MARGIN"
    assert result.journey["incoming"]["arrival_source"] == "confirmed"
    assert all(r["departure_estimated_at"] > now for r in result.recovery.recommended)


def test_many_direct_trains_do_not_trigger_unbounded_live_requests():
    fake = _Rail()
    for index in range(10):
        row = _table(str(800 + index), "13:15", f"15:{index:02d}")
        fake.onward.append(row)
        fake.runs[str(800 + index)] = _run(row)
    result = assess(REQUEST, railway=fake.client)
    assert len(fake.paths) == 8
    assert len(result.recovery.recommended) == 2
    assert len(result.recovery.requires_verification) == 3
    assert all(
        row["departure_source"] == "scheduled" for row in result.recovery.requires_verification
    )
    assert result.provider_usage["railway_exhausted"]
    assert result.provider_usage["weather_attempts"] == 0


def test_timetable_order_and_reported_skips_are_checked_before_recommendation():
    fake = _Rail()
    fake.incoming[0]["from"]["sequence"] = 8
    fake.incoming[0]["to"]["sequence"] = 7
    assert assess(REQUEST, railway=fake.client).connection.feasibility == "INSUFFICIENT_DATA"
    fake = _Rail()
    fake.runs["00303"]["route"][1].update(status="skipped", provenance="reported")
    fake.runs["00404"]["route"][1].update(status="skipped", provenance="predicted")
    result = assess(REQUEST, railway=fake.client)
    assert not result.recovery.recommended
    assert any(
        r["reason"] == "SEGMENT_BLOCKED" and r["train"] == "00303" for r in result.recovery.excluded
    )
    assert [r["train"] for r in result.recovery.requires_verification] == ["00404"]
