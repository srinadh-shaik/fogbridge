"""Inspect a local schedule aggregate or an explicitly synthetic transfer example."""

import argparse
import json
import sys
from dataclasses import asdict
from datetime import date, datetime, time, timedelta
from pathlib import Path

from backend.domain.historical import IST, Evidence, Sample, Schedule, StopEvent

from .build_historical import schedule_arguments, schedule_from
from .historical_store import SOURCE, HistoricalStore


def _synthetic(schedule: Schedule) -> Evidence:
    def sample(train: str, clock: str, offset: int, delays: tuple[int, ...]) -> Sample:
        events = []
        for index, delay in enumerate(delays):
            day = date(2025, 1, 6) + timedelta(days=index + offset)
            scheduled = datetime.combine(day, time.fromisoformat(clock), IST)
            events.append(
                StopEvent(
                    train,
                    schedule.station,
                    day,
                    1,
                    "completed",
                    scheduled,
                    scheduled + timedelta(minutes=delay),
                    delay,
                )
            )
        return Sample(tuple(events), {})

    return Evidence(
        schedule,
        datetime(2025, 1, 15, tzinfo=IST),
        sample(schedule.incoming, schedule.arrival, 0, (-5, 0, 100)),
        sample(schedule.onward, schedule.departure, schedule.day_offset, (0, 20, 0)),
    )


def main() -> None:
    """Print descriptive historical evidence with recomputed threshold and transfer margins."""
    parser = argparse.ArgumentParser(description=__doc__)
    schedule_arguments(parser)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--aggregate", type=Path)
    source.add_argument("--synthetic", action="store_true", help="Use three fictional observations")
    parser.add_argument("--transfer-minutes", type=int, default=15)
    parser.add_argument(
        "--threshold", type=float, help="Defaults to scheduled gap less transfer time"
    )
    args = parser.parse_args()
    try:
        schedule = schedule_from(args)
        if args.synthetic:
            evidence = _synthetic(schedule)
            generated = None
        else:
            evidence, generated = HistoricalStore(args.aggregate).load(schedule)
        report = evidence.report(args.transfer_minutes, args.threshold)
    except (OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))
    json.dump(
        {
            "source": "FogBridge synthetic example" if args.synthetic else SOURCE,
            "synthetic": args.synthetic,
            "generated_at": generated.isoformat() if generated else None,
            "as_of": evidence.as_of.isoformat(),
            "timezone": IST.key,
            "schedule": asdict(schedule),
            **report,
        },
        sys.stdout,
        indent=2,
        allow_nan=False,
    )
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
