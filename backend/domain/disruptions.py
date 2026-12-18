"""Screen active exceptions against a passenger leg, using the train origin date."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .models import _assert_aware


@dataclass(frozen=True)
class Alert:
    """Boundary is independently verified as the retained end of a shortened run."""

    number: str
    run: date
    kind: str
    boundary: str | None = None
    skipped: tuple[str, ...] = ()


@dataclass(frozen=True)
class Bulletin:
    """Provider snapshot for reuse across all candidates."""

    observed_at: datetime
    alerts: tuple[Alert, ...]
    complete: bool = True


def _action(alert: Alert, src: str, dst: str, route: tuple[str, ...]) -> str:
    if alert.kind == "CANCELLED":
        return "cancelled"
    if alert.kind == "RESCHEDULED":
        return "refresh_times"
    if alert.kind == "DIVERTED" and (src in alert.skipped or dst in alert.skipped):
        return "segment_blocked"
    if alert.kind not in ("PARTIAL_SOURCE", "PARTIAL_DESTINATION") or not alert.boundary:
        return "verify_segment"
    if any(route.count(c) != 1 for c in (src, dst, alert.boundary)):
        return "verify_segment"
    start, end, boundary = map(route.index, (src, dst, alert.boundary))
    if start >= end:
        return "verify_segment"
    blocked = start < boundary if alert.kind == "PARTIAL_SOURCE" else end > boundary
    return "segment_blocked" if blocked else "outside_segment"


def screen(
    feed: Bulletin,
    number: str,
    run: date,
    src: str,
    dst: str,
    *,
    now: datetime,
    route: tuple[str, ...] = (),
    max_age: timedelta = timedelta(minutes=15),
) -> tuple[str, list[str]]:
    """Return strongest action and matched kinds. Absence never confirms service."""
    _assert_aware(now, "now")
    _assert_aware(feed.observed_at, "observed_at")
    if not all((src, dst, number)) or src == dst or type(run) is not date:
        raise ValueError("Invalid passenger leg")
    matches = [x for x in feed.alerts if x.number == number and x.run == run]
    kinds = sorted({x.kind for x in matches})
    if not timedelta(0) <= now - feed.observed_at <= max_age:
        return "unknown", kinds
    effects = {_action(x, src, dst, route) for x in matches}
    if not feed.complete:
        effects.add("unknown")
    for action in (
        "cancelled",
        "segment_blocked",
        "unknown",
        "verify_segment",
        "refresh_times",
        "outside_segment",
    ):
        if action in effects:
            return action, kinds
    return "no_matching_alert", kinds
