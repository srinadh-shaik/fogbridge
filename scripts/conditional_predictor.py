import json
from statistics import median, quantiles

from config import DELAY_TOLERANCES, MIN_SAMPLES, MODEL_VERSION, TRAINING_CUTOFF
from station_pairs import get_station_pairs


def predict_delay(
    train_number: str,
    source: str,
    target: str,
    current_delay: int,
    source_event: str = "departure",
    target_event: str = "arrival",
    historical_rows: list[tuple] | None = None,
) -> dict:

    if historical_rows is None:
        rows = get_station_pairs(train_number, source, target, source_event, target_event)
    else:
        rows = historical_rows

    result = {
        "model_version": MODEL_VERSION,
        "training_cutoff": TRAINING_CUTOFF.isoformat(),
        "train_number": train_number,
        "source_station": source.upper(),
        "target_station": target.upper(),
        "source_event": source_event,
        "target_event": target_event,
        "current_delay_min": current_delay,
        "available_journeys": len(rows),
        "validated": False,
    }

    matched = []

    for tolerance in DELAY_TOLERANCES:
        matched = [row for row in rows if abs(row[8] - current_delay) <= tolerance]

        if len(matched) < MIN_SAMPLES:
            continue

        changes = [row[10] for row in matched]

        median_change = median(changes)

        percentiles = quantiles(changes, n=10, method="inclusive")

        p10 = percentiles[0]
        p90 = percentiles[8]

        predicted_delay = current_delay + median_change

        recovery_count = sum(change < 0 for change in changes)

        increase_count = sum(change > 0 for change in changes)

        result.update(
            {
                "predicted_delay_min": round(predicted_delay, 2),
                "median_delay_change_min": round(median_change, 2),
                "p10_delay_min": round(current_delay + p10, 2),
                "p90_delay_min": round(current_delay + p90, 2),
                "sample_size": len(matched),
                "matching_tolerance_min": tolerance,
                "recovery_percentage": round(recovery_count / len(matched) * 100, 2),
                "increase_percentage": round(increase_count / len(matched) * 100, 2),
                "prediction_method": "conditional_historical",
                "fallback_used": False,
            }
        )

        return result

    # Persistence baseline fallback
    result.update(
        {
            "predicted_delay_min": current_delay,
            "median_delay_change_min": None,
            "p10_delay_min": None,
            "p90_delay_min": None,
            "sample_size": len(matched),
            "matching_tolerance_min": DELAY_TOLERANCES[-1],
            "recovery_percentage": None,
            "increase_percentage": None,
            "prediction_method": "persistence_baseline",
            "fallback_used": True,
            "reason": "Insufficient historical observations",
        }
    )

    return result


def main() -> None:

    test_cases = [
        ("12075", "AWY", "ERS", 27),
        ("12639", "VN", "JTJ", 22),
        ("11107", "CKTD", "MKP", 26),
        ("01904", "JAT", "PTKC", 30),
        ("01904", "JAT", "LDH", 30),
    ]

    print("\nFOGBRIDGE CONDITIONAL PREDICTOR")

    for train, source, target, delay in test_cases:
        prediction = predict_delay(train, source, target, delay)

        print("\n" + "=" * 50)

        print(json.dumps(prediction, indent=4))


if __name__ == "__main__":
    main()
