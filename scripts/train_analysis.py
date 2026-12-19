import duckdb

con = duckdb.connect()

con.execute("""
    SET temp_directory = 'D:/fogbridge-data/temp'
""")

# Load all Parquet files
con.sql("""
    CREATE OR REPLACE VIEW delays AS
    SELECT *
    FROM read_parquet('data/raw/data/**/*.parquet')
""")

print("Dataset loaded successfully!")


# Analysis 1 — Data coverage
con.sql("""
SELECT
    MIN(start_date) AS earliest_journey,
    MAX(start_date) AS latest_journey,
    COUNT(DISTINCT station_code) AS total_stations,
    COUNT(DISTINCT (train_number, start_date))
        AS total_journeys
FROM delays
""").show()
# Analysis 2 — Missing data
con.sql("""
SELECT
    COUNT(*) AS total_records,
    COUNT(*) FILTER (
        WHERE arrival_delay_min IS NULL
    ) AS missing_arrivals,
    COUNT(*) FILTER (
        WHERE departure_delay_min IS NULL
    ) AS missing_departures,
    COUNT(*) FILTER (
        WHERE run_quality = 0
    ) AS zero_quality_records
FROM delays
""").show()
# Analysis 3 — Train running status
con.sql("""
SELECT
    status,
    COUNT(DISTINCT (train_number, start_date))
        AS total_journeys
FROM delays
GROUP BY status
ORDER BY total_journeys DESC
""").show()
# Analysis 4 — Train-specific delay
con.sql("""
SELECT
    train_number,
    train_name,
    COUNT(*) AS observations,
    ROUND(AVG(arrival_delay_min), 2) AS avg_delay,
    MEDIAN(arrival_delay_min) AS median_delay,
    MAX(arrival_delay_min) AS max_delay,
    QUANTILE_CONT(arrival_delay_min, 0.90)
        AS p90_delay
FROM delays
WHERE arrival_reported = TRUE
AND arrival_delay_min IS NOT NULL
GROUP BY train_number, train_name
HAVING COUNT(*) >= 20
ORDER BY avg_delay DESC
LIMIT 20
""").show()
# Analysis 5 — Station-specific delay
con.sql("""
SELECT
    station_code,
    COUNT(*) AS observations,
    ROUND(AVG(arrival_delay_min), 2) AS avg_delay,
    MEDIAN(arrival_delay_min) AS median_delay,
    QUANTILE_CONT(arrival_delay_min, 0.90)
        AS p90_delay
FROM delays
WHERE arrival_reported = TRUE
AND arrival_delay_min IS NOT NULL
GROUP BY station_code
HAVING COUNT(*) >= 100
ORDER BY avg_delay DESC
LIMIT 20
""").show()
