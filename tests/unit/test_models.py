"""
Unit tests for domain models.

Run with: pytest tests/unit/test_models.py
"""

import pytest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from backend.domain.models import (
    Confidence,
    ConnectionRisk,
    DelayEstimate,
    EventType,
    Journey,
    JourneyStatus,
    Leg,
    LegStatus,
    Observation,
    ObservationSource,
    RiskLevel,
    UncertaintyEnvelope,
    _assert_aware,
)


LONDON = ZoneInfo("Europe/London")
UTC = timezone.utc

AWARE_TS = datetime(2026, 1, 15, 8, 32, tzinfo=UTC)
NAIVE_TS = datetime(2026, 1, 15, 8, 32)


class TestAssertAware:
    def test_aware_passes(self):
        _assert_aware(AWARE_TS, "some_field")  # no exception

    def test_naive_raises(self):
        with pytest.raises(ValueError, match="timezone-aware"):
            _assert_aware(NAIVE_TS, "some_field")


class TestUncertaintyEnvelope:
    def test_valid(self):
        e = UncertaintyEnvelope(p10_minutes=5.0, p90_minutes=20.0, confidence=Confidence.MEDIUM)
        assert e.p10_minutes == 5.0

    def test_p10_greater_than_p90_raises(self):
        with pytest.raises(ValueError, match="p10_minutes must be"):
            UncertaintyEnvelope(p10_minutes=25.0, p90_minutes=10.0, confidence=Confidence.LOW)


class TestConnectionRisk:
    def test_valid_score(self):
        risk = ConnectionRisk(level=RiskLevel.MEDIUM, score=0.42, updated_at=AWARE_TS)
        assert risk.level == RiskLevel.MEDIUM

    def test_score_out_of_range(self):
        with pytest.raises(ValueError, match="score must be"):
            ConnectionRisk(level=RiskLevel.LOW, score=1.5, updated_at=AWARE_TS)

    def test_naive_updated_at_raises(self):
        with pytest.raises(ValueError):
            ConnectionRisk(level=RiskLevel.LOW, score=0.1, updated_at=NAIVE_TS)


class TestLeg:
    def _make_leg(self, **overrides):
        defaults = dict(
            leg_id="leg_W12345_LDS_MAN",
            train_uid="W12345",
            service_date="2026-01-15",
            origin_crs="LDS",
            destination_crs="MAN",
            departure_scheduled_at=datetime(2026, 1, 15, 8, 32, tzinfo=LONDON),
            arrival_scheduled_at=datetime(2026, 1, 15, 9, 28, tzinfo=LONDON),
            departure_estimated_at=datetime(2026, 1, 15, 8, 47, tzinfo=LONDON),
            arrival_estimated_at=datetime(2026, 1, 15, 9, 43, tzinfo=LONDON),
            platform="3A",
            delay=None,
            status=LegStatus.DELAYED,
        )
        defaults.update(overrides)
        return Leg(**defaults)

    def test_valid_leg(self):
        leg = self._make_leg()
        assert leg.origin_crs == "LDS"

    def test_naive_departure_raises(self):
        with pytest.raises(ValueError):
            self._make_leg(departure_scheduled_at=NAIVE_TS)
