"""Run an Open-Meteo diagnostic or an explicitly offline fog simulation."""

import argparse
import json
import sys
from dataclasses import asdict
from datetime import datetime

from backend.domain.weather import Coordinates, StationLocation, WeatherAssessment, simulate_fog

from .open_meteo import OpenMeteoClient


def _report(result: WeatherAssessment, calls: int) -> dict[str, object]:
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
        "calls": calls,
    }


def main() -> None:
    """Print a single station forecast as JSON. Simulation requires no network."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--station", required=True)
    parser.add_argument("--latitude", type=float, required=True)
    parser.add_argument("--longitude", type=float, required=True)
    parser.add_argument("--at", required=True, help="Estimated arrival in ISO 8601 with UTC offset")
    parser.add_argument("--simulate-fog", action="store_true", help="Use offline synthetic fog")
    args = parser.parse_args()
    try:
        station = StationLocation(args.station, Coordinates(args.latitude, args.longitude))
        target = datetime.fromisoformat(args.at)
        if target.utcoffset() is None:
            parser.error("--at requires a UTC offset")
        if args.simulate_fog:
            result = simulate_fog(station, target)
            calls = 0
        else:
            client = OpenMeteoClient()
            result = client.assess(station, target)
            calls = client.calls
    except (ValueError, OverflowError):
        parser.error("Check station, coordinates and arrival timestamp")
    json.dump(_report(result, calls), sys.stdout, indent=2, allow_nan=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
