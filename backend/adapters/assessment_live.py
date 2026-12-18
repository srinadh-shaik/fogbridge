"""Server-supplied dependencies for an explicitly enabled, restricted live invocation."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace

from backend.application.assessment import History, Weather, assess
from backend.domain.assessment import Assessment, AssessmentRequest
from backend.domain.weather import Coordinates

from .rail_client import RailClient


@dataclass(frozen=True, kw_only=True)
class LiveProviders:
    """Bind trusted factories and an approved station registry to the assessment service.

    The railway factory must return a fresh client per invocation because its attempt
    counter is cumulative. A history provider selects approved evidence via load(schedule).
    No provider configuration comes from the passenger or the HTTP event.
    """

    railway_factory: Callable[[], RailClient]
    stations: Mapping[str, Coordinates] = field(default_factory=dict)
    weather_factory: Callable[[], Weather] | None = None
    history_factory: Callable[[], History] | None = None

    def __call__(self, request: AssessmentRequest) -> Assessment:
        """Create live dependencies after validation and apply server station metadata."""
        if request.mode != "live":
            raise ValueError("Live requests only")
        coordinates = self.stations.get(request.transfer)
        request = replace(request, coordinates=coordinates)
        railway = self.railway_factory()
        # Missing optional resources must leave the railway assessment usable.
        weather = None
        if coordinates is not None and self.weather_factory is not None:
            try:
                weather = self.weather_factory()
            except OSError:
                weather = None
        try:
            history = self.history_factory() if self.history_factory is not None else None
        except FileNotFoundError:
            history = None
        return assess(request, railway=railway, weather=weather, history=history)
