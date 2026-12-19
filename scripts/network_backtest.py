import json
import time
from collections import defaultdict

from backtest import calculate_metrics
from conditional_predictor import predict_delay
from config import (
    MODEL_VERSION,
    PROCESSED_DIR,
    RAW_FILES,
    TEST_END,
    TEST_START,
    TRAINING_CUTOFF,
    get_connection,
)

MAX_ROUTES = 300

con = get_connection()


def prepare_test_data() -> None:
    """Extract held-out arrival and departure observations."""

    print("\nPreparing held-out evaluation data...")

    con.read_parquet(RAW_FILES, union_by_name=True).create_view("raw_delays")

    con.execute(
        """
        CREATE TEMP TABLE test_departures AS

        WITH records AS (
            SELECT DISTINCT
                train_number,
                start_date,
                station_code,
                seq,
                scheduled_departure,
                actual_departure,
                departure_delay_min

            FROM raw_delays

            WHERE departure_reported = TRUE
                AND departure_delay_min IS NOT NULL
                AND actual_departure >= ?
                AND actual_departure < ?
                AND scheduled_departure IS NOT NULL
                AND start_date IS NOT NULL
                AND seq >= 0

                AND regexp_full_match(
                    train_number, '[0-9]{1,6}'
                )

                AND regexp_full_match(
                    station_code, '[A-Z0-9]{1,10}'
                )

                AND ABS(
                    EPOCH(
                        actual_departure
                        - scheduled_departure
                    )
                    - departure_delay_min * 60.0
                ) < 60
        )

        SELECT *
        FROM records

        QUALIFY
            COUNT(*) OVER (
                PARTITION BY train_number, start_date, seq
            ) = 1

            AND COUNT(*) OVER (
                PARTITION BY
                    train_number,
                    start_date,
                    station_code
            ) = 1
    """,
        [TEST_START, TEST_END],
    )

    con.execute(
        """
        CREATE TEMP TABLE test_arrivals AS

        WITH records AS (
            SELECT DISTINCT
                train_number,
                start_date,
                station_code,
                seq,
                scheduled_arrival,
                actual_arrival,
                arrival_delay_min

            FROM raw_delays

            WHERE arrival_reported = TRUE
                AND arrival_delay_min IS NOT NULL
                AND actual_arrival >= ?
                AND actual_arrival < ?
                AND scheduled_arrival IS NOT NULL
                AND start_date IS NOT NULL
                AND seq >= 0

                AND regexp_full_match(
                    train_number, '[0-9]{1,6}'
                )

                AND regexp_full_match(
                    station_code, '[A-Z0-9]{1,10}'
                )

                AND ABS(
                    EPOCH(
                        actual_arrival
                        - scheduled_arrival
                    )
                    - arrival_delay_min * 60.0
                ) < 60
        )

        SELECT *
        FROM records

        QUALIFY
            COUNT(*) OVER (
                PARTITION BY train_number, start_date, seq
            ) = 1

            AND COUNT(*) OVER (
                PARTITION BY
                    train_number,
                    start_date,
                    station_code
            ) = 1
    """,
        [TEST_START, TEST_END],
    )

    print("Held-out observations prepared.")


def select_routes() -> list[tuple]:
    """Select one reproducible station pair per sampled train."""

    print("\nSelecting evaluation routes...")

    con.execute(f"""
        CREATE TEMP TABLE sampled_trains AS

        SELECT DISTINCT train_number
        FROM test_departures

        ORDER BY hash(train_number, 2026)

        LIMIT {MAX_ROUTES}
    """)

    routes = con.sql("""
        WITH candidate_pairs AS (

            SELECT DISTINCT
                d.train_number,
                d.station_code AS source,
                a.station_code AS target

            FROM test_departures d

            INNER JOIN sampled_trains s
                ON d.train_number = s.train_number

            INNER JOIN test_arrivals a
                ON d.train_number = a.train_number
                AND d.start_date = a.start_date

            WHERE d.seq < a.seq
                AND d.station_code != a.station_code

                AND d.scheduled_departure
                    < a.scheduled_arrival

                AND d.actual_departure
                    <= a.actual_arrival
        )

        SELECT train_number, source, target

        FROM candidate_pairs

        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY train_number
            ORDER BY hash(
                train_number,
                source,
                target,
                2026
            ), source, target
        ) = 1

        ORDER BY train_number
    """).fetchall()

    if not routes:
        raise ValueError("No eligible test routes found.")

    print(f"Selected routes: {len(routes)}")

    return routes


