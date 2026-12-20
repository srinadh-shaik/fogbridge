"""Historical arrival evidence for a selected connection."""

import re
from datetime import date, datetime, time

from backend.domain.weather import IST


def connection_evidence(con, training_cutoff, params):
    train = params["train"][0].strip()
    station = params["station"][0].upper()
    board = date.fromisoformat(params["date"][0])
    if not re.fullmatch(r"[0-9]{5}", train) or not re.fullmatch(r"[A-Z0-9]{1,10}", station):
        raise ValueError("Invalid train or station")
    origin = date.fromisoformat(params.get("origin", [board.isoformat()])[0])
    if origin > board:
        raise ValueError("Origin follows boarding")
    cut = min(training_cutoff, datetime.combine(board, time.min, tzinfo=IST))
    count, delay = con.execute(
        """
        WITH runs AS (
            SELECT start_date, max(delay_minutes) AS delay
            FROM arrivals
            WHERE train_number = ? AND station_code = ?
              AND start_date < ? AND scheduled_at < ? AND observed_at < ?
              AND delay_minutes IS NOT NULL
            GROUP BY start_date
            HAVING count(*) = 1
        )
        SELECT count(*), quantile_cont(delay, 0.9) FROM runs
    """,
        [train, station, origin, cut, cut],
    ).fetchone()
    return {
        "history_runs": count,
        "p90_delay": float(delay) if count >= 10 and delay is not None else None,
        "evidence_before": cut.isoformat(),
    }
