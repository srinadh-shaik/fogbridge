"""Portable JSON evidence with atomic local publication and strict round-trip validation."""

import json
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from backend.domain.historical import Evidence, Sample, Schedule, StopEvent
from backend.domain.models import _assert_aware

DATASET = "pjay-in/indian-railways-delays"
CONFIG = "2026-10-10_"
SPLIT = "train"
QUERY_LENGTH = 100
SOURCE = {
    "dataset": DATASET,
    "config": CONFIG,
    "split": SPLIT,
    "attribution": f"https://huggingface.co/datasets/{DATASET}",
}
_VERSION = 1


def _unique(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def read_json(path: Path) -> dict:
    """Read one bounded JSON object without silently accepting repeated keys."""
    with path.open("rb") as stream:
        data = stream.read(4_194_305)
    if len(data) > 4_194_304:
        raise ValueError("Historical file too large")
    doc = json.loads(data, object_pairs_hook=_unique)
    if not isinstance(doc, dict):
        raise ValueError("Expected a JSON object")
    return doc


def _canonical(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _sample(sample: Sample) -> dict:
    # Store only the fields needed to audit cutoff, identity, statuses and empirical values.
    if sample.counts["rows"] > QUERY_LENGTH:
        raise ValueError("Sample exceeds the source query limit")
    frequencies = Counter(e.delay_minutes for e in sample.events)
    return {
        "counts": sample.counts,
        "delay_minutes_and_counts": sorted(frequencies.items()),
        "observations": [
            [
                e.start_date.isoformat(),
                e.seq,
                e.status,
                e.scheduled_at.isoformat(),
                e.observed_at.isoformat(),
                e.delay_minutes,
            ]
            for e in sample.events
        ],
    }


def _restore(data: dict, train: str, station: str) -> Sample:
    if not isinstance(data["observations"], list) or len(data["observations"]) > QUERY_LENGTH:
        raise ValueError("Invalid observation list")
    reasons = data["counts"]["reasons"]
    if not isinstance(reasons, dict) or any(
        not k or type(v) is not int or v <= 0 for k, v in reasons.items()
    ):
        raise ValueError("Invalid exclusion counts")
    events = tuple(
        StopEvent(
            train,
            station,
            date.fromisoformat(start),
            seq,
            status,
            datetime.fromisoformat(scheduled),
            datetime.fromisoformat(actual),
            delay,
        )
        for start, seq, status, scheduled, actual, delay in data["observations"]
    )
    return Sample(events, reasons)


def _document(evidence: Evidence, generated: datetime) -> dict:
    _assert_aware(generated, "generated")
    if generated < evidence.as_of:
        raise ValueError("Cutoff exceeds generation time")
    # A zero-minute requirement stores unadjusted gaps and the full timetable interval.
    doc = {
        "schema_version": _VERSION,
        "source": SOURCE,
        "generated_at": generated.isoformat(),
        "as_of": evidence.as_of.isoformat(),
        "schedule": asdict(evidence.schedule),
        "timezone": "Asia/Kolkata",
        "columns": ["start_date", "seq", "status", "scheduled_at", "observed_at", "delay_minutes"],
        "incoming": _sample(evidence.incoming),
        "onward": _sample(evidence.onward),
        "gaps_minutes": [[day.isoformat(), gap] for day, gap in evidence.gaps()],
        "unadjusted_summary": evidence.report(0),
    }
    doc["sha256"] = sha256(_canonical(doc)).hexdigest()
    return doc


@dataclass(frozen=True)
class HistoricalStore:
    """One local schedule aggregate. An S3 repository can implement the same load operation."""

    path: Path

    def save(self, evidence: Evidence) -> None:
        """Publish only a fully written aggregate using a same-directory replacement."""
        payload = _canonical(_document(evidence, datetime.now(UTC))) + b"\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(payload)
                stream.close()
                temporary.replace(self.path)
            finally:
                temporary.unlink(missing_ok=True)

    def load(self, expected: Schedule) -> tuple[Evidence, datetime]:
        """Validate schema, schedule, cutoff, checksums and all derived statistics on read."""
        try:
            doc = read_json(self.path)
            if (
                doc["schema_version"] != _VERSION
                or doc["schedule"] != asdict(expected)
                or doc["source"] != SOURCE
            ):
                raise ValueError
            generated = datetime.fromisoformat(doc["generated_at"])
            evidence = Evidence(
                expected,
                datetime.fromisoformat(doc["as_of"]),
                _restore(doc["incoming"], expected.incoming, expected.station),
                _restore(doc["onward"], expected.onward, expected.station),
            )
            # Comparing canonical JSON also distinguishes booleans from integer counts.
            if _canonical(doc) != _canonical(_document(evidence, generated)):
                raise ValueError
            return evidence, generated
        except (TypeError, KeyError, ValueError, OverflowError, RecursionError):
            raise ValueError("Invalid, incompatible or mismatched historical aggregate") from None
