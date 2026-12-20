"""Limit a selected trip's experimental prediction to earlier completed observations."""

from datetime import date, datetime, time

from backend.domain.weather import IST


def prior_rows(rows: list, before: str, origin: str, cutoff: datetime) -> tuple[list, datetime]:
    """Exclude the selected run and both time boundaries, including overnight journeys."""
    board = date.fromisoformat(before)
    start = date.fromisoformat(origin)
    if start > board:
        raise ValueError("Origin date follows boarding")
    limit = min(cutoff, datetime.combine(board, time.min, tzinfo=IST))
    eligible = [row for row in rows if row[1] < start and row[11] < limit and row[12] < limit]
    return eligible, limit
