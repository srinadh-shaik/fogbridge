from pathlib import Path
from config import (
    get_connection,
    CLEAN_FILE,
    PROCESSED_DIR
)

BATCHES = 32

# Check input dataset
if not Path(CLEAN_FILE).is_file():
    raise FileNotFoundError(
        "Clean dataset not found. Run preprocess.py first."
    )

# Initialize DuckDB
con = get_connection()

con.execute("SET threads = 1")
con.execute("SET memory_limit = '1GB'")
con.execute("SET preserve_insertion_order = false")

# Output directories
batch_dir = PROCESSED_DIR / "propagation_batches"

batch_dir.mkdir(
    parents=True,
    exist_ok=True
)

output = PROCESSED_DIR / "delay_propagation.parquet"

# Load required columns
con.read_parquet(CLEAN_FILE).project("""
    train_number,
    start_date,
    station_code,
    seq,
    scheduled_arrival,
    actual_arrival,
    arrival_delay_min
""").create_view("arrivals")

print("Clean dataset loaded successfully!")

total_records = con.sql("""
    SELECT COUNT(*) FROM arrivals
""").fetchall()[0][0]

print(f"Total records: {total_records:,}")

batch_files = []

print("\nStarting delay propagation analysis...")

# Process train journeys in batches
for batch in range(BATCHES):

    print(
        f"Processing batch {batch + 1}/{BATCHES}",
        flush=True
    )

    batch_file = (
        batch_dir / f"batch_{batch:02d}.parquet"
    )

    query = f"""
    WITH journey_stops AS (

        SELECT
            train_number,
            start_date,

            station_code AS from_station,

            seq AS from_seq,

            scheduled_arrival AS from_scheduled_arrival,

            actual_arrival AS from_actual_arrival,

            arrival_delay_min AS current_delay,

            LEAD(station_code) OVER journey
                AS to_station,

            LEAD(seq) OVER journey
                AS to_seq,

            LEAD(scheduled_arrival) OVER journey
                AS to_scheduled_arrival,

            LEAD(actual_arrival) OVER journey
                AS to_actual_arrival,

            LEAD(arrival_delay_min) OVER journey
                AS next_delay

        FROM arrivals

        WHERE hash(train_number) % {BATCHES} = {batch}

        WINDOW journey AS (
            PARTITION BY train_number, start_date
            ORDER BY seq
        )
    )

    SELECT
        train_number,
        start_date,

        from_station,
        to_station,

        from_seq,
        to_seq,

        to_seq - from_seq AS sequence_gap,

        from_scheduled_arrival,
        to_scheduled_arrival,

        from_actual_arrival,
        to_actual_arrival,

        current_delay,
        next_delay,

        next_delay - current_delay
            AS delay_change,

        ROUND(
            EPOCH(
                to_scheduled_arrival
                - from_scheduled_arrival
            ) / 60.0,
            2
        ) AS scheduled_duration_min,

        ROUND(
            EPOCH(
                to_actual_arrival
                - from_actual_arrival
            ) / 60.0,
            2
        ) AS actual_duration_min,

        CASE
            WHEN next_delay > current_delay
                THEN 'INCREASED'

            WHEN next_delay < current_delay
                THEN 'RECOVERED'

            ELSE 'UNCHANGED'
        END AS propagation_status,

        CASE
            WHEN current_delay < 0
                THEN 'EARLY'

            WHEN current_delay <= 15
                THEN '0-15'

            WHEN current_delay <= 30
                THEN '16-30'

            WHEN current_delay <= 60
                THEN '31-60'

            WHEN current_delay <= 120
                THEN '61-120'

            ELSE '120+'
        END AS delay_bucket

    FROM journey_stops

    WHERE to_station IS NOT NULL
        AND next_delay IS NOT NULL
        AND to_seq > from_seq
        AND to_actual_arrival >= from_actual_arrival
        AND to_scheduled_arrival >= from_scheduled_arrival
    """

    # Save batch to D drive
    con.sql(query).write_parquet(
        batch_file.as_posix(),
        compression="zstd"
    )

    batch_files.append(batch_file.as_posix())

    print(
        f"Batch {batch + 1} completed!",
        flush=True
    )

