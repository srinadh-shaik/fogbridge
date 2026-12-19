import json
import runpy
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest


@pytest.fixture
def exporter(monkeypatch, tmp_path):
    """Load exporter with isolated offline dependencies."""

    config = ModuleType("config")

    config.ARTIFACT_DIR = tmp_path / "artifacts"
    config.DATASET_NAME = "pjay-in/indian-railways-delays"
    config.DATASET_CONFIG = "2026-10-10_"
    config.DELAY_TOLERANCES = [5, 10, 20, 30]
    config.MIN_SAMPLES = 10
    config.MODEL_VERSION = "conditional-median-v1"
    config.SCHEMA_VERSION = 1

    config.TRAINING_CUTOFF = datetime.fromisoformat("2020-12-01T00:00:00+05:30")

    station_pairs = ModuleType("station_pairs")

    station_pairs.get_station_pairs = Mock(return_value=[])

    monkeypatch.setitem(sys.modules, "config", config)
    monkeypatch.setitem(sys.modules, "station_pairs", station_pairs)

    script = Path(__file__).resolve().parents[2] / "scripts" / "export_artifacts.py"

    return runpy.run_path(str(script))


@pytest.fixture
def artifact(exporter):
    """Generate a valid synthetic artifact."""

    return exporter["build_artifact"](
        "01904",
        "JAT",
        "PTKC",
    )


def make_row(source_time, target_time):
    """Construct a synthetic station-pair record."""

    row = [None] * 13

    row[1] = date(2020, 11, 20)
    row[8] = 20
    row[9] = 15
    row[11] = source_time
    row[12] = target_time

    return tuple(row)


def test_valid_artifact(exporter, artifact):
    exporter["validate_artifact"](artifact)


def test_checksum_length(artifact):
    assert len(artifact["sha256"]) == 64


def test_checksum_deterministic(exporter):
    data = {"train": "01904", "delay": 20}

    first = exporter["generate_checksum"](data)
    second = exporter["generate_checksum"](data)

    assert first == second


def test_checksum_key_order(exporter):
    first = {"train": "01904", "delay": 20}
    second = {"delay": 20, "train": "01904"}

    assert exporter["generate_checksum"](first) == exporter["generate_checksum"](second)


def test_tampered_artifact(exporter, artifact):
    artifact["route"]["target_station"] = "LDH"

    with pytest.raises(ValueError, match="Checksum mismatch"):
        exporter["validate_artifact"](artifact)


def test_corrupted_checksum(exporter, artifact):
    artifact["sha256"] = "0" * 64

    with pytest.raises(ValueError, match="Checksum mismatch"):
        exporter["validate_artifact"](artifact)


def test_invalid_schema(exporter, artifact):
    artifact["schema_version"] = 999

    with pytest.raises(ValueError, match="Invalid schema"):
        exporter["validate_artifact"](artifact)


def test_invalid_model(exporter, artifact):
    artifact["model_version"] = "unknown-model"

    with pytest.raises(ValueError, match="Invalid model"):
        exporter["validate_artifact"](artifact)


def test_invalid_sample_count(exporter, artifact):
    artifact["sample_count"] = 999

    with pytest.raises(ValueError, match="Sample count mismatch"):
        exporter["validate_artifact"](artifact)


def test_leading_zero_preserved(artifact):
    assert artifact["route"]["train_number"] == "01904"
    assert isinstance(artifact["route"]["train_number"], str)


@pytest.mark.parametrize(
    "train",
    [1904, "", "ABC12", None, "01-04"],
)
def test_invalid_train_number(exporter, artifact, train):
    artifact["route"]["train_number"] = train

    with pytest.raises(ValueError, match="Invalid train number"):
        exporter["validate_artifact"](artifact)


def test_naive_training_cutoff(exporter, artifact):
    artifact["training_cutoff"] = "2020-12-01T00:00:00"

    with pytest.raises(ValueError, match="Naive training cutoff"):
        exporter["validate_artifact"](artifact)


def test_naive_generation_time(exporter, artifact):
    artifact["generated_at"] = "2020-12-20T00:00:00"

    with pytest.raises(ValueError, match="Naive generation time"):
        exporter["validate_artifact"](artifact)


