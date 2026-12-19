"""Read structured exception types. Do not guess boundaries from prose."""

import re
from datetime import date, datetime

from backend.domain.disruptions import Alert, Bulletin
from backend.domain.models import _assert_aware

from .rail_client import RailError


def exception_kinds(row: dict) -> set[str]:
    """Read explicit type codes, including nested exceptions, without inferring boundaries."""
    kinds: set[str] = set()

    def visit(item: object, depth: int) -> None:
        if not isinstance(item, dict) or depth > 4:
            kinds.add("UNKNOWN")
            return
        kind = item.get("type")
        if kind == "MULTIPLE":
            children = item.get("multipleExceptions")
            if not isinstance(children, list) or not children:
                kinds.add("UNKNOWN")
            else:
                for sub in children:
                    visit(sub, depth + 1)
        elif kind in (
            "CANCELLED",
            "RESCHEDULED",
            "DIVERTED",
            "PARTIAL_SOURCE",
            "PARTIAL_DESTINATION",
            "PARTIALLY_CANCELLED",
        ):
            kinds.add(kind)
        else:
            kinds.add("UNKNOWN")

    primary = row.get("primaryType")
    if primary and primary != "MULTIPLE":
        visit({"type": primary}, 0)
    items = row.get("exceptions", [])
    if isinstance(items, list):
        for item in items:
            visit(item, 0)
    else:
        kinds.add("UNKNOWN")
    return kinds or {"UNKNOWN"}


def parse_bulletin(data: dict) -> Bulletin:
    """Normalize the unfiltered feed. Incomplete counts prevent negative conclusions."""
    try:
        summary = data["summary"]
        rows = data["trains"]
        stamp = datetime.fromisoformat(summary["updatedAt"])
        _assert_aware(stamp, "updatedAt")
        if not isinstance(rows, list):
            raise ValueError
        complete = type(summary.get("total")) is int and summary["total"] == len(rows)
        alerts: list[Alert] = []
        for row in rows:
            number = row["trainNumber"]
            if not isinstance(number, str) or not re.fullmatch("[0-9]{1,6}", number):
                raise ValueError
            run = date.fromisoformat(row["startDate"])
            if run.isoformat() != row["startDate"]:
                raise ValueError
            alerts.extend(Alert(number, run, k) for k in sorted(exception_kinds(row)))
        return Bulletin(stamp, tuple(alerts), complete)
    except (TypeError, ValueError, AttributeError, KeyError, OverflowError):
        raise RailError("Unusable exception bulletin") from None
