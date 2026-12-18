import json
from config import get_connection, PROCESSED_DIR

# Dataset location
PROPAGATION_FILE = (
    PROCESSED_DIR / "delay_propagation.parquet"
)

# Initial experimental thresholds
MIN_SAMPLES = 10

DELAY_TOLERANCES = [5, 10, 20, 30]

# Check dataset
if not PROPAGATION_FILE.is_file():
    raise FileNotFoundError(
        "Run delay_propagation.py first."
    )

# Initialize DuckDB
con = get_connection()

con.execute("SET threads = 1")
con.execute("SET memory_limit = '1GB'")

# Load historical transitions
con.read_parquet(
    PROPAGATION_FILE.as_posix()
).create_view("propagation")


def predict_delay(
    train_number,
    from_station,
    to_station,
    current_delay
):

    train_number = str(train_number).strip()
    from_station = from_station.strip().upper()
    to_station = to_station.strip().upper()

    if not train_number or not from_station or not to_station:
        raise ValueError("Train and station details are required.")

    if from_station == to_station:
        raise ValueError("Stations must be different.")

    # Search similar historical observations
    for tolerance in DELAY_TOLERANCES:

        query = """
        WITH matched AS (
            SELECT
                start_date,
                current_delay,
                next_delay,
                delay_change,
                sequence_gap,

                COUNT(*) OVER (
                    PARTITION BY start_date
                ) AS matches_per_journey

            FROM propagation

            WHERE train_number = ?
                AND from_station = ?
                AND to_station = ?
                AND ABS(current_delay - ?) <= ?
                AND sequence_gap >= 1
        )

        SELECT
            COUNT(*) AS sample_size,

            MEDIAN(delay_change)
                AS median_change,

            AVG(delay_change)
                AS mean_change,

            QUANTILE_CONT(delay_change, 0.10)
                AS p10_change,

            QUANTILE_CONT(delay_change, 0.90)
                AS p90_change,

            AVG(
                CASE
                    WHEN delay_change < 0
                    THEN 1.0
                    ELSE 0.0
                END
            ) AS recovery_rate,

            AVG(
                CASE
                    WHEN delay_change > 0
                    THEN 1.0
                    ELSE 0.0
                END
            ) AS increase_rate,

            AVG(
                CASE
                    WHEN delay_change = 0
                    THEN 1.0
                    ELSE 0.0
                END
            ) AS unchanged_rate

        FROM matched

        WHERE matches_per_journey = 1
        """

        result = con.execute(
            query,
            [
                train_number,
                from_station,
                to_station,
                current_delay,
                tolerance
            ]
        ).fetchall()[0]

        (
            sample_size,
            median_change,
            mean_change,
            p10_change,
            p90_change,
            recovery_rate,
            increase_rate,
            unchanged_rate
        ) = result

        # Use historical prediction when enough
        # matching observations are available
        if sample_size >= MIN_SAMPLES:

            predicted_delay = (
                current_delay + median_change
            )

            lower_estimate = (
                current_delay + p10_change
            )

            upper_estimate = (
                current_delay + p90_change
            )

            return {
                "train_number": train_number,

                "from_station": from_station,

                "to_station": to_station,

                "current_delay_min": current_delay,

                "predicted_delay_min": round(
                    predicted_delay, 2
                ),

                "expected_delay_change_min": round(
                    median_change, 2
                ),

                "mean_delay_change_min": round(
                    mean_change, 2
                ),

                "p10_delay_min": round(
                    lower_estimate, 2
                ),

                "p90_delay_min": round(
                    upper_estimate, 2
                ),

                "recovery_percentage": round(
                    recovery_rate * 100, 2
                ),

                "increase_percentage": round(
                    increase_rate * 100, 2
                ),

                "unchanged_percentage": round(
                    unchanged_rate * 100, 2
                ),

                "sample_size": sample_size,

                "matching_tolerance_min": tolerance,

                "prediction_method":
                    "conditional_historical",

                "fallback_used": False,

                "validated": False
            }

    # Fallback when insufficient evidence exists
    return {
        "train_number": train_number,

        "from_station": from_station,

        "to_station": to_station,

        "current_delay_min": current_delay,

        "predicted_delay_min": current_delay,

        "expected_delay_change_min": 0,

        "mean_delay_change_min": None,

        "p10_delay_min": None,

        "p90_delay_min": None,

        "recovery_percentage": None,

        "increase_percentage": None,

        "unchanged_percentage": None,

        "sample_size": sample_size,

        "matching_tolerance_min":
            DELAY_TOLERANCES[-1],

        "prediction_method":
            "constant_delay_baseline",

        "fallback_used": True,

        "validated": False,

        "reason":
            "Insufficient matching historical observations"
    }


# Find suitable examples from the actual dataset
def find_test_cases():

    query = """
    SELECT
        train_number,
        from_station,
        to_station,

        COUNT(*) AS observations,

        ROUND(
            MEDIAN(current_delay)
        ) AS typical_delay

    FROM propagation

    WHERE sequence_gap = 1
        AND current_delay BETWEEN 10 AND 60

    GROUP BY
        train_number,
        from_station,
        to_station

    HAVING COUNT(*) >= 30

    ORDER BY observations DESC,
             train_number,
             from_station,
             to_station

    LIMIT 5
    """

    return con.sql(query).fetchall()


# Main execution
if __name__ == "__main__":

    print("\nFOGBRIDGE DELAY PREDICTION ENGINE")

    print("Historical dataset loaded successfully!")

    try:

        print("\nFinding suitable test cases...")

        test_cases = find_test_cases()

        if not test_cases:
            print("No suitable automatic test cases found.")

        # Automatic testing
        for index, case in enumerate(test_cases, start=1):

            (
                train_number,
                from_station,
                to_station,
                observations,
                typical_delay
            ) = case

            print(f"\nTEST CASE {index}")
            print("-" * 50)

            prediction = predict_delay(
                train_number=train_number,
                from_station=from_station,
                to_station=to_station,
                current_delay=int(typical_delay)
            )

            print(
                json.dumps(
                    prediction,
                    indent=4
                )
            )

        # Manual prediction
        print("\nMANUAL PREDICTION")

        while True:

            choice = input(
                "\nPredict another train? (y/n): "
            ).strip().lower()

            if choice != "y":
                break

            try:

                train_number = input(
                    "Enter train number: "
                ).strip()

                from_station = input(
                    "Enter current station code: "
                ).strip().upper()

                to_station = input(
                    "Enter target station code: "
                ).strip().upper()

                current_delay = int(
                    input("Enter current delay in minutes: ")
                )

                prediction = predict_delay(
                    train_number,
                    from_station,
                    to_station,
                    current_delay
                )

                print("\nPREDICTION RESULT")

                print(
                    json.dumps(
                        prediction,
                        indent=4
                    )
                )

            except ValueError as error:
                print(f"Invalid input: {error}")

    finally:
        con.close()

    print("\nPrediction engine closed.")
