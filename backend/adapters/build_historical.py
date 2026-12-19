"""Preprocess complete, cached Hugging Face filter responses without contacting the provider."""

import argparse
import json
import sys
from collections import Counter
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode

from backend.domain.historical import Evidence, Sample, Schedule, StopEvent, select_sample
from backend.domain.models import _assert_aware

from .historical_store import CONFIG, DATASET, QUERY_LENGTH, SPLIT, HistoricalStore, read_json


def cache_name(train: str, station: str) -> str:
    """Recreate the offline research cache key including query parameter order."""
    query = urlencode(
        {
            "dataset": DATASET,
            "config": CONFIG,
            "split": SPLIT,
            "length": QUERY_LENGTH,
            "where": f"\"train_number\"='{train}' AND \"station_code\"='{station}'",
        }
    )
    url = "https://datasets-server.huggingface.co/filter?" + query
    return sha256(url.encode()).hexdigest() + ".json"


def _rows(doc: dict) -> list:
    rows = doc.get("rows")
    total = doc.get("num_rows_total")
    page = doc.get("num_rows_per_page", QUERY_LENGTH)
    if (
        doc.get("partial") is not False
        or not isinstance(rows, list)
        or type(total) is not int
        or total != len(rows)
        or type(page) is not int
        or not total <= page <= QUERY_LENGTH
        or page < 1
    ):
        raise ValueError("Incomplete or invalid historical query")
    # Viewer envelopes omit dataset identity. The exact cache key binds the query.
    for name, expected in (("dataset", DATASET), ("config", CONFIG), ("split", SPLIT)):
        if doc.get(name, expected) != expected:
            raise ValueError("Unexpected historical source")
    if "features" in doc:
        features = doc["features"]
        if not isinstance(features, list) or not all(isinstance(f, dict) for f in features):
            raise ValueError("Invalid historical feature metadata")
        required = {"train_number", "start_date", "station_code", "seq", "status", "run_quality"}
        for event in ("arrival", "departure"):
            required.update(
                (f"scheduled_{event}", f"actual_{event}", f"{event}_reported", f"{event}_delay_min")
            )
        names = [f.get("name") for f in features]
        if (
            not all(isinstance(n, str) for n in names)
            or len(set(names)) != len(names)
            or not required.issubset(names)
        ):
            raise ValueError("Missing or ambiguous historical features")
    return rows


def _timestamp(raw: object) -> datetime:
    if not isinstance(raw, str):
        raise ValueError("missing_timestamp")
    try:
        stamp = datetime.fromisoformat(raw)
        _assert_aware(stamp, "event")
        return stamp
    except ValueError:
        raise ValueError("invalid_timestamp") from None


def _event(row: dict, role: str) -> StopEvent:
    # The two report flags are independent. A departure cannot stand in for an arrival.
    if row.get(f"{role}_reported") is not True:
        raise ValueError("unreported")
    try:
        start = date.fromisoformat(row.get("start_date", ""))
    except (TypeError, ValueError):
        raise ValueError("invalid_start_date") from None
    quality = row.get("run_quality")
    if type(quality) not in (int, float) or not 0 <= quality <= 1:
        raise ValueError("invalid_run_quality")
    status = row.get("status")
    if not isinstance(status, str):
        raise ValueError("invalid_status")
    delay = row.get(f"{role}_delay_min")
    if delay is None:
        raise ValueError("invalid_delay")
    return StopEvent(
        row["train_number"],
        row["station_code"],
        start,
        row.get("seq", -1),
        status.strip().lower().replace(" ", "_"),
        _timestamp(row.get(f"scheduled_{role}")),
        _timestamp(row.get(f"actual_{role}")),
        delay,
    )


def normalize(doc: dict, schedule: Schedule, as_of: datetime, *, incoming: bool) -> Sample:
    """Validate a complete viewer envelope and account for each rejected event."""
    number = schedule.incoming if incoming else schedule.onward
    role = "arrival" if incoming else "departure"
    rejected: Counter[str] = Counter()
    events = []
    for item in _rows(doc):
        if not isinstance(item, dict) or not isinstance(item.get("row"), dict):
            rejected["invalid_row"] += 1
            continue
        if item.get("truncated_cells", []) != []:
            raise ValueError("Truncated historical response")
        row = item["row"]
        if row.get("train_number") != number or row.get("station_code") != schedule.station:
            raise ValueError("Rows do not match the historical query")
        try:
            events.append(_event(row, role))
        except ValueError as exc:
            rejected[str(exc)] += 1
        except OverflowError:
            rejected["invalid_timestamp"] += 1
    return select_sample(events, schedule, as_of, incoming=incoming, rejected=rejected)


def build(cache: Path, schedule: Schedule, as_of: datetime) -> Evidence:
    """Read precisely the two requested cached queries and construct offline evidence."""
    _assert_aware(as_of, "as_of")

    def sample(number: str, incoming: bool) -> Sample:
        path = cache / cache_name(number, schedule.station)
        return normalize(read_json(path), schedule, as_of, incoming=incoming)

    return Evidence(
        schedule, as_of, sample(schedule.incoming, True), sample(schedule.onward, False)
    )


def schedule_arguments(parser: argparse.ArgumentParser) -> None:
    """Define the shared exact schedule identity for preprocessing and diagnostics."""
    parser.add_argument("--incoming", required=True)
    parser.add_argument("--onward", required=True)
    parser.add_argument("--station", required=True, type=str.upper)
    parser.add_argument("--arrival", required=True, help="Scheduled arrival HH:MM IST")
    parser.add_argument("--departure", required=True, help="Scheduled departure HH:MM IST")
    parser.add_argument("--day-offset", type=int, default=0, help="1 for next-day departures")


def schedule_from(args: argparse.Namespace) -> Schedule:
    """Validate the CLI schedule without converting train identifiers to integers."""
    return Schedule(
        args.incoming, args.onward, args.station, args.arrival, args.departure, args.day_offset
    )


def main() -> None:
    """Generate one schedule aggregate without modifying any source file."""
    parser = argparse.ArgumentParser(description=__doc__)
    schedule_arguments(parser)
    parser.add_argument("--cache-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--as-of", required=True, type=datetime.fromisoformat)
    args = parser.parse_args()
    try:
        if args.output.resolve().is_relative_to(args.cache_dir.resolve()):
            parser.error("Choose an output outside the source cache")
        evidence = build(args.cache_dir, schedule_from(args), args.as_of)
        HistoricalStore(args.output).save(evidence)
    except (ValueError, OSError, RecursionError, OverflowError) as exc:
        parser.error(str(exc))
    json.dump(
        {
            "incoming": evidence.incoming.counts,
            "onward": evidence.onward.counts,
            "pairs": len(evidence.gaps()),
        },
        sys.stdout,
        indent=2,
    )
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
