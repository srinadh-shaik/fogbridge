# AGENTS.md — FogBridge

Shared rules for every contributor and AI agent working in this repository.  
Team **white_walkers** · AWS Winter Hacks 2026

---

## Repository overview

FogBridge is an uncertainty-aware railway connection assessment and recovery platform. It is split into three independently owned workstreams that coordinate through shared contracts.

---

## Directory ownership

| Directory | Owner | What goes here |
|-----------|-------|----------------|
| `backend/domain/` | **Srinadh** | Pure business logic — no AWS SDK imports |
| `fixtures/` | **Srinadh** | Synthetic timetable JSON |
| `tests/unit/` | **Srinadh** | Domain-layer tests (no infrastructure) |
| `backend/adapters/` | **Rudra** | AWS boundary — DynamoDB, EventBridge, SNS, Lambda handlers |
| `infra/` | **Rudra** | AWS CDK stacks and constructs |
| `tests/integration/` | **Rudra** | LocalStack / sandbox tests |
| `web/` | **Frontend teammate** | React + TypeScript frontend |
| `docs/` | **Shared — team agreement required** | Architecture, API contract, decisions |
| `docs/api-contract.md` | **Shared — team agreement required** | Canonical REST + EventBridge contract |
| `docs/architecture.md` | **Shared — team agreement required** | System design |

**Shared contract rule:** any PR that modifies `docs/api-contract.md`, `docs/architecture.md`, or the EventBridge event schemas must be approved by all three workstream owners before merging.

---

## Architecture rules

### Layer boundary (non-negotiable)

1. `backend/domain/` **must not** import `boto3`, `aws_lambda_powertools`, or any AWS package. The domain layer must be testable with `pytest` alone — no LocalStack, no moto, no credentials.
2. `backend/adapters/` calls domain functions and translates results. It must not contain business logic.
3. `infra/` reads all configuration from environment variables or CDK context. No hardcoded account IDs, region strings, ARNs, or secrets.

### Timestamps (non-negotiable)

All `datetime` values must be timezone-aware. The domain model's `_assert_aware` guard enforces this at construction time. Never pass a naive `datetime` across any module boundary.

Three timestamp roles are in use — do not introduce others:

| Suffix | Meaning |
|--------|---------|
| `*_scheduled_at` | Immutable timetable value |
| `*_estimated_at` | Mutable best estimate |
| `observed_at` | Wall-clock time an event was recorded |

### Uncertainty model

`p10_minutes` and `p90_minutes` are assumed bounds, not statistically calibrated percentiles. Do not describe them as percentiles in code comments, docs, or UI copy until validated against historical railway data.

### Privacy

No passenger names, email addresses, payment details, or any personally identifiable information may appear in code, fixtures, logs, or tests. Use opaque tokens (`pax_anon_*`, `tok_anon_*`).

---

## Coding standards

### Python (`backend/`, `tests/`)

- Python **3.12**. Use `pyproject.toml` or `requirements*.txt`; pin major versions.
- Type annotations on all public functions. `mypy` must pass with `strict = false` (at minimum).
- Docstrings on all public functions and classes (one-line summary + Args/Returns where non-trivial).
- `ruff` for linting and formatting (line length 100). Config lives in `pyproject.toml`.
- No `print()` in production code — use `logging` or structured output.
- Tests use `pytest`. Fixtures go in `conftest.py`. No test may rely on external network access.

### TypeScript (`web/`, `infra/`)

- Node **22 LTS** / npm. Version pinned in `.nvmrc` and `package.json` `engines`.
- `strict: true` in `tsconfig.json` for both `web/` and `infra/`.
- `eslint` + `prettier` for linting and formatting (config in each package's root).
- No `any` without a comment explaining why it is unavoidable.
- CDK constructs: one construct per file, exported by name.

### General

- No secrets, credentials, or `.env` files in the repository. See `.env.example` for the full list of expected environment variables.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/): `type(scope): description`.
- Every PR must include or update tests for the changed code.

---

## Deployment restrictions

- **No AWS resources are created by running tests or building the project.**
- CDK `cdk deploy` must only be run by Rudra (infra owner) against the designated sandbox account.
- The sandbox AWS account ID and region are set via environment variables — never committed.
- Production deployment (if the project advances beyond the hackathon sandbox) requires explicit team agreement.

---

## AI agent guidance

When an AI agent is working in this repository:

1. Read `docs/api-contract.md` before writing any handler, API client, or type definition.
2. Read `docs/architecture.md` before modifying any directory structure.
3. Do not add AWS SDK calls to `backend/domain/`.
4. Do not modify `docs/api-contract.md` without noting the change in a comment or PR description.
5. Do not create, modify, or delete infrastructure resources (no `cdk deploy`, no AWS CLI mutating commands).
6. Run `pytest tests/unit/ -v` after any change to `backend/` and confirm all tests pass before finishing.
7. Do not add personal data, real credentials, or real timetable data to `fixtures/`.
