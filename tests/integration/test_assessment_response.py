"""Contract checks for passenger results using in-memory scenarios and fake rail transport."""

import json
import re
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from backend.adapters.api_errors import ApiError
from backend.adapters.assessment_request import parse_assessment_request
from backend.adapters.assessment_response import assessment_response
from backend.adapters.open_meteo import OpenMeteoClient
from backend.application.assessment import assess
from backend.application.simulation import SCENARIOS, scenario_request, synthetic_history
from backend.domain.historical import Sample

from .test_assessment import NOW, PLAN, REQUEST, _Rail, _run, _table


def _simulation(name, request_id="req_example"):
    body = json.dumps({"mode": "simulation", "scenario": name})
    return assessment_response(assess(parse_assessment_request(body)), request_id)


def _examples():
    contract = (Path(__file__).resolve().parents[2] / "docs/api-contract.md").read_text()
    examples = contract.split("## Complete assessment examples")[1].split("## Errors")[0]
    return [json.loads(body) for body in re.findall(r"```json\n(.*?)\n```", examples, re.S)]


def _compare(actual, expected):
    # Wording is illustrative. Require all fields, array ordering and evidence values.
    if isinstance(expected, dict):
        assert actual.keys() == expected.keys()
        for key, value in expected.items():
            if key in ("advisory", "explanation"):
                assert isinstance(actual[key], str) and actual[key].strip()
            else:
                _compare(actual[key], value)
    elif isinstance(expected, list):
        assert isinstance(actual, list)
        for item, example in zip(actual, expected, strict=True):
            _compare(item, example)
    else:
        assert actual == expected
        if isinstance(expected, bool):
            assert actual is expected


def test_complete_simulation_examples_from_merged_contract():
    examples = [example for example in _examples() if example["mode"] == "simulation"]
    assert len(examples) == 5
    for example in examples:
        _compare(_simulation(example["scenario"], example["request_id"]), example)


@pytest.mark.parametrize("name", SCENARIOS)
def test_all_scenarios_are_deterministic_strict_json_without_live_dependencies(name, monkeypatch):
    forbidden = Mock(side_effect=AssertionError("Unexpected provider access"))
    for target in (
        "http.client.HTTPSConnection",
        "backend.adapters.rail_client.RailClient.__init__",
        "backend.adapters.open_meteo.OpenMeteoClient.__init__",
        "backend.adapters.historical_store.HistoricalStore.load",
    ):
        monkeypatch.setattr(target, forbidden)
    doc = _simulation(name)
    assert doc | {"request_id": "second"} == _simulation(name, "second")
    assert not forbidden.mock_calls
    assert json.loads(json.dumps(doc, allow_nan=False)) == doc
    assert doc["scenario"] == name and doc["mode"] == "simulation"
    assert doc["weather"]["simulated"] and doc["historical"]["simulated"]
    assert "Simulation only" in doc["warnings"][0]
    assert doc["connection"]["verification_required"] is (
        doc["connection"]["feasibility"] == "VERIFICATION_REQUIRED"
    )
    for group, status in (
        ("recommended", "ELIGIBLE"),
        ("requires_verification", "VERIFICATION_REQUIRED"),
    ):
        for option in doc["recovery"][group]:
            assert option["seat_availability"] == "UNKNOWN"
            assert option["verification_status"] == status
            assert bool(option["verification_reasons"]) == (status != "ELIGIBLE")
            assert isinstance(option["train"], str)


def test_operational_decisions_take_precedence_over_comfortable_timing():
    uncertain = _simulation("partial-cancellation")["connection"]
    assert uncertain["timing_outcome"] == "COMFORTABLE" and uncertain["risk_level"] == "low"
    assert uncertain["feasibility"] == "VERIFICATION_REQUIRED"
    assert "partial cancellation" in uncertain["explanation"].lower()
    blocked = _simulation("cancelled-onward")["connection"]
    assert blocked["timing_outcome"] == "COMFORTABLE" and blocked["risk_level"] == "critical"
    assert blocked["feasibility"] == "OPERATIONALLY_BLOCKED"
    assert "cancelled" in blocked["explanation"]


