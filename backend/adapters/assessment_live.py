"""Server-supplied dependencies for an explicitly enabled, restricted live invocation."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from threading import Event
from time import monotonic

from backend.application.assessment import History, Weather, assess
from backend.application.reconciliation import BlockHistory
from backend.domain.assessment import Assessment, AssessmentRequest
from backend.domain.weather import Coordinates

from .api_errors import ApiError
from .execution import Execution, Outcome
from .quota import LocalQuota, Quota
from .rail_client import RailClient, RailError


@dataclass(frozen=True, kw_only=True)
class LiveProviders:
    """One trusted configuration and account, with a fresh execution per invocation.

    Factories may return warm clients for the same configuration. Replace this
    service and its clients on configuration or account rotation. The default
    coordinator is local to this object and cannot authorize public access.
    """

    railway_factory: Callable[[], RailClient]
    stations: Mapping[str, Coordinates] = field(default_factory=dict)
    weather_factory: Callable[[], Weather] | None = None
    history_factory: Callable[[], History] | None = None
    clock: Callable[[], float] = monotonic
    seconds: float = 28
    reserve: float = 4
    optional_minimum: float = 0.25
    budget: int = 8
    quota: Quota | None = None
    blocks: BlockHistory = field(default_factory=BlockHistory)
    _coordinator_failed: Event = field(default_factory=Event, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.quota is None:
            object.__setattr__(self, "quota", LocalQuota(clock=self.clock))
        if type(self.budget) is not int or not 0 <= self.budget <= 8:
            raise ValueError("Invalid restricted railway budget")

    def __call__(self, request: AssessmentRequest, *, runtime: object = None) -> Assessment:
        """Resolve private dependencies only after validation and server authorization."""
        if request.mode != "live":
            raise ValueError("Live requests only")
        execution = Execution(
            clock=self.clock,
            seconds=self.seconds,
            reserve=self.reserve,
            optional_minimum=self.optional_minimum,
            budget=self.budget,
            runtime=runtime,
            quota=self.quota,
            coordinator_failed=self._coordinator_failed,
        )
        try:
            if not execution.remaining:
                execution.record("railway", Outcome.DEADLINE)
                raise ApiError("ASSESSMENT_DEADLINE_EXCEEDED")
            try:
                railway = self.railway_factory()
                if not isinstance(railway, RailClient):
                    raise ValueError
            except (OSError, ValueError, RuntimeError, KeyError, RailError):
                execution.record("railway", Outcome.NOT_CONFIGURED)
                raise ApiError("RAILWAY_UNAVAILABLE") from None
            return assess(
                replace(request, coordinates=self.stations.get(request.transfer)),
                railway=railway,
                execution=execution,
                blocks=self.blocks,
                weather_factory=self.weather_factory,
                history_factory=self.history_factory,
            )
        finally:
            execution.report()
