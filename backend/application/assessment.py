"""Coordinate railway, weather and historical evidence for a single two-train assessment."""

from collections.abc import Callable
from dataclasses import asdict
from datetime import date, datetime, timedelta
from typing import Protocol

from backend.adapters.assessment_rail import LiveRail
from backend.adapters.execution import Execution, Outcome
from backend.adapters.historical_store import SOURCE
from backend.adapters.open_meteo import OpenMeteoClient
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

from .reconciliation import BlockHistory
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


def _history(
    req: AssessmentRequest, provider: History | None, a: Leg, b: Leg, execution: Execution | None
) -> dict:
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
        if execution and not execution.can_start_optional:
            return {"available": False, "reason": "CHECK_SKIPPED_DEADLINE"}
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
    except (OSError, ValueError, TypeError, OverflowError, AttributeError, RuntimeError, KeyError):
        return {"available": False, "reason": "HISTORY_UNAVAILABLE"}


def _weather(
    req: AssessmentRequest, provider: Weather | None, target: datetime, execution: Execution | None
) -> dict:
    if req.coordinates is None:
        return {"available": False, "reason": "NO_COORDINATES"}
    if provider is not None:
        try:
            station = StationLocation(req.transfer, req.coordinates)
            if execution and not execution.can_start_optional:
                execution.record("weather", Outcome.DEADLINE)
                return {"available": False, "reason": "CHECK_SKIPPED_DEADLINE"}
            if isinstance(provider, OpenMeteoClient):
                weather = provider.assess(station, target, execution=execution)
            else:
                weather = provider.assess(station, target)
            if (
                weather.station == station
                and weather.arrival_estimated_at == target
                and weather.simulated == (req.mode == "simulation")
            ):
                return weather_report(weather)
        except (
            OSError,
            ValueError,
            OverflowError,
            AttributeError,
            TypeError,
            RuntimeError,
            KeyError,
        ):
            pass
    return {
        "available": False,
        "reason": "WEATHER_UNAVAILABLE",
        "requested_coordinates": asdict(req.coordinates),
    }