def test_overnight_recovery_zero_and_negative_margins():
    zero = _simulation("zero-margin")["connection"]
    assert zero["remaining_margin_minutes"] == 0 and zero["timing_outcome"] == "ZERO_MARGIN"
    overnight = _simulation("overnight-recovery")
    assert overnight["connection"]["remaining_margin_minutes"] == -740
    assert overnight["connection"]["feasibility"] == "PROJECTED_INFEASIBLE"
    (option,) = overnight["recovery"]["recommended"]
    assert option["boarding_date"] == "2026-01-11" and option["origin_date"] == "2026-01-10"
    assert option["departure_estimated_at"] == "2026-01-11T00:30:00+05:30"


def test_simulated_weather_and_history_are_advisory_only():
    clear = _simulation("comfortable")
    for name in ("severe-fog", "weather-unavailable", "history-unavailable"):
        doc = _simulation(name)
        assert doc["connection"] == clear["connection"]
        assert doc["recovery"] == clear["recovery"]
    history = _simulation("history-unavailable")["historical"]
    assert history["reason"] == "HISTORY_UNAVAILABLE"
    assert history["incoming"] is history["paired"] is None
    assert "cannot predict" in clear["historical"]["advisory"]
    assert "frequency" not in json.dumps(clear["historical"])


@pytest.mark.parametrize(
    ("age", "issue", "wording"),
    [(16, "STALE_OBSERVATION", "too old"), (-1, "FUTURE_OBSERVATION", "after this assessment")],
)
def test_live_mixed_timing_stale_and_future_observations(age, issue, wording):
    rail = _Rail(35)
    stamp = (NOW - timedelta(minutes=age)).isoformat()
    rail.runs["00202"]["lastUpdatedAt"] = stamp
    doc = assessment_response(assess(REQUEST, railway=rail.client), "req_live")
    example = next(ex for ex in _examples() if ex["mode"] == "live")
    for section, value in example.items():
        if isinstance(value, dict):
            assert doc[section].keys() == value.keys()
    assert doc["mode"] == "live" and doc["scenario"] is None
    assert doc["journey"]["incoming"]["arrival_source"] == "predicted"
    onward = doc["journey"]["onward"]
    assert onward["departure_source"] == "scheduled" and onward["issue"] == issue
    assert onward["observed_at"] == stamp
    decision = doc["connection"]
    assert decision["timing_basis"] == "mixed" and decision["remaining_margin_minutes"] == 45
    assert decision["reasons"] == ["COMFORTABLE", f"ONWARD_{issue}", "ONWARD_SCHEDULE_ONLY"]
    assert decision["verification_required"] and decision["risk_level"] == "low"
    assert wording in decision["explanation"] and "scheduled departure" in decision["explanation"]
    assert f"ONWARD_{issue}" in doc["data_quality"]["limitations"]
    assert doc["data_quality"]["onward_fresh"] is False


def test_confirmed_departure_and_fractional_precision():
    rail = _Rail(0)
    stamp = NOW - timedelta(seconds=1, microseconds=123456)
    rail.runs["00202"]["route"][0].update(
        status="departed", provenance="reported", actualDeparture=stamp.isoformat()
    )
    result = assess(REQUEST, railway=rail.client)
    doc = assessment_response(result, "req")
    assert doc["journey"]["onward"]["departure_source"] == "confirmed"
    assert doc["journey"]["onward"]["departure_estimated_at"] == stamp.isoformat()
    decision = doc["connection"]
    assert decision["feasibility"] == "OPERATIONALLY_BLOCKED"
    assert "ONWARD_DEPARTED" in decision["reasons"] and "departed" in decision["explanation"]
    assert decision["remaining_margin_minutes"] == result.connection.remaining_margin_minutes
    assert decision["remaining_margin_minutes"] < -135


