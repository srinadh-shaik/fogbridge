"""Discover two-train connections from historical schedules."""

import argparse
import json
from datetime import date, datetime, timedelta

from config import TRAINING_CUTOFF
from station_pairs import con
from train_discovery import discover_trains


def discover_connections(
    source: str,
    transfer: str,
    destination: str,
    boarding_date: date,
    transfer_minutes: int = 15,
) -> list[dict]:
    """Find historical connections with enough scheduled transfer time."""

    source = source.strip().upper()
    transfer = transfer.strip().upper()
    destination = destination.strip().upper()

    if len({source, transfer, destination}) != 3:
        raise ValueError("Choose three different stations.")

    if not 0 <= transfer_minutes <= 1440:
        raise ValueError("Invalid transfer duration.")

    incoming = discover_trains(
        source,
        transfer,
        boarding_date,
    )

    onward_cache = {}
    connections = []

    for first in incoming:
        arrival = datetime.fromisoformat(
            first["scheduled_arrival"]
        )

        latest = arrival + timedelta(hours=24)

        for onward_date in (
            arrival.date(),
            arrival.date() + timedelta(days=1),
        ):
            if onward_date >= TRAINING_CUTOFF.date():
                continue

            if onward_date not in onward_cache:
                onward_cache[onward_date] = discover_trains(
                    transfer,
                    destination,
                    onward_date,
                )

            for second in onward_cache[onward_date]:
                if first["train_number"] == second["train_number"]:
                    continue

                departure = datetime.fromisoformat(
                    second["scheduled_departure"]
                )

                if departure > latest:
                    continue

                gap = (
                    departure - arrival
                ).total_seconds() / 60

                margin = gap - transfer_minutes

                if gap <= 0 or margin <= 0:
                    continue

                connections.append(
                    {
                        "incoming": first,
                        "onward": second,
                        "transfer_station": transfer,
                        "scheduled_gap_minutes": gap,
                        "transfer_minutes": transfer_minutes,
                        "remaining_margin_minutes": margin,
                        "mode": "historical",
                    }
                )

    connections.sort(
        key=lambda item: (
            datetime.fromisoformat(
                item["onward"]["scheduled_arrival"]
            ),
            datetime.fromisoformat(
                item["onward"]["scheduled_arrival"]
            )
            - datetime.fromisoformat(
                item["incoming"]["scheduled_departure"]
            ),
            -item["remaining_margin_minutes"],
        )
    )

    return connections


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument("--from", dest="source", required=True)
    parser.add_argument("--via", required=True)
    parser.add_argument("--to", dest="destination", required=True)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    parser.add_argument("--transfer-minutes", type=int, default=15)

    args = parser.parse_args()

    try:
        results = discover_connections(
            args.source,
            args.via,
            args.destination,
            args.date,
            args.transfer_minutes,
        )

        print(
            json.dumps(
                {
                    "count": len(results),
                    "options": results[:10],
                },
                indent=2,
            )
        )

    finally:
        con.close()
