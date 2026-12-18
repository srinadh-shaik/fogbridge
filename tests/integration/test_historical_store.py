"""Synthetic dataset viewer envelopes. Never open a research cache or contact a provider."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest

from backend.adapters import build_historical, check_historical
from backend.adapters.build_historical import build, cache_name, normalize
from backend.adapters.historical_store import SOURCE, HistoricalStore
from backend.domain.historical import IST, Schedule

PLAN = Schedule("00111", "00222", "AAA", "09:00", "10:00")
CUTOFF = datetime(2025, 1, 10, tzinfo=UTC)
ARGS = [
    "--incoming",
    "00111",
    "--onward",
    "00222",
    "--station",
    "aaa",
    "--arrival",
    "09:00",
    "--departure",
    "10:00",
]


def _row(onward=False, **changes):
    return {
        "train_number": "00222" if onward else "00111",
        "start_date": "2025-01-05" if onward else "2025-01-04",
        "station_code": "AAA",
        "seq": 4,
        "run_quality": 0.7,
        "status": "completed",
        "scheduled_arrival": "2025-01-05T03:30:00Z",
        "actual_arrival": "2025-01-05T09:05:00+05:30",
        "scheduled_departure": "2025-01-05T04:30:00Z",
        "actual_departure": "2025-01-05T04:30:00Z",
        "arrival_delay_min": 5,
        "departure_delay_min": 0,
        "arrival_reported": True,
        "departure_reported": True,
    } | changes


def _envelope(*rows):
    return {
        "partial": False,
        "num_rows_total": len(rows),
        "num_rows_per_page": 100,
        "rows": [{"row_idx": i, "row": row, "truncated_cells": []} for i, row in enumerate(rows)],
        "features": [{"name": name} for name in _row()],
    }


def _cache(tmp_path):
    path = tmp_path / "cache"
    path.mkdir()
    for onward in (False, True):
        row = _row(onward)
        name = cache_name(row["train_number"], row["station_code"])
        (path / name).write_text(json.dumps(_envelope(row)))
    return path


def _store(tmp_path):
    store = HistoricalStore(tmp_path / "local" / "evidence.json")
    store.save(build(_cache(tmp_path), PLAN, CUTOFF))
    return store


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"arrival_reported": False}, "unreported"),
        ({"arrival_reported": 1}, "unreported"),
        ({"actual_arrival": None}, "missing_timestamp"),
        ({"scheduled_arrival": "bad"}, "invalid_timestamp"),
        ({"actual_arrival": "2025-01-05T09:05:00"}, "invalid_timestamp"),
        ({"arrival_delay_min": True}, "invalid_delay"),
        ({"arrival_delay_min": None}, "invalid_delay"),
        ({"arrival_delay_min": -55}, "inconsistent_delay"),
        ({"start_date": "bad"}, "invalid_start_date"),
        ({"start_date": "2025-01-06"}, "invalid_start_date"),
        ({"seq": False}, "invalid_sequence"),
        ({"seq": None}, "invalid_sequence"),
        ({"run_quality": float("nan")}, "invalid_run_quality"),
        ({"run_quality": True}, "invalid_run_quality"),
        ({"status": None}, "invalid_status"),
        ({"actual_arrival": "2025-01-11T09:05:00+05:30"}, "after_cutoff"),
    ],
)
def test_rejections_are_counted(change, reason):
    sample = normalize(_envelope(_row(**change)), PLAN, CUTOFF, incoming=True)
    assert not sample.events and sample.rejected == {reason: 1}
    assert sample.counts["rows"] == sample.counts["rejected"] == 1


@pytest.mark.parametrize(
    "change",
    [
        {"departure_reported": False},
        {"actual_departure": None},
        {"departure_delay_min": True},
        {"actual_departure": "2025-01-11T09:05Z"},
    ],
)
def test_onward_must_have_its_own_report(change):
    sample = normalize(_envelope(_row(True, **change)), PLAN, CUTOFF, incoming=False)
    assert not sample.events and sample.counts["rejected"] == 1


def test_normalized_duplicates_and_utc_conversion():
    duplicate = _row(actual_arrival="2025-01-05T03:35:00Z")
    sample = normalize(_envelope(_row(), duplicate, None), PLAN, CUTOFF, incoming=True)
    assert sample.rejected == {"invalid_row": 1, "duplicate": 1}
    (event,) = sample.events
    assert event.train == "00111" and event.scheduled_at.tzinfo == IST
    assert event.observed_at.isoformat() == "2025-01-05T09:05:00+05:30"
    conflict = _row(status="diverted")
    rejected = normalize(_envelope(_row(), conflict), PLAN, CUTOFF, incoming=True)
    assert rejected.rejected == {"conflicting_stop": 2}


@pytest.mark.parametrize(
    "change",
    [
        {"partial": True},
        {"partial": None},
        {"num_rows_total": 2},
        {"num_rows_total": True},
        {"num_rows_per_page": 0},
        {"features": []},
        {"dataset": "other"},
        {"split": "test"},
        {"config": "other"},
        {"rows": None},
        {"rows": [{"row": _row(), "truncated_cells": ["actual_arrival"]}]},
        {"rows": [{"row": _row(train_number=111)}]},
        {"rows": [{"row": _row(station_code="BBB")}]},
    ],
)
def test_incomplete_or_wrong_source_rejected(change):
    with pytest.raises(ValueError):
        normalize(_envelope(_row()) | change, PLAN, CUTOFF, incoming=True)


def test_empty_complete_envelope_is_valid():
    assert not normalize(_envelope(), PLAN, CUTOFF, incoming=True).events


def test_roundtrip_and_dynamic_calculations(tmp_path):
    store = _store(tmp_path)
    evidence, generated = store.load(PLAN)
    assert evidence.as_of == CUTOFF and generated.tzinfo is not None
    assert evidence.incoming.events[0].start_date != evidence.onward.events[0].start_date
    doc = json.loads(store.path.read_bytes())
    assert doc["schema_version"] == 1 and doc["source"] == SOURCE
    assert doc["schedule"]["onward"] == "00222"
    assert doc["incoming"]["delay_minutes_and_counts"] == [[5, 1]]
    assert doc["gaps_minutes"] == [["2025-01-05", 55]]
    assert evidence.report(15)["paired"]["margins_minutes"] == [40]
    assert evidence.report(55, 5)["paired"]["zero"] == 1
    assert evidence.report(60, 4)["paired"]["negative"] == 1
    assert evidence.report(15, 4)["incoming"]["all"]["exceedance_frequency"] == 1
    assert evidence.report(15, 5)["incoming"]["all"]["exceedance_frequency"] == 0
    with pytest.raises(ValueError):
        store.load(replace(PLAN, departure="10:01"))


def test_roundtrip_with_subminute_precision_and_observation_cutoff(tmp_path):
    cache = _cache(tmp_path)
    row = _row(actual_arrival="2025-01-05T09:05:30+05:30")
    path = cache / cache_name(PLAN.incoming, PLAN.station)
    path.write_text(json.dumps(_envelope(row)))
    evidence = build(cache, PLAN, CUTOFF)
    assert evidence.report(15)["paired"]["margins_minutes"] == [39.5]
    early = build(cache, PLAN, datetime(2025, 1, 5, 9, 5, tzinfo=IST))
    assert not early.incoming.events and not early.onward.events
    with pytest.raises(ValueError):
        build(cache, PLAN, CUTOFF.replace(tzinfo=None))


@pytest.mark.parametrize("data", [b"bad", b"[]", b'{"x":1,"x":2}', b"{}", b"\xff"])
def test_malformed_documents(tmp_path, data):
    store = HistoricalStore(tmp_path / "broken.json")
    store.path.write_bytes(data)
    with pytest.raises(ValueError):
        store.load(PLAN)


@pytest.mark.parametrize(
    "field",
    [
        "version",
        "count",
        "summary",
        "gap",
        "source",
        "date",
        "checksum",
        "delay",
        "extra",
        "cutoff",
    ],
)
def test_invalid_aggregate_even_with_recomputed_digest(tmp_path, field):
    store = _store(tmp_path)
    doc = json.loads(store.path.read_bytes())
    if field == "version":
        doc["schema_version"] = 2
    elif field == "count":
        doc["incoming"]["counts"]["accepted"] = True
    elif field == "summary":
        doc["unadjusted_summary"]["paired"]["count"] = 10
    elif field == "gap":
        doc["gaps_minutes"][0][1] = 5
    elif field == "source":
        doc["source"]["dataset"] = "other"
    elif field == "date":
        doc["generated_at"] = "2025-01-01"
    elif field == "delay":
        doc["incoming"]["observations"][0][-1] = False
    elif field == "extra":
        doc["other"] = {}
    elif field == "cutoff":
        doc["as_of"] = "2025-01-01T00:00:00Z"
    del doc["sha256"]
    encoded = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    doc["sha256"] = "bad" if field == "checksum" else sha256(encoded).hexdigest()
    store.path.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        store.load(PLAN)


def test_failed_publication_preserves_previous_file(tmp_path, monkeypatch):
    store = _store(tmp_path)
    original = store.path.read_bytes()
    evidence, _ = store.load(PLAN)

    def fail(self, target):
        raise OSError("synthetic failure")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError):
        store.save(evidence)
    assert store.path.read_bytes() == original
    assert list(store.path.parent.iterdir()) == [store.path]


def test_cli_build_and_check(tmp_path, monkeypatch, capsys):
    cache = _cache(tmp_path)
    output = tmp_path / "output.json"
    before = {p.name: p.read_bytes() for p in cache.iterdir()}
    monkeypatch.setattr(
        "sys.argv",
        [
            "build",
            *ARGS,
            "--as-of",
            CUTOFF.isoformat(),
            "--cache-dir",
            str(cache),
            "--output",
            str(output),
        ],
    )
    build_historical.main()
    assert json.loads(capsys.readouterr().out)["pairs"] == 1
    assert {p.name: p.read_bytes() for p in cache.iterdir()} == before
    monkeypatch.setattr(
        "sys.argv",
        [
            "check",
            *ARGS,
            "--aggregate",
            str(output),
            "--threshold",
            "5",
            "--transfer-minutes",
            "55",
        ],
    )
    check_historical.main()
    result = json.loads(capsys.readouterr().out)
    assert result["incoming"]["all"]["equal_threshold"] == 1
    assert result["paired"]["zero"] == 1
    assert not result["synthetic"] and result["available"]


def test_cli_never_overwrites_input(tmp_path, monkeypatch):
    cache = _cache(tmp_path)
    source = cache / cache_name(PLAN.incoming, PLAN.station)
    original = source.read_bytes()
    monkeypatch.setattr(
        "sys.argv",
        [
            "build",
            *ARGS,
            "--as-of",
            CUTOFF.isoformat(),
            "--cache-dir",
            str(cache),
            "--output",
            str(source),
        ],
    )
    with pytest.raises(SystemExit):
        build_historical.main()
    assert source.read_bytes() == original


def test_explicit_synthetic_cli(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["check", *ARGS, "--synthetic"])
    check_historical.main()
    result = json.loads(capsys.readouterr().out)
    assert result["synthetic"] and "synthetic" in result["source"]
    assert result["paired"]["count"] == 3
    assert result["paired"]["coverage"]["band"] == "LIMITED"