def test_inline_cancellation_and_incomplete_bulletin():
    rail = _Rail(0)
    rail.runs["00101"]["exceptions"] = [{"type": "CANCELLED"}]
    rail.bulletin["summary"]["total"] = 1
    doc = assessment_response(assess(REQUEST, railway=rail.client), "req")
    decision = doc["connection"]
    assert decision["timing_outcome"] == decision["feasibility"] == "OPERATIONALLY_BLOCKED"
    assert doc["data_quality"]["bulletin_complete"] is False
    assert "BULLETIN_INCOMPLETE" in doc["data_quality"]["limitations"]
    assert doc["disruptions"]["onward"] == {"action": "unknown", "kinds": []}
    assert doc["recovery"]["status"] == "REPLAN_FROM_ORIGIN"


def test_unresolved_run_has_null_measurements_and_actionable_guidance():
    rail = _Rail()
    rail.onward.append(rail.onward[0])
    doc = assessment_response(assess(REQUEST, railway=rail.client), "req")
    decision = doc["connection"]
    assert decision["feasibility"] == "INSUFFICIENT_DATA"
    assert decision["reasons"] == ["ONWARD_RUN_UNRESOLVED"]
    assert "onward" in decision["explanation"] and "origin date" in decision["explanation"]
    for key in (
        "scheduled_gap_minutes",
        "scheduled_margin_minutes",
        "remaining_margin_minutes",
        "ready_estimated_at",
        "risk_level",
        "timing_outcome",
    ):
        assert decision[key] is None
    assert decision["timing_basis"] == "unavailable"
    assert doc["journey"]["incoming"] is doc["journey"]["onward"] is None
    assert all(value == {"action": "unknown", "kinds": []} for value in doc["disruptions"].values())
    assert not doc["weather"]["available"] and not doc["historical"]["available"]
    assert doc["recovery"]["status"] == "NOT_ASSESSED"
    for key in (
        "incoming_fresh",
        "onward_fresh",
        "bulletin_complete",
        "bulletin_fresh",
        "bulletin_observed_at",
    ):
        assert doc["data_quality"][key] is None


@pytest.mark.parametrize("time", ["09:59", "10:00"])
def test_invalid_scheduled_chronology_is_a_public_error(time):
    rail = _Rail()
    rail.onward[0]["from"]["departure"] = time
    with pytest.raises(ApiError) as caught:
        assessment_response(assess(REQUEST, railway=rail.client), "req")
    assert caught.value.code == "INVALID_CONNECTION_CHRONOLOGY"
    assert len(rail.paths) == 2


def test_timetable_failure_is_not_passenger_ambiguity_or_assumed_quota():
    rail = _Rail()
    rail.quota = "0"
    with pytest.raises(ApiError) as caught:
        assessment_response(assess(REQUEST, railway=rail.client), "req")
    assert caught.value.to_dict("req") == {
        "error": {
            "code": "RAILWAY_UNAVAILABLE",
            "message": "We could not retrieve the timetable. Please try again later.",
            "request_id": "req",
        }
    }


def test_partial_recovery_search_still_returns_options():
    rail = _Rail()
    with patch.object(
        rail.client,
        "between",
        side_effect=[
            rail.client.between("AAAA", "BBBB", REQUEST.incoming_date),
            rail.client.between("BBBB", "CCCC", REQUEST.onward_date),
            TimeoutError("private"),
        ],
    ):
        doc = assessment_response(assess(REQUEST, railway=rail.client), "req")
    assert doc["recovery"]["status"] == "PARTIAL_SEARCH"
    assert doc["recovery"]["recommended"] and "PARTIAL_SEARCH" in doc["data_quality"]["limitations"]
    assert "private" not in json.dumps(doc)


def test_no_quota_or_budget_claim_from_usage_or_missing_updates():
    for budget in (4, 8):
        rail = _Rail()
        result = assess(replace(REQUEST, budget=budget), railway=rail.client)
        assert result.provider_usage["railway_exhausted"]
        doc = assessment_response(result, "req")
        text = json.dumps(doc).lower()
        assert all(key not in text for key in ("budget", "quota", "allowance", "exhausted"))
        if budget == 4:
            assert doc["journey"]["onward"]["issue"] == "LIVE_UNAVAILABLE"
        else:
            assert doc["recovery"]["recommended"]


