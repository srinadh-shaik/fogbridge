"""Bounded process-local memory of verified blocks for one railway configuration."""

from collections import OrderedDict
from dataclasses import replace
from datetime import datetime, timedelta
from threading import Lock

from backend.domain.assessment import Timing, disruption
from backend.domain.disruptions import Bulletin
from backend.domain.models import LegStatus

_Key = tuple[str, str, str, str]


class BlockHistory:
    """Keep unresolved observations, never extend a block's operational validity."""

    def __init__(self) -> None:
        self._blocks: OrderedDict[_Key, datetime] = OrderedDict()
        self._lock = Lock()

    def reconcile(self, timing: Timing, feed: Bulletin | None, now: datetime) -> Timing:
        """Require a newer complete feed and corroborating events at both stops.

        A cancellation applies throughout a run. Other verified blocks apply to
        the ordered passenger segment. Old evidence alone can require review,
        but only a current block can make the segment operationally blocked.
        """
        leg = timing.leg
        run = (leg.train_uid, leg.service_date, "", "")
        segment = (leg.train_uid, leg.service_date, leg.origin_crs, leg.destination_crs)
        impact = disruption(timing, feed, now)
        current = feed is not None and timedelta(0) <= now - feed.observed_at <= timedelta(
            minutes=15
        )
        updates = []
        if current and feed is not None:
            # Keep the two clocks separate when inline evidence masks a bulletin block.
            notice = disruption(
                Timing(replace(leg, status=LegStatus.UNKNOWN), route=timing.route), feed, now
            )
            if notice.blocked:
                updates.append((run if notice.action == "cancelled" else segment, feed.observed_at))
        if timing.observed_at is not None and timedelta(0) <= now - timing.observed_at <= timedelta(
            minutes=15
        ):
            if leg.status == LegStatus.CANCELLED:
                updates.append((run, timing.observed_at))
            if timing.issue == "CONFIRMED_SKIPPED_STOP":
                updates.append((segment, timing.observed_at))

        with self._lock:
            for key, stamp in updates:
                self._blocks[key] = max(stamp, self._blocks.get(key, stamp))
                self._blocks.move_to_end(key)
                if len(self._blocks) > 1024:
                    self._blocks.popitem(last=False)
            if impact.blocked:
                return timing
            previous = [self._blocks[k] for k in (run, segment) if k in self._blocks]
            if not previous:
                return timing
            if (
                current
                and feed is not None
                and feed.complete
                and feed.observed_at > max(previous)
                and impact.action in ("no_matching_alert", "outside_segment", "refresh_times")
                and timing.issue is None
                and timing.observed_at is not None
                and feed.observed_at <= timing.observed_at <= now
                and timing.departure_source in ("predicted", "confirmed")
                and timing.arrival_source in ("predicted", "confirmed")
            ):
                self._blocks.pop(run, None)
                self._blocks.pop(segment, None)
                return timing
            return replace(timing, issue="DISRUPTION_UNRESOLVED")
