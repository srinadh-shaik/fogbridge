"""Run an Open-Meteo diagnostic or an explicitly offline fog simulation."""

import argparse
import json
import sys
from datetime import datetime

from backend.domain.weather import Coordinates, StationLocation, simulate_fog, weather_report

from .open_meteo import OpenMeteoClient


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
    json.dump(weather_report(result) | {"calls": calls}, sys.stdout, indent=2, allow_nan=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
