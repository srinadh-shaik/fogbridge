"""Discover historically recorded railway services."""

import argparse
import json
import re
from datetime import date
from zoneinfo import ZoneInfo

from config import TRAINING_CUTOFF
from station_pairs import con


def discover_trains(
    source: str,
    destination: str,
    boarding_date: date,
) -> list[dict]:
    """Find unambiguous historical services between two stations."""

    source = source.strip().upper()
    destination = destination.strip().upper()

    if not all(
        re.fullmatch(r"[A-Z0-9]{1,10}", code)
        for code in (source, destination)
    ):
        raise ValueError("Invalid station code.")

    if source == destination:
        raise ValueError("Choose different stations.")

    cutoff_date = TRAINING_CUTOFF.astimezone(
        ZoneInfo("Asia/Kolkata")
    ).date()

    if boarding_date >= cutoff_date:
        raise ValueError(
            "Choose a historical date before the training cutoff."
        )

    query = """
    WITH source_stops AS (
        SELECT *,
            COUNT(*) OVER (
                PARTITION BY train_number, start_date
            ) AS visits
        FROM departures
        WHERE station_code = ?
          AND scheduled_at < ?
          AND observed_at < ?
    ),
    target_stops AS (
        SELECT *,
            COUNT(*) OVER (
                PARTITION BY train_number, start_date
            ) AS visits
        FROM arrivals
        WHERE station_code = ?
          AND scheduled_at < ?
          AND observed_at < ?
    )
    SELECT
        a.train_number,
        a.start_date,
        a.scheduled_at,
        b.scheduled_at
    FROM source_stops a
    JOIN target_stops b
      ON a.train_number = b.train_number
     AND a.start_date = b.start_date
    WHERE a.seq < b.seq
      AND a.visits = 1
      AND b.visits = 1
      AND a.scheduled_at < b.scheduled_at
      AND a.observed_at <= b.observed_at
      AND CAST(a.scheduled_at AS DATE) = ?
    ORDER BY a.scheduled_at, a.train_number, a.start_date
    LIMIT 100
    """

    rows = con.execute(
        query,
        [
            source,
            TRAINING_CUTOFF,
            TRAINING_CUTOFF,
            destination,
            TRAINING_CUTOFF,
            TRAINING_CUTOFF,
            boarding_date,
        ],
    ).fetchall()

    return [
        {
            "train_number": row[0],
            "origin_date": row[1].isoformat(),
            "source": source,
            "destination": destination,
            "scheduled_departure": row[2].isoformat(),
            "scheduled_arrival": row[3].isoformat(),
            "duration_minutes": int(
                (row[3] - row[2]).total_seconds() / 60
            ),
            "mode": "historical",
        }
        for row in rows
    ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument("--from", dest="source", required=True)
    parser.add_argument("--to", dest="destination", required=True)
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        required=True,
    )

    args = parser.parse_args()

    try:
        results = discover_trains(
            args.source,
            args.destination,
            args.date,
        )

        print(json.dumps(results, indent=2))

    finally:
        con.close()
