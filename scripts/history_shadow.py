"""Opt-in local artifact comparison; never a source of passenger timings."""

import re
from datetime import UTC, datetime
from pathlib import Path

from backend.domain.artifact_predictor import predict_from_artifact


def compare_local_artifact(
    train: str,
    source: str,
    target: str,
    delay: int,
    records: list,
    offline_prediction: dict,
) -> str:
    """Compare against the exact local data used by the explorer, without publishing output."""
    if (
        not re.fullmatch(r"[0-9]{5}", train)
        or any(not re.fullmatch(r"[A-Z0-9]{1,10}", station) for station in (source, target))
        or source == target
    ):
        return "INVALID_ROUTE"
    try:
        from config import ARTIFACT_DIR, TRAINING_CUTOFF
        from export_artifacts import read_artifact

        path = Path(ARTIFACT_DIR) / "v1" / train / f"{source}_{target}_departure_arrival.json"
        artifact = read_artifact(path)
        route = {
            "train_number": train,
            "source_station": source,
            "target_station": target,
            "source_event": "departure",
            "target_event": "arrival",
        }
        if artifact["route"] != route:
            return "ROUTE_MISMATCH"
        cutoff = datetime.fromisoformat(artifact["training_cutoff"])
        generated = datetime.fromisoformat(artifact["generated_at"])
        if cutoff != TRAINING_CUTOFF or not cutoff <= generated <= datetime.now(UTC):
            return "CUTOFF_MISMATCH"
        # A checksum alone does not establish identical training data. Compare the actual rows.
        if sorted(artifact["observations"]) != sorted(records):
            return "SNAPSHOT_MISMATCH"
        shadow = predict_from_artifact(artifact, delay)
        matches = all(offline_prediction.get(k) == v for k, v in shadow.items())
        return "MATCH" if matches else "DIFFERENT"
    except FileNotFoundError:
        return "NOT_EXPORTED"
    except (OSError, ValueError, TypeError, RuntimeError, ImportError, KeyError, OverflowError):
        return "UNAVAILABLE"
