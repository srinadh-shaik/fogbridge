import os
from pathlib import Path
import duckdb

# Dataset location
BASE_DIR = Path(
    os.getenv("FOGBRIDGE_DATA_DIR", "D:/fogbridge-data")
)

RAW_DIR = BASE_DIR / "raw"
PROCESSED_DIR = BASE_DIR / "processed"
TEMP_DIR = BASE_DIR / "temp"

# Create required directories
for directory in [RAW_DIR, PROCESSED_DIR, TEMP_DIR]:
    directory.mkdir(parents=True, exist_ok=True)

# Dataset paths
RAW_FILES = (RAW_DIR / "data" / "**" / "*.parquet").as_posix()

CLEAN_FILE = (
    PROCESSED_DIR / "clean_arrivals.parquet"
).as_posix()

STATS_FILE = (
    PROCESSED_DIR / "historical_stats.parquet"
).as_posix()


# Create DuckDB connection
def get_connection():
    con = duckdb.connect()

    con.execute("""
        SET temp_directory = 'D:/fogbridge-data/temp'
    """)

    con.execute("SET memory_limit = '1GB'")

    con.execute("SET threads = 1")

    con.execute("SET preserve_insertion_order = false")

    return con

# Verify raw dataset
def check_dataset():
    files = list((RAW_DIR / "data").rglob("*.parquet"))

    if not files:
        raise FileNotFoundError(
            f"No Parquet files found in {RAW_DIR / 'data'}"
        )

    print(f"Parquet files found: {len(files)}")
