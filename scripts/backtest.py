import json
import math
from statistics import mean

from conditional_predictor import predict_delay
from config import PROCESSED_DIR, RAW_FILES, TEST_END, TEST_START, TRAINING_CUTOFF, get_connection

con = get_connection()

con.read_parquet(RAW_FILES, union_by_name=True).create_view("raw_delays")


ROUTES = [
    ("12075", "AWY", "ERS"),
    ("12639", "VN", "JTJ"),
    ("11107", "CKTD", "MKP"),
    ("01904", "JAT", "PTKC"),
    ("01904", "JAT", "LDH"),
]


def get_test_journeys(train: str, source: str, target: str) -> list[tuple]:

    query = """
    WITH sources AS (

        SELECT DISTINCT
            train_number,
            start_date,
            seq,
            scheduled_departure,
            actual_departure,
            departure_delay_min

        FROM raw_delays

        WHERE train_number = ?
            AND station_code = ?
            AND departure_reported = TRUE
            AND departure_delay_min IS NOT NULL
            AND scheduled_departure IS NOT NULL
            AND actual_departure >= ?
            AND actual_departure < ?
            AND seq >= 0
            AND ABS(
                EPOCH(actual_departure - scheduled_departure)
                - departure_delay_min * 60.0
            ) < 60
    ),

    targets AS (

        SELECT DISTINCT
            train_number,
            start_date,
            seq,
            scheduled_arrival,
            actual_arrival,
            arrival_delay_min

        FROM raw_delays

        WHERE train_number = ?
            AND station_code = ?
            AND arrival_reported = TRUE
            AND arrival_delay_min IS NOT NULL
            AND scheduled_arrival IS NOT NULL
            AND actual_arrival < ?
            AND seq >= 0
            AND ABS(
                EPOCH(actual_arrival - scheduled_arrival)
                - arrival_delay_min * 60.0
            ) < 60
    ),

    unique_sources AS (

        SELECT *
        FROM sources

        QUALIFY COUNT(*) OVER (
            PARTITION BY train_number, start_date
        ) = 1
    ),

    unique_targets AS (

        SELECT *
        FROM targets

        QUALIFY COUNT(*) OVER (
            PARTITION BY train_number, start_date
        ) = 1
    )

    SELECT
        a.train_number,
        a.start_date,
        a.departure_delay_min,
        b.arrival_delay_min,
        a.actual_departure,
        b.actual_arrival

    FROM unique_sources a

    INNER JOIN unique_targets b

        ON a.train_number = b.train_number
        AND a.start_date = b.start_date

    WHERE a.seq < b.seq
        AND a.scheduled_departure < b.scheduled_arrival
        AND a.actual_departure <= b.actual_arrival

    ORDER BY a.start_date
    """

    return con.execute(
        query, [train, source, TEST_START, TEST_END, train, target, TEST_END]
    ).fetchall()


def calculate_metrics(records: list[dict]) -> dict:

    if not records:
        return {"samples": 0}

    model_errors = [r["model_error"] for r in records]

    baseline_errors = [r["baseline_error"] for r in records]

    model_mae = mean(model_errors)

    baseline_mae = mean(baseline_errors)

    model_rmse = math.sqrt(mean(error**2 for error in model_errors))

    baseline_rmse = math.sqrt(mean(error**2 for error in baseline_errors))

    improvement = (baseline_mae - model_mae) / baseline_mae * 100 if baseline_mae > 0 else None

    fallback_count = sum(r["fallback_used"] for r in records)

    interval_records = [r for r in records if r["interval_covered"] is not None]

    coverage = (
        mean(r["interval_covered"] for r in interval_records) * 100 if interval_records else None
    )

    return {
        "samples": len(records),
        "baseline_mae_min": round(baseline_mae, 3),
        "model_mae_min": round(model_mae, 3),
        "baseline_rmse_min": round(baseline_rmse, 3),
        "model_rmse_min": round(model_rmse, 3),
        "mae_improvement_pct": (round(improvement, 2) if improvement is not None else None),
        "fallback_count": fallback_count,
        "fallback_rate_pct": round(fallback_count / len(records) * 100, 2),
        "prediction_availability_pct": round(
            (len(records) - fallback_count) / len(records) * 100, 2
        ),
        "interval_samples": len(interval_records),
        "interval_coverage_pct": (round(coverage, 2) if coverage is not None else None),
    }


def main() -> None:

    print("\nFOGBRIDGE CHRONOLOGICAL BACKTEST")

    print("Training cutoff:", TRAINING_CUTOFF)
    print("Testing start:", TEST_START)
    print("Testing end:", TEST_END)

    all_records = []

    route_results = []

    for train, source, target in ROUTES:
        print("\n" + "=" * 50)

        print(f"Train: {train}")
        print(f"Route: {source} -> {target}")

        journeys = get_test_journeys(train, source, target)

        print(f"Test journeys: {len(journeys)}")

        route_records = []

        for row in journeys:
            current_delay = row[2]
            actual_delay = row[3]

            prediction = predict_delay(train, source, target, current_delay)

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
                "start_date": str(row[1]),
                "current_delay": current_delay,
                "actual_delay": actual_delay,
                "predicted_delay": predicted,
                "baseline_error": baseline_error,
                "model_error": model_error,
                "fallback_used": prediction["fallback_used"],
                "interval_covered": interval_covered,
            }

            route_records.append(record)
            all_records.append(record)

        metrics = calculate_metrics(route_records)

        route_results.append(
            {"train_number": train, "source": source, "target": target, "metrics": metrics}
        )

        print(json.dumps(metrics, indent=4))

    print("\n" + "=" * 50)
    print("OVERALL BACKTEST RESULTS")

    overall = calculate_metrics(all_records)

    print(json.dumps(overall, indent=4))

    report = {
        "evaluation_type": "pilot_chronological",
        "training_cutoff": TRAINING_CUTOFF.isoformat(),
        "test_start": TEST_START.isoformat(),
        "test_end": TEST_END.isoformat(),
        "routes": route_results,
        "overall": overall,
        "predictions": all_records,
    }

    output = PROCESSED_DIR / "backtest_report.json"

    output.write_text(json.dumps(report, indent=4), encoding="utf-8")

    print(f"\nReport saved to: {output}")
    print("Backtesting completed!")


if __name__ == "__main__":
    try:
        main()
    finally:
        con.close()
