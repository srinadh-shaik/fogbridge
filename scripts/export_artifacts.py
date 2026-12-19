import hashlib
import json
import os
import re
from datetime import UTC, date, datetime, time
from pathlib import Path
from statistics import median, quantiles
from zoneinfo import ZoneInfo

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


def _uncertainty(changes: list[int]) -> dict:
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

    return uncertainty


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

    uncertainty = _uncertainty(changes)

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
            "revision": _revision(),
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
            "delay_tolerances_min": list(DELAY_TOLERANCES),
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


def _revision() -> str | None:
    revision = os.getenv("FOGBRIDGE_DATASET_REVISION")
    if revision is not None and not re.fullmatch("[a-f0-9]{40}", revision):
        raise ValueError("Expected a full lowercase dataset commit SHA.")
    return revision


def _check_content(doc: dict, cutoff: datetime) -> None:
    if (
        doc["artifact_type"] != "conditional_delay_prediction"
        or doc["deployment_mode"] != "shadow_only"
        or doc["timezone"] != "Asia/Kolkata"
        or doc["cutoff_policy"] != "exclusive"
        or cutoff != TRAINING_CUTOFF
        or doc["columns"] != ["start_date", "source_delay_min", "target_delay_min"]
        or doc["uncertainty_scope"] != "unconditional_route_delay_change"
    ):
        raise ValueError("Unexpected artifact policy.")
    source = doc["source"]
    if (
        source["dataset"] != DATASET_NAME
        or source["config"] != DATASET_CONFIG
        or source["split"] != "train"
        or source["attribution"] != "https://huggingface.co/datasets/" + DATASET_NAME
    ):
        raise ValueError("Unexpected dataset.")
    revision = source.get("revision")
    expected = _revision()
    if (revision is not None and not re.fullmatch("[a-f0-9]{40}", revision)) or (
        expected is not None and revision != expected
    ):
        raise ValueError("Invalid dataset revision.")
    route = doc["route"]
    for key in ("source_station", "target_station"):
        if not re.fullmatch("[A-Z0-9]+", route[key]):
            raise ValueError("Invalid station.")
    if (
        route["source_station"] == route["target_station"]
        or route["source_event"] != "departure"
        or route["target_event"] != "arrival"
    ):
        raise ValueError("Invalid route.")
    expected_parameters = {
        "minimum_samples": MIN_SAMPLES,
        "delay_tolerances_min": DELAY_TOLERANCES,
        "aggregation": "median",
        "fallback": "persistence_baseline",
    }
    if canonical_json(doc["model_parameters"]) != canonical_json(expected_parameters):
        raise ValueError("Invalid model parameters.")
    seen = set()
    changes = []
    for row in doc["observations"]:
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError("Invalid observation.")
        day, start, end = row
        parsed = date.fromisoformat(day)
        midnight = datetime.combine(parsed, time.min, ZoneInfo("Asia/Kolkata"))
        if (
            parsed.isoformat() != day
            or day in seen
            or midnight >= cutoff
            or type(start) is not int
            or type(end) is not int
        ):
            raise ValueError("Invalid observation.")
        seen.add(day)
        changes.append(end - start)
    if canonical_json(doc["uncertainty"]) != canonical_json(_uncertainty(changes)):
        raise ValueError("Invalid uncertainty.")


def validate_artifact(artifact: dict) -> None:
    """Normalize malformed input errors before publication."""
    try:
        _validate(artifact)
    except (TypeError, KeyError, AttributeError, OverflowError, RecursionError) as exc:
        raise ValueError("Malformed artifact.") from exc


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key.")
        result[key] = value
    return result


def read_artifact(path: Path) -> dict:
    """Validate a local export against this pipeline's configuration."""
    with path.open("rb") as stream:
        data = stream.read(1_048_577)
    if len(data) > 1_048_576:
        raise ValueError("Oversized artifact.")
    try:
        doc = json.loads(data, object_pairs_hook=_unique_object)
        validate_artifact(doc)
    except RecursionError as exc:
        raise ValueError("Excessive JSON nesting.") from exc
    return doc


def _validate(artifact: dict) -> None:
    """Check artifact consistency before export."""

    if type(artifact["schema_version"]) is not int or artifact["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Invalid schema version.")

    if artifact["model_version"] != MODEL_VERSION:
        raise ValueError("Invalid model version.")

    if type(artifact["sample_count"]) is not int or not isinstance(artifact["observations"], list):
        raise ValueError("Invalid sample data.")
    if artifact["sample_count"] != len(artifact["observations"]):
        raise ValueError("Sample count mismatch.")

    train = artifact["route"]["train_number"]

    if not isinstance(train, str) or not re.fullmatch("[0-9]+", train):
        raise ValueError("Invalid train number.")

    cutoff = datetime.fromisoformat(artifact["training_cutoff"])

    generated = datetime.fromisoformat(artifact["generated_at"])

    if cutoff.utcoffset() is None:
        raise ValueError("Naive training cutoff.")

    if generated.utcoffset() is None:
        raise ValueError("Naive generation time.")

    if generated < cutoff:
        raise ValueError("Generation time precedes cutoff.")

    _check_content(artifact, cutoff)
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
    read_artifact(temporary)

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
