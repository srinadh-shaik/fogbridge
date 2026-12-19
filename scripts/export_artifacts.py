import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from statistics import median, quantiles

from config import (
    ARTIFACT_DIR,
    DATASET_CONFIG,
    DATASET_NAME,
    DELAY_TOLERANCES,
    MIN_SAMPLES,
    MODEL_VERSION,
    SCHEMA_VERSION,
    TRAINING_CUTOFF,
)
from station_pairs import get_station_pairs

# Initial integration routes
ROUTES = [
    ("12075", "AWY", "ERS"),
    ("12639", "VN", "JTJ"),
    ("11107", "CKTD", "MKP"),
    ("01904", "JAT", "PTKC"),
    ("01904", "JAT", "LDH"),
]


def canonical_json(data: dict) -> bytes:
    """Serialize JSON consistently for checksums."""

    return json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def generate_checksum(data: dict) -> str:
    """Generate a SHA-256 content checksum."""

    return hashlib.sha256(canonical_json(data)).hexdigest()


def build_artifact(
    train_number: str,
    source: str,
    target: str,
    source_event: str = "departure",
    target_event: str = "arrival",
) -> dict:

    rows = get_station_pairs(
        train_number,
        source,
        target,
        source_event,
        target_event,
    )

    observations = []

    for row in rows:
        if row[11] >= TRAINING_CUTOFF or row[12] >= TRAINING_CUTOFF:
            raise ValueError("Historical cutoff violation.")

        observations.append(
            [
                row[1].isoformat(),
                row[8],
                row[9],
            ]
        )

    changes = [target_delay - source_delay for _, source_delay, target_delay in observations]

    uncertainty = {
        "p10_change_min": None,
        "median_change_min": None,
        "p90_change_min": None,
    }

    if len(changes) >= MIN_SAMPLES:
        percentiles = quantiles(
            changes,
            n=10,
            method="inclusive",
        )

        uncertainty = {
            "p10_change_min": round(percentiles[0], 2),
            "median_change_min": round(median(changes), 2),
            "p90_change_min": round(percentiles[8], 2),
        }

    artifact = {
        "schema_version": SCHEMA_VERSION,
        "artifact_type": "conditional_delay_prediction",
        "model_version": MODEL_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "training_cutoff": TRAINING_CUTOFF.isoformat(),
        "cutoff_policy": "exclusive",
        "timezone": "Asia/Kolkata",
        "source": {
            "dataset": DATASET_NAME,
            "config": DATASET_CONFIG,
            "split": "train",
            "attribution": ("https://huggingface.co/datasets/" + DATASET_NAME),
        },
        "route": {
            "train_number": train_number,
            "source_station": source,
            "target_station": target,
            "source_event": source_event,
            "target_event": target_event,
        },
        "model_parameters": {
            "minimum_samples": MIN_SAMPLES,
            "delay_tolerances_min": DELAY_TOLERANCES,
            "aggregation": "median",
            "fallback": "persistence_baseline",
        },
        "sample_count": len(observations),
        "columns": [
            "start_date",
            "source_delay_min",
            "target_delay_min",
        ],
        "observations": observations,
        "uncertainty": uncertainty,
        "uncertainty_scope": "unconditional_route_delay_change",
        "deployment_mode": "shadow_only",
    }

    artifact["sha256"] = generate_checksum(artifact)

    return artifact


def validate_artifact(artifact: dict) -> None:
    """Check artifact consistency before export."""

    if artifact["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Invalid schema version.")

    if artifact["model_version"] != MODEL_VERSION:
        raise ValueError("Invalid model version.")

    if artifact["sample_count"] != len(artifact["observations"]):
        raise ValueError("Sample count mismatch.")

    train = artifact["route"]["train_number"]

    if not isinstance(train, str) or not train.isdigit():
        raise ValueError("Invalid train number.")

    cutoff = datetime.fromisoformat(artifact["training_cutoff"])

    generated = datetime.fromisoformat(artifact["generated_at"])

    if cutoff.utcoffset() is None:
        raise ValueError("Naive training cutoff.")

    if generated.utcoffset() is None:
        raise ValueError("Naive generation time.")

    if generated < cutoff:
        raise ValueError("Generation time precedes cutoff.")

    payload = artifact.copy()

    stored_checksum = payload.pop("sha256")

    calculated_checksum = generate_checksum(payload)

    if stored_checksum != calculated_checksum:
        raise ValueError("Checksum mismatch.")


def save_artifact(artifact: dict) -> Path:
    """Save using an atomic file replacement."""

    validate_artifact(artifact)

    route = artifact["route"]

    directory = ARTIFACT_DIR / f"v{SCHEMA_VERSION}" / route["train_number"]

    directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    filename = (
        f"{route['source_station']}_"
        f"{route['target_station']}_"
        f"{route['source_event']}_"
        f"{route['target_event']}.json"
    )

    output = directory / filename

    temporary = output.with_suffix(".tmp")

    temporary.write_bytes(canonical_json(artifact) + b"\n")

    # Read back and verify
    saved = json.loads(temporary.read_text(encoding="utf-8"))

    validate_artifact(saved)

    temporary.replace(output)

    return output


def main() -> None:

    print("\nFOGBRIDGE ARTIFACT GENERATOR")

    print(f"Model: {MODEL_VERSION}")
    print(f"Schema: {SCHEMA_VERSION}")
    print(f"Training cutoff: {TRAINING_CUTOFF}")

    exported = 0
    total_size = 0
    insufficient = 0

    for train, source, target in ROUTES:
        print("\n" + "=" * 50)

        print(f"Train: {train}")
        print(f"Route: {source} -> {target}")

        artifact = build_artifact(
            train,
            source,
            target,
        )

        output = save_artifact(artifact)

        size = output.stat().st_size

        total_size += size
        exported += 1

        if artifact["sample_count"] < MIN_SAMPLES:
            insufficient += 1

        print(f"Historical samples: {artifact['sample_count']}")

        print(f"Artifact size: {size / 1024:.2f} KB")

        print("Checksum verified.")

        print(f"Saved: {output}")

    print("\n" + "=" * 50)

    print("ARTIFACT EXPORT COMPLETED")

    print(f"Total artifacts: {exported}")

    print(f"Below minimum sample count: {insufficient}")

    print(f"Total size: {total_size / 1024:.2f} KB")

    print(f"Output directory: {ARTIFACT_DIR}")


if __name__ == "__main__":
    main()