def test_generation_before_cutoff(exporter, artifact):
    artifact["generated_at"] = "2020-11-01T00:00:00+05:30"

    with pytest.raises(ValueError, match="Generation time precedes"):
        exporter["validate_artifact"](artifact)


@pytest.mark.parametrize(
    ("source_offset", "target_offset"),
    [
        (0, 10),
        (-10, 0),
        (1, 20),
        (-30, 15),
    ],
)
def test_historical_cutoff_enforcement(
    exporter,
    source_offset,
    target_offset,
):
    cutoff = exporter["TRAINING_CUTOFF"]

    row = make_row(
        cutoff + timedelta(minutes=source_offset),
        cutoff + timedelta(minutes=target_offset),
    )

    exporter["get_station_pairs"].return_value = [row]

    with pytest.raises(ValueError, match="Historical cutoff violation"):
        exporter["build_artifact"](
            "01904",
            "JAT",
            "PTKC",
        )


def test_valid_historical_observation(exporter):
    cutoff = exporter["TRAINING_CUTOFF"]

    row = make_row(
        cutoff - timedelta(minutes=30),
        cutoff - timedelta(minutes=1),
    )

    exporter["get_station_pairs"].return_value = [row]

    result = exporter["build_artifact"](
        "01904",
        "JAT",
        "PTKC",
    )

    assert result["sample_count"] == 1
    assert result["observations"] == [["2020-11-20", 20, 15]]


def test_insufficient_sample_uncertainty(artifact):
    assert artifact["uncertainty"]["p10_change_min"] is None
    assert artifact["uncertainty"]["median_change_min"] is None
    assert artifact["uncertainty"]["p90_change_min"] is None


def test_sufficient_sample_uncertainty(exporter):
    rows = []

    for day in range(1, 11):
        source = datetime(2020, 11, day, 10, tzinfo=UTC)
        target = source + timedelta(hours=1)

        row = list(make_row(source, target))
        row[1] = source.date()

        rows.append(tuple(row))

    exporter["get_station_pairs"].return_value = rows

    result = exporter["build_artifact"](
        "12075",
        "AWY",
        "ERS",
    )

    assert result["sample_count"] == 10
    assert result["uncertainty"]["p10_change_min"] == -5
    assert result["uncertainty"]["median_change_min"] == -5
    assert result["uncertainty"]["p90_change_min"] == -5


def test_shadow_only_generation(artifact):
    assert artifact["deployment_mode"] == "shadow_only"


def test_event_identity(artifact):
    assert artifact["route"]["source_event"] == "departure"
    assert artifact["route"]["target_event"] == "arrival"


def test_source_provenance(artifact):
    assert artifact["source"]["dataset"] == "pjay-in/indian-railways-delays"
    assert artifact["source"]["split"] == "train"
    assert artifact["cutoff_policy"] == "exclusive"


def test_save_and_reload(exporter, artifact):
    output = exporter["save_artifact"](artifact)

    assert output.exists()

    saved = json.loads(output.read_text(encoding="utf-8"))

    assert saved == artifact

    exporter["validate_artifact"](saved)


def test_output_directory(exporter, artifact):
    output = exporter["save_artifact"](artifact)

    assert output.parent.name == "01904"
    assert output.parent.parent.name == "v1"
    assert output.name == "JAT_PTKC_departure_arrival.json"


def test_no_temporary_file_after_save(exporter, artifact):
    output = exporter["save_artifact"](artifact)

    assert not output.with_suffix(".tmp").exists()


def test_invalid_artifact_cannot_replace_valid_file(
    exporter,
    artifact,
):
    output = exporter["save_artifact"](artifact)

    original = output.read_bytes()

    artifact["sha256"] = "invalid"

    with pytest.raises(ValueError, match="Checksum mismatch"):
        exporter["save_artifact"](artifact)

    assert output.read_bytes() == original


def test_reject_nan_serialization(exporter):
    with pytest.raises(ValueError):
        exporter["canonical_json"]({"delay": float("nan")})
