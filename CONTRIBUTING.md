# Contributing to FogBridge

Team **white_walkers** · AWS Winter Hacks 2026

---

## Before you start

1. Read `AGENTS.md` — it contains the non-negotiable architecture rules and ownership map.
2. Read `docs/api-contract.md` — it is the shared interface between all three workstreams.
3. Set up your local environment using the onboarding guide for your workstream (see `docs/onboarding/`).

---

## Branching

Use short-lived feature branches off `main`.

```
<type>/<scope>/<short-description>
```

| Type | When to use |
|------|-------------|
| `feat` | New capability |
| `fix` | Bug fix |
| `chore` | Tooling, config, dependency updates |
| `docs` | Documentation only |
| `refactor` | Code change with no behaviour change |
| `test` | Test additions or corrections |

Examples:
```
feat/domain/add-risk-scoring
fix/adapters/dynamodb-query-projection
docs/api-contract/add-put-journey-endpoint
chore/infra/upgrade-cdk-v2
```

Branch off `main`, keep the branch focused on one concern, and open a PR when ready.

---

## Commits

Follow [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<scope>): <imperative description, ≤72 chars>

[optional body — explain *why*, not *what*]

[optional footer — e.g. Closes #12]
```

Examples:
```
feat(domain): add UncertaintyEnvelope validation for p10/p90 ordering
fix(timetable): skip services where origin is a terminus
test(unit): cover naive-datetime rejection on Leg construction
docs(api-contract): clarify p10/p90 as assumed bounds
```

**Do not** use past tense ("added", "fixed"). Use imperative ("add", "fix").

---

## Pull requests

### Size

Keep PRs small and focused. A PR that touches all three workstream directories is a signal that a contract change is happening — make that explicit.

### Title

Use the same `type(scope): description` format as commits.

### Template

The PR template at `.github/pull_request_template.md` will pre-populate when you open a PR on GitHub. Fill every section honestly; skip a section only if it genuinely does not apply and say why.

### Checks that must pass before merging

| Check | Enforced by |
|-------|-------------|
| `pytest tests/unit/` passes | CI |
| Frontend lint + type-check passes (once scaffold exists) | CI |
| No secrets detected | CI (gitleaks / trufflehog) |
| PR template filled | Reviewer |
| At least one approval | GitHub branch protection |

---

## Code review

### Who reviews what

| Changed path | Required reviewer |
|-------------|------------------|
| `backend/domain/`, `fixtures/`, `tests/unit/` | Srinadh |
| `backend/adapters/`, `infra/`, `tests/integration/` | Rudra |
| `web/` | Frontend teammate |
| `docs/api-contract.md`, `docs/architecture.md` | All three owners |

### Review standards

- Approve only code you have read and understood.
- Suggest, don't mandate, style preferences. Mandate only violations of `AGENTS.md` rules.
- If a PR needs significant rework, request changes rather than leaving comments and approving.
- Aim to review within one working day during the hackathon sprint.

### Merging

- Squash-merge feature branches into `main` to keep history readable.
- The PR author merges after approval (not the reviewer).
- Delete the branch after merging.

---

## Contract changes

Any change to `docs/api-contract.md` or `docs/architecture.md` follows a stricter process:

1. Open a PR that modifies **only** the doc (no implementation yet).
2. All three workstream owners must approve.
3. After merging, each workstream owner updates their own code in a follow-up PR.

This prevents one workstream from breaking another's in-progress work.

---

## What not to commit

- `.env` files or any file containing real credentials.
- Personal data of any kind.
- Real railway timetable or operational data (fixtures are synthetic only).
- AWS account IDs, region strings, or ARNs hardcoded in source files.
- Files larger than 5 MB (use a presigned S3 URL for large test assets if needed).

The `.gitignore` covers common patterns, but always check `git diff --staged` before committing.
