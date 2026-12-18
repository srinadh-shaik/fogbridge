# FogBridge architecture

**Assessment MVP · proposal for review · 2026-12-18 · white_walkers**

FogBridge answers two questions for a passenger changing trains. How much time
should remain after the transfer? Does current operational evidence support
using those trains? **Show operational feasibility first.** A comfortable margin
can coexist with a cancellation or a departure that still needs verification.

| Scope | Status |
|---|---|
| Python assessment, recovery, provider adapters and simulation | Implemented in backend reference `4d5d151` on the feature branches. Module paths below refer to that commit, which is separate from the documentation baseline. |
| HTTP API and AWS SAM | Technology decisions in [ADR-001 and ADR-006](decisions.md). |
| [Passenger API](api-contract.md), frontend integration and cloud topology | Proposed. No public handler, template or deployment is implied by this document. |
| Saved journeys, observation events and notifications | Deferred. See the original design below. |

## Existing assessment engine

The diagnostic entry point is `backend/adapters/check_assessment.py`. It requires
an explicit mode, builds a request, supplies live dependencies when requested
and prints the internal result. The separate `backend/adapters/handlers/demo.py`
is a direct-invocation example outside the proposed API.

```mermaid
flowchart TD
    CLI["Assessment CLI"] --> App["Application service assess()"]
    App -->|simulation| Sim["Simulation with fixed clock and fictional evidence"]
    App -->|live| Rail["LiveRail and RailClient"]
    Rail --> Radar["RailRadar"]
    App -->|live with coordinates| Forecast["OpenMeteoClient"]
    Forecast --> Meteo["Open-Meteo"]
    App -->|live with aggregate| Store["HistoricalStore"]
    Store --> File["Local schedule aggregate"]
    App --> Domain["Pure domain decisions and evidence summaries"]
    Domain --> Transfer["Resolve runs, screen disruptions and assess transfer"]
    Domain --> Recovery["Screen and rank direct replacements"]
    Domain --> Guidance["Weather and historical guidance"]
    App --> Result["Internal Assessment"]
```

### Layer boundaries at the reference commit

All paths in this table are relative to `backend/`.

| Layer | Modules and responsibilities |
|---|---|
| Application | `application/assessment.py` coordinates one `assess()` call. Its session memoizes timetable lookups, including failures. It wraps an injected `RailClient` in `LiveRail` and accepts weather and history through protocols. |
| Offline evidence | `application/simulation.py` supplies `SCENARIOS`, `scenario_request()` and `Simulation`. The same assessment rules run against in-memory evidence. |
| Domain | `domain/models.py` defines standard dataclasses and aware timestamps. `domain/assessment.py` validates `AssessmentRequest`, resolves runs and separates timing from feasibility. `domain/risk.py` computes signed margins and severity bands. No AWS imports. |
| Operations and recovery | `domain/disruptions.py` screens an exact run and segment. `domain/recovery.py` screens, shortlists and rechecks candidates. `domain/alternatives.py` ranks eligible direct services. `domain/timetable.py` supports older synthetic fixture queries. |
| Railway I/O | `adapters/rail_client.py` bounds transport, cache and attempts. `adapters/railradar.py` reads station predictions. `adapters/assessment_rail.py` validates run identity, route, chronology and event provenance. `adapters/rail_alerts.py` normalizes structured bulletin entries. |
| Weather | `adapters/open_meteo.py` retrieves and caches hourly series. `domain/weather.py` matches the nearest usable hour within 30 minutes of effective arrival, preferring the earlier tie. Visibility and explicit fog codes are independent. |
| History | `adapters/build_historical.py` preprocesses cached source queries offline. `adapters/historical_store.py` validates a local aggregate. `domain/historical.py` filters observations, pairs scheduled transfer dates and describes the sample. |

The application makes the timing and operational decision and searches for
backups before attaching advisory weather and history. Neither advisory changes
train times, feasibility or ranking. Simulation ignores external dependencies,
including a supplied bulletin. Its 16 scenarios use fictional evidence and
a fixed evaluation instant.

## Proposed HTTP integration

