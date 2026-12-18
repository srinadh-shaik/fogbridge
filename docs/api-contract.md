# FogBridge API Contract

**Version:** 0.1.0  
**Base path:** `/v1`  
**Team:** white_walkers — AWS Winter Hacks 2026

---

## Conventions

### Timestamps

Every timestamp in request and response bodies **must** include a UTC offset or `Z`.  
Three distinct timestamp roles are used throughout:

| Role | Field suffix | Meaning |
|------|-------------|---------|
| Scheduled | `_scheduled_at` | Time published in the official timetable; never changes after journey creation |
| Estimated | `_estimated_at` | Current best-guess arrival/departure; updated as observations arrive |
| Observed | `_observed_at` | Wall-clock time at which a human or sensor recorded a fact |

Example values:
```
"departure_scheduled_at": "2026-01-15T08:32:00+01:00"
"departure_estimated_at": "2026-01-15T08:47:00+01:00"
"observed_at":            "2026-01-15T08:35:22Z"
```

### Uncertainty envelope

Delay and risk fields carry an explicit uncertainty model. `p10_minutes` and `p90_minutes` are **assumed bounds**, not statistically calibrated percentiles — they are placeholder values until validated against historical railway delay data.

```jsonc
{
  "delay_minutes": 15,
  "uncertainty": {
    "p10_minutes": 10,   // assumed optimistic bound
    "p90_minutes": 25,   // assumed pessimistic bound
    "confidence": "medium"  // "low" | "medium" | "high"
  }
}
```

### Error shape

All error responses share this envelope:

```jsonc
{
  "error": {
    "code": "JOURNEY_NOT_FOUND",   // machine-readable constant
    "message": "No journey with the given ID exists.",
    "request_id": "req_abc123"
  }
}
```

### Common HTTP status codes

| Status | Meaning |
|--------|---------|
| 200 | Success |
| 201 | Resource created |
| 400 | Validation error in request body |
| 404 | Resource not found |
| 409 | Conflict (duplicate creation) |
| 422 | Semantically invalid request |
| 500 | Internal server error |

---

## Resources

### Journey

A `Journey` represents one passenger's planned trip from an origin station to a destination station, composed of one or more `Leg` segments.

```jsonc
{
  "journey_id": "jrn_01HXYZ",          // server-assigned ULID
  "passenger_ref": "pax_anon_7f3a",    // opaque, non-personal token
  "origin_crs": "LDS",                 // CRS station code (synthetic)
  "destination_crs": "MAN",
  "legs": [ /* Leg[] — see below */ ],
  "status": "on_time",                 // "on_time" | "delayed" | "disrupted" | "completed"
  "connection_risk": {                 // aggregate risk across all connections
    "level": "medium",                 // "low" | "medium" | "high" | "critical"
    "score": 0.42,                     // 0.0–1.0
    "updated_at": "2026-01-15T08:35:22Z"
  },
  "created_at": "2026-01-15T07:00:00Z",
  "updated_at": "2026-01-15T08:35:22Z"
}
```

### Leg

```jsonc
{
  "leg_id": "leg_01HABC",
  "train_uid": "W12345",               // synthetic train UID
  "service_date": "2026-01-15",        // YYYY-MM-DD, local operating day
  "origin_crs": "LDS",
  "destination_crs": "MNR",
  "departure_scheduled_at": "2026-01-15T08:32:00+01:00",
  "departure_estimated_at": "2026-01-15T08:47:00+01:00",
  "arrival_scheduled_at":   "2026-01-15T09:14:00+01:00",
  "arrival_estimated_at":   "2026-01-15T09:31:00+01:00",
  "platform": "3A",
  "delay": {
    "delay_minutes": 15,
    "uncertainty": {
      "p10_minutes": 10,                // assumed optimistic bound
      "p90_minutes": 25,                // assumed pessimistic bound
      "confidence": "medium"
    }
  },
  "status": "delayed"                  // "on_time" | "delayed" | "cancelled" | "unknown"
}
```

### Observation

A reported fact about a train's actual state.

