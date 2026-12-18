import json

from backend.domain.data_quality import (
    assess_data_quality
)

predictions = [
    {
        "train_number": "12075",
        "sample_size": 33,
        "matching_tolerance_min": 5,
        "p10_delay_min": 11,
        "p90_delay_min": 29,
        "fallback_used": False
    },
    {
        "train_number": "12639",
        "sample_size": 39,
        "matching_tolerance_min": 5,
        "p10_delay_min": 8.8,
        "p90_delay_min": 12.2,
        "fallback_used": False
    },
    {
        "train_number": "11107",
        "sample_size": 26,
        "matching_tolerance_min": 5,
        "p10_delay_min": 0,
        "p90_delay_min": 9,
        "fallback_used": False
    },
    {
        "train_number": "01904",
        "sample_size": 4,
        "matching_tolerance_min": 30,
        "p10_delay_min": None,
        "p90_delay_min": None,
        "fallback_used": True
    }
]

for prediction in predictions:

    result = assess_data_quality(prediction)

    print("\nTrain:", prediction["train_number"])

    print(json.dumps(result, indent=4))
