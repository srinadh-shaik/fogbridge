"""Offline checks of passenger weather guidance for Indian transfer times."""

from datetime import UTC, datetime, timedelta

import pytest

from backend.domain.weather import (
    IST,
    Coordinates,
    ForecastSeries,
    HourlyForecast,
    StationLocation,
    WeatherAssessment,
    classify_fog,
    classify_visibility,
    simulate_fog,
)

HOUR = datetime(2026, 12, 19, 10, tzinfo=IST)
RETRIEVED = datetime(2026, 12, 18, 12, tzinfo=UTC)
LOCATION = StationLocation("BZA", Coordinates(16.5184, 80.6195))


@pytest.mark.parametrize(
    ("metres", "category"),
    [
        (0, "EXTREMELY_LOW"),
        (199.99, "EXTREMELY_LOW"),
        (200, "VERY_LOW"),
        (499.99, "VERY_LOW"),
        (500, "LOW"),
        (999.99, "LOW"),
        (1000, "REDUCED"),
        (5000, "REDUCED"),
        (5000.01, "GOOD"),
    ],
)
def test_visibility_boundaries(metres, category):
    assert classify_visibility(metres) == category


@pytest.mark.parametrize(
    "invalid", [None, -1, float("nan"), float("inf"), float("-inf"), True, False, "100", [], {}]
)
def test_unusable_visibility_preserves_fog_evidence(invalid):
    assert classify_visibility(invalid) == "UNKNOWN"
    hour = HourlyForecast(HOUR, invalid, 48)
    result = WeatherAssessment(LOCATION, HOUR, "Test", hour)
    assert hour.visibility_metres is None and result.available
    assert result.visibility_category == "UNKNOWN"
    assert "Visibility unavailable" in result.advisory
    assert "Depositing rime fog" in result.advisory


@pytest.mark.parametrize(
    ("code", "indication"),
    [
        (45, "FOG"),
        (48, "DEPOSITING_RIME_FOG"),
        (0, "NOT_INDICATED"),
        (61, "NOT_INDICATED"),
        (None, "UNKNOWN"),
        (True, "UNKNOWN"),
        (-1, "UNKNOWN"),
        (100, "UNKNOWN"),
        ("45", "UNKNOWN"),
        (45.5, "UNKNOWN"),
    ],
)
def test_fog_only_from_explicit_code(code, indication):
    assert classify_fog(code) == indication
    result = WeatherAssessment(LOCATION, HOUR, "Test", HourlyForecast(HOUR, 0, code))
    assert result.available and result.fog_indication == indication
    assert result.visibility_category == "EXTREMELY_LOW"
    assert "0 m" in result.advisory and "10:00 IST" in result.advisory
    if code not in (45, 48):
        assert "fog" not in result.advisory.lower()
        assert "clear" not in result.advisory.lower()


def test_high_visibility_does_not_override_weather_code():
    result = WeatherAssessment(LOCATION, HOUR, "Test", HourlyForecast(HOUR, 6000, 45))
    assert result.visibility_category == "GOOD"
    assert result.fog_indication == "FOG"


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [(-31, None), (-30, 10), (0, 10), (30, 10), (31, 11), (90, 11), (91, None)],
)
def test_matching_is_inclusive_and_independent_of_row_order(minutes, expected):
    earlier = HourlyForecast(HOUR, 100, 45)
    later = HourlyForecast(HOUR + timedelta(hours=1), 2000, 3)
    series = ForecastSeries(LOCATION.coordinates, RETRIEVED, (later, earlier))
    arrival = HOUR + timedelta(minutes=minutes)
    match = series.nearest(arrival)
    assert (match.forecast_estimated_at.hour if match else None) == expected
    assert series.nearest(arrival.astimezone(UTC)) == match


def test_missing_hour_and_tighter_window():
    missing = HourlyForecast(HOUR, None, None)
    later = HourlyForecast(HOUR + timedelta(hours=1), None, 0)
    series = ForecastSeries(LOCATION.coordinates, RETRIEVED, (missing, later))
    assert series.nearest(HOUR) is None
    tie = HOUR + timedelta(minutes=30)
    assert series.nearest(tie) == later
    assert series.nearest(tie, timedelta(minutes=29)) is None
    with pytest.raises(ValueError):
        series.nearest(tie, timedelta(minutes=-1))


def test_reject_duplicate_instants_and_non_hourly_times():
    hour = HourlyForecast(HOUR, 10, 45)
    same_in_utc = HourlyForecast(HOUR.astimezone(UTC), 20, 48)
    with pytest.raises(ValueError, match="Duplicate"):
        ForecastSeries(LOCATION.coordinates, RETRIEVED, (hour, same_in_utc))
    with pytest.raises(ValueError):
        HourlyForecast(HOUR + timedelta(minutes=1), 10, 45)


def test_naive_times_rejected():
    naive = HOUR.replace(tzinfo=None)
    with pytest.raises(ValueError):
        HourlyForecast(naive, 100, 45)
    with pytest.raises(ValueError):
        ForecastSeries(LOCATION.coordinates, naive, ())
    with pytest.raises(ValueError):
        ForecastSeries(LOCATION.coordinates, RETRIEVED, ()).nearest(naive)
    with pytest.raises(ValueError):
        WeatherAssessment(LOCATION, naive, "Test")
    with pytest.raises(ValueError):
        simulate_fog(LOCATION, naive)


@pytest.mark.parametrize(
    ("lat", "lon"),
    [
        (-90.01, 0),
        (91, 0),
        (0, -181),
        (0, 181),
        (float("nan"), 0),
        (0, float("inf")),
        (False, 0),
        (0, True),
        ("10", 0),
        (0, None),
    ],
)
def test_invalid_coordinates(lat, lon):
    with pytest.raises(ValueError):
        Coordinates(lat, lon)


def test_station_location_validation():
    coords = Coordinates(-90, 180)
    assert StationLocation("bza", coords).code == "BZA"
    with pytest.raises(ValueError):
        StationLocation("A B", coords)


def test_explicit_simulation_crosses_midnight_without_claiming_retrieval():
    result = simulate_fog(LOCATION, HOUR.replace(hour=23, minute=58))
    assert result.forecast.forecast_estimated_at == HOUR.replace(day=20, hour=0)
    assert result.simulated and result.available
    assert result.observed_at is None and result.grid is None
    assert result.fog_indication == "FOG" and "Simulated" in result.advisory
    assert "Open-Meteo" not in result.source
