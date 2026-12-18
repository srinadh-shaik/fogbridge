"""Opt-in one-request diagnostic. Never prints the key or raw payload."""

import argparse
import getpass
import json
import os
import sys
from datetime import date

from backend.adapters.rail_client import RailClient, RailError


def main() -> None:
    """Check one live run, one static schedule or one station pair."""
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--live", metavar="TRAIN")
    modes.add_argument("--schedule", metavar="TRAIN")
    modes.add_argument("--between", nargs=3, metavar=("FROM", "TO", "BOARDING_DATE"))
    parser.add_argument("--origin-date", type=date.fromisoformat)
    args = parser.parse_args()
    if args.origin_date and not args.live:
        parser.error("--origin-date is only for --live")
    key = os.environ.get("RAILRADAR_API_KEY")
    if not key:
        if not sys.stdin.isatty():
            raise SystemExit("Run in an interactive terminal")
        key = getpass.getpass("RailRadar API key (hidden): ").strip()
    output: dict = {}
    try:
        client = RailClient(key, budget=1)
        if args.live:
            data = client.live(args.live, args.origin_date)
            output = {
                k: data.get(k)
                for k in ("trainNumber", "startDate", "status", "lastUpdatedAt", "isLive")
            }
        elif args.schedule:
            output = {"halts": len(client.schedule(args.schedule)["route"])}
        else:
            a, b, d = args.between
            legs = client.between(a, b, date.fromisoformat(d))
            output = {
                "scheduled_only": True,
                "count": len(legs),
                "options": [
                    {
                        "train": leg.train_uid,
                        "origin_date": leg.service_date,
                        "departure": leg.departure_scheduled_at.isoformat(),
                        "arrival": leg.arrival_scheduled_at.isoformat(),
                    }
                    for leg in legs[:3]
                ],
            }
    except RailError as e:
        raise SystemExit(str(e)) from None
    except ValueError:
        raise SystemExit("Check date, train, station or key format") from None
    json.dump(dict(output, calls=client.calls, remaining=client.remaining), sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
