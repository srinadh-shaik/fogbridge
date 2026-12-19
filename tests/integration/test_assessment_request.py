"""Offline validation of the original passenger JSON body."""

import json
from datetime import date, datetime
from unittest.mock import patch

import pytest

from backend.adapters.api_errors import ApiError
from backend.adapters.assessment_request import parse_assessment_request
from backend.application.simulation import SCENARIOS, scenario_request
from backend.domain.assessment import AssessmentRequest
from backend.domain.weather import IST

NOW = datetime(2028, 2, 27, 22, tzinfo=IST)
LIVE = {
    "mode": "live",
    "incoming_train": "000001",
    "incoming_boarding_station": "hWh",
    "incoming_boarding_date": "2028-02-29",
    "transfer_station": "bza",
    "onward_train": "07221",
    "onward_boarding_date": "2028-03-01",
    "destination_station": "tnKu",
}
SIM = {"mode": "simulation", "scenario": "comfortable"}


def _error(body, code):
    with pytest.raises(ApiError) as caught:
        parse_assessment_request(body, evaluated_at=NOW)
    doc = caught.value.to_dict("req_invalid")
    assert set(doc) == {"error"}
    assert doc["error"]["request_id"] == "req_invalid"
    assert doc["error"]["code"] == code
    assert "private" not in json.dumps(doc, allow_nan=False)
    return doc["error"]


def test_live_conversion_defaults_and_ist_calendar_days():
    assert parse_assessment_request(
        json.dumps(LIVE).encode(), evaluated_at=NOW
    ) == AssessmentRequest(
        mode="live",
        incoming="000001",
        incoming_from="HWH",
        incoming_date=date(2028, 2, 29),
        transfer="BZA",
        onward="07221",
        onward_date=date(2028, 3, 1),
        destination="TNKU",
        transfer_minutes=15,
        evaluated_at=NOW,
    )


@pytest.mark.parametrize("minutes", [0, 1, 1440])
def test_valid_boundaries_and_distinct_origin_dates(minutes):
    body = LIVE | {
        "transfer_minutes": minutes,
        "incoming_origin_date": "2028-01-30",
        "onward_boarding_date": "2028-02-29",
        "onward_origin_date": "2028-02-29",
        "incoming_train": "1",
        "transfer_station": "a1B2c3D4e5",
        "destination_station": "7",
    }
    request = parse_assessment_request(json.dumps(body), evaluated_at=NOW)
    assert request.transfer_minutes == minutes
    assert request.incoming_origin_date == date(2028, 1, 30)
    assert request.onward_origin_date == request.onward_date == request.incoming_date
    assert request.transfer == "A1B2C3D4E5" and request.incoming == "1"


@pytest.mark.parametrize("field", list(LIVE))
def test_each_required_field(field):
    body = LIVE.copy()
    del body[field]
    detail = _error(json.dumps(body), "VALIDATION_ERROR")["fields"][0]
    assert detail["field"] == field and detail["code"] == "REQUIRED"


@pytest.mark.parametrize(
    "field", [*LIVE, "incoming_origin_date", "onward_origin_date", "transfer_minutes"]
)
def test_explicit_null_is_never_a_default(field):
    assert (
        _error(json.dumps(LIVE | {field: None}), "VALIDATION_ERROR")["fields"][0]["field"] == field
    )


@pytest.mark.parametrize("minutes", [-1, 1441, 10**40, 15.0, 0.5, True, False, "15", [], {}])
def test_transfer_is_a_bounded_integer(minutes):
    error = _error(json.dumps(LIVE | {"transfer_minutes": minutes}), "VALIDATION_ERROR")
    assert error["fields"][0]["code"] == "INVALID_TRANSFER_MINUTES"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("incoming_train", 721),
        ("incoming_train", "0000000"),
        ("incoming_train", "१२३"),
        ("incoming_train", "1\n"),
        ("onward_train", " 1"),
        ("onward_train", ""),
        ("onward_train", LIVE["incoming_train"]),
        ("incoming_boarding_station", "ß"),
        ("incoming_boarding_station", "AB-C"),
        ("transfer_station", " ABC"),
        ("transfer_station", "ＡＢＣ"),
        ("transfer_station", "12345678901"),
        ("destination_station", ["A"]),
        ("incoming_boarding_date", 20280229),
        ("onward_origin_date", True),
        ("mode", {}),
    ],
)
def test_invalid_identifiers_and_types(field, value):
    error = _error(json.dumps(LIVE | {field: value}), "VALIDATION_ERROR")
    assert error["fields"][0]["field"] == field


def test_public_train_error_matches_contract_example():
    assert _error(json.dumps(LIVE | {"onward_train": "private"}), "VALIDATION_ERROR") == {
        "code": "VALIDATION_ERROR",
        "message": "Check the highlighted journey details.",
        "request_id": "req_invalid",
        "fields": [
            {
                "field": "onward_train",
                "code": "INVALID_TRAIN_NUMBER",
                "message": "Enter one to six digits as text, keeping any leading zeroes.",
            }
        ],
    }