Use one native Python 3.12 Lambda entry point with two explicit routes. The
request adapter translates public names into domain inputs. The response adapter
selects approved fields from `Assessment`. Scoring, screening and ranking remain
in the domain. Keep `Assessment.to_dict()` for internal diagnostics.

### Adapter mapping for review

| Public contract | Existing Python boundary |
|---|---|
| `incoming_train`, `incoming_boarding_station`, `incoming_boarding_date` | `AssessmentRequest.incoming`, `incoming_from`, `incoming_date` |
| `transfer_station`, `onward_train`, `onward_boarding_date`, `destination_station` | `transfer`, `onward`, `onward_date`, `destination` |
| `mode`, optional origin dates and transfer duration | Same field names after validation and defaults. Simulation uses the scenario factory instead. |
| Journey event fields | Select the transfer arrival and departure from `Timing.details()`. Map the segment's `from` to `boarding_station`. |
| `observed_at`, `connection.ready_estimated_at`, `connection.risk_level` | Assessment's `evaluated_at`, connection's `ready_at` and `level` |
| Weather hour and observation | Map `forecast_time` to `forecast_estimated_at` and `retrieved_at` to weather's `observed_at`. |
| Historical summaries | Select counts, median, threshold and coverage from `incoming.all` and matched margin counts from `paired`. |
| Explanations and limits | Translate known causes to approved messages. Omit raw warnings, rejected options and `provider_usage`. |

### Proposed deployment

```mermaid
flowchart LR
    Browser["React and TypeScript"] -->|HTTPS| Gateway["API Gateway HTTP API"]
    subgraph Runtime["Proposed Python Lambda"]
        Entry["HTTP event adapter"] -->|GET /health| Health["Local health response"]
        Entry -->|POST /v1/assessments| Validate["Strict request validation"]
        Validate -->|simulation| Scenario["scenario_request()"]
        Validate -->|live enabled| Factory["Private configuration and live dependencies"]
        Scenario --> Engine["Existing assess()"]
        Factory --> Engine
        Engine --> Public["Passenger response mapper"]
        Validate -->|invalid or disabled| Errors["Safe error mapper"]
        Engine -->|essential failure| Errors
    end
    Gateway -->|Payload 2.0| Entry
    Factory --> Stations["Approved station registry"]
    Factory --> History["Approved aggregate manifest"]
    SAM["AWS SAM template"] -.-> Gateway
    SAM -.-> Entry
```

The dashed arrows describe future resource configuration. SAM is outside the
request path. Use a SAM HTTP API and function with explicit method and path
events, least-privilege execution permissions and environment-specific values.
Preserve the `backend` package namespace and verify `Asia/Kolkata` timezone
availability in the built artifact. Exclude local caches, credentials, raw
provider files and development environments.

### Request lifecycle

```mermaid
sequenceDiagram
    participant UI as Passenger UI
    participant GW as HTTP API
    participant H as Lambda adapter
    participant A as Assessment service
    participant R as Railway adapter
    participant E as Advisory evidence
    UI->>GW: GET /health or POST /v1/assessments
    GW->>H: Payload 2.0 and request ID
    alt Health
        H-->>GW: 200 local health
    else Invalid request or disabled live mode
        H-->>GW: Structured error before provider access
    else Valid assessment
        alt Explicit simulation
            H->>A: Fixed scenario request
            A->>A: Assess using fictional evidence only
        else Enabled live mode
            H->>A: Validated request, clock and live dependencies
            A->>R: Resolve both timetables by boarding date
            R-->>A: Scheduled segments or resolution cause
            opt Unique runs in scheduled order
                A->>R: Shared bulletin and exact run timings
                R-->>A: Station sources, alerts and evidence gaps
                A->>A: Decide timing and feasibility
                opt Recovery warranted and incoming segment usable
                    A->>R: Search timetables and check shortlisted runs
                    R-->>A: Eligible evidence, omissions or partial coverage
                    A->>A: Recheck and rank separately
                end
                A->>E: Forecast near arrival and exact schedule history
                E-->>A: Independent summaries or unavailable reasons
            end
        end
        A-->>H: Assessment or structured failure cause
        alt Useful result or actionable run ambiguity
            H-->>GW: 200 passenger projection with limitations
        else Invalid chronology or essential failure
            H-->>GW: Safe error and request ID
        end
    end
    GW-->>UI: HTTP status and response
```

