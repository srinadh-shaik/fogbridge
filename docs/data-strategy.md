# FogBridge — Data Strategy

**Team:** white_walkers · AWS Winter Hacks 2026
**Version:** 1.0.0 (Architecture V2)

---

## Purpose

This document defines how FogBridge sources, represents, and falls back between its three classes of input data: synthetic fixtures, manual observations, and authorized live data. It is the reference for anyone implementing an adapter, writing a risk calculation, or evaluating the reliability of a risk score.

---

## Data modes

FogBridge operates in one of three explicitly selected data modes. The active mode is set via the `FOGBRIDGE_DATA_MODE` environment variable.

| Mode | Value | Description |
|------|-------|-------------|
| Synthetic simulation | `synthetic` | All railway and weather data comes from local fixture files. No external API calls. Fully reproducible. |
| Manual observation | `manual` | Timetable comes from fixtures; delay information comes from passenger and operator observations submitted via the API. No external API calls. |
| Authorized live data | `live` | Timetable and live delay data from RailRadar (subject to verified API access); weather from Open-Meteo; historical statistics from S3. |

**Default for local development and unit tests:** `synthetic`.
**Default for integration tests:** `manual`.
**Sandbox and production:** `live` (requires confirmed RailRadar access).

Mode selection must be explicit. The adapter layer must not silently fall through to a different mode without logging a warning and updating the data provenance metadata attached to the response.

---

## Data sources

### Synthetic fixtures

- Location: `fixtures/stations.json`, `fixtures/services.json`
- Owner: Srinadh
- Contents: Ten synthetic stations and six synthetic train services. All CRS codes and train UIDs are fictional (UIDs follow `W[0-9]{5}`).
- Guarantees: No network access required. All times are static (`operating_day: 2026-01-15`). Fully reproducible across machines and runs.
- Limitations: Does not represent real service patterns or real delay distributions. `p10_minutes` and `p90_minutes` values are placeholder assumed bounds.
- Do not: add real operational data, real passenger data, or statistically calibrated values to these files.

### Manual observations

- Submitted via `POST /v1/journeys/{journey_id}/observations`.
- Recorded as `Observation` entities in DynamoDB.
- Source field must be `manual`, `sensor`, or `operator_feed`.
- Confidence level increases with observation count and recency (see uncertainty model in `docs/architecture.md`).
- Do not: fabricate observations in tests using realistic-looking times and sources as a proxy for real data quality.

### RailRadar (authorized live data)

- Provides live train positions, departure/arrival times, and delay information.
- Access model: authorized API key — subject to verified access at hackathon time.
- Adapter: `backend/adapters/railradar.py` (planned).
- Failure modes: API unavailable, rate limit exceeded, timeout, authentication failure.
- Fallback: log a structured warning including `source: "railradar"`, `error_type`, and `fallback_to: "synthetic"|"manual"`. Return data marked with `confidence: "low"` and `data_mode: "fallback"`.
- Do not: cache stale RailRadar responses beyond their declared validity window and serve them silently as fresh data.

### Open-Meteo (weather)

- Provides weather forecasts and current conditions including visibility and precipitation.
- Access model: public API, no key required. Free tier supports reasonable request volumes.
- Adapter: `backend/adapters/open_meteo.py` (planned).
- Failure modes: API unavailable, timeout, unexpected response schema.
- Fallback: omit weather evidence from the risk calculation and log a structured warning. Do not substitute fabricated weather values.
- Constraint: weather evidence must not introduce arbitrary uncalibrated delay penalties. Any weather-to-delay translation coefficient must be documented, sourced, and exposed in the risk output metadata.

### S3 historical statistics

- Location: S3 bucket defined in `template.yaml` (name set via SAM parameter).
- Purpose: provides historical delay distributions by route, time of day, and service to calibrate `p10_minutes` and `p90_minutes` bounds.
- Owner: Srinadh (preprocessing scripts in `scripts/`); Rudra (S3 bucket provisioning).
- Format: to be defined in `scripts/README.md` once preprocessing is implemented.
- Load strategy: loaded by the `historical_store.py` adapter at Lambda initialisation; refreshed on a configurable TTL.
- Do not: commit raw historical datasets to the repository. Commit only the processed statistics artifacts (after confirming licensing). See `data/README.md`.
- Do not: fabricate historical statistics to make risk scores look calibrated. If real data is unavailable, the domain layer must operate with `confidence: "low"` and document the absence.

---

## Data representations

The following fields are distinct and must not be conflated in code or documentation.

| Representation | Description |
|----------------|-------------|
| `*_scheduled_at` | Immutable published timetable time. Never changes after journey creation. |
| `*_estimated_at` | Current best estimate of actual departure/arrival. Updated by observations and live data. |
| `observed_at` | Wall-clock time at which a human or sensor recorded a fact. |
| `evaluated_at` | Moment a risk calculation was performed (not when the underlying data was fetched). |
| `fetched_at` | Timestamp when external data (RailRadar, Open-Meteo) was retrieved. |
| `data_valid_until` | Declared expiry of external data (from API headers or provider documentation). |
| Historical statistics | Aggregated delay distributions from past services — not predictions. |
| Weather evidence | Translated into a qualitative delay signal, not a point delay value. |

---

## Data freshness and provenance

Every risk assessment result must include a provenance summary indicating:

- Which data mode was active (`synthetic`, `manual`, `live`, or `fallback`).
- Whether historical statistics were available and their age.
- Whether weather evidence was available.
- The `evaluated_at` timestamp.
- The `confidence` level and what drove it.

This information travels with the risk result to the frontend so that the UI can display appropriate caveats.

---

## Stale data policy

| Condition | Behaviour |
|-----------|-----------|
| RailRadar data older than its declared validity window | Treat as stale; flag confidence as `low`; do not lower a previously-elevated risk score based on stale data alone. |
| Open-Meteo data older than 1 hour | Treat as stale; omit weather evidence; log warning. |
| Historical statistics older than 7 days | Log warning; continue using; note in provenance. |
| DynamoDB observation older than 4 hours with no newer data | Flag leg as `confidence: "low"` in the risk output. |

---

## External API failure handling

All external API calls must follow this pattern:

1. Set a request timeout (recommended: 3 s for railway data, 5 s for weather).
2. On timeout or HTTP 5xx: log a structured error with `source`, `url_pattern` (no credentials), `status_code` or `error_type`, and `journey_id` if applicable.
3. Apply the fallback defined for the source (see per-source sections above).
4. Set `confidence: "low"` on any risk output affected by the fallback.
5. Never propagate API error messages to the passenger-facing API response — return a generic `DATA_UNAVAILABLE` indicator instead.

Rate limit responses (HTTP 429) must trigger an exponential backoff on retry, not an immediate re-request.

---

## What not to fabricate

The following must never be fabricated in code, comments, fixtures, tests, or documentation:

- Live API responses (do not hard-code realistic-looking RailRadar payloads as production stand-ins).
- Statistically calibrated risk probabilities (the placeholder bounds in the synthetic phase are not calibrated; do not present them as such).
- Historical delay data (do not generate fake distributions to populate the `p10_minutes`/`p90_minutes` fields until real data has been processed).

If real data is unavailable, the platform degrades gracefully with explicit `confidence: "low"` and provenance metadata — it does not fabricate confidence.

---

*Last updated: Architecture V2 · white_walkers*