class _Session:
    """Memoize even failed timetable reads for the duration of one assessment."""

    def __init__(
        self, req: AssessmentRequest, rail: Railway, blocks: BlockHistory | None = None
    ) -> None:
        self.blocks = blocks
        self.execution = rail.execution if isinstance(rail, LiveRail) else None
        self.failure: Outcome | None = None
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
            except (RailError, OSError, ValueError, OverflowError) as exc:
                if self.resolved is None and self.failure is None:
                    self.failure = exc.cause if isinstance(exc, RailError) else Outcome.UNAVAILABLE
                self.tables[key] = None
                self.warnings.append(f"Timetable unavailable for {src} to {dst} on {day}.")
        return self.tables[key]

    def reconcile(self, timing: Timing, feed: Bulletin | None) -> Timing:
        """Use only corroborated evidence after a previously verified operational block."""
        if self.blocks is None or not isinstance(self.rail, LiveRail):
            return timing
        now = self.req.evaluated_at
        result = self.blocks.reconcile(timing, feed, now)
        if result.issue == "DISRUPTION_UNRESOLVED" or disruption(result, feed, now).blocked:
            self.rail.client.invalidate_run(timing.leg, self.rail.execution)
        return result

    def recover(
        self,
        first: Timing,
        second: Timing,
        inbound: Impact,
        feed: Bulletin | None,
        connection: Connection,
    ) -> Recovery:
        if self.execution and (inbound.blocked or not connection.search_needed):
            self.execution.record("recovery", Outcome.NOT_REQUESTED)
        if inbound.blocked:
            return Recovery("REPLAN_FROM_ORIGIN")
        if not connection.search_needed or connection.ready_at is None:
            return Recovery()
        if self.execution and not self.execution.can_start_optional:
            self.execution.record("recovery", Outcome.DEADLINE)
            return Recovery("PARTIAL_SEARCH")
        req = self.req
        start = max(req.evaluated_at, connection.ready_at)
        search = Search(
            req, first, second, inbound, feed, start, start + timedelta(hours=req.search_hours)
        )
        result = Recovery()
        rows = []
        for day in search.dates:
            if self.execution and not self.execution.can_start_optional:
                self.execution.record("recovery", Outcome.DEADLINE)
                result.status = "PARTIAL_SEARCH"
                break
            services = self.timetable(req.transfer, req.destination, day)
            if services is None:
                result.status = "PARTIAL_SEARCH"
            else:
                rows.extend((day, leg) for leg in services)
        options = search.screen_candidates(rows, result)
        if self.blocks and feed and feed.alerts:
            # Remember confirmed exclusions even when the run never reaches the shortlist.
            blocked = {
                (row.get("train"), row.get("origin_date"))
                for row in result.excluded
                if row["reason"] in ("CANCELLED", "SEGMENT_BLOCKED")
            }
            for _, leg in rows:
                if (leg.train_uid, leg.service_date) in blocked:
                    self.reconcile(Timing(leg), feed)
        checked = {}
        for leg in search.shortlist(options):
            key = leg.train_uid, leg.service_date
            if self.execution and not self.execution.can_start_optional:
                self.execution.record("tracking", Outcome.DEADLINE)
                checked[key] = Timing(leg, issue="CHECK_SKIPPED_DEADLINE")
            else:
                checked[key] = self.rail.timing(leg)
        if self.execution and len(checked) < len(options):
            self.execution.record("shortlist", Outcome.DISABLED)
        search.finish(
            [
                self.reconcile(checked.get((t.leg.train_uid, t.leg.service_date), t), feed)
                for t in options
            ],
            result,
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
            (self.timetable(req.transfer, req.destination, req.onward_date) or [])
            if self.failure is None
            else [],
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
                    "timetable_unavailable": self.failure is not None,
                    "timetable_failure": self.failure
                    if isinstance(self.rail, LiveRail) and self.rail.detailed
                    else None,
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
        first = self.reconcile(self.rail.timing(a), feed)
        second = self.reconcile(self.rail.timing(b), feed)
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
    execution: Execution | None = None,
    blocks: BlockHistory | None = None,
    weather_factory: Callable[[], Weather] | None = None,
    history_factory: Callable[[], History] | None = None,
) -> Assessment:
    """Evaluate at the request's injected instant.

    An optional normalized bulletin may supply independently verified boundaries or skipped
    stops. Simulation ignores every external dependency, including any supplied bulletin.
    """
    req = request
    if req.mode == "simulation":
        execution = None
        weather_factory = history_factory = None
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
        # CLI projections retain their legacy coarse issues. Restricted services supply
        # an explicit execution and can distinguish omissions from attempted failures.
        detailed = execution is not None
        execution = execution or Execution(budget=req.budget)
        execution.budget = min(execution.budget, req.budget, railway.attempt_limit)
        rail = LiveRail(railway, req.evaluated_at, execution, detailed=detailed)
        session = _Session(req, rail, blocks or railway.blocks)
        result = session.run(bulletin)
        calls = execution.railway_attempts
        remaining = railway.remaining
        exhausted = calls >= execution.budget
        if any(op.outcome == Outcome.BUDGET for op in execution.operations):
            result.warnings.append("Railway request allowance exhausted. Some checks were skipped.")
    result.provider_usage.update(
        railway_attempts=calls,
        railway_budget=execution.budget if execution else req.budget,
        railway_remaining=remaining,
        railway_exhausted=exhausted,
        weather_attempts=0,
    )
    if session.resolved is None:
        if execution:
            for name in ("bulletin", "tracking", "recovery", "weather", "history"):
                execution.record(name, Outcome.NOT_REQUESTED)
        return result

    first, second = session.resolved
    target = result.connection.arrival_estimated_at
    assert target is not None
    # Optional factories may do local I/O. Defer even construction until after recovery.
    if (
        execution
        and req.coordinates is not None
        and weather_factory
        and execution.can_start_optional
    ):
        try:
            weather = weather_factory()
        except (OSError, ValueError, RuntimeError, KeyError):
            execution.record("weather_factory", Outcome.UNAVAILABLE)
    if execution and req.coordinates is not None and not execution.can_start_optional:
        execution.record("weather", Outcome.DEADLINE)
        result.weather.update(available=False, reason="CHECK_SKIPPED_DEADLINE")
    else:
        result.weather.update(_weather(req, weather, target, execution))
        if execution and (weather is None or req.coordinates is None):
            execution.record("weather", Outcome.NOT_CONFIGURED)
        elif execution and not isinstance(weather, OpenMeteoClient):
            execution.record(
                "weather", Outcome.SUCCESS if result.weather["available"] else Outcome.UNAVAILABLE
            )
    if execution:
        result.provider_usage["weather_attempts"] = execution.weather_attempts
    if execution and history_factory and execution.can_start_optional:
        try:
            history = history_factory()
        except (OSError, ValueError, RuntimeError, KeyError):
            execution.record("history_factory", Outcome.UNAVAILABLE)
    if execution and not execution.can_start_optional:
        result.historical.update(available=False, reason="CHECK_SKIPPED_DEADLINE")
    else:
        result.historical.update(_history(req, history, first, second, execution))
    if execution:
        if result.historical.get("reason") == "CHECK_SKIPPED_DEADLINE":
            execution.record("history", Outcome.DEADLINE)
        elif history is None:
            execution.record("history", Outcome.NOT_CONFIGURED)
        else:
            execution.record(
                "history",
                Outcome.SUCCESS if result.historical["available"] else Outcome.UNAVAILABLE,
            )
    if not result.weather["available"]:
        result.warnings.append("No usable transfer weather forecast.")
    if not result.historical["available"]:
        result.warnings.append("No applicable historical sample.")
    return result
