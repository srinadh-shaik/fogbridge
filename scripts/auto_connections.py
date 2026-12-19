"""Find historical journeys with exactly one change on the existing DuckDB views."""

import re
from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
SQL = """
WITH first_runs AS (
    SELECT train_number, start_date, seq, scheduled_at
    FROM departures
    WHERE station_code = $src AND scheduled_at >= $begin AND scheduled_at < $end_time
      AND scheduled_at < $cut AND observed_at < $cut
    QUALIFY count(*) OVER (PARTITION BY train_number, start_date) = 1
), inbound AS (
    SELECT a.train_number AS n1, a.start_date AS d1, a.scheduled_at AS dep1,
           b.station_code AS via, b.scheduled_at AS arr1
    FROM first_runs a JOIN arrivals b USING (train_number, start_date)
    WHERE b.seq > a.seq AND b.scheduled_at > a.scheduled_at
      AND b.station_code NOT IN ($src, $dst)
      AND b.scheduled_at < $cut AND b.observed_at < $cut
    QUALIFY count(*) OVER (PARTITION BY a.train_number,a.start_date,b.station_code) = 1
), last_runs AS (
    SELECT train_number, start_date, seq, scheduled_at
    FROM arrivals
    WHERE station_code = $dst AND scheduled_at > $begin
      AND scheduled_at < $cut AND observed_at < $cut
    QUALIFY count(*) OVER (PARTITION BY train_number, start_date) = 1
), outbound AS (
    SELECT d.train_number AS n2, d.start_date AS d2, c.scheduled_at AS dep2,
           c.station_code AS via, d.scheduled_at AS arr2
    FROM last_runs d JOIN departures c USING (train_number, start_date)
    WHERE c.seq < d.seq AND c.scheduled_at < d.scheduled_at
      AND c.scheduled_at >= $begin AND c.observed_at < $cut
      AND c.station_code IN (SELECT via FROM inbound)
    QUALIFY count(*) OVER (PARTITION BY d.train_number,d.start_date,c.station_code) = 1
), pairs AS (
    SELECT *, arr2-dep1 AS elapsed, dep2-arr1 AS gap
    FROM inbound JOIN outbound USING (via)
    WHERE n1 <> n2 AND dep2 > arr1
      AND dep2 >= arr1 + $walk * INTERVAL '1 minute'
      AND dep2 <= arr1 + INTERVAL '24 hours'
), ranked AS (
    SELECT *, row_number() OVER (
        PARTITION BY via ORDER BY elapsed, arr2, gap DESC, n1, n2, d1, d2
    ) AS position_at_station
    FROM pairs
)
SELECT n1,d1,dep1,arr1,via,n2,d2,dep2,arr2,count(*) OVER (),
       count(*) FILTER (WHERE position_at_station=1) OVER ()
FROM ranked
ORDER BY (position_at_station=1) DESC, elapsed, arr2, gap DESC, via, n1, n2, d1, d2
LIMIT 20
"""


def _minutes(start, end):
    return (end - start).total_seconds() / 60


def _leg(number, origin, source, target, departure, arrival):
    return {
        "train_number": str(number),
        "origin_date": origin.isoformat(),
        "source": source,
        "destination": target,
        "scheduled_departure": departure.astimezone(IST).isoformat(),
        "scheduled_arrival": arrival.astimezone(IST).isoformat(),
        "duration_minutes": _minutes(departure, arrival),
        "mode": "historical",
    }


def automatic_connections(con, cutoff, params):
    """Use local boarding day, including services originating on earlier dates."""
    source, target = (params[k][0].strip().upper() for k in ("source", "target"))
    boarding = date.fromisoformat(params["date"][0])
    walk = int(params.get("transfer_minutes", ["15"])[0])
    if (
        any(not re.fullmatch(r"[A-Z0-9]{1,10}", s) for s in (source, target))
        or source == target
        or not 0 <= walk <= 1440
        or boarding >= cutoff.astimezone(IST).date()
    ):
        raise ValueError("Invalid search")
    start = datetime.combine(boarding, time.min, IST)
    rows = con.execute(
        SQL,
        {
            "src": source,
            "dst": target,
            "begin": start,
            "end_time": start + timedelta(days=1),
            "cut": cutoff,
            "walk": walk,
        },
    ).fetchall()
    options = []
    for n1, d1, dep1, arr1, via, n2, d2, dep2, arr2, _, _ in rows:
        gap = _minutes(arr1, dep2)
        options.append(
            {
                "incoming": _leg(n1, d1, source, via, dep1, arr1),
                "onward": _leg(n2, d2, via, target, dep2, arr2),
                "transfer_station": via,
                "scheduled_gap_minutes": gap,
                "transfer_minutes": walk,
                "remaining_margin_minutes": gap - walk,
                "mode": "historical",
            }
        )
    return {
        "mode": "historical",
        "automatic": True,
        "count": rows[0][-2] if rows else 0,
        "station_count": rows[0][-1] if rows else 0,
        "options": options,
        "training_cutoff": cutoff.isoformat(),
    }
