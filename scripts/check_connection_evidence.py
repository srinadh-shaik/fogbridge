"""Offline check of historical date boundaries and duplicate-run handling."""

from datetime import datetime

import duckdb
from connection_evidence import connection_evidence

from backend.domain.weather import IST

con = duckdb.connect()
con.execute("""
    CREATE TABLE arrivals AS
    SELECT '12345' AS train_number, 'BZA' AS station_code,
           DATE '2026-11-01' + CAST(i AS INTEGER) AS start_date,
           TIMESTAMPTZ '2026-11-01 09:00:00+05:30' + i * INTERVAL '1 day' AS scheduled_at,
           TIMESTAMPTZ '2026-11-01 09:00:00+05:30' + i * INTERVAL '1 day' AS observed_at,
           i AS delay_minutes
    FROM range(11) t(i)
""")
params = {"train": ["12345"], "station": ["BZA"], "date": ["2026-11-11"]}
cutoff = datetime(2026, 12, 1, tzinfo=IST)
result = connection_evidence(con, cutoff, params)
assert result["history_runs"] == 10 and abs(result["p90_delay"] - 8.1) < 1e-9
assert connection_evidence(con, cutoff, dict(params, origin=["2026-11-10"]))["history_runs"] == 9
con.execute("INSERT INTO arrivals SELECT * FROM arrivals WHERE delay_minutes=1")
result = connection_evidence(con, cutoff, params)
assert result["history_runs"] == 9 and result["p90_delay"] is None
print("Historical connection evidence checks passed")
