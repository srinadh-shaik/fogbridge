# FogBridge — Architecture

**Team:** white_walkers — AWS Winter Hacks 2026  
**Version:** 0.1.0 (foundation)

---

## Purpose

FogBridge assesses the real-time risk that a railway passenger will miss a planned connection and suggests alternative routings when that risk exceeds an acceptable threshold. It models uncertainty explicitly: every delay estimate carries a confidence interval rather than a single point value.

---

## High-level overview

```
┌──────────────────────────────────────────────────────────┐
│  Browser (React + TypeScript)                            │
│  · Journey planner                                       │
│  · Live delay board with uncertainty bands               │
│  · Alternative selector                                  │
└───────────────────┬──────────────────────────────────────┘
                    │ HTTPS
┌───────────────────▼──────────────────────────────────────┐
│  API Gateway (HTTP API)                                  │
│  /v1/*                                                   │
└──────────┬─────────────────────────┬─────────────────────┘
           │                         │
┌──────────▼──────────┐   ┌──────────▼──────────────────────┐
│  Journey Lambda     │   │  Observation Lambda              │
│  · Create journey   │   │  · Submit observation            │
│  · Get journey      │   │  · Publishes to EventBridge      │
│  · Delay preview    │   └──────────┬───────────────────────┘
│  · List alternatives│              │
└──────────┬──────────┘   ┌──────────▼───────────────────────┐
           │              │  EventBridge (fogbridge.obs bus)  │
           │              │  Rules fan-out to:                │
           │              │  · Risk Calculator Lambda         │
           │              │  · SNS → passenger notifications  │
           │              └──────────┬────────────────────────┘
           │                         │
┌──────────▼─────────────────────────▼──────────────────────┐
│  DynamoDB (single-table design)                           │
│  · Journeys, Legs, Observations, Alternatives             │
└───────────────────────────────────────────────────────────┘
```

---

## Directory layout

```
fogbridge/
├── web/                    # React + TypeScript frontend
│   ├── src/
│   │   ├── components/
│   │   ├── pages/
│   │   ├── hooks/
│   │   ├── api/            # typed API client (matches api-contract.md)
│   │   └── types/          # shared TypeScript types
│   └── public/
│
├── backend/
│   ├── domain/             # pure business logic, no AWS imports
│   │   ├── models.py       # dataclasses for Journey, Leg, Observation, Alternative
│   │   ├── risk.py         # connection risk scoring with uncertainty
│   │   ├── timetable.py    # synthetic timetable queries
│   │   └── alternatives.py # alternative routing engine
│   │
│   └── adapters/           # I/O boundary — AWS SDK calls live here only
│       ├── dynamodb.py     # DynamoDB repository implementations
│       ├── eventbridge.py  # event publisher
│       ├── sns.py          # notification publisher
│       └── handlers/       # Lambda handler entry points
│           ├── journey.py
│           ├── observation.py
│           └── risk_calculator.py
│
├── fixtures/               # synthetic timetable JSON — no personal data
│   ├── stations.json
│   ├── services.json
│   └── README.md
│
├── tests/
│   ├── unit/               # pure domain tests, no AWS
│   └── integration/        # LocalStack or AWS sandbox tests
│
├── infra/                  # AWS CDK (TypeScript)
│   ├── bin/
│   ├── lib/
│   │   ├── fogbridge-stack.ts
│   │   └── constructs/
│   └── test/
│
└── docs/
    ├── architecture.md     # this file
    └── api-contract.md
```

---

## Component responsibilities

### Frontend (`web/`)

| Responsibility | Notes |
|----------------|-------|
| Journey planner form | Calls `POST /v1/journeys` |
| Live status view | Polls `GET /v1/journeys/{id}/delay-preview` |
| Uncertainty visualisation | Renders p10/p90 bands, not just a point estimate |
| Alternative selector | Renders ranked results from `GET /v1/journeys/{id}/alternatives`; selection calls `PUT /v1/journeys/{id}` (future) |
| Observation input | Calls `POST /v1/journeys/{id}/observations` |

