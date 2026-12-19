from config import TRAIN_ARRIVALS, TRAIN_DEPARTURES, TRAINING_CUTOFF, get_connection

con = get_connection()

con.read_parquet(TRAIN_ARRIVALS.as_posix()).create_view("arrivals")

con.read_parquet(TRAIN_DEPARTURES.as_posix()).create_view("departures")


def get_station_pairs(
    train_number: str,
    source: str,
    target: str,
    source_event: str = "departure",
    target_event: str = "arrival",
) -> list[tuple]:

    if not isinstance(train_number, str):
        raise TypeError("Train number must be a string.")

    train_number = train_number.strip()

    source = source.strip().upper()
    target = target.strip().upper()

    if source == target:
        raise ValueError("Source and target must be different.")

    tables = {"arrival": "arrivals", "departure": "departures"}

    if source_event not in tables:
        raise ValueError("Invalid source event.")

    if target_event not in tables:
        raise ValueError("Invalid target event.")

    source_table = tables[source_event]
    target_table = tables[target_event]

    query = f"""
    WITH source_stops AS (

        SELECT
            *,
            COUNT(*) OVER (
                PARTITION BY train_number, start_date
            ) AS visits

        FROM {source_table}

        WHERE train_number = ?
            AND station_code = ?
            AND scheduled_at < ?
            AND observed_at < ?
    ),

    target_stops AS (

        SELECT
            *,
            COUNT(*) OVER (
                PARTITION BY train_number, start_date
            ) AS visits

        FROM {target_table}

        WHERE train_number = ?
            AND station_code = ?
            AND scheduled_at < ?
            AND observed_at < ?
    )

    SELECT
        a.train_number,
        a.start_date,
        a.station_code AS source_station,
        b.station_code AS target_station,

        a.seq AS source_sequence,
        b.seq AS target_sequence,

        a.event_type AS source_event,
        b.event_type AS target_event,

        a.delay_minutes AS source_delay,
        b.delay_minutes AS target_delay,

        b.delay_minutes - a.delay_minutes
            AS delay_change,

        a.observed_at AS source_observed_at,
        b.observed_at AS target_observed_at

    FROM source_stops a

    INNER JOIN target_stops b

        ON a.train_number = b.train_number
        AND a.start_date = b.start_date

    WHERE a.seq < b.seq
        AND a.visits = 1
        AND b.visits = 1
        AND a.scheduled_at < b.scheduled_at
        AND a.observed_at <= b.observed_at

    ORDER BY a.start_date
    """

    return con.execute(
        query,
        [
            train_number,
            source,
            TRAINING_CUTOFF,
            TRAINING_CUTOFF,
            train_number,
            target,
            TRAINING_CUTOFF,
            TRAINING_CUTOFF,
        ],
    ).fetchall()


def main() -> None:

    print("\nFOGBRIDGE EXACT STATION MATCHING")

    print("Training cutoff:", TRAINING_CUTOFF)

    test_cases = [
        ("12075", "AWY", "ERS"),
        ("12639", "VN", "JTJ"),
        ("11107", "CKTD", "MKP"),
        ("01904", "JAT", "PTKC"),
        ("01904", "JAT", "LDH"),
    ]

    for train, source, target in test_cases:
        print("\n" + "=" * 50)

        print(f"Train: {train}")
        print(f"Route: {source} -> {target}")

        rows = get_station_pairs(train, source, target)

        print(f"Matched journeys: {len(rows)}")

        if not rows:
            print("No unambiguous matching records.")
            continue

        changes = [row[10] for row in rows]

        average_change = sum(changes) / len(changes)

        print(f"Average delay change: {average_change:.2f} minutes")

        print("\nSample records:")

        for row in rows[:5]:
            print(
                f"Date: {row[1]} | "
                f"Source delay: {row[8]} | "
                f"Target delay: {row[9]} | "
                f"Change: {row[10]}"
            )


if __name__ == "__main__":
    try:
        main()
    finally:
        con.close()