def load_selected_routes(routes: list[tuple]) -> None:

    con.execute("""
        CREATE TEMP TABLE selected_routes (
            train_number VARCHAR,
            source VARCHAR,
            target VARCHAR
        )
    """)

    con.executemany("INSERT INTO selected_routes VALUES (?, ?, ?)", routes)


def load_training_data() -> dict:
    """Load historical observations for selected routes."""

    from config import TRAIN_ARRIVALS, TRAIN_DEPARTURES

    print("\nLoading matched historical journeys...")

    con.read_parquet(TRAIN_DEPARTURES.as_posix()).create_view("training_departures")

    con.read_parquet(TRAIN_ARRIVALS.as_posix()).create_view("training_arrivals")

    rows = con.execute(
        """
        WITH departures AS (

            SELECT
                d.*,
                r.source,
                r.target

            FROM training_departures d

            INNER JOIN selected_routes r
                ON d.train_number = r.train_number
                AND d.station_code = r.source

            WHERE d.observed_at < ?
                AND d.scheduled_at < ?

            QUALIFY COUNT(*) OVER (
                PARTITION BY
                    d.train_number,
                    d.start_date,
                    r.source,
                    r.target
            ) = 1
        ),

        arrivals AS (

            SELECT
                a.*,
                r.source,
                r.target

            FROM training_arrivals a

            INNER JOIN selected_routes r
                ON a.train_number = r.train_number
                AND a.station_code = r.target

            WHERE a.observed_at < ?
                AND a.scheduled_at < ?

            QUALIFY COUNT(*) OVER (
                PARTITION BY
                    a.train_number,
                    a.start_date,
                    r.source,
                    r.target
            ) = 1
        )

        SELECT
            d.train_number,
            d.start_date,
            d.station_code,
            a.station_code,

            d.seq,
            a.seq,

            d.event_type,
            a.event_type,

            d.delay_minutes,
            a.delay_minutes,

            a.delay_minutes - d.delay_minutes,

            d.observed_at,
            a.observed_at

        FROM departures d

        INNER JOIN arrivals a
            ON d.train_number = a.train_number
            AND d.start_date = a.start_date
            AND d.source = a.source
            AND d.target = a.target

        WHERE d.seq < a.seq
            AND d.scheduled_at < a.scheduled_at
            AND d.observed_at <= a.observed_at

    """,
        [TRAINING_CUTOFF, TRAINING_CUTOFF, TRAINING_CUTOFF, TRAINING_CUTOFF],
    ).fetchall()

    history = defaultdict(list)

    for row in rows:
        key = (row[0], row[2], row[3])

        history[key].append(row)

    print(f"Historical training pairs: {len(rows):,}")

    return history


def load_test_journeys() -> list[tuple]:

    return con.sql("""
        SELECT
            d.train_number,
            d.start_date,

            d.station_code AS source,
            a.station_code AS target,

            d.departure_delay_min,
            a.arrival_delay_min,

            d.actual_departure,
            a.actual_arrival,

            a.seq - d.seq AS sequence_gap

        FROM test_departures d

        INNER JOIN selected_routes r
            ON d.train_number = r.train_number
            AND d.station_code = r.source

        INNER JOIN test_arrivals a
            ON d.train_number = a.train_number
            AND d.start_date = a.start_date
            AND a.station_code = r.target

        WHERE d.seq < a.seq

            AND d.scheduled_departure
                < a.scheduled_arrival

            AND d.actual_departure
                <= a.actual_arrival

        ORDER BY d.train_number, d.start_date
    """).fetchall()