### Domain layer (`backend/domain/`)

No AWS SDK imports are allowed here. All business logic is plain Python so it can be unit-tested without mocking infrastructure.

| Module | Responsibility |
|--------|----------------|
| `models.py` | Pydantic dataclasses; enforces timezone-aware datetimes |
| `risk.py` | Computes connection risk score (0.0–1.0) and confidence level from leg delays and buffer time |
| `timetable.py` | Loads and queries `fixtures/services.json`; returns `Leg` objects |
| `alternatives.py` | Enumerates alternative legs and ranks by delay + uncertainty |

### Adapter layer (`backend/adapters/`)

Translates between domain objects and AWS services. Thin functions only; no business logic.

### Infrastructure (`infra/`)

CDK stacks define:

- API Gateway HTTP API with Lambda integrations
- DynamoDB table (single-table, on-demand billing)
- EventBridge custom bus `fogbridge.observations`
- SNS topic `fogbridge-notifications`
- IAM roles with least-privilege policies
- No hardcoded account IDs, regions, or secrets

---

## Data model (DynamoDB single-table sketch)

| Entity | PK | SK |
|--------|----|----|
| Journey | `JOURNEY#<journey_id>` | `#METADATA` |
| Leg | `JOURNEY#<journey_id>` | `LEG#<leg_id>` |
| Observation | `JOURNEY#<journey_id>` | `OBS#<observation_id>` |
| Alternative | `JOURNEY#<journey_id>` | `ALT#<alternative_id>` |

GSI-1 (`train_uid` → journeys) supports the risk calculator looking up all journeys affected by a train.

---

## Uncertainty model

The core design principle distinguishing FogBridge from a simple delay board: every delay figure is a distribution, not a point.

```
delay_minutes   = point estimate (median)
p10_minutes     = assumed optimistic bound (to be calibrated against historical data)
p90_minutes     = assumed pessimistic bound (to be calibrated against historical data)
confidence      = "low" | "medium" | "high"
                  driven by number of observations and recency
```

Connection risk score is derived from the probability that `arrival_estimated + uncertainty_band > departure_next_leg_scheduled`. As confidence grows (more observations), the band narrows and the score stabilises.

> **Note:** `p10_minutes` and `p90_minutes` are assumed bounds, not statistically calibrated percentiles. The values used in the synthetic timetable phase are placeholders. They must be validated against historical railway delay distributions before the platform is used for real journey guidance.

---

## Timestamp discipline

- All stored and transmitted timestamps include a UTC offset or `Z`.
- Three roles are enforced at the type level (see `api-contract.md`):
  - `*_scheduled_at` — immutable timetable value
  - `*_estimated_at` — mutable best estimate
  - `observed_at` — wall-clock recording time
- Python code uses `datetime` objects with `tzinfo` set; naive datetimes are rejected at model construction.
- The frontend stores and displays times in the user's local timezone but always sends UTC-offset strings to the API.

---

## Privacy and data minimisation

- No passenger names, email addresses, or payment data are stored.
- Passengers are identified by an opaque `passenger_ref` token (`pax_anon_*`) generated client-side.
- Reporters are identified by an opaque `reporter_token` (`tok_anon_*`).
- Fixture files contain entirely synthetic data.

---

## Team workstream boundaries

| Area | Owner | Key files |
|------|-------|-----------|
| Frontend | Frontend teammate | `web/` |
| Backend domain + fixtures + unit tests | Srinadh | `backend/domain/`, `fixtures/`, `tests/unit/` |
| Backend adapters + infra + integration tests | Rudra | `backend/adapters/`, `infra/`, `tests/integration/` |

The `api-contract.md` and `docs/architecture.md` are the shared interface. Changes that affect the contract must be agreed by all three workstream owners before merging. See `docs/decisions.md` for the reasoning behind each major architecture choice.

---

*Last updated: 2026-01-15 · white_walkers*
