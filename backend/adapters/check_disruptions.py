"""Screen several explicit run identities with one shared request."""

import argparse
import getpass
import json
import os
import sys
from datetime import date, datetime

from backend.domain.disruptions import screen

from .rail_alerts import parse_bulletin
from .rail_client import IST, RailClient, RailError, _code, _number


def main() -> None:
    """Print selected run assessments and bulletin timestamp."""
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--leg",
        nargs=4,
        action="append",
        required=True,
        metavar=("TRAIN", "ORIGIN_DATE", "FROM", "TO"),
    )
    args = parser.parse_args()
    try:
        legs = [(_number(n), date.fromisoformat(d), _code(a), _code(b)) for n, d, a, b in args.leg]
        if any(a == b for _, _, a, b in legs):
            raise ValueError
    except ValueError:
        parser.error("Check train number, origin date and station pair")
    key = os.environ.get("RAILRADAR_API_KEY")
    if not key:
        if not sys.stdin.isatty():
            raise SystemExit("Run interactively")
        key = getpass.getpass("RailRadar API key (hidden): ").strip()
    try:
        client = RailClient(key, budget=1)
        feed = parse_bulletin(client.exceptions())
    except (RailError, ValueError) as error:
        raise SystemExit(f"Disruption status unknown. {error}") from None
    now = datetime.now(IST)
    results = []
    for n, d, a, b in legs:
        action, kinds = screen(feed, n, d, a, b, now=now)
        results.append(
            {
                "train": n,
                "origin_date": d.isoformat(),
                "segment": [a, b],
                "impact": action,
                "kinds": kinds,
            }
        )
    json.dump(
        {
            "bulletin_ist": feed.observed_at.astimezone(IST).isoformat(),
            "complete": feed.complete,
            "results": results,
            "calls": client.calls,
            "remaining": client.remaining,
        },
        sys.stdout,
        indent=2,
    )
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
