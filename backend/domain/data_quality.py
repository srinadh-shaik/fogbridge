from typing import Any


def assess_data_quality(
    prediction: dict[str, Any]
) -> dict[str, Any]:

    sample_size = prediction.get("sample_size", 0)
    tolerance = prediction.get("matching_tolerance_min")
    p10 = prediction.get("p10_delay_min")
    p90 = prediction.get("p90_delay_min")
    fallback = prediction.get("fallback_used", False)

    reasons = []

    # Calculate historical interval width
    interval_width = None

    if p10 is not None and p90 is not None:
        interval_width = round(p90 - p10, 2)

        if interval_width < 0:
            raise ValueError("Invalid prediction interval")

    # Insufficient historical evidence
    if fallback or sample_size < 10:
        return {
            "evidence_quality": "INSUFFICIENT",
            "sample_size": sample_size,
            "interval_width_min": interval_width,
            "fallback_used": fallback,
            "validated": False,
            "reasons": [
                "Insufficient matching historical journeys."
            ]
        }

    # Evaluate sample size
    if sample_size >= 30:
        sample_score = 3
        reasons.append("At least 30 matching journeys.")

    elif sample_size >= 15:
        sample_score = 2
        reasons.append("Moderate historical sample size.")

    else:
        sample_score = 1
        reasons.append("Limited historical sample size.")

    # Evaluate matching tolerance
    if tolerance is None:
        tolerance_score = 0
        reasons.append("Matching tolerance unavailable.")

    elif tolerance <= 5:
        tolerance_score = 3
        reasons.append("Closely matched historical delays.")

    elif tolerance <= 15:
        tolerance_score = 2
        reasons.append("Moderately similar historical delays.")

    else:
        tolerance_score = 1
        reasons.append("Wide historical matching tolerance.")

    # Evaluate historical uncertainty
    if interval_width is None:
        interval_score = 0
        reasons.append("Historical interval unavailable.")

    elif interval_width <= 10:
        interval_score = 3
        reasons.append("Low historical variability.")

    elif interval_width <= 30:
        interval_score = 2
        reasons.append("Moderate historical variability.")

    else:
        interval_score = 1
        reasons.append("High historical variability.")

    total_score = (
        sample_score
        + tolerance_score
        + interval_score
    )

    # Experimental evidence classification
    if tolerance is None or interval_width is None:
        quality = "LOW"

    elif total_score == 9:
        quality = "HIGH"

    elif total_score >= 6:
        quality = "MODERATE"

    else:
        quality = "LOW"

    return {
        "evidence_quality": quality,
        "evidence_score": total_score,
        "maximum_score": 9,
        "sample_size": sample_size,
        "matching_tolerance_min": tolerance,
        "interval_width_min": interval_width,
        "fallback_used": fallback,
        "validated": False,
        "reasons": reasons
    }
