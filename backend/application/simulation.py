"""Offline examples built from fictional station events, never external services."""

from dataclasses import replace
from datetime import date, datetime, time, timedelta

from backend.domain.assessment import AssessmentRequest, Timing
from backend.domain.disruptions import Alert, Bulletin
from backend.domain.historical import IST, Evidence, Sample, Schedule, StopEvent
from backend.domain.models import Leg, LegStatus
from backend.domain.weather import (
    Coordinates,
    HourlyForecast,
    StationLocation,
    WeatherAssessment,
    simulate_fog,
)


def synthetic_history(schedule: Schedule) -> Evidence:
    """Build a small labelled demo sample for the supplied timetable."""

    def sample(train: str, clock: str, offset: int, delays: tuple[int, ...]) -> Sample:
        events = []
        for index, delay in enumerate(delays):
            day = date(2025, 1, 6) + timedelta(days=index + offset)
            scheduled = datetime.combine(day, time.fromisoformat(clock), IST)
            events.append(
                StopEvent(
                    train,
                    schedule.station,
                    day,
                    1,
                    "completed",
                    scheduled,
                    scheduled + timedelta(minutes=delay),
                    delay,
                )
            )
        return Sample(tuple(events), {})

    return Evidence(
        schedule,
        datetime(2025, 1, 15, tzinfo=IST),
        sample(schedule.incoming, schedule.arrival, 0, (-5, 0, 100)),
        sample(schedule.onward, schedule.departure, schedule.day_offset, (0, 20, 0)),
    )


SCENARIOS = (
    "comfortable",
    "tight",
    "zero-margin",
    "missed-connection",
    "delayed-onward",
    "severe-fog",
    "cancelled-onward",
    "partial-cancellation",
    "diverted-alternative",
    "weather-unavailable",
    "history-unavailable",
    "stale-live",
    "overnight-recovery",
    "no-alternatives",
    "winter-disruption",
    "cancelled-incoming",
)


def scenario_request(name: str) -> AssessmentRequest:
    """Create the repeatable two-leg demo with fictional identities and coordinates."""
    if name not in SCENARIOS:
        raise ValueError("Unknown simulation")
    return AssessmentRequest(
        incoming="00101",
        incoming_from="AAAA",
        incoming_date=date(2026, 1, 9),
        transfer="BBBB",
        onward="00202",
        onward_date=date(2026, 1, 10),
        destination="CCCC",
        transfer_minutes=15,
        evaluated_at=datetime(2026, 1, 10, 8, tzinfo=IST),
        coordinates=Coordinates(20, 80),
        mode="simulation",
        scenario=name,
    )


class Simulation:
    """In-memory timetable, station events and operational reports. No provider access."""

    def __init__(self, req: AssessmentRequest) -> None:
        if req.scenario not in SCENARIOS:
            raise ValueError("Unknown simulation")
        self.req = req
        self.name = req.scenario
        self.now = req.evaluated_at
        day = datetime.combine(req.onward_date, time(10), IST)

        def leg(
            number: str, src: str, dst: str, departure: int, arrival: int, days: int = 0
        ) -> Leg:
            dep = day + timedelta(minutes=departure)
            arr = day + timedelta(minutes=arrival)
            origin = dep.date() - timedelta(days=days)
            return Leg(
                "leg_" + number,
                number,
                origin.isoformat(),
                src,
                dst,
                dep,
                arr,
                dep,
                arr,
                None,
                None,
                LegStatus.UNKNOWN,
            )

        self.legs = [
            leg(req.incoming, req.incoming_from, req.transfer, -780, 0, 1),
            leg(req.onward, req.transfer, req.destination, 95, 205),
        ]
        if self.name == "overnight-recovery":
            self.legs.append(leg("00303", req.transfer, req.destination, 870, 990, 1))
        elif self.name != "no-alternatives":
            self.legs.extend(
                [
                    leg("00303", req.transfer, req.destination, 150, 240, 1),
                    leg("00404", req.transfer, req.destination, 180, 270),
                ]
            )

    def between(self, src: str, dst: str, boarding: date) -> list[Leg]:
        """Return only demo segments boarding at the requested station and date."""
        return [
            leg
            for leg in self.legs
            if (leg.origin_crs, leg.destination_crs, leg.departure_scheduled_at.date())
            == (src, dst, boarding)
        ]

    def bulletin(self) -> Bulletin:
        """Create run-specific alerts, including an unresolved diversion."""
        alerts = []

        def alert(index: int, kind: str) -> None:
            leg = self.legs[index]
            alerts.append(Alert(leg.train_uid, date.fromisoformat(leg.service_date), kind))

        if self.name == "cancelled-incoming":
            alert(0, "CANCELLED")
        if self.name == "cancelled-onward":
            alert(1, "CANCELLED")
        if self.name in ("partial-cancellation", "winter-disruption"):
            alert(1, "PARTIALLY_CANCELLED")
        if self.name in ("diverted-alternative", "winter-disruption"):
            alert(2, "DIVERTED")
        return Bulletin(self.now, tuple(alerts))

    def timing(self, leg: Leg) -> Timing:
        """Apply fictional station-specific delays, preserving the scheduled times."""
        if self.name == "stale-live":
            return Timing(
                leg, observed_at=self.now - timedelta(minutes=20), issue="STALE_OR_FUTURE"
            )
        delays = {
            "tight": 70,
            "zero-margin": 80,
            "missed-connection": 90,
            "delayed-onward": 90,
            "winter-disruption": 90,
            "diverted-alternative": 90,
            "no-alternatives": 90,
            "overnight-recovery": 820,
        }
        if leg.train_uid == self.req.incoming:
            leg = replace(
                leg,
                arrival_estimated_at=leg.arrival_scheduled_at
                + timedelta(minutes=delays.get(self.name, 0)),
            )
        elif self.name == "delayed-onward" and leg.train_uid == self.req.onward:
            leg = replace(
                leg,
                departure_estimated_at=leg.departure_scheduled_at + timedelta(minutes=30),
                arrival_estimated_at=leg.arrival_scheduled_at + timedelta(minutes=30),
            )
        return Timing(
            leg, "simulated", "simulated", self.now, route=(leg.origin_crs, leg.destination_crs)
        )

    def assess(self, station: StationLocation, arrival_estimated_at: datetime) -> WeatherAssessment:
        """Supply explicitly simulated weather at the target hour."""
        fog = simulate_fog(station, arrival_estimated_at)
        if self.name in ("severe-fog", "winter-disruption"):
            return fog
        if self.name == "weather-unavailable":
            return replace(fog, forecast=None, error="Simulated outage")
        assert fog.forecast is not None
        return replace(fog, forecast=HourlyForecast(fog.forecast.forecast_estimated_at, 8000, 0))

    def load(self, expected: Schedule) -> tuple[Evidence, datetime]:
        """Supply synthetic samples only, with a separate unavailable case."""
        if self.name == "history-unavailable":
            raise FileNotFoundError
        sample = synthetic_history(expected)
        return sample, sample.as_of
