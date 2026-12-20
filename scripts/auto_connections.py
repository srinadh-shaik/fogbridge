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
), prior_runs AS (
    SELECT i.d1, a.train_number, a.station_code, a.start_date, max(a.delay_minutes) AS delay_min
    FROM arrivals a
    JOIN (SELECT DISTINCT n1, via, d1 FROM inbound) i
      ON a.train_number=i.n1 AND a.station_code=i.via
    WHERE a.scheduled_at < $begin AND a.observed_at < $begin
      AND a.start_date < $board AND a.start_date < i.d1 AND a.delay_minutes IS NOT NULL
    GROUP BY i.d1, a.train_number, a.station_code, a.start_date
    HAVING count(*)=1
), evidence AS (
    SELECT d1 AS run_origin, train_number, station_code, count(*) AS samples,
           quantile_cont(delay_min, 0.9) AS p90
    FROM prior_runs GROUP BY d1, train_number, station_code
)
SELECT n1,d1,dep1,arr1,via,n2,d2,dep2,arr2,coalesce(samples,0),p90
FROM pairs LEFT JOIN evidence ON n1=train_number AND via=station_code AND d1=run_origin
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


MIN_RUNS = 10
MODES = {"recommended", "fast", "risk", "wait", "overnight", "early", "spare", "stations"}


def _rank(rows, mode, walk):
    """Rank all candidates before truncating. Never interpret the score as probability."""
    ranked = []
    stations = set()
    for row in rows:
        n1, d1, dep1, arr1, via, n2, d2, dep2, arr2, samples, p90 = row
        if mode == "overnight" and dep1.astimezone(IST).date() == arr2.astimezone(IST).date():
            continue
        usable = samples >= MIN_RUNS and p90 is not None
        if mode == "risk" and not usable:
            continue
        elapsed = _minutes(dep1, arr2)
        gap = _minutes(arr1, dep2)
        margin = gap - walk
        # Early arrivals never increase the buffer used for ranking.
        buffer = margin - max(0, float(p90)) if usable else None
        # Neutral historical component when evidence is insufficient.
        resilience = min(1, max(0, (buffer + 30) / 60)) if usable else 0.5
        score = (
            40 * resilience
            + 30 * 360 / (360 + elapsed)
            + 20 * min(1, margin / 45)
            + (10 * min(1, samples / 30) if usable else 0)
        )
        primary = {
            "recommended": -score,
            "risk": -buffer if usable else 0,
            "fast": elapsed,
            "overnight": elapsed,
            "early": arr2,
            "wait": gap,
            "spare": -margin,
            "stations": elapsed,
        }[mode]
        key = (primary, elapsed, arr2, -gap, via, n1, n2, d1, d2)
        ranked.append((key, row, buffer))
        stations.add(via)
    ranked.sort(key=lambda item: item[0])
    if mode == "stations":
        # Preserve the previous API ordering for callers without a ranking parameter.
        first = {}
        for index, item in enumerate(ranked):
            first.setdefault(item[1][4], index)
        ranked = [
            item
            for _, item in sorted(
                enumerate(ranked), key=lambda pair: pair[0] != first[pair[1][1][4]]
            )
        ]
    return ranked, len(stations)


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
    mode = params.get("ranking", ["stations"])[0]
    if mode not in MODES:
        raise ValueError("Invalid ranking")
    rows = con.execute(
        SQL,
        {
            "src": source,
            "dst": target,
            "begin": start,
            "board": boarding,
            "end_time": start + timedelta(days=1),
            "cut": cutoff,
            "walk": walk,
        },
    ).fetchall()
    ranked, station_count = _rank(rows, mode, walk)
    options = []
    for _, row, buffer in ranked[:20]:
        n1, d1, dep1, arr1, via, n2, d2, dep2, arr2, samples, p90 = row
        gap = _minutes(arr1, dep2)
        options.append(
            {
                "incoming": _leg(n1, d1, source, via, dep1, arr1),
                "onward": _leg(n2, d2, via, target, dep2, arr2),
                "transfer_station": via,
                "history_runs": samples,
                "p90_delay": round(float(p90), 1) if buffer is not None else None,
                "stress_margin": round(buffer, 1) if buffer is not None else None,
                "scheduled_gap_minutes": gap,
                "transfer_minutes": walk,
                "remaining_margin_minutes": gap - walk,
                "mode": "historical",
            }
        )
    return {
        "mode": "historical",
        "automatic": True,
        "ranking": mode,
        "total_count": len(rows),
        "count": len(ranked),
        "station_count": station_count,
        "options": options,
        "training_cutoff": cutoff.isoformat(),
    }
