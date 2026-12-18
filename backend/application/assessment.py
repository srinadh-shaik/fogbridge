"""Coordinate railway, weather and historical evidence for a single two-train assessment."""

from dataclasses import asdict
from datetime import date, datetime, timedelta
from typing import Protocol

from backend.adapters.assessment_rail import LiveRail
from backend.adapters.historical_store import SOURCE
from backend.adapters.rail_client import RailClient, RailError
from backend.domain.assessment import (
    Assessment,
    AssessmentRequest,
    Connection,
    Impact,
    Recovery,
    Timing,
    decide,
    disruption,
    resolve,
)
from backend.domain.disruptions import Bulletin
from backend.domain.historical import Evidence, Schedule
from backend.domain.models import Leg
from backend.domain.recovery import Search
from backend.domain.weather import IST, StationLocation, WeatherAssessment, weather_report

from .simulation import Simulation


class Railway(Protocol):
    """Normalized timetable, bulletin and per-run evidence for one evaluation instant."""

    def between(self, src: str, dst: str, boarding: date) -> list[Leg]:
        """Return direct scheduled services for one boarding date."""
        ...

    def bulletin(self) -> Bulletin:
        """Return the active bulletin shared by all legs."""
        ...

    def timing(self, leg: Leg) -> Timing:
        """Return endpoint timing for a resolved run."""
        ...


class Weather(Protocol):
    """Station-area forecast provider."""

    def assess(self, station: StationLocation, arrival_estimated_at: datetime) -> WeatherAssessment:
        """Match a forecast to the expected arrival."""
        ...


class History(Protocol):
    """Schedule-specific aggregate repository."""

    def load(self, expected: Schedule) -> tuple[Evidence, datetime]:
        """Load historical samples and generation time."""
        ...


def _history(req: AssessmentRequest, provider: History | None, a: Leg, b: Leg) -> dict:
    if provider is None:
        return {"available": False, "reason": "NO_AGGREGATE"}
    arrival = a.arrival_scheduled_at.astimezone(IST)
    departure = b.departure_scheduled_at.astimezone(IST)
    if any(t.second or t.microsecond for t in (arrival, departure)):
        return {"available": False, "reason": "SCHEDULE_MISMATCH"}
    try:
        schedule = Schedule(
            req.incoming,
            req.onward,
            req.transfer,
            arrival.strftime("%H:%M"),
            departure.strftime("%H:%M"),
            (departure.date() - arrival.date()).days,
        )
        evidence, generated = provider.load(schedule)
        if evidence.schedule != schedule:
            return {"available": False, "reason": "SCHEDULE_MISMATCH"}
        if not evidence.as_of <= generated <= req.evaluated_at:
            return {"available": False, "reason": "HISTORY_CUTOFF"}
        # The historical baseline uses timetable clocks only. Live delay never enters it.
        report = evidence.assessment_report(req.transfer_minutes)
        return report | {
            "source": "FogBridge simulation" if req.mode == "simulation" else SOURCE,
            "simulated": req.mode == "simulation",
            "schedule": asdict(schedule),
            "as_of": evidence.as_of,
            "generated_at": generated,
        }
    except (OSError, ValueError, TypeError, OverflowError):
        return {"available": False, "reason": "HISTORY_UNAVAILABLE"}


def _weather(req: AssessmentRequest, provider: Weather | None, target: datetime) -> dict:
    if req.coordinates is None:
        return {"available": False, "reason": "NO_COORDINATES"}
    if provider is not None:
        try:
            station = StationLocation(req.transfer, req.coordinates)
            weather = provider.assess(station, target)
            if (
                weather.station == station
                and weather.arrival_estimated_at == target
                and weather.simulated == (req.mode == "simulation")
            ):
                return weather_report(weather)
        except (OSError, ValueError, OverflowError):
            pass
    return {
        "available": False,
        "reason": "WEATHER_UNAVAILABLE",
        "requested_coordinates": asdict(req.coordinates),
    }


