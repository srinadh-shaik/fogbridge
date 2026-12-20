"""Synthetic regression checks for the selected-journey evidence boundary."""

from datetime import date, datetime, timedelta

from research_window import prior_rows

end = datetime.fromisoformat("2026-11-29T00:00:00+05:30")
early = end - timedelta(hours=2)
origin = date(2026, 11, 28)
previous = origin - timedelta(days=1)


def record(start: date, arrival: datetime) -> tuple:
    """Create the station-pair tuple shape used by the history endpoint."""
    return ("00123", start, *([None] * 9), early, arrival)


valid = record(previous, early)
rows = [
    valid,
    record(origin, early),
    record(previous, end),
    record(previous, end + timedelta(days=1)),
]
args = (rows, "2026-11-29", "2026-11-28")
assert prior_rows(*args, end + timedelta(days=2)) == ([valid], end)
assert prior_rows(*args, early) == ([], early)
print("Prior-run and cutoff checks passed")