def main() -> None:

    started = time.perf_counter()

    print("\nFOGBRIDGE NETWORK BACKTEST")

    print("Model:", MODEL_VERSION)
    print("Training cutoff:", TRAINING_CUTOFF)
    print("Testing start:", TEST_START)
    print("Testing end:", TEST_END)

    prepare_test_data()

    routes = select_routes()

    load_selected_routes(routes)

    history = load_training_data()

    journeys = load_test_journeys()

    print(f"\nTotal test observations: {len(journeys):,}")

    if not journeys:
        raise ValueError("No test journeys available.")

    records = []

    route_records = defaultdict(list)

    print("\nStarting predictions...")

    for index, row in enumerate(journeys, start=1):
        (
            train,
            start_date,
            source,
            target,
            current_delay,
            actual_delay,
            departure_time,
            arrival_time,
            sequence_gap,
        ) = row

        key = (train, source, target)

        prediction = predict_delay(
            train_number=train,
            source=source,
            target=target,
            current_delay=current_delay,
            historical_rows=history.get(key, []),
        )

        predicted = prediction["predicted_delay_min"]

        baseline_error = abs(actual_delay - current_delay)

        model_error = abs(actual_delay - predicted)

        lower = prediction["p10_delay_min"]

        upper = prediction["p90_delay_min"]

        interval_covered = (
            lower <= actual_delay <= upper if lower is not None and upper is not None else None
        )

        record = {
            "train_number": train,
            "source": source,
            "target": target,
            "start_date": str(start_date),
            "source_observed_at": departure_time.isoformat(),
            "target_observed_at": arrival_time.isoformat(),
            "sequence_gap": sequence_gap,
            "current_delay": current_delay,
            "actual_delay": actual_delay,
            "predicted_delay": predicted,
            "baseline_error": baseline_error,
            "model_error": model_error,
            "sample_size": prediction["sample_size"],
            "fallback_used": prediction["fallback_used"],
            "interval_covered": interval_covered,
        }

        records.append(record)

        route_records[key].append(record)

        if index % 100 == 0:
            print(f"Processed {index}/{len(journeys)}", flush=True)

    overall = calculate_metrics(records)

    predicted_records = [r for r in records if not r["fallback_used"]]

    model_only = calculate_metrics(predicted_records)

    routes_improved = 0
    routes_worsened = 0
    routes_unchanged = 0

    route_results = []

    for key, observations in route_records.items():
        metrics = calculate_metrics(observations)

        model_error_sum = sum(r["model_error"] for r in observations)

        baseline_error_sum = sum(r["baseline_error"] for r in observations)

        if model_error_sum < baseline_error_sum:
            routes_improved += 1

        elif model_error_sum > baseline_error_sum:
            routes_worsened += 1

        else:
            routes_unchanged += 1

        route_results.append(
            {"train_number": key[0], "source": key[1], "target": key[2], "metrics": metrics}
        )

    elapsed = round(time.perf_counter() - started, 2)

    report = {
        "model_version": MODEL_VERSION,
        "evaluation_type": "sampled_network_chronological",
        "training_cutoff": TRAINING_CUTOFF.isoformat(),
        "test_start": TEST_START.isoformat(),
        "test_end": TEST_END.isoformat(),
        "selected_routes": len(routes),
        "evaluated_routes": len(route_records),
        "routes_improved": routes_improved,
        "routes_worsened": routes_worsened,
        "routes_unchanged": routes_unchanged,
        "execution_seconds": elapsed,
        "overall": overall,
        "conditional_predictions_only": model_only,
        "routes": route_results,
    }

    output = PROCESSED_DIR / "network_backtest_report.json"

    output.write_text(json.dumps(report, indent=4), encoding="utf-8")

    predictions_output = PROCESSED_DIR / "network_predictions.json"

    predictions_output.write_text(json.dumps(records, indent=4), encoding="utf-8")

    print("\n" + "=" * 50)
    print("OVERALL NETWORK BACKTEST RESULTS")

    print(json.dumps(overall, indent=4))

    print("\nCONDITIONAL PREDICTIONS ONLY")

    print(json.dumps(model_only, indent=4))

    print("\nROUTE PERFORMANCE")

    print(f"Evaluated routes: {len(route_records)}")
    print(f"Routes improved: {routes_improved}")
    print(f"Routes worsened: {routes_worsened}")
    print(f"Routes unchanged: {routes_unchanged}")

    print(f"\nExecution time: {elapsed} seconds")

    print(f"Report saved: {output}")
    print(f"Predictions saved: {predictions_output}")

    print("\nNETWORK BACKTEST COMPLETED!")


if __name__ == "__main__":
    try:
        main()
    finally:
        con.close()
