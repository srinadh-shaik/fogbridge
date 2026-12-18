from pathlib import Path
from config import (
    get_connection,
    RAW_FILES,
    CLEAN_FILE,
    check_dataset
)

check_dataset()

con = get_connection()

# Load raw dataset
con.read_parquet(
    RAW_FILES,
    union_by_name=True
).create_view("raw_delays")

print("Raw dataset loaded successfully!")

# Clean arrival records

con.sql("""
CREATE OR REPLACE VIEW clean_arrivals AS

SELECT DISTINCT *

FROM raw_delays

WHERE status = 'completed'
    AND arrival_reported = TRUE
    AND arrival_delay_min IS NOT NULL
    AND actual_arrival IS NOT NULL
    AND scheduled_arrival IS NOT NULL
    AND train_number IS NOT NULL
    AND station_code IS NOT NULL
    AND start_date IS NOT NULL
    AND seq IS NOT NULL
    AND run_quality > 0
""")

print("\nRECORD COUNTS")

raw_count = con.sql("""
    SELECT COUNT(*) FROM raw_delays
""").fetchall()[0][0]

clean_count = con.sql("""
    SELECT COUNT(*) FROM clean_arrivals
""").fetchall()[0][0]

print(f"Raw records: {raw_count:,}")
print(f"Clean records: {clean_count:,}")
print(f"Excluded records: {raw_count - clean_count:,}")

if clean_count == 0:
    raise ValueError("No valid arrival records found.")

# Check conflicting stops

conflicts = con.sql("""
SELECT COUNT(*)
FROM (
    SELECT train_number, start_date, seq
    FROM clean_arrivals
    GROUP BY train_number, start_date, seq
    HAVING COUNT(*) > 1
)
""").fetchall()[0][0]

print(f"Conflicting stops: {conflicts}")

if conflicts > 0:
    raise ValueError(
        "Conflicting stop records detected. Review before saving."
    )

# Save temporary output

output = Path(CLEAN_FILE)
temporary = output.with_suffix(".tmp.parquet")

print("\nSaving cleaned dataset...")

con.table("clean_arrivals").write_parquet(
    temporary.as_posix(),
    compression="zstd"
)

# Verify saved records

saved_count = con.read_parquet(
    temporary.as_posix()
).count("*").fetchall()[0][0]

if saved_count != clean_count:
    raise ValueError("Saved record count mismatch.")

con.close()

# Replace previous output after validation

temporary.replace(output)

print(f"Saved records: {saved_count:,}")
print(f"Output: {output}")
print("Arrival preprocessing completed successfully!")
