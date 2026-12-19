import json

from conditional_predictor import predict_delay
from config import ARTIFACT_DIR, SCHEMA_VERSION
from export_artifacts import ROUTES, validate_artifact
from station_pairs import get_station_pairs

from backend.domain.artifact_predictor import (
    predict_from_artifact,
)

TEST_DELAYS = [-10, 0, 5, 10, 15, 20, 22, 25, 26, 27, 30, 35, 45, 60, 90, 120, 180]


def main() -> None:

    print("\nFOGBRIDGE ARTIFACT EQUIVALENCE TEST")

    passed = 0
    failed = 0

    for train, source, target in ROUTES:
        path = (
            ARTIFACT_DIR
            / f"v{SCHEMA_VERSION}"
            / train
            / f"{source}_{target}_departure_arrival.json"
        )

        artifact = json.loads(path.read_text(encoding="utf-8"))

        validate_artifact(artifact)

        expected_route = {
            "train_number": train,
            "source_station": source,
            "target_station": target,
            "source_event": "departure",
            "target_event": "arrival",
        }

        if artifact["route"] != expected_route:
            raise ValueError("Artifact route mismatch.")

        historical_rows = get_station_pairs(train, source, target)

        print("\n" + "=" * 50)
        print(f"Train: {train}")
        print(f"Route: {source} -> {target}")

        for delay in TEST_DELAYS:
            original = predict_delay(
                train_number=train,
                source=source,
                target=target,
                current_delay=delay,
                historical_rows=historical_rows,
            )

            exported = predict_from_artifact(
                artifact,
                delay,
            )

            differences = {
                key: {
                    "original": original[key],
                    "artifact": value,
                }
                for key, value in exported.items()
                if original[key] != value
            }

            if differences:
                failed += 1

                print(f"FAILED: Delay {delay}")

                print(json.dumps(differences, indent=4))

            else:
                passed += 1

                print(f"PASSED: Delay {delay} -> {exported['predicted_delay_min']} min")

    print("\n" + "=" * 50)
    print("ARTIFACT VALIDATION SUMMARY")

    print(f"Total tests: {passed + failed}")
    print(f"Passed: {passed}")
    print(f"Failed: {failed}")

    if failed:
        raise RuntimeError("Artifact prediction equivalence failed.")

    print("\nALL ARTIFACT PREDICTIONS MATCH!")


if __name__ == "__main__":
    main()