def test_provisional_options_distinguish_not_shortlisted_from_missing_update():
    rail = _Rail()
    rail.runs["00303"] = TimeoutError("private")
    for train in ("00505", "00606"):
        table = _table(train, "13:15", "15:00")
        rail.onward.append(table)
        rail.runs[train] = _run(table)
    result = assess(replace(REQUEST, budget=10), railway=rail.client)
    doc = assessment_response(result, "req")
    failed, outside = doc["recovery"]["requires_verification"]
    assert failed["verification_reasons"] == ["LIVE_UNAVAILABLE", "SCHEDULE_ONLY"]
    assert outside["verification_reasons"] == ["CHECK_SKIPPED_POLICY", "SCHEDULE_ONLY"]
    assert "shortlist" in outside["explanation"] and "shortlist" not in failed["explanation"]
    assert "private" not in json.dumps(doc)


@pytest.mark.parametrize(
    ("visibility", "code", "band", "fog"),
    [
        (0, None, "EXTREMELY_LOW", "UNKNOWN"),
        (None, 45, "UNKNOWN", "FOG"),
        (13000.25, 0, "GOOD", "NOT_INDICATED"),
    ],
)
def test_live_independent_weather_measurements_and_unpaired_history(visibility, code, band, fog):
    payload = {
        "timezone": "Asia/Kolkata",
        "latitude": 20,
        "longitude": 80,
        "hourly": {
            "time": ["2026-01-10T10:00"],
            "visibility": [visibility],
            "weather_code": [code],
        },
    }
    weather = OpenMeteoClient(
        request=Mock(return_value=(200, json.dumps(payload).encode())),
        now=lambda: NOW,
    )
    history = Mock()
    sample = synthetic_history(PLAN)
    sample = replace(sample, incoming=Sample(sample.incoming.events[:2], {}), onward=Sample((), {}))
    history.load.return_value = sample, sample.as_of
    result = assess(REQUEST, railway=_Rail(0).client, weather=weather, history=history)
    doc = assessment_response(result, "req")
    report = doc["weather"]
    assert report["source"] == "Open-Meteo" and not report["simulated"]
    assert report["observed_at"] == NOW.isoformat()
    assert report["visibility_metres"] == visibility
    assert (report["visibility_category"], report["fog_indication"]) == (band, fog)
    assert doc["connection"]["remaining_margin_minutes"] == 80
    historical = doc["historical"]
    assert historical["source"] == "pjay-in/indian-railways-delays"
    assert historical["incoming"]["median_delay_minutes"] == -2.5
    assert historical["paired"] == {
        "available": False,
        "matched_observations": 0,
        "positive_margins": 0,
        "zero_margins": 0,
        "negative_margins": 0,
        "coverage": "UNAVAILABLE",
        "incomplete": True,
    }
    assert "INCOMPLETE_HISTORY" in doc["data_quality"]["limitations"]


def test_live_absent_advisories_keep_specific_reasons_and_no_simulation():
    result = assess(replace(REQUEST, coordinates=None), railway=_Rail(0).client)
    doc = assessment_response(result, "req")
    assert doc["historical"]["reason"] == "NO_AGGREGATE"
    assert doc["weather"]["reason"] == "NO_COORDINATES"
    for section in ("weather", "historical"):
        assert doc[section]["simulated"] is False
        assert doc[section]["source"] is None


def test_allowlist_never_exports_diagnostics_or_arbitrary_internal_objects():
    result = assess(scenario_request("winter-disruption"))
    private = "/private/file"
    result.warnings.append(private)
    result.explanations.append(private)
    result.provider_usage["credential"] = object()
    result.data_quality["path"] = private
    result.journey["request"]["token"] = private
    result.journey["onward"]["payload"] = object()
    result.weather.update(error=private, source=private, grid_coordinates=object())
    result.historical["source"] = private
    result.historical["paired"]["margins_minutes"] = object()
    result.recovery.excluded.append({"train": private})
    result.recovery.requires_verification[0]["explanation"] = private
    with patch.object(type(result), "to_dict", side_effect=AssertionError):
        doc = assessment_response(result, "req")
    encoded = json.dumps(doc, allow_nan=False)
    for key in (
        private,
        "credential",
        "coordinates",
        "provider_usage",
        "payload",
        "railway_attempts",
        "margins_minutes",
        "excluded",
        "shortlisted",
        "generated_at",
        "score",
    ):
        assert key not in encoded


