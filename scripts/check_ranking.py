"""Offline checks with synthetic station events. No project data required."""

import json
from datetime import datetime

import duckdb
from auto_connections import automatic_connections

db = duckdb.connect()
cut = datetime.fromisoformat("2026-12-01T00:00:00+05:30")
for table in ("arrivals", "departures"):
    db.execute(f"""CREATE TABLE {table}(
        train_number VARCHAR, start_date DATE, station_code VARCHAR, seq INTEGER,
        scheduled_at TIMESTAMPTZ, observed_at TIMESTAMPTZ, delay_minutes INTEGER)""")


def leg(n, src, dst, start, end, origin="2026-11-28", observed=None):
    for table, station, seq, stamp in [
        ("departures", src, 1, start),
        ("arrivals", dst, 2, end),
    ]:
        ts = f"2026-11-{stamp}:00+05:30"
        db.execute(
            f"INSERT INTO {table} VALUES (?,?,?,?,?,?,0)",
            [n, origin, station, seq, ts, observed or ts],
        )


def search(walk=15, source="BZA"):
    return automatic_connections(
        db,
        cut,
        {
            "source": [source],
            "target": ["MAS"],
            "date": ["2026-11-29"],
            "transfer_minutes": [str(walk)],
        },
    )


leg("22707", "BZA", "OGL", "29 05:00", "29 07:44")
leg("22612", "OGL", "MAS", "29 09:10", "29 14:05", "2026-11-27")
leg("22707", "OGL", "MAS", "29 08:30", "29 12:00")
leg("99999", "OGL", "MAS", "29 07:58", "29 11:00")
leg("99998", "OGL", "MAS", "30 08:00", "30 12:00")
leg("99997", "OGL", "MAS", "29 08:30", "29 10:00", observed=cut)
leg("99996", "BZA", "OGL", "28 23:59", "29 01:00")
assert search()["count"] == 1
assert search(86)["options"][0]["remaining_margin_minutes"] == 0
assert search(87)["count"] == 0
assert search(source="XXX")["count"] == 0
leg("01904", "BZA", "XYZ", "29 22:00", "29 23:55")
leg("00222", "XYZ", "MAS", "30 00:15", "30 03:00")
data = search()
assert data["station_count"] == data["count"] == 2
assert data["options"][0]["incoming"]["train_number"] == "01904"
assert data["options"][1]["remaining_margin_minutes"] == 71
assert data["options"][1]["onward"]["origin_date"] == "2026-11-27"
assert "05:00:00+05:30" in json.dumps(data)
for i in range(25):
    leg(str(30000 + i), "XYZ", "MAS", "30 00:16", "30 03:10")
result = search()
assert result["count"] == 27 and len(result["options"]) == 20
assert result["options"][1]["transfer_station"] == "OGL"
for walk, code in [(-1, "BZA"), (1441, "BZA"), (15, "MAS"), (15, "!")]:
    try:
        search(walk, code)
    except ValueError:
        continue
    raise AssertionError("Invalid request accepted")
print("Automatic connection checks passed")


def ranked(mode):
    return automatic_connections(
        db,
        cut,
        {"source": ["BZA"], "target": ["MAS"], "date": ["2026-11-29"], "ranking": [mode]},
    )


assert ranked("risk")["count"] == 0
assert ranked("overnight")["count"] == 26
assert ranked("fast")["options"][0]["incoming"]["train_number"] == "01904"
assert ranked("wait")["options"][0]["scheduled_gap_minutes"] == 20
assert ranked("spare")["options"][0]["transfer_station"] == "OGL"
for i in range(1, 11):
    db.execute(
        """INSERT INTO arrivals VALUES
        ('22707', ?, 'OGL', 2, ?, ?, 12)""",
        [f"2026-11-{i:02}"] * 3,
    )
db.execute("""INSERT INTO arrivals VALUES
    ('22707','2026-11-15','OGL',2,'2026-11-15','2026-11-30',999)""")
db.execute("""INSERT INTO arrivals VALUES
    ('22707','2026-11-28','OGL',2,'2026-11-28','2026-11-28',999)""")
best = ranked("recommended")["options"][0]
assert best["history_runs"] == 10 and best["stress_margin"] == 59
assert ranked("risk")["count"] == 1
leg("09090", "XYZ", "MAS", "30 01:30", "30 04:00")
assert "09090" not in [o["onward"]["train_number"] for o in search()["options"]]
assert ranked("spare")["options"][0]["onward"]["train_number"] == "09090"
print("Ranking checks passed")
