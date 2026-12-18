from pathlib import Path
from config import get_connection, CLEAN_FILE, STATS_FILE

BATCHES = 32

if not Path(CLEAN_FILE).is_file():
    raise FileNotFoundError("Run preprocess.py first.")

con = get_connection()

con.execute("SET threads = 1")
con.execute("SET memory_limit = '1GB'")
con.execute("SET preserve_insertion_order = false")

# Load required columns
con.read_parquet(CLEAN_FILE).project("""
    train_number,
    station_code,
    start_date,
    arrival_delay_min
""").create_view("arrivals")

print("Clean dataset loaded successfully!")

total_records = con.sql("""
    SELECT COUNT(*) FROM arrivals
""").fetchall()[0][0]

print(f"Total records: {total_records:,}")

# Create output directory
output = Path(STATS_FILE)
output.parent.mkdir(parents=True, exist_ok=True)

batch_dir = output.parent / "stats_batches"
batch_dir.mkdir(parents=True, exist_ok=True)

batch_files = []

print("\nStarting batch processing...")

for batch in range(BATCHES):

    print(
        f"Processing batch {batch + 1}/{BATCHES}",
        flush=True
    )

    batch_file = batch_dir / f"batch_{batch:02d}.parquet"

    query = f"""
    SELECT
        train_number,
        station_code,

        COUNT(*) AS observations,

        COUNT(DISTINCT start_date)
            AS journey_count,

        ROUND(AVG(arrival_delay_min), 2)
            AS mean_delay,

        MEDIAN(arrival_delay_min)
            AS median_delay,

        MIN(arrival_delay_min)
            AS min_delay,

        MAX(arrival_delay_min)
            AS max_delay,

        ROUND(STDDEV_SAMP(arrival_delay_min), 2)
            AS std_delay,

        ROUND(
            QUANTILE_CONT(arrival_delay_min, 0.10),
            2
        ) AS p10_delay,

        ROUND(
            QUANTILE_CONT(arrival_delay_min, 0.90),
            2
        ) AS p90_delay,

        ROUND(
            QUANTILE_CONT(arrival_delay_min, 0.95),
            2
        ) AS p95_delay,

        ROUND(
            100.0 * AVG(
                CASE WHEN arrival_delay_min > 15
                THEN 1 ELSE 0 END
            ), 2
        ) AS delay_over_15_pct,

        ROUND(
            100.0 * AVG(
                CASE WHEN arrival_delay_min > 30
                THEN 1 ELSE 0 END
            ), 2
        ) AS delay_over_30_pct,

        ROUND(
            100.0 * AVG(
                CASE WHEN arrival_delay_min > 60
                THEN 1 ELSE 0 END
            ), 2
        ) AS delay_over_60_pct,

        MIN(start_date) AS first_journey,

        MAX(start_date) AS last_journey

    FROM arrivals

    WHERE hash(train_number) % {BATCHES} = {batch}

    GROUP BY train_number, station_code
    """

    con.sql(query).write_parquet(
        batch_file.as_posix(),
        compression="zstd"
    )

    batch_files.append(batch_file.as_posix())

    print(f"Batch {batch + 1} completed!", flush=True)

print("\nCombining all batches...")

# Combine batch files
con.read_parquet(batch_files).create_view(
    "historical_stats"
)

# Historical coverage
print("\nHISTORICAL DATA COVERAGE")

con.sql("""
SELECT
    COUNT(*) AS train_station_pairs,
    COUNT(DISTINCT train_number) AS total_trains,
    COUNT(DISTINCT station_code) AS total_stations,
    MAX(journey_count) AS max_journeys,
    ROUND(AVG(journey_count), 2) AS avg_journeys
FROM historical_stats
""").show()

# Sample statistics
print("\nSAMPLE STATISTICS")

con.sql("""
SELECT *
FROM historical_stats
ORDER BY journey_count DESC
LIMIT 10
""").show()

# Sample size distribution
print("\nSAMPLE SIZE DISTRIBUTION")

con.sql("""
SELECT
    COUNT(*) FILTER (
        WHERE journey_count < 5
    ) AS below_5,

    COUNT(*) FILTER (
        WHERE journey_count BETWEEN 5 AND 14
    ) AS between_5_and_14,

    COUNT(*) FILTER (
        WHERE journey_count BETWEEN 15 AND 29
    ) AS between_15_and_29,

    COUNT(*) FILTER (
        WHERE journey_count >= 30
    ) AS at_least_30

FROM historical_stats
""").show()

# Validate record coverage
covered_records = con.sql("""
    SELECT SUM(observations)
    FROM historical_stats
""").fetchall()[0][0]

if covered_records != total_records:
    raise ValueError("Record coverage mismatch.")

# Save final output
temporary = output.with_suffix(".tmp.parquet")

con.table("historical_stats").write_parquet(
    temporary.as_posix(),
    compression="zstd"
)

saved_records = con.read_parquet(
    temporary.as_posix()
).count("*").fetchall()[0][0]

if saved_records == 0:
    raise ValueError("Output file is empty.")

con.close()

temporary.replace(output)

print("\nHISTORICAL STATISTICS COMPLETED!")
print(f"Input records: {total_records:,}")
print(f"Output records: {saved_records:,}")
print(f"Saved to: {output}")
