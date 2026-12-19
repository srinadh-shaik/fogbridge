import os
from datetime import datetime
from pathlib import Path

import duckdb

# Project directories
PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_DATA_DIR = (
    Path("D:/fogbridge-data") if os.name == "nt" and Path("D:/").exists() else PROJECT_ROOT / "data"
)

BASE_DIR = Path(os.getenv("FOGBRIDGE_DATA_DIR", str(DEFAULT_DATA_DIR)))

RAW_DIR = BASE_DIR / "raw"
PROCESSED_DIR = BASE_DIR / "processed"
TEMP_DIR = BASE_DIR / "temp"
ARTIFACT_DIR = PROCESSED_DIR / "artifacts"

for directory in [RAW_DIR, PROCESSED_DIR, TEMP_DIR, ARTIFACT_DIR]:
    directory.mkdir(parents=True, exist_ok=True)


# Dataset paths
RAW_FILES = (RAW_DIR / "data" / "**" / "*.parquet").as_posix()

CLEAN_FILE = (PROCESSED_DIR / "clean_arrivals.parquet").as_posix()

STATS_FILE = (PROCESSED_DIR / "historical_stats.parquet").as_posix()

TRAIN_ARRIVALS = PROCESSED_DIR / "train_arrivals.parquet"

TRAIN_DEPARTURES = PROCESSED_DIR / "train_departures.parquet"


# Historical data configuration
DATASET_NAME = "pjay-in/indian-railways-delays"

DATASET_CONFIG = "2026-10-10_"

MODEL_VERSION = "conditional-median-v1"

SCHEMA_VERSION = 1


# Training cutoff
# Only events strictly before this instant are accepted.
TRAINING_CUTOFF = datetime.fromisoformat(
    os.getenv("FOGBRIDGE_TRAINING_CUTOFF", "2026-12-01T00:00:00+05:30")
)

if TRAINING_CUTOFF.utcoffset() is None:
    raise ValueError("Training cutoff must be timezone-aware.")


# Chronological evaluation configuration
TEST_START = datetime.fromisoformat("2026-12-08T00:00:00+05:30")

TEST_END = datetime.fromisoformat("2026-12-18T00:00:00+05:30")

if not TRAINING_CUTOFF <= TEST_START < TEST_END:
    raise ValueError("Invalid chronological split.")


# Processing configuration
BATCHES = 32

MIN_SAMPLES = 10

DELAY_TOLERANCES = [5, 10, 20, 30]


def get_connection() -> duckdb.DuckDBPyConnection:
    """Create a memory-efficient DuckDB connection."""

    con = duckdb.connect()

    con.execute("SET temp_directory = ?", [TEMP_DIR.as_posix()])

    con.execute("SET memory_limit = '1GB'")
    con.execute("SET threads = 1")
    con.execute("SET preserve_insertion_order = false")
    con.execute("SET TimeZone = 'Asia/Kolkata'")

    return con


def check_dataset() -> None:
    """Verify availability of raw Parquet files."""

    files = list((RAW_DIR / "data").rglob("*.parquet"))

    if not files:
        raise FileNotFoundError(f"No Parquet files found in {RAW_DIR / 'data'}")

    print(f"Parquet files found: {len(files)}")
