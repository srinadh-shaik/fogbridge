# FogBridge

**Uncertainty-aware railway connection assessment and recovery platform**  
Team **white_walkers** · AWS Winter Hacks 2026

---

## What it does

FogBridge tells passengers how likely they are to make a connection — not just whether a train is late. Every delay estimate carries an explicit confidence interval (p10/p90 bounds). When risk crosses a threshold, FogBridge suggests ranked alternative routings before the missed connection becomes a crisis.

---

## Repository layout

```
fogbridge/
├── web/            # React + TypeScript frontend
├── backend/
│   ├── domain/     # Pure business logic (no AWS imports)
│   └── adapters/   # AWS boundary: Lambda handlers, DynamoDB, EventBridge, SNS
├── fixtures/       # Synthetic railway timetable (stations + services)
├── tests/
│   ├── unit/       # Domain layer tests (no infrastructure required)
│   └── integration/# LocalStack / AWS sandbox tests
├── infra/          # AWS CDK (TypeScript)
└── docs/
    ├── architecture.md   # System design and component responsibilities
    └── api-contract.md   # Canonical REST + EventBridge contracts
```

---

## Technology stack

| Layer | Technology |
|-------|-----------|
| Frontend | React, TypeScript |
| Backend | Python 3.12 |
| Compute | AWS Lambda |
| API | AWS API Gateway (REST) |
| Storage | AWS DynamoDB (single-table) |
| Events | AWS EventBridge |
| Notifications | AWS SNS |
| Infrastructure-as-Code | AWS CDK (TypeScript) |

---

## Team workstreams

| Workstream | Owner | Directory | Contract boundary |
|-----------|-------|-----------|-------------------|
| Frontend | Frontend teammate | `web/` | Consumes `docs/api-contract.md` |
| Backend domain | Srinadh | `backend/domain/`, `fixtures/`, `tests/unit/` | Implements domain logic; framework-free |
| Adapters + infrastructure | Rudra | `backend/adapters/`, `infra/`, `tests/integration/` | AWS boundary + CDK stacks |

**The shared interface between all three workstreams is `docs/api-contract.md`.** Changes that affect request/response shapes, field names, timestamp formats, or EventBridge event schemas must be agreed and merged before downstream code is written.

---

## Getting started

Each workstream has a detailed onboarding guide in `docs/onboarding/`:

- `docs/onboarding/domain-developer.md` — Srinadh
- `docs/onboarding/infrastructure-developer.md` — Rudra
- `docs/onboarding/frontend-developer.md` — Frontend teammate

### Quick start — backend domain and unit tests

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS / Linux

pip install -e ".[dev]"       # installs pytest and tzdata from pyproject.toml
pytest tests/unit/ -v
```

### Quick start — frontend

```bash
cd web
# See docs/onboarding/frontend-developer.md — Vite scaffold not yet initialised
```

### Quick start — infrastructure

```bash
cd infra
# See docs/onboarding/infrastructure-developer.md — CDK project not yet initialised
```

---

## Key design decisions

### Uncertainty is first-class

Delay estimates are distributions, not point values. Every `delay_minutes` field ships with `p10_minutes`, `p90_minutes`, and a `confidence` level. The UI renders bands, not just numbers.

`p10_minutes` and `p90_minutes` are **assumed bounds**, not statistically calibrated percentiles. The values used during the synthetic timetable phase are placeholders that must be validated against historical railway delay data before the platform is used for real journey guidance. See `docs/architecture.md` for the full uncertainty model.

### Three timestamp roles, always timezone-aware

| Suffix | Meaning |
|--------|---------|
| `*_scheduled_at` | Immutable timetable value |
| `*_estimated_at` | Mutable best estimate |
| `observed_at` | Wall-clock time an event was recorded |

Naive datetimes are rejected at the Python model layer and are never sent to or accepted from the API.

### No personal data

Passengers and reporters are identified by opaque tokens (`pax_anon_*`, `tok_anon_*`). No names, emails, or payment data are stored. All fixture data is synthetic.

### Strict layer boundary

The `backend/domain/` package contains zero AWS imports. Business logic can be unit-tested without LocalStack, moto, or real credentials.

---

## Contributing

See `CONTRIBUTING.md` for branching, commit conventions, pull request process, and code review expectations.

See `AGENTS.md` for architecture rules, directory ownership, and AI agent guidance.

---

*No AWS resources are created by cloning this repository.*
