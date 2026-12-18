# Onboarding — Infrastructure developer (Rudra)

**Workstream:** `backend/adapters/`, `infra/`, `tests/integration/`  
**Stack:** Python 3.12 (adapters), TypeScript / Node 22 LTS (CDK), AWS CDK v2

---

## What you own

| Path | Purpose |
|------|---------|
| `backend/adapters/dynamodb.py` | DynamoDB repository — get/put/query entities |
| `backend/adapters/eventbridge.py` | EventBridge event publisher |
| `backend/adapters/sns.py` | SNS notification publisher |
| `backend/adapters/handlers/journey.py` | Lambda handler: Create, Get, DelayPreview, Alternatives |
| `backend/adapters/handlers/observation.py` | Lambda handler: SubmitObservation |
| `backend/adapters/handlers/risk_calculator.py` | Lambda handler: recalculate risk on events |
| `infra/` | CDK stacks and constructs |
| `tests/integration/` | LocalStack or sandbox tests |

You do **not** own `backend/domain/` — call its functions, do not modify them without coordinating with Srinadh. Changes to `docs/api-contract.md` or `docs/architecture.md` require agreement from all three owners.

---

## First-time setup

### Python (adapter layer)

```bash
# From repo root — reuse the same venv as the domain workstream
python -m venv .venv
.venv\Scripts\activate      # Windows
source .venv/bin/activate   # macOS / Linux

pip install -e ".[dev,lint]"
pytest tests/unit/ -v       # confirm existing tests still pass
```

### CDK (infra)

```bash
# Node 22 LTS — use nvm or install directly
nvm install   # reads .nvmrc (node 22)
nvm use

cd infra
npm install

# Verify CDK CLI is available
npx cdk --version
```

### AWS credentials (sandbox only)

Configure credentials for the sandbox account using environment variables — do not store them in files within the repository:

```bash
export AWS_ACCESS_KEY_ID=...
export AWS_SECRET_ACCESS_KEY=...
export AWS_SESSION_TOKEN=...           # if using temporary credentials
export AWS_REGION=eu-west-2
export AWS_ACCOUNT_ID=<sandbox-id>
```

Or use an AWS profile (`~/.aws/credentials`) named `fogbridge-sandbox` and set `AWS_PROFILE=fogbridge-sandbox`.

---

## Adapter layer rules

1. **Call domain functions; do not duplicate their logic.** The adapter translates between AWS event/response shapes and domain objects. Business rules live in `backend/domain/`.

2. **Read all config from environment variables.** The Lambda runtime injects `FOGBRIDGE_TABLE_NAME`, `FOGBRIDGE_EVENT_BUS_NAME`, `FOGBRIDGE_NOTIFICATION_TOPIC_ARN`, etc. Use `os.environ` — never hardcode.

3. **HTTP API payload format (v2.0).** Handlers receive the payload format version 2.0. Use `event["requestContext"]["http"]["method"]` and `event["rawPath"]`; not `event["httpMethod"]` and `event["path"]` (those are REST API v1.0 fields). See ADR-001 in `docs/decisions.md`.

4. **Return the standard error envelope** on failures:
   ```python
   {"error": {"code": "JOURNEY_NOT_FOUND", "message": "...", "request_id": "..."}}
   ```
   Use the `request_id` from `event["requestContext"]["requestId"]`.

5. **Log with structured output.** Use Python's `logging` module or `aws_lambda_powertools.logging`. Never `print()`.

---

## CDK stack structure (planned)

```
infra/
├── bin/
│   └── fogbridge.ts          # CDK app entry point
├── lib/
│   ├── fogbridge-stack.ts    # top-level stack
│   └── constructs/
│       ├── api.ts            # API Gateway HTTP API + routes
│       ├── data.ts           # DynamoDB table + GSIs
│       └── events.ts         # EventBridge bus, rules, SNS topic
└── test/
    └── fogbridge.test.ts     # CDK snapshot / assertion tests
```

One construct per file, exported by name. No hardcoded account IDs, region strings, or ARNs anywhere in `infra/`.

### Deploying to the sandbox

```bash
cd infra

# First deploy only — bootstrap CDK in the account/region
npx cdk bootstrap aws://$AWS_ACCOUNT_ID/$AWS_REGION

# Synthesise (generates CloudFormation, creates cdk.out/)
npx cdk synth

# Deploy all stacks
npx cdk deploy --all

# Destroy when done (avoid unnecessary costs)
npx cdk destroy --all
```

`cdk.out/` and `cdk.context.json` are gitignored — do not commit them.

---

## Integration tests

Integration tests in `tests/integration/` run against LocalStack or the sandbox and must not run in the standard `pytest tests/unit/` command.

Mark them with `@pytest.mark.integration` and configure pytest to skip that mark by default:

```python
# tests/integration/test_dynamodb.py
import pytest

@pytest.mark.integration
def test_put_and_get_journey():
    ...
```

```bash
# Run integration tests explicitly
pytest tests/integration/ -v -m integration

# LocalStack
export AWS_ENDPOINT_URL=http://localhost:4566
docker run -d -p 4566:4566 localstack/localstack
pytest tests/integration/ -v -m integration
```

---

## API shapes

Before writing any handler, re-read `docs/api-contract.md`. Key points:

- Every timestamp in responses must include a UTC offset or `Z`.
- Error responses always use the standard envelope with `code`, `message`, and `request_id`.
- `p10_minutes` / `p90_minutes` fields come from domain objects — pass them through; do not reinterpret them as calibrated percentiles.

---

## Coordinating with teammates

- **Srinadh (domain)** owns the functions you call. If a domain function signature changes, Srinadh will notify you. Coordinate timing so adapter and domain changes land in the same sprint.
- **Frontend teammate** will call your deployed API. If you change a route, payload shape, or error code, update `docs/api-contract.md` first (requires all three approvals) before deploying.
- Share the deployed sandbox API base URL in the team channel after each significant deploy so the frontend teammate can test against it.