@pytest.mark.parametrize(
    "override",
    [{"transfer_station": "HWH"}, {"destination_station": "BZA"}, {"destination_station": "hwh"}],
)
def test_station_combinations_after_normalization(override):
    _error(json.dumps(LIVE | override), "INVALID_STATION_COMBINATION")


@pytest.mark.parametrize(
    "override",
    [
        {"incoming_boarding_date": "2027-02-29"},
        {"incoming_boarding_date": "20280229"},
        {"incoming_boarding_date": "2028-W09-2"},
        {"incoming_boarding_date": "2028-02-29T00:00:00+05:30"},
        {"onward_boarding_date": "2028-02-28"},
        {"onward_boarding_date": "9999-12-31"},
        {"incoming_origin_date": "2028-01-29"},
        {"incoming_origin_date": "2028-03-01"},
        {"onward_origin_date": "2028-01-30"},
        {"onward_origin_date": "2028-03-02"},
        {"onward_origin_date": "2028-02-30"},
    ],
)
def test_calendar_order_and_origin_offsets(override):
    _error(json.dumps(LIVE | override), "INVALID_JOURNEY_DATES")


def test_optional_live_window_uses_both_boarding_dates_only():
    body = json.dumps(LIVE | {"incoming_origin_date": "2028-02-10"})
    first, last = date(2028, 2, 29), date(2028, 3, 1)
    parse_assessment_request(body, evaluated_at=NOW, boarding_window=(first, last))
    for window in ((first, first), (last, last)):
        with pytest.raises(ApiError) as caught:
            parse_assessment_request(body, evaluated_at=NOW, boarding_window=window)
        assert caught.value.code == "INVALID_JOURNEY_DATES"


@pytest.mark.parametrize("body", [None, "", b"", "null", "[]", "123", '"private"', "false"])
def test_missing_or_non_object(body):
    _error(body, "INVALID_REQUEST")


@pytest.mark.parametrize(
    "body",
    [
        b'{"mode":"\xff"}',
        '{"private":',
        "{} {}",
        '{"mode":"live","mode":"simulation"}',
        r'{"mode":"live","m\u006fde":"live"}',
        '{"private":{"a":1,"a":2}}',
        '{"mode":"simulation","scenario":"tight","scenario":"comfortable"}',
        '{"transfer_minutes":NaN}',
        '{"transfer_minutes":Infinity}',
        '{"transfer_minutes":-Infinity}',
        '{"transfer_minutes":1e1000}',
        pytest.param("[" * 2000, id="unterminated-nesting"),
    ],
)
def test_malformed_or_ambiguous_body(body):
    _error(body, "INVALID_JSON")


def test_size_is_measured_in_utf8_bytes():
    exact = json.dumps(SIM).ljust(8192)
    assert parse_assessment_request(exact) == scenario_request("comfortable")
    _error(exact.encode() + b" ", "REQUEST_TOO_LARGE")
    _error('"' + "é" * 4096 + '"', "REQUEST_TOO_LARGE")


@pytest.mark.parametrize(
    "field",
    [
        "api_key",
        "provider_endpoint",
        "coordinates",
        "latitude",
        "historical_aggregate",
        "budget",
        "deadline",
        "aws_region",
        "evaluated_at",
        "search_hours",
        "max_results",
        "debug",
        "private",
        "boarding_window",
    ],
)
def test_no_provider_or_server_overrides(field):
    with (
        patch("backend.adapters.rail_client.RailClient.__init__", side_effect=AssertionError),
        patch("backend.adapters.open_meteo.OpenMeteoClient.__init__", side_effect=AssertionError),
    ):
        for valid in (LIVE, SIM):
            error = _error(json.dumps(valid | {field: "private"}), "UNKNOWN_FIELD")
            assert "fields" not in error


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"mode": "LIVE"}, "UNSUPPORTED_MODE"),
        ({"mode": "private"}, "UNSUPPORTED_MODE"),
        ({"mode": "simulation"}, "VALIDATION_ERROR"),
        (SIM | {"scenario": None}, "VALIDATION_ERROR"),
        (SIM | {"scenario": 1}, "VALIDATION_ERROR"),
        (SIM | {"scenario": "Comfortable"}, "UNKNOWN_SCENARIO"),
        (SIM | {"scenario": "private"}, "UNKNOWN_SCENARIO"),
        (SIM | {"incoming_train": "1"}, "UNKNOWN_FIELD"),
        (SIM | {"transfer_minutes": 0}, "UNKNOWN_FIELD"),
        (LIVE | {"scenario": "comfortable"}, "UNKNOWN_FIELD"),
    ],
)
def test_mode_specific_errors(body, code):
    _error(json.dumps(body), code)


@pytest.mark.parametrize("name", SCENARIOS)
def test_simulation_factory_ignores_live_clock_and_window(name):
    assert len(SCENARIOS) == 16
    request = parse_assessment_request(
        json.dumps(SIM | {"scenario": name}),
        evaluated_at=NOW,
        boarding_window=(NOW.date(), NOW.date()),
    )
    assert request == scenario_request(name)
