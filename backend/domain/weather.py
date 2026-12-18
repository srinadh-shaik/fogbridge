"""Station-area forecasts for passenger guidance. No effect on train times or risk scores."""

import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from .models import _assert_aware

IST = ZoneInfo("Asia/Kolkata")
MATCH_WINDOW = timedelta(minutes=30)


class Visibility(StrEnum):
    """FogBridge advisory thresholds, not official railway operating classifications."""

    GOOD = "GOOD"
    REDUCED = "REDUCED"
    LOW = "LOW"
    VERY_LOW = "VERY_LOW"
    EXTREMELY_LOW = "EXTREMELY_LOW"
    UNKNOWN = "UNKNOWN"


class Fog(StrEnum):
    """Explicit indication in a forecast weather code, independent of visibility."""

    FOG = "FOG"
    DEPOSITING_RIME_FOG = "DEPOSITING_RIME_FOG"
    NOT_INDICATED = "NOT_INDICATED"
    UNKNOWN = "UNKNOWN"


def classify_visibility(metres: object) -> Visibility:
    """Classify a nonnegative, finite distance in metres for passenger guidance."""
    if not isinstance(metres, (float, int)) or isinstance(metres, bool):
        return Visibility.UNKNOWN
    if not 0 <= metres < float("inf"):
        return Visibility.UNKNOWN
    if metres > 5000:
        return Visibility.GOOD
    if metres >= 1000:
        return Visibility.REDUCED
    if metres >= 500:
        return Visibility.LOW
    if metres >= 200:
        return Visibility.VERY_LOW
    return Visibility.EXTREMELY_LOW


def classify_fog(code: object) -> Fog:
    """Read WMO present weather codes without inferring fog from visibility alone."""
    if type(code) is not int or not 0 <= code <= 99:
        return Fog.UNKNOWN
    if code == 45:
        return Fog.FOG
    if code == 48:
        return Fog.DEPOSITING_RIME_FOG
    return Fog.NOT_INDICATED


@dataclass(frozen=True, slots=True)
class Coordinates:
    """Geographic coordinates in decimal degrees for a station or forecast grid point."""

    latitude: float
    longitude: float

    def __post_init__(self) -> None:
        for value, limit in ((self.latitude, 90), (self.longitude, 180)):
            if type(value) not in (int, float) or not -limit <= value <= limit:
                raise ValueError("Invalid geographic coordinates")


@dataclass(frozen=True, slots=True)
class StationLocation:
    """Station metadata supplied by the caller, independent of the weather grid."""

    code: str
    coordinates: Coordinates

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not re.fullmatch(r"[A-Za-z0-9]{1,10}", self.code):
            raise ValueError("Invalid station code")
        object.__setattr__(self, "code", self.code.upper())


@dataclass(frozen=True, slots=True)
class HourlyForecast:
    """One forecast hour. Unusable measurements are independently marked missing."""

    forecast_estimated_at: datetime
    visibility_metres: float | None
    weather_code: int | None

    def __post_init__(self) -> None:
        _assert_aware(self.forecast_estimated_at, "forecast_estimated_at")
        local = self.forecast_estimated_at.astimezone(IST)
        if local.minute or local.second or local.microsecond:
            raise ValueError("Expected a whole forecast hour in India")
        object.__setattr__(self, "forecast_estimated_at", local)
        if classify_visibility(self.visibility_metres) == Visibility.UNKNOWN:
            object.__setattr__(self, "visibility_metres", None)
        if classify_fog(self.weather_code) == Fog.UNKNOWN:
            object.__setattr__(self, "weather_code", None)

    @property
    def available(self) -> bool:
        """Either measurement alone is useful, including zero visibility or code zero."""
        return self.visibility_metres is not None or self.weather_code is not None