print("\nCombining all batches...")

# Combine all batch files
con.read_parquet(batch_files).create_view(
    "propagation"
)

# Overall dataset summary
print("\nDELAY PROPAGATION SUMMARY")

con.sql("""
SELECT
    COUNT(*) AS total_transitions,

    COUNT(DISTINCT train_number)
        AS total_trains,

    COUNT(DISTINCT (train_number, start_date))
        AS total_journeys,

    ROUND(AVG(delay_change), 2)
        AS avg_delay_change,

    MIN(delay_change)
        AS max_recovery_signed,

    MAX(delay_change)
        AS max_delay_increase

FROM propagation
""").show()

# Delay recovery analysis
print("\nDELAY RECOVERY ANALYSIS")

con.sql("""
SELECT
    propagation_status,

    COUNT(*) AS total_records,

    ROUND(
        100.0 * COUNT(*) /
        SUM(COUNT(*)) OVER (),
        2
    ) AS percentage,

    ROUND(AVG(delay_change), 2)
        AS avg_delay_change

FROM propagation

GROUP BY propagation_status

ORDER BY total_records DESC
""").show()

# Delay bucket analysis
print("\nDELAY BUCKET ANALYSIS")

con.sql("""
SELECT
    delay_bucket,

    COUNT(*) AS observations,

    ROUND(AVG(current_delay), 2)
        AS avg_current_delay,

    ROUND(AVG(next_delay), 2)
        AS avg_next_delay,

    ROUND(AVG(delay_change), 2)
        AS avg_delay_change,

    ROUND(
        100.0 * AVG(
            CASE
                WHEN delay_change < 0
                THEN 1
                ELSE 0
            END
        ),
        2
    ) AS recovery_percentage

FROM propagation

GROUP BY delay_bucket

ORDER BY MIN(current_delay)
""").show()

# Check consecutive and skipped observations
print("\nSTATION SEQUENCE COVERAGE")

con.sql("""
SELECT
    COUNT(*) FILTER (
        WHERE sequence_gap = 1
    ) AS consecutive_stops,

    COUNT(*) FILTER (
        WHERE sequence_gap > 1
    ) AS non_consecutive_stops

FROM propagation
""").show()

# Display sample records
print("\nSAMPLE DELAY PROPAGATION RECORDS")

con.sql("""
SELECT
    train_number,
    start_date,
    from_station,
    to_station,
    current_delay,
    next_delay,
    delay_change,
    propagation_status

FROM propagation

LIMIT 15
""").show()

# Validate generated records
print("\nVALIDATING DATASET...")

total_transitions = con.sql("""
    SELECT COUNT(*) FROM propagation
""").fetchall()[0][0]

invalid_records = con.sql("""
SELECT COUNT(*)

FROM propagation

WHERE from_station IS NULL
    OR to_station IS NULL
    OR current_delay IS NULL
    OR next_delay IS NULL
    OR delay_change IS NULL
    OR sequence_gap <= 0
    OR actual_duration_min < 0
    OR scheduled_duration_min < 0
    OR delay_change != next_delay - current_delay
""").fetchall()[0][0]

print(f"Total transitions: {total_transitions:,}")
print(f"Invalid records: {invalid_records:,}")

if total_transitions == 0:
    raise ValueError(
        "No valid delay transitions generated."
    )

if invalid_records > 0:
    raise ValueError(
        "Invalid delay propagation records detected."
    )

# Save final output
temporary = output.with_suffix(".tmp.parquet")

print("\nSaving delay propagation dataset...")

con.table("propagation").write_parquet(
    temporary.as_posix(),
    compression="zstd"
)

# Verify saved output
saved_records = con.read_parquet(
    temporary.as_posix()
).count("*").fetchall()[0][0]

if saved_records != total_transitions:
    raise ValueError(
        "Saved record count mismatch."
    )

con.close()

# Replace previous output after validation
temporary.replace(output)

file_size = output.stat().st_size / (1024 * 1024)

print("\nDELAY PROPAGATION COMPLETED!")

print(f"Input records: {total_records:,}")
print(f"Output records: {saved_records:,}")
print(f"File size: {file_size:.2f} MB")
print(f"Saved to: {output}")