class _Session:
    """Memoize even failed timetable reads for the duration of one assessment."""

    def __init__(self, req: AssessmentRequest, rail: Railway) -> None:
        self.req = req
        self.rail = rail
        self.tables: dict[tuple[str, str, date], list[Leg] | None] = {}
        self.warnings: list[str] = []
        self.resolved: tuple[Leg, Leg] | None = None

    def timetable(self, src: str, dst: str, day: date) -> list[Leg] | None:
        key = src, dst, day
        if key not in self.tables:
            try:
                self.tables[key] = self.rail.between(*key)
            except (RailError, OSError, ValueError, OverflowError):
                self.tables[key] = None
                self.warnings.append(f"Timetable unavailable for {src} to {dst} on {day}.")
        return self.tables[key]

    def recover(
        self,
        first: Timing,
        second: Timing,
        inbound: Impact,
        feed: Bulletin | None,
        connection: Connection,
    ) -> Recovery:
        if inbound.blocked:
            return Recovery("REPLAN_FROM_ORIGIN")
        if not connection.search_needed or connection.ready_at is None:
            return Recovery()
        req = self.req
        start = max(req.evaluated_at, connection.ready_at)
        search = Search(
            req, first, second, inbound, feed, start, start + timedelta(hours=req.search_hours)
        )
        result = Recovery()
        rows = []
        for day in search.dates:
            services = self.timetable(req.transfer, req.destination, day)
            if services is None:
                result.status = "PARTIAL_SEARCH"
            else:
                rows.extend((day, leg) for leg in services)
        options = search.screen_candidates(rows, result)
        checked = {
            (leg.train_uid, leg.service_date): self.rail.timing(leg)
            for leg in search.shortlist(options)
        }
        search.finish(
            [checked.get((t.leg.train_uid, t.leg.service_date), t) for t in options], result
        )
        for option in result.requires_verification:
            # Selection alone does not establish whether a network attempt was made.
            option["shortlisted"] = (option["train"], option["origin_date"]) in checked
        return result

    def run(self, feed: Bulletin | None = None) -> Assessment:
        req = self.req
        now = req.evaluated_at
        a = resolve(
            self.timetable(req.incoming_from, req.transfer, req.incoming_date) or [],
            req.incoming,
            req.incoming_from,
            req.transfer,
            req.incoming_date,
            req.incoming_origin_date,
        )
        b = resolve(
            self.timetable(req.transfer, req.destination, req.onward_date) or [],
            req.onward,
            req.transfer,
            req.destination,
            req.onward_date,
            req.onward_origin_date,
        )
        query = {
            "incoming": req.incoming,
            "incoming_from": req.incoming_from,
            "incoming_date": req.incoming_date,
            "transfer": req.transfer,
            "onward": req.onward,
            "onward_date": req.onward_date,
            "destination": req.destination,
            "scenario": req.scenario,
        }
        if not a or not b or b.departure_scheduled_at <= a.arrival_scheduled_at:
            reasons = []
            if not a:
                reasons.append("INCOMING_RUN_UNRESOLVED")
            if not b:
                reasons.append("ONWARD_RUN_UNRESOLVED")
            if a and b:
                reasons.append("INVALID_CONNECTION_CHRONOLOGY")
            message = "Verify the boarding dates, train runs and scheduled station order."
            return Assessment(
                req.mode,
                now,
                {"request": query, "incoming": None, "onward": None},
                Connection("INSUFFICIENT_DATA", tuple(reasons), message, req.transfer_minutes),
                {"incoming": Impact("unknown"), "onward": Impact("unknown")},
                {"available": False},
                {"available": False},
                Recovery("NOT_ASSESSED"),
                {
                    "timetable_resolved": False,
                    "timetable_unavailable": any(table is None for table in self.tables.values()),
                },
                [message],
                self.warnings,
                {},
            )
        self.resolved = a, b
        if feed is None:
            try:
                feed = self.rail.bulletin()
            except (RailError, OSError, ValueError):
                feed = None
        fresh = feed is not None and timedelta(0) <= now - feed.observed_at <= timedelta(minutes=15)
        if not fresh or not feed or not feed.complete:
            self.warnings.append("Disruption bulletin unavailable, stale or incomplete.")
        first = self.rail.timing(a)
        second = self.rail.timing(b)
        inbound = disruption(first, feed, now)
        outbound = disruption(second, feed, now)
        connection = decide(req, first, second, inbound, outbound, feed)
        recovery = self.recover(first, second, inbound, feed, connection)
        if connection.timing_basis in ("schedule_only", "mixed"):
            self.warnings.append("Timetable values are provisional. Verify current train timings.")
        if "no_matching_alert" in (inbound.action, outbound.action):
            self.warnings.append("Absence of a matching alert does not confirm normal service.")
        quality = {
            "timetable_resolved": True,
            "incoming_fresh": first.observed_at is not None
            and timedelta(0) <= now - first.observed_at <= timedelta(minutes=15),
            "onward_fresh": second.observed_at is not None
            and timedelta(0) <= now - second.observed_at <= timedelta(minutes=15),
            "bulletin_fresh": fresh,
            "bulletin_complete": feed.complete if feed else False,
            "bulletin_observed_at": feed.observed_at if feed else None,
        }
        return Assessment(
            req.mode,
            now,
            {"request": query, "incoming": first.details(), "onward": second.details()},
            connection,
            {"incoming": inbound, "onward": outbound},
            {},
            {},
            recovery,
            quality,
            [connection.explanation],
            self.warnings,
            {},
        )