def test_reject_nonfinite_public_numbers():
    result = assess(scenario_request("comfortable"))
    result.weather["visibility_metres"] = float("nan")
    with pytest.raises(ApiError) as caught:
        assessment_response(result, "req")
    assert caught.value.code == "INTERNAL_ERROR"


def test_live_request_origin_disambiguates_and_short_scheduled_gap_is_valid():
    rail = _Rail(0)
    rail.incoming.append(_table("00101", "21:00", "10:00", 1))
    body = {
        "mode": "live",
        "incoming_train": "00101",
        "incoming_boarding_station": "aaaa",
        "incoming_boarding_date": "2026-01-09",
        "transfer_station": "bbbb",
        "onward_train": "00202",
        "onward_boarding_date": "2026-01-10",
        "destination_station": "cccc",
        "transfer_minutes": 100,
    }
    ambiguous = parse_assessment_request(json.dumps(body), evaluated_at=NOW)
    doc = assessment_response(assess(ambiguous, railway=rail.client), "req")
    assert doc["connection"]["reasons"] == ["INCOMING_RUN_UNRESOLVED"]
    assert len(rail.paths) == 2
    body.update(incoming_origin_date="2026-01-08", onward_origin_date="2026-01-10")
    exact = parse_assessment_request(json.dumps(body), evaluated_at=NOW)
    doc = assessment_response(assess(exact, railway=rail.client), "req")
    assert doc["journey"]["incoming"]["origin_date"] == "2026-01-08"
    assert doc["journey"]["incoming"]["boarding_date"] == "2026-01-09"
    assert doc["connection"]["scheduled_margin_minutes"] == -5
    assert doc["connection"]["feasibility"] == "PROJECTED_INFEASIBLE"


def test_newer_reschedule_requires_verification_despite_fresh_station_updates():
    rail = _Rail(0)
    rail.runs["00202"]["lastUpdatedAt"] = (NOW - timedelta(minutes=1)).isoformat()
    rail.bulletin["trains"] = [
        {"trainNumber": "00202", "startDate": "2026-01-10", "primaryType": "RESCHEDULED"}
    ]
    rail.bulletin["summary"]["total"] = 1
    doc = assessment_response(assess(REQUEST, railway=rail.client), "req")
    assert doc["data_quality"]["onward_fresh"]
    assert doc["connection"]["verification_required"]
    assert doc["connection"]["reasons"] == ["COMFORTABLE", "ONWARD_REFRESH_TIMES"]
    assert "rescheduling" in doc["connection"]["explanation"]


def test_missing_station_prediction_preserves_other_event_provenance():
    rail = _Rail()
    del rail.runs["00303"]["route"][1]["actualArrival"]
    doc = assessment_response(assess(REQUEST, railway=rail.client), "req")
    (option,) = doc["recovery"]["requires_verification"]
    assert option["departure_source"] == "predicted" and option["arrival_source"] == "scheduled"
    assert "scheduled arrival" in option["explanation"]
    assert "scheduled departure" not in option["explanation"]


def test_stale_simulation_keeps_warning_and_schedule_fallback():
    doc = _simulation("stale-live")
    assert doc["connection"]["timing_basis"] == "schedule_only"
    assert doc["connection"]["feasibility"] == "VERIFICATION_REQUIRED"
    assert doc["journey"]["incoming"]["arrival_source"] == "scheduled"
    assert doc["journey"]["onward"]["departure_source"] == "scheduled"
    assert doc["journey"]["incoming"]["issue"] == "STALE_OBSERVATION"
    assert "Simulation only" in doc["warnings"][0]
    assert not doc["recovery"]["recommended"]