1. Read the [HTTP API v2 event](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-lambda.html)
   using `routeKey`, `rawPath`, `requestContext.http.method` and
   `requestContext.requestId`. Health returns without loading provider settings.
2. Check the media type, bound the body, honor `isBase64Encoded`, decode strict
   UTF-8 and validate the mode-specific JSON object. Reject duplicate keys,
   unrecognized fields and non-finite numbers before any provider work.
3. For simulation, call `scenario_request()` and `assess()` directly. For live
   mode, check server enablement and access policy, inject one aware evaluation
   instant and resolve private dependencies. Never silently change mode.
4. Resolve each timetable by boarding station and IST boarding date. A run uses
   the train number and its origin date. Apply at most one shared bulletin
   snapshot across the original and replacement runs for this assessment.
5. Search when the decision warrants recovery. For a blocked incoming segment,
   advise replanning from origin. Otherwise start at the later of readiness
   and the evaluation instant, covering both IST dates if the window crosses
   midnight. Keep uncertain candidates separate.
6. Map normalized evidence to the [response schema](api-contract.md#passenger-response).
   Return an explicit proxy status, JSON content type, `Cache-Control: no-store`,
   a strict JSON string body and `isBase64Encoded: false`. Log only approved
   operational metadata such as request ID, duration, counts and cause codes.

### Failure handling and live access requirements

The following safeguards are **requirements for future integration**. Some
build on existing mechanisms, as distinguished below.

| Concern | At `4d5d151` | Required for the proposed service |
|---|---|---|
| Attempt accounting | Default eight railway attempts per assessment. Failures consume attempts. A client also has a cumulative budget (default ten). The exhaustion flag includes monthly zero. | Give each invocation an independent allowance. Keep cache hits free. Distinguish reaching a limit from actually skipping a check. Record local budget, monthly quota, rate limit, deadline, policy omission and attempted failure separately. |
| Warm caches | Railway and weather clients each bound their cache to 64 entries. Railway live and bulletin entries last 60 seconds, between-station results 600 seconds, weather series 1,800 seconds by default. | Reuse bounded caches and cooldowns where safe. Recheck freshness and run identity on reuse. Never share a request session or consume the next invocation's allowance. Measure memory with large bulletins. |
| Shared quota | Local rate limiting and provider monthly balance observations apply to one client. | Restrict live access until an atomic shared allowance protects concurrent instances. Reserve before uncached attempts, reconcile reported balances, define reset and cooldown behavior, and refuse new attempts when authorization cannot be established. Throttling and concurrency caps supplement this control. |
| Time | Both synchronous transports use eight-second socket timeouts. Eight rail operations and one weather operation could together spend roughly 72 seconds waiting. Socket timeouts alone give no overall bound. | Track a monotonic deadline against Lambda time remaining. Cap connection and read work by remaining time, preserve time to serialize, prioritize essential evidence and skip optional checks explicitly. Avoid automatic retries. |
| Evidence conflicts | Run updates and bulletins must be between zero and 15 minutes old. A newer bulletin can omit a prior block while cached timings remain. | Reconcile changes by exact run, invalidate conflicting cached evidence and require fresh corroboration to clear a prior block. If unresolved, request verification. Define how this state spans instances before relying on it. |
| Failure causes | Unavailable and unmatched timetables can both yield `INSUFFICIENT_DATA`. Some prevented live checks surface as `LIVE_UNAVAILABLE`. | Preserve the cause at the provider or scheduling boundary. Distinguish an actionable ambiguity from essential service failure. Never classify errors by parsing exception prose. |

A starting budget for testing is 24 seconds of application work inside a
28-second Lambda timeout and a 29-second integration timeout. Measure cold starts,
large responses and serialization before adoption. The [HTTP API ceiling](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-quotas.html)
is 30 seconds. For explicit payload and timeout settings, follow the
[SAM HttpApi event requirements](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/sam-property-function-httpapi.html)
for inline OpenAPI configuration.

Preserve a resolved assessment if optional work fails. Missing live evidence
uses labeled timetable values and requires review unless stronger evidence
blocks the connection. Missing recovery timetable dates can produce
`PARTIAL_SEARCH`. Missing advisory data stays unavailable. If the essential
timetable cannot be obtained, return the appropriate service or timeout error.
See the [HTTP error policy](api-contract.md#errors-and-degraded-results).

### Station and evidence selection

- **Proposed station registry.** Map the normalized transfer code to approved,
  validated coordinates on the server. A missing entry skips Open-Meteo and
  leaves the timetable assessment usable. Synthetic fixture membership does
  not establish live station validity.
- **Proposed aggregate registry.** Implement the existing `History.load(expected)`
  interface with an allowlisted manifest. Match both train strings, transfer
  code, exact scheduled IST arrival and departure clocks and their local date
  offset (zero or one). For the BZA example, the offset is zero even though the
  two boarding dates differ. Unsupported schedules yield no comparable evidence.
- **Existing validation.** Use `HistoricalStore.load()` to check schema, source,
  schedule, checksum and recomputed statistics. The service requires the evidence
  cutoff to precede or equal generation, and generation to precede or equal
  evaluation. Recompute margins for the submitted transfer duration.
- **Release decision.** Aggregates contain normalized observations. Confirm
  redistribution permission and attribution before packaging any real data.
  Include only approved read-only artifacts, separately from synthetic fixtures.
  If approval or a matching artifact is missing, report history unavailable.

### Frontend and offline verification

Use one typed assessment call per explicit submission or refresh. Suppress
duplicates and automatic polling. Preserve digit strings and IST calendar dates.
Show the mode, operational decision, reason and signed margin together. Label
scheduled fallbacks, separate provisional options and display unavailable data
without filling in zeroes. Seats remain unknown. FogBridge neither books tickets
nor guarantees a connection.

Configure [CORS at the gateway](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-cors.html)
for approved origins, GET, POST and required headers. Let the gateway answer
preflight. Enforce live access independently of browser CORS.

Test the proposed handler with synthetic v2 events, fixed clocks, injected
transports and local evidence. Cover all scenarios, health without configuration,
repeat invocations, changed alerts, quota and deadline omissions, strict JSON and
redaction. Use the contract examples as frontend mocks. Never require live access
for offline tests.

## Deferred journey design

The original journey planner would create and retrieve saved journeys, poll
delay previews, record observations and fetch separate alternatives. A possible
future update route would select a replacement. The [deferred contract](api-contract.md#deferred-journey-management)
retains the resource and event shapes. The original design uses Journey and
Observation Lambdas, an EventBridge bus (`fogbridge.observations`), a risk
calculator and SNS notifications. These have no role in the synchronous MVP.

The ADR-003 single-table sketch remains available for that later design.

| Entity | PK | SK |
|---|---|---|
| Journey | `JOURNEY#<id>` | `#METADATA` |
| Leg | `JOURNEY#<id>` | `LEG#<leg_id>` |
| Observation | `JOURNEY#<id>` | `OBS#<observation_id>` |
| Alternative | `JOURNEY#<id>` | `ALT#<alternative_id>` |

A train-UID index would support affected-journey lookup. Opaque passenger and
reporter tokens belong to that deferred workflow. The MVP needs neither token
nor personal data. Legacy p10 and p90 fields represent assumed bounds.

## Governance

The current ownership map in [AGENTS.md](../AGENTS.md) assigns domain, fixtures
and unit tests to Srinadh, adapters, infrastructure and integration tests to
Rudra, and the web client to the frontend workstream. Any reassignment needs
separate agreement. Under [CONTRIBUTING.md](../CONTRIBUTING.md), changes to the
shared contract and architecture require a documentation-only PR approved by
all three workstream owners before merge and downstream implementation. The
same shared approval rule applies to EventBridge schema changes.