@dataclass(frozen=True, slots=True)
class ForecastSeries:
    """Immutable hourly forecasts for one grid point. observed_at records retrieval."""

    grid: Coordinates
    observed_at: datetime
    hours: tuple[HourlyForecast, ...]

    def __post_init__(self) -> None:
        _assert_aware(self.observed_at, "observed_at")
        object.__setattr__(self, "hours", tuple(self.hours))
        if len({hour.forecast_estimated_at for hour in self.hours}) != len(self.hours):
            raise ValueError("Duplicate forecast hour")

    def nearest(
        self, arrival_estimated_at: datetime, max_difference: timedelta = MATCH_WINDOW
    ) -> HourlyForecast | None:
        """Match the nearest usable hour within the inclusive window, preferring earlier ties."""
        _assert_aware(arrival_estimated_at, "arrival_estimated_at")
        if max_difference < timedelta(0):
            raise ValueError("Negative forecast window")
        target = arrival_estimated_at.astimezone(IST)
        match = min(
            (hour for hour in self.hours if hour.available),
            key=lambda h: (abs(h.forecast_estimated_at - target), h.forecast_estimated_at),
            default=None,
        )
        if match and abs(match.forecast_estimated_at - target) <= max_difference:
            return match
        return None


@dataclass(frozen=True, slots=True)
class WeatherAssessment:
    """A passenger forecast with provenance, or an explicit gap in weather coverage."""

    station: StationLocation
    arrival_estimated_at: datetime
    source: str
    forecast: HourlyForecast | None = None
    grid: Coordinates | None = None
    observed_at: datetime | None = None
    simulated: bool = False
    error: str | None = None

    def __post_init__(self) -> None:
        _assert_aware(self.arrival_estimated_at, "arrival_estimated_at")
        if self.observed_at is not None:
            _assert_aware(self.observed_at, "observed_at")

    @property
    def available(self) -> bool:
        """At least one weather measurement is usable for this arrival."""
        return self.forecast is not None and self.forecast.available

    @property
    def visibility_category(self) -> Visibility:
        """Return the advisory band for the selected visibility."""
        return classify_visibility(self.forecast.visibility_metres if self.forecast else None)

    @property
    def fog_indication(self) -> Fog:
        """Return the explicit forecast indication or unknown for missing codes."""
        return classify_fog(self.forecast.weather_code if self.forecast else None)

    @property
    def advisory(self) -> str:
        """Describe forecast evidence separately from railway operations."""
        station = self.station.code
        label = "Simulated forecast" if self.simulated else "Forecast"
        if not self.available or self.forecast is None:
            return f"{label} unavailable near {station} for your transfer. Monitor railway updates."
        hour = self.forecast
        text = f"{label} near {station} for {hour.forecast_estimated_at:%Y-%m-%d %H:%M} IST."
        if hour.visibility_metres is None:
            text += " Visibility unavailable."
        else:
            band = self.visibility_category.lower().replace("_", " ")
            text += f" {band.capitalize()} visibility ({hour.visibility_metres} m)."
        if self.fog_indication == Fog.FOG:
            text += " Fog is forecast."
        elif self.fog_indication == Fog.DEPOSITING_RIME_FOG:
            text += " Depositing rime fog is forecast."
        return text + " Monitor railway updates."


def simulate_fog(station: StationLocation, arrival_estimated_at: datetime) -> WeatherAssessment:
    """Build an explicitly synthetic scenario without claiming a provider retrieval."""
    _assert_aware(arrival_estimated_at, "arrival_estimated_at")
    target = arrival_estimated_at.astimezone(IST)
    hour = target.replace(minute=0, second=0, microsecond=0)
    if target - hour > MATCH_WINDOW:
        hour += timedelta(hours=1)
    return WeatherAssessment(
        station, target, "FogBridge simulation", HourlyForecast(hour, 150, 45), simulated=True
    )


def weather_report(result: WeatherAssessment) -> dict[str, object]:
    """Project only normalized passenger weather fields into a serializable report."""
    hour = result.forecast
    return {
        "station": result.station.code,
        "arrival_estimated_at": result.arrival_estimated_at.isoformat(),
        "forecast_time": hour.forecast_estimated_at.isoformat() if hour else None,
        "retrieved_at": result.observed_at.isoformat() if result.observed_at else None,
        "requested_coordinates": asdict(result.station.coordinates),
        "grid_coordinates": asdict(result.grid) if result.grid else None,
        "visibility_metres": hour.visibility_metres if hour else None,
        "weather_code": hour.weather_code if hour else None,
        "visibility_category": result.visibility_category,
        "fog_indication": result.fog_indication,
        "advisory": result.advisory,
        "source": result.source,
        "available": result.available,
        "simulated": result.simulated,
        "error": result.error,
    }