```jsonc
{
  "observation_id": "obs_01HDEF",
  "journey_id": "jrn_01HXYZ",
  "leg_id": "leg_01HABC",
  "event_type": "departure",           // "departure" | "arrival" | "cancellation" | "platform_change"
  "station_crs": "LDS",
  "actual_time": "2026-01-15T08:46:30+01:00",   // what actually happened
  "observed_at": "2026-01-15T08:46:35Z",         // when it was recorded
  "source": "manual",                             // "manual" | "sensor" | "operator_feed"
  "reporter_token": "tok_anon_9b2c"              // opaque, non-personal
}
```

### Alternative

A substitute routing suggested when a connection is at risk.

```jsonc
{
  "alternative_id": "alt_01HGHI",
  "journey_id": "jrn_01HXYZ",
  "legs": [ /* Leg[] */ ],
  "total_delay_minutes": 22,
  "uncertainty": {
    "p10_minutes": 15,                // assumed optimistic bound
    "p90_minutes": 35,                // assumed pessimistic bound
    "confidence": "low"
  },
  "trade_offs": {
    "extra_changes": 1,
    "extra_minutes": 22,
    "saved_connection_risk": 0.31
  },
  "valid_until": "2026-01-15T08:50:00Z"
}
```

---

## Endpoints

### 1 · Create a journey

**`POST /v1/journeys`**

Creates a new journey from a timetable lookup. The backend resolves legs from the synthetic timetable; the caller supplies origin, destination, and desired departure window.

#### Request body

```jsonc
{
  "origin_crs": "LDS",
  "destination_crs": "MAN",
  "earliest_departure_at": "2026-01-15T08:00:00+01:00",  // inclusive
  "latest_departure_at":   "2026-01-15T09:00:00+01:00",  // inclusive; max window 4 h
  "passenger_ref": "pax_anon_7f3a"                        // optional opaque token
}
```

#### Validation rules

- `origin_crs` and `destination_crs` must be distinct three-letter codes present in the synthetic station list.
- `latest_departure_at` must be after `earliest_departure_at`.
- Departure window must not exceed 4 hours.
- `passenger_ref`, if supplied, must match `^pax_anon_[a-z0-9]{4,16}$`.

#### Response `201`

```jsonc
{
  "journey": { /* Journey */ }
}
```

#### Errors

| Code | Status | Condition |
|------|--------|-----------|
| `STATION_NOT_FOUND` | 400 | Unknown CRS code |
| `INVALID_TIME_WINDOW` | 400 | Window validation failed |
| `NO_SERVICE_FOUND` | 422 | No timetable entry matches the window |

---

### 2 · Retrieve a journey

**`GET /v1/journeys/{journey_id}`**

Returns the current state of a journey, including latest estimated times and connection risk.

#### Path parameters

| Parameter | Type | Description |
|-----------|------|-------------|
| `journey_id` | string | ULID assigned at creation |

#### Response `200`

```jsonc
{
  "journey": { /* Journey */ }
}
```

#### Errors

| Code | Status | Condition |
|------|--------|-----------|
| `JOURNEY_NOT_FOUND` | 404 | Unknown `journey_id` |

---

### 3 · Preview a delay

**`GET /v1/journeys/{journey_id}/delay-preview`**

Returns current delay estimates and connection risk for every leg without mutating state. Intended for polling or pre-fetch.

#### Query parameters

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `at` | ISO-8601 datetime | No | Evaluate as-of this moment (defaults to now); must include UTC offset |

#### Response `200`

```jsonc
{
  "journey_id": "jrn_01HXYZ",
  "evaluated_at": "2026-01-15T08:35:22Z",
  "legs": [
    {
      "leg_id": "leg_01HABC",
      "delay": {
        "delay_minutes": 15,
        "uncertainty": {
          "p10_minutes": 10,          // assumed optimistic bound
          "p90_minutes": 25,          // assumed pessimistic bound
          "confidence": "medium"
        }
      },
      "departure_estimated_at": "2026-01-15T08:47:00+01:00",
      "arrival_estimated_at":   "2026-01-15T09:31:00+01:00",
      "status": "delayed"
    }
  ],
  "connection_risk": {
    "level": "medium",
    "score": 0.42,
    "updated_at": "2026-01-15T08:35:22Z"
  }
}
```

#### Errors

