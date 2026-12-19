import json
import runpy
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest


@pytest.fixture
def pipeline(monkeypatch, tmp_path):
    """Create an isolated historical artifact pipeline."""

    monkeypatch.delenv("FOGBRIDGE_DATASET_REVISION", raising=False)

    config = ModuleType("config")

    config.ARTIFACT_DIR = tmp_path
    config.DATASET_NAME = "pjay-in/indian-railways-delays"
    config.DATASET_CONFIG = "2026-10-10_"
    config.DELAY_TOLERANCES = [5, 10, 20, 30]
    config.MIN_SAMPLES = 10
    config.MODEL_VERSION = "conditional-median-v1"
    config.SCHEMA_VERSION = 1

    config.TRAINING_CUTOFF = datetime.fromisoformat("2020-12-01T00:00:00+05:30")

    pairs = ModuleType("station_pairs")

    rows = []

    for day in range(1, 11):
        row = [None] * 13

        row[1] = date(2020, 11, day)
        row[8:10] = [20, 15]

        row[11:13] = [datetime(2020, 11, day, h, tzinfo=UTC) for h in (9, 10)]

        rows.append(row)

    pairs.get_station_pairs = Mock(return_value=rows)

    monkeypatch.setitem(sys.modules, "config", config)
    monkeypatch.setitem(sys.modules, "station_pairs", pairs)

    script = Path(__file__).resolve().parents[2] / "scripts" / "export_artifacts.py"

    return runpy.run_path(str(script))


@pytest.fixture
def doc(pipeline):
    """Generate a valid synthetic prediction artifact."""

    return pipeline["build_artifact"](
        "01904",
        "JAT",
        "LDH",
    )


@pytest.mark.parametrize(
    ("path", "bad"),
    [
        (("deployment_mode",), "live"),
        (("schema_version",), True),
        (("route", "source_station"), "../JAT"),
        (("route", "target_station"), "JAT"),
        (("route", "target_event"), "departure"),
        (("route", "train_number"), 1904),
        (("source", "dataset"), "other"),
        (("source", "revision"), "short"),
        (("model_parameters", "minimum_samples"), 2),
        (("model_parameters", "delay_tolerances_min"), [10, 5]),
        (("observations", 0, 1), True),
        (("observations", 0, 0), "2020-11-02"),
        (("observations", 0, 0), "2020-12-01"),
        (("observations", 0, 0), "2020-02-31"),
        (("observations", 0), []),
        (("uncertainty", "median_change_min"), 123),
        (("training_cutoff",), "2020-12-03T00:00:00+05:30"),
    ],
    ids=[
        "invalid-deployment-mode",
        "invalid-schema-version",
        "invalid-source-station",
        "identical-stations",
        "invalid-target-event",
        "numeric-train-number",
        "incorrect-dataset",
        "invalid-revision",
        "invalid-minimum-samples",
        "invalid-tolerances",
        "boolean-delay",
        "duplicate-observation-date",
        "cutoff-violation",
        "invalid-calendar-date",
        "empty-observation",
        "incorrect-uncertainty",
        "unexpected-training-cutoff",
    ],
)
def test_invalid_content_with_recomputed_checksum(
    pipeline,
    doc,
    path,
    bad,
    tmp_path,
):
    """Reject invalid content even with a recomputed checksum."""

    node = doc

    for part in path[:-1]:
        node = node[part]

    node[path[-1]] = bad

    del doc["sha256"]

    doc["sha256"] = pipeline["generate_checksum"](doc)

    file = tmp_path / "bad.json"

    file.write_text(
        json.dumps(doc),
        encoding="utf-8",
    )

    with pytest.raises(ValueError):
        pipeline["read_artifact"](file)


@pytest.mark.parametrize(
    "raw",
    [
        b"{",
        b"[]",
        b"{}",
        b'{"a":1,"a":2}',
        b" " * 1048577,
    ],
    ids=[
        "malformed-json",
        "json-array",
        "empty-object",
        "duplicate-keys",
        "oversized-file",
    ],
)
def test_invalid_json_file(pipeline, tmp_path, raw):
    """Reject malformed, duplicate-key and oversized JSON files."""

    path = tmp_path / "invalid.json"

    path.write_bytes(raw)

    with pytest.raises(ValueError):
        pipeline["read_artifact"](path)


def test_revision_policy(pipeline, doc, monkeypatch):
    """Verify dataset revision tracking and enforcement."""

    assert doc["source"]["revision"] is None

    pipeline["validate_artifact"](doc)

    monkeypatch.setenv(
        "FOGBRIDGE_DATASET_REVISION",
        "a" * 40,
    )

    with pytest.raises(ValueError, match="revision"):
        pipeline["validate_artifact"](doc)

    pinned = pipeline["build_artifact"](
        "01904",
        "JAT",
        "LDH",
    )

    assert pinned["source"]["revision"] == "a" * 40

    output = pipeline["save_artifact"](pinned)

    assert pipeline["read_artifact"](output) == pinned

    monkeypatch.setenv(
        "FOGBRIDGE_DATASET_REVISION",
        "b" * 40,
    )

    with pytest.raises(ValueError, match="revision"):
        pipeline["read_artifact"](output)
