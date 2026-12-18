"""Inspect a local schedule aggregate or an explicitly synthetic transfer example."""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from backend.application.simulation import synthetic_history
from backend.domain.historical import IST

from .build_historical import schedule_arguments, schedule_from
from .historical_store import SOURCE, HistoricalStore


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
            evidence = synthetic_history(schedule)
            generated = None
        else:
            evidence, generated = HistoricalStore(args.aggregate).load(schedule)
        report = evidence.assessment_report(args.transfer_minutes, args.threshold)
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
