# Architecture Decision Records

Team **white_walkers** · AWS Winter Hacks 2026

Decisions are recorded in the order they were made. Each entry states the question, the choice, the reason, and the consequences the team accepted.

---

## ADR-001 · API Gateway: HTTP API over REST API

**Date:** 2026-01-15  
**Status:** Accepted  
**Owners:** All three workstreams

### Question

Which API Gateway product do we use — REST API (v1) or HTTP API (v2)?

### Decision

HTTP API (v2).

### Reasoning

- HTTP API has lower per-request cost and lower cold-start latency, both relevant for a hackathon demo where we cannot predict traffic.
- The feature set we need — Lambda proxy integrations, JWT authorisation, CORS — is fully covered by HTTP API.
- REST API's additional features (request validation, usage plans, AWS WAF integration) are not required at this stage.
- HTTP API is the product AWS recommends for new Lambda-backed APIs without legacy REST API requirements.

### Consequences

- Lambda handlers receive the HTTP API payload format (v2.0), not the REST API format. The adapter layer must parse `event["requestContext"]["http"]["method"]` and `event["rawPath"]`, not `event["httpMethod"]` and `event["path"]`.
- If AWS WAF or usage-plan-based throttling becomes a requirement, a migration to REST API would be needed.

---

## ADR-002 · Infrastructure as code: AWS CDK (TypeScript)

**Date:** 2026-01-15  
**Status:** Accepted  
**Owners:** Rudra (infra)

### Question

Which IaC tool do we use — AWS CDK, AWS SAM, Terraform, or raw CloudFormation?

### Decision

AWS CDK with TypeScript.

### Reasoning

- CDK is an AWS-native tool with first-class support for the full service set we use (Lambda, DynamoDB, EventBridge, SNS, API Gateway HTTP API).
- TypeScript CDK gives us compile-time checking of construct props, reducing misconfiguration errors.
- CDK's higher-level constructs (e.g. `aws-cdk-lib/aws-lambda-nodejs`) handle bundling and IAM defaults, reducing boilerplate.
- The team already uses TypeScript for the frontend, so sharing a language across `web/` and `infra/` lowers the cognitive overhead.
- SAM is a subset of CDK's capability; Terraform adds a separate state-management concern for a three-day hackathon.

### Consequences

- `infra/` requires Node 22 LTS and the CDK CLI installed locally to synthesise or deploy.
- CDK bootstrap (`cdk bootstrap`) must be run once per AWS account/region before the first deploy.
- `cdk.out/` and `cdk.context.json` are gitignored — do not commit them.

---

## ADR-003 · Storage: DynamoDB single-table design

**Date:** 2026-01-15  
**Status:** Accepted  
**Owners:** Rudra (infra), Srinadh (domain model)

### Question

What database do we use, and do we use a single table or multiple tables?

### Decision

DynamoDB with a single-table design. On-demand (pay-per-request) billing.

### Reasoning

- DynamoDB requires no server management and scales to zero at rest — appropriate for a hackathon demo with unpredictable and bursty traffic.
- Single-table design collocates all entities for a journey under one partition key (`JOURNEY#<id>`), enabling efficient reads of an entire journey's legs, observations, and alternatives in one query.
- On-demand billing avoids the need to estimate and provision capacity units.
- The access patterns (get journey, list legs by journey, list observations by journey) are well-suited to DynamoDB's key-value and query model.

### Consequences

- All entity types (Journey, Leg, Observation, Alternative) share one table. The sort-key prefix (`#METADATA`, `LEG#`, `OBS#`, `ALT#`) distinguishes them.
- GSI-1 is added to support train-UID lookups (risk calculator needs all journeys affected by a train). GSI design must not be changed without updating the CDK stack and the adapter queries together.
- No ad-hoc SQL queries. Any new access pattern requires a planned GSI or a scan (avoid scans in production paths).

---

## ADR-004 · Synthetic timetable data for development

**Date:** 2026-01-15  
**Status:** Accepted  
**Owners:** Srinadh (domain, fixtures)

### Question

What timetable data do we develop against before connecting to a real data source?

### Decision

Fully synthetic timetable data in `fixtures/stations.json` and `fixtures/services.json`.

### Reasoning

- Real UK rail open data (National Rail Darwin, ATOC CIF) requires registration, imposes licence conditions, and may contain personal or operationally sensitive data not appropriate for a public hackathon repository.
- Synthetic data gives complete control over edge cases (cancellations, connections with tight buffers, multi-leg journeys) needed to test the risk model.
- The fixture loader (`backend/domain/timetable.py`) exposes a stable interface; swapping in a real data adapter later requires only a new implementation of `find_legs` and `list_known_crs` without touching domain or adapter code.

### Consequences

- CRS codes in fixtures reuse familiar three-letter codes for readability but carry no operational data. Do not treat them as authoritative.
- Train UIDs follow the pattern `W[0-9]{5}`. Real UK train UIDs follow a different scheme; the two must not be mixed.
- The `operating_day` field in `services.json` is static (`2026-01-15`). Time-window queries during development must use dates and times on or near this day, or the fixture loader will return no results.
- When historical delay data becomes available, `p10_minutes`/`p90_minutes` values in the domain layer must be recalibrated. They are currently assumed bounds, not validated percentiles (see `docs/architecture.md`).

---

## ADR-005 · Layer boundary: domain code has zero AWS imports

**Date:** 2026-01-15  
**Status:** Accepted  
**Owners:** Srinadh (domain), Rudra (adapters)

### Question

Where does AWS SDK code live, and how do we keep the domain testable?

### Decision

`backend/domain/` contains no AWS imports. All boto3/SDK calls live exclusively in `backend/adapters/`.

### Reasoning

- Domain logic can be unit-tested with `pytest` and no AWS credentials, no LocalStack, and no moto — reducing CI setup cost and test reliability risk.
- The boundary is enforced by convention and by the CI lint job, which would surface AWS imports in domain modules.
- This is the hexagonal architecture (ports and adapters) pattern. The domain defines interfaces; the adapter layer implements them against specific AWS services.

### Consequences

- Any new domain function that needs to persist or publish data must expose a plain Python return value or raise a plain Python exception. The adapter layer decides what to do with it.
- If a domain function ever appears to need an AWS call directly (e.g. to fetch current time from a time service), model that as an injected dependency or a parameter, not an import.

---

*Last updated: 2026-01-15 · white_walkers*
