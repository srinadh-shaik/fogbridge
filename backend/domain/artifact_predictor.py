from statistics import median, quantiles


def predict_from_artifact(
    artifact: dict,
    current_delay: int,
) -> dict:
    """Generate a shadow prediction from a validated artifact."""

    if type(current_delay) is not int:
        raise ValueError("Current delay must be an integer.")

    if artifact.get("schema_version") != 1:
        raise ValueError("Unsupported schema version.")

    if artifact.get("model_version") != "conditional-median-v1":
        raise ValueError("Unsupported model version.")

    if artifact.get("deployment_mode") != "shadow_only":
        raise ValueError("Only shadow inference is supported.")

    observations = artifact["observations"]

    parameters = artifact["model_parameters"]

    minimum = parameters["minimum_samples"]

    tolerances = parameters["delay_tolerances_min"]

    if len(observations) != artifact["sample_count"]:
        raise ValueError("Sample count mismatch.")

    if type(minimum) is not int or minimum < 2:
        raise ValueError("Invalid minimum sample count.")

    if not tolerances or any(type(t) is not int or t < 0 for t in tolerances):
        raise ValueError("Invalid matching tolerances.")

    if tolerances != sorted(set(tolerances)):
        raise ValueError("Tolerances must be strictly increasing.")

    for row in observations:
        if (
            not isinstance(row, list)
            or len(row) != 3
            or type(row[1]) is not int
            or type(row[2]) is not int
        ):
            raise ValueError("Invalid historical observation.")

    matched = []

    for tolerance in tolerances:
        matched = [
            target_delay - source_delay
            for _, source_delay, target_delay in observations
            if abs(source_delay - current_delay) <= tolerance
        ]

        if len(matched) < minimum:
            continue

        median_change = median(matched)

        percentiles = quantiles(
            matched,
            n=10,
            method="inclusive",
        )

        return {
            "predicted_delay_min": round(current_delay + median_change, 2),
            "median_delay_change_min": round(median_change, 2),
            "p10_delay_min": round(current_delay + percentiles[0], 2),
            "p90_delay_min": round(current_delay + percentiles[8], 2),
            "sample_size": len(matched),
            "matching_tolerance_min": tolerance,
            "recovery_percentage": round(
                sum(x < 0 for x in matched) / len(matched) * 100,
                2,
            ),
            "increase_percentage": round(
                sum(x > 0 for x in matched) / len(matched) * 100,
                2,
            ),
            "fallback_used": False,
            "prediction_method": "conditional_historical",
        }

    return {
        "predicted_delay_min": current_delay,
        "median_delay_change_min": None,
        "p10_delay_min": None,
        "p90_delay_min": None,
        "sample_size": len(matched),
        "matching_tolerance_min": tolerances[-1],
        "recovery_percentage": None,
        "increase_percentage": None,
        "fallback_used": True,
        "prediction_method": "persistence_baseline",
    }