def assess(
    request: AssessmentRequest,
    *,
    railway: RailClient | None = None,
    weather: Weather | None = None,
    history: History | None = None,
    bulletin: Bulletin | None = None,
) -> Assessment:
    """Evaluate at the request's injected instant.

    An optional normalized bulletin may supply independently verified boundaries or skipped
    stops. Simulation ignores every external dependency, including any supplied bulletin.
    """
    req = request
    if req.mode == "simulation":
        simulation = Simulation(req)
        session = _Session(req, simulation)
        result = session.run()
        weather = simulation
        history = simulation
        calls, remaining, exhausted = 0, None, False
        result.warnings.append("Simulation only. All journey evidence is fictional.")
    else:
        if railway is None:
            raise ValueError("Live assessment requires an explicit railway client")
        session = _Session(req, LiveRail(railway, req.evaluated_at))
        with railway.assessment_budget(req.budget) as initial:
            result = session.run(bulletin)
            calls = railway.calls - initial
            remaining = railway.remaining
            exhausted = railway.exhausted
        if exhausted:
            result.warnings.append(
                "Railway request allowance exhausted. Some checks may be unavailable."
            )
    result.provider_usage.update(
        railway_attempts=calls,
        railway_budget=req.budget,
        railway_remaining=remaining,
        railway_exhausted=exhausted,
    )
    weather_start = getattr(weather, "calls", None)
    if session.resolved is not None:
        first, second = session.resolved
        assert result.connection.arrival_estimated_at is not None
        result.weather.update(_weather(req, weather, result.connection.arrival_estimated_at))
        result.historical.update(_history(req, history, first, second))
        if not result.weather["available"]:
            result.warnings.append("No usable transfer weather forecast.")
        if not result.historical["available"]:
            result.warnings.append("No applicable historical sample.")
    if (
        weather is None
        or req.mode == "simulation"
        or req.coordinates is None
        or session.resolved is None
    ):
        result.provider_usage["weather_attempts"] = 0
    else:
        weather_end = getattr(weather, "calls", None)
        result.provider_usage["weather_attempts"] = (
            weather_end - weather_start
            if type(weather_end) is int and type(weather_start) is int
            else None
        )
    return result
