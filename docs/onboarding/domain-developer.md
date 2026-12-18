# Onboarding — Domain developer (Srinadh)

**Workstream:** `backend/domain/`, `fixtures/`, `tests/unit/`  
**Stack:** Python 3.12, pytest, ruff

---

## What you own

| Path | Purpose |
|------|---------|
| `backend/domain/models.py` | Dataclasses for every domain entity; timezone-aware datetime enforcement |
| `backend/domain/risk.py` | Connection risk scoring (placeholder — to be replaced) |
| `backend/domain/timetable.py` | Synthetic timetable loader; returns `Leg` objects |
| `backend/domain/alternatives.py` | Alternative routing engine (placeholder — to be replaced) |
| `fixtures/stations.json` | Ten synthetic stations |
| `fixtures/services.json` | Six synthetic train services |
| `tests/unit/` | All pytest tests that run without AWS |

You do **not** own `backend/adapters/`, `infra/`, or `web/`. Changes to `docs/api-contract.md` or `docs/architecture.md` require agreement from all three owners.

---

## First-time setup

```bash
# 1. Clone the repository and enter it
git clone <repo-url>
cd fogbridge

# 2. Create a virtual environment with Python 3.12
python -m venv .venv

# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate

# 3. Install development dependencies
pip install -e ".[dev,lint]"

# 4. Run the existing tests — all nine should pass
pytest tests/unit/ -v
```

You do not need AWS credentials, Docker, or Node.js to work in this workstream.

---

## Daily workflow

```bash
# Activate the virtual environment
.venv\Scripts\activate      # Windows
source .venv/bin/activate   # macOS / Linux

# Run all unit tests
pytest tests/unit/ -v

# Run a single test file
pytest tests/unit/test_models.py -v

# Lint and format check
ruff check backend/ tests/
ruff format --check backend/ tests/

# Auto-fix lint issues
ruff check --fix backend/ tests/
ruff format backend/ tests/
```

---

## Key rules for this workstream

1. **No AWS imports.** `backend/domain/` must not import `boto3`, `aws_lambda_powertools`, or anything from the `aws_cdk` namespace. The CI lint job will catch violations, but check before pushing.

2. **All datetimes are timezone-aware.** `_assert_aware()` in `models.py` raises `ValueError` on naive datetimes at construction time. Never pass a naive `datetime` across any function boundary.

3. **p10/p90 are assumed bounds.** Do not describe them as percentiles or statistically calibrated values in code comments or docstrings until validated against real historical data.

4. **No personal data in fixtures.** Passengers use opaque tokens (`pax_anon_*`). Do not add real names, emails, or any identifiable information to `fixtures/`.

5. **Every public function has a type annotation.** Run `ruff check` before pushing — it covers missing annotations via pyflakes.

---

## Understanding the existing code

### `models.py`

Defines `Journey`, `Leg`, `Observation`, `Alternative`, and their value objects (`UncertaintyEnvelope`, `DelayEstimate`, `ConnectionRisk`). All entity constructors call `_assert_aware` on every datetime field.

### `risk.py`

`score_connection_risk(journey)` returns a `ConnectionRisk`. The current implementation is a placeholder (max delay ÷ 60). `compute_uncertainty(observations_count)` returns assumed bounds that narrow as observation count grows. **Replace both with a real model.**

### `timetable.py`

`find_legs(origin_crs, destination_crs, earliest, latest)` loads `fixtures/services.json` and returns matching `Leg` objects. Times in fixtures are `HH:MM` local strings; the loader resolves them against the station's `timezone` using `zoneinfo.ZoneInfo`.

Note: `operating_day` in `services.json` is static (`2026-01-15`). Your test `earliest_departure_at` and `latest_departure_at` values must span times on that date to get results back.

### `alternatives.py`

`find_alternatives(journey)` queries `timetable.find_legs` for services departing within 2 hours of now, skips legs already in the journey, and returns ranked `Alternative` objects. The delay calculation is a placeholder.

---

## Writing tests

All tests live in `tests/unit/`. Follow the existing style in `test_models.py`:

```python
# tests/unit/test_risk.py
import pytest
from datetime import datetime, timezone
from backend.domain.models import Journey, ...
from backend.domain.risk import score_connection_risk

UTC = timezone.utc

class TestScoreConnectionRisk:
    def test_no_delay_gives_low_risk(self):
        journey = ...  # build a Journey with no delays
        risk = score_connection_risk(journey)
        assert risk.level == RiskLevel.LOW
```

Shared test fixtures go in `tests/unit/conftest.py` (create it when you have two or more tests reusing the same setup).

---

## Coordinating with teammates

- **Rudra (adapters/infra)** consumes domain functions from `backend/adapters/`. If you change a function signature, tell Rudra before merging so the adapter code can update in the same sprint.
- **Frontend teammate** does not call domain code directly — they talk to the API. Coordinate through `docs/api-contract.md`.
- Contract changes (new fields, renamed enums, changed timestamp semantics) require a PR to `docs/api-contract.md` approved by all three owners before any implementation changes.
