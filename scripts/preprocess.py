from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
from config import (
    BATCHES,
    RAW_FILES,
    TEMP_DIR,
    TRAIN_ARRIVALS,
    TRAIN_DEPARTURES,
    TRAINING_CUTOFF,
    check_dataset,
    get_connection,
)


def process_event(con: duckdb.DuckDBPyConnection, event: str, output: Path) -> None:
    """Generate cutoff-safe historical event records."""

    if event not in ("arrival", "departure"):
        raise ValueError("Invalid event type.")

    print(f"\nPROCESSING {event.upper()} EVENTS")

    cutoff = TRAINING_CUTOFF.isoformat()

    with TemporaryDirectory(dir=TEMP_DIR, prefix=f"{event}_") as folder:
        batch_files = []

        for batch in range(BATCHES):
            print(f"{event}: batch {batch + 1}/{BATCHES}", flush=True)

            batch_path = Path(folder) / f"batch_{batch:02d}.parquet"

            query = f"""
            WITH filtered AS (

                SELECT DISTINCT

                    train_number,
                    start_date,
                    station_code,
                    seq,

                    '{event}' AS event_type,

                    scheduled_{event}
                        AS scheduled_at,

                    actual_{event}
                        AS observed_at,

                    {event}_delay_min
                        AS delay_minutes

                FROM raw_delays

                WHERE hash(train_number) % {BATCHES}
                    = {batch}

                    AND regexp_full_match(
                        train_number, '[0-9]{{1,6}}'
                    )

                    AND regexp_full_match(
                        station_code, '[A-Z0-9]{{1,10}}'
                    )

                    AND start_date IS NOT NULL
                    AND seq IS NOT NULL
                    AND seq >= 0

                    AND {event}_reported = TRUE

                    AND scheduled_{event} IS NOT NULL
                    AND actual_{event} IS NOT NULL
                    AND {event}_delay_min IS NOT NULL

                    AND scheduled_{event}
                        < TIMESTAMPTZ '{cutoff}'

                    AND actual_{event}
                        < TIMESTAMPTZ '{cutoff}'

                    AND start_date <=
                        CAST(scheduled_{event} AS DATE)

                    AND ABS(
                        EPOCH(
                            actual_{event}
                            - scheduled_{event}
                        )
                        - {event}_delay_min * 60.0
                    ) < 60
            ),

            checked AS (

                SELECT
                    *,

                    COUNT(*) OVER (
                        PARTITION BY
                            train_number,
                            start_date,
                            seq
                    ) AS stop_count

                FROM filtered
            )

            SELECT
                train_number,
                start_date,
                station_code,
                seq,
                event_type,
                scheduled_at,
                observed_at,
                delay_minutes

            FROM checked

            WHERE stop_count = 1
            """

            con.sql(query).write_parquet(batch_path.as_posix(), compression="zstd")

            batch_files.append(batch_path.as_posix())

        # Combine all batches
        view_name = f"clean_{event}_events"

        con.read_parquet(batch_files).create_view(view_name)

        print("\nDATASET SUMMARY")

        con.sql(f"""
            SELECT
                COUNT(*) AS total_events,

                COUNT(DISTINCT train_number)
                    AS unique_trains,

                COUNT(DISTINCT station_code)
                    AS unique_stations,

                MIN(observed_at)
                    AS earliest_observation,

                MAX(observed_at)
                    AS latest_observation

            FROM {view_name}
        """).show()

        # Validate historical cutoff
        future_events = con.sql(f"""
            SELECT COUNT(*)

            FROM {view_name}

            WHERE observed_at >= TIMESTAMPTZ '{cutoff}'

               OR scheduled_at >= TIMESTAMPTZ '{cutoff}'
        """).fetchall()[0][0]

        if future_events != 0:
            raise ValueError("Historical cutoff violation detected.")

        # Validate train identifiers
        invalid_trains = con.sql(f"""
            SELECT COUNT(*)

            FROM {view_name}

            WHERE NOT regexp_full_match(
                train_number, '[0-9]{{1,6}}'
            )
        """).fetchall()[0][0]

        if invalid_trains != 0:
            raise ValueError("Invalid train identifiers detected.")

        total_events = con.sql(f"""
            SELECT COUNT(*)
            FROM {view_name}
        """).fetchall()[0][0]

        if total_events == 0:
            raise ValueError(f"No valid {event} events generated.")

        leading_zero_count = con.sql(f"""
            SELECT COUNT(*)
            FROM {view_name}
            WHERE train_number LIKE '0%'
        """).fetchall()[0][0]

        print(f"Valid events: {total_events:,}")
        print(f"Future events: {future_events}")
        print(f"Invalid train numbers: {invalid_trains}")
        print(f"Leading-zero records: {leading_zero_count:,}")

        # Save validated output
        temporary = output.with_suffix(".tmp.parquet")

        con.table(view_name).write_parquet(temporary.as_posix(), compression="zstd")

        saved_count = con.read_parquet(temporary.as_posix()).count("*").fetchall()[0][0]

        if saved_count != total_events:
            raise ValueError("Saved record count mismatch.")

        con.execute(f"DROP VIEW {view_name}")

        temporary.replace(output)

        print(f"Saved records: {saved_count:,}")
        print(f"Output: {output}")


def main() -> None:
    """Execute historical training preprocessing."""

    check_dataset()

    con = get_connection()

    try:
        con.read_parquet(RAW_FILES, union_by_name=True).create_view("raw_delays")

        print("Raw dataset loaded successfully!")

        print("Training cutoff:", TRAINING_CUTOFF.isoformat())

        # Validate input train number type
        train_type = con.sql("""
            SELECT typeof(train_number)
            FROM raw_delays
            LIMIT 1
        """).fetchall()

        if not train_type or train_type[0][0] != "VARCHAR":
            raise ValueError("Train numbers must be stored as strings.")

        # Process independent event types
        process_event(con, "arrival", TRAIN_ARRIVALS)

        process_event(con, "departure", TRAIN_DEPARTURES)

        print("\nPREPROCESSING COMPLETED SUCCESSFULLY!")

    finally:
        con.close()


if __name__ == "__main__":
    main()
