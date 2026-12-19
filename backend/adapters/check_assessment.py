"""Inspect a unified transfer assessment. Live access always requires --live."""

import argparse
import getpass
import json
import os
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

from backend.application.assessment import assess
from backend.application.simulation import SCENARIOS, scenario_request
from backend.domain.assessment import AssessmentRequest
from backend.domain.weather import IST, Coordinates

from .historical_store import HistoricalStore
from .open_meteo import OpenMeteoClient
from .rail_client import RailClient


def _now() -> datetime:
    return datetime.now(IST)


def main(clock: Callable[[], datetime] = _now) -> None:
    """Print strict JSON for an offline example or an explicitly requested live assessment."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--simulate", choices=SCENARIOS, help="Run an offline fictional example")
    modes.add_argument("--live", action="store_true", help="Enable live provider access")
    for flag in ("incoming", "incoming-from", "transfer", "onward", "destination"):
        parser.add_argument("--" + flag)
    for flag in ("incoming-date", "onward-date", "incoming-origin-date", "onward-origin-date"):
        parser.add_argument("--" + flag, type=date.fromisoformat, metavar="YYYY-MM-DD")
    parser.add_argument("--transfer-minutes", type=int, default=15)
    parser.add_argument("--latitude", type=float)
    parser.add_argument("--longitude", type=float)
    parser.add_argument("--historical-aggregate", type=Path)
    parser.add_argument("--search-hours", type=int, default=24)
    parser.add_argument("--max-results", type=int, default=3)
    parser.add_argument("--budget", type=int, default=8, help="Railway network attempts")
    args = parser.parse_args()
    try:
        if args.simulate:
            request = replace(
                scenario_request(args.simulate),
                transfer_minutes=args.transfer_minutes,
                search_hours=args.search_hours,
                max_results=args.max_results,
                budget=args.budget,
            )
            result = assess(request)
        else:
            if (args.latitude is None) != (args.longitude is None):
                parser.error("Provide both latitude and longitude")
            coordinates = (
                Coordinates(args.latitude, args.longitude) if args.latitude is not None else None
            )
            request = AssessmentRequest(
                mode="live",
                incoming=args.incoming,
                incoming_from=args.incoming_from,
                incoming_date=args.incoming_date,
                onward=args.onward,
                onward_date=args.onward_date,
                transfer=args.transfer,
                destination=args.destination,
                coordinates=coordinates,
                incoming_origin_date=args.incoming_origin_date,
                onward_origin_date=args.onward_origin_date,
                transfer_minutes=args.transfer_minutes,
                evaluated_at=clock(),
                search_hours=args.search_hours,
                max_results=args.max_results,
                budget=args.budget,
            )
            key = os.environ.get("RAILRADAR_API_KEY")
            if not key:
                if not sys.stdin.isatty():
                    parser.error("Run live mode interactively to enter the Railway API key")
                key = getpass.getpass("RailRadar API key (hidden): ").strip()
            client = RailClient(key, budget=max(1, request.budget))
            history = (
                HistoricalStore(args.historical_aggregate) if args.historical_aggregate else None
            )
            result = assess(
                request,
                railway=client,
                weather=OpenMeteoClient() if coordinates else None,
                history=history,
            )
    except (ValueError, OverflowError) as exc:
        parser.error(str(exc))
    json.dump(result.to_dict(), sys.stdout, indent=2, allow_nan=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