| Code | Status | Condition |
|------|--------|-----------|
| `JOURNEY_NOT_FOUND` | 404 | Unknown `journey_id` |
| `INVALID_AT_PARAM` | 400 | `at` is not a valid timezone-aware datetime |

---

### 4 · Submit an observation

**`POST /v1/journeys/{journey_id}/observations`**

Records a real-world event (departure, arrival, cancellation, platform change) for a specific leg. Triggers downstream delay recalculation via EventBridge.

#### Request body

```jsonc
{
  "leg_id": "leg_01HABC",
  "event_type": "departure",
  "station_crs": "LDS",
  "actual_time": "2026-01-15T08:46:30+01:00",
  "observed_at": "2026-01-15T08:46:35Z",
  "source": "manual",
  "reporter_token": "tok_anon_9b2c"   // optional
}
```

#### Validation rules

- `leg_id` must belong to the journey identified by `journey_id`.
- `actual_time` and `observed_at` must be timezone-aware.
- `observed_at` must not be in the future (server time ± 60 s tolerance).
- `event_type` must be one of `departure | arrival | cancellation | platform_change`.
- `source` must be one of `manual | sensor | operator_feed`.
- `reporter_token`, if supplied, must match `^tok_anon_[a-z0-9]{4,16}$`.

#### Response `201`

```jsonc
{
  "observation": { /* Observation */ }
}
```

#### Errors

| Code | Status | Condition |
|------|--------|-----------|
| `JOURNEY_NOT_FOUND` | 404 | Unknown `journey_id` |
| `LEG_NOT_IN_JOURNEY` | 400 | `leg_id` does not belong to this journey |
| `FUTURE_OBSERVATION` | 422 | `observed_at` is in the future |
| `DUPLICATE_OBSERVATION` | 409 | Identical event already recorded for this leg |

---

### 5 · List alternatives

**`GET /v1/journeys/{journey_id}/alternatives`**

Returns ranked alternative routings when a connection is at risk. Results are ordered by ascending `total_delay_minutes`.

#### Query parameters

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `min_risk_score` | float 0.0–1.0 | No | Only return results when connection risk exceeds this threshold (default `0.3`) |
| `max_results` | integer 1–10 | No | Maximum alternatives to return (default `5`) |

#### Response `200`

```jsonc
{
  "journey_id": "jrn_01HXYZ",
  "generated_at": "2026-01-15T08:35:22Z",
  "alternatives": [ /* Alternative[] ordered by total_delay_minutes asc */ ],
  "current_risk": {
    "level": "medium",
    "score": 0.42
  }
}
```

If risk is below `min_risk_score`, `alternatives` is an empty array and no error is raised.

#### Errors

| Code | Status | Condition |
|------|--------|-----------|
| `JOURNEY_NOT_FOUND` | 404 | Unknown `journey_id` |
| `INVALID_PARAM` | 400 | `min_risk_score` out of range or `max_results` out of range |

---

## EventBridge events (async)

These events are published to the `fogbridge.observations` bus. Consumers must not assume they arrive in order.

### `fogbridge.observation.recorded`

Published after every successful observation submission.

```jsonc
{
  "source": "fogbridge.observations",
  "detail-type": "ObservationRecorded",
  "detail": {
    "journey_id": "jrn_01HXYZ",
    "leg_id": "leg_01HABC",
    "observation_id": "obs_01HDEF",
    "event_type": "departure",
    "observed_at": "2026-01-15T08:46:35Z"
  }
}
```

### `fogbridge.risk.elevated`

Published when connection risk crosses from `low` → `medium`, `medium` → `high`, or `high` → `critical`.

```jsonc
{
  "source": "fogbridge.observations",
  "detail-type": "ConnectionRiskElevated",
  "detail": {
    "journey_id": "jrn_01HXYZ",
    "previous_level": "low",
    "current_level": "medium",
    "score": 0.42,
    "evaluated_at": "2026-01-15T08:35:22Z"
  }
}
```

---

## Synthetic timetable

All timetable data shipped in `fixtures/` is fictional. Station CRS codes reuse real three-letter codes for realism but carry no live data. Train UIDs follow the pattern `W[0-9]{5}`. No personal data is stored or transmitted.

---

*Last updated: 2026-01-15 · white_walkers*
