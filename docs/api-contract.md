# FogBridge API contract

**Proposed revision 0.2.0 · pending review · 2026-12-18 · white_walkers**

The passenger UI needs one answer about two specific trains at a transfer
station. **Lead with operational feasibility**, then explain the timing margin
and the evidence behind it. FogBridge offers guidance only. It cannot guarantee
a connection, confirm seats or book tickets.

[Requests](#assessment-requests) · [Response](#passenger-response) ·
[Examples](#complete-assessment-examples) · [Errors](#errors-and-degraded-results) ·
[Provider policy](#provider-policy-and-privacy)

| Scope | Status |
|---|---|
| Assessment, disruption screening, advisory evidence, recovery and 16 offline scenarios | Implemented in Python at backend commit `4d5d151` on the feature branches. |
| The two HTTP routes, JSON mappings, errors and examples below | Proposed for the MVP. No handler or deployed HTTP output is claimed. |
| [Journey management](#deferred-journey-management) | The original 0.1.0 designs for persistence, polling, observations, alternatives and events remain deferred. |
| Future work | Saved monitoring, notifications and selection of replacement journeys require separate decisions. |

This proposal requires a documentation-only PR and approval by all three
workstream owners before merge. See [governance](architecture.md#governance).
Keep additive extensions compatible within `/v1`. A breaking change to an
established field, meaning or requirement needs a new API version.

## Proposed routes

| Method and path | Inputs | Success |
|---|---|---|
| `GET /health` | No body or query | 200 service liveness without provider, credential, storage or AWS service checks |
| `POST /v1/assessments` | One live or simulation JSON object, no query | 200 stateless evaluation including any recovery results |

### Health response

```json
{
  "status": "ok",
  "service": "fogbridge",
  "api_version": "v1"
}
```

Health remains available when live mode is disabled. All three fields are
required strings with the values shown.

## Assessment requests

Send `Content-Type: application/json` with UTF-8 encoding. The proposed limit
is 8 KiB (8,192 decoded bytes). Require exactly one object with unique keys.
Reject invalid encoding, malformed JSON, non-finite numbers, unknown fields
and any fields outside the chosen mode. No request value may be null. Omit
optional inputs to use their defaults. Never coerce numbers, booleans or strings
into another type.

### Live

```json
{
  "mode": "live",
  "incoming_train": "12841",
  "incoming_boarding_station": "HWH",
  "incoming_boarding_date": "2026-12-18",
  "transfer_station": "BZA",
  "onward_train": "07221",
  "onward_boarding_date": "2026-12-19",
  "destination_station": "TNKU",
  "transfer_minutes": 15
}
```

| Field | Type | Required | Meaning and checks |
|---|---|---|---|
| `mode` | string | Yes | Exactly `live` for this form |
| `incoming_train` | string | Yes | Train reaching the transfer station |
| `incoming_boarding_station` | string | Yes | Passenger's first boarding station |
| `incoming_boarding_date` | date string | Yes | Local day the passenger boards there |
| `transfer_station` | string | Yes | Incoming arrival and onward boarding station |
| `onward_train` | string | Yes | Distinct connecting train |
| `onward_boarding_date` | date string | Yes | Local boarding day at the transfer, on or after the first boarding date |
| `destination_station` | string | Yes | Passenger's stop on the onward train |
| `transfer_minutes` | integer | No | Default 15. Proposed public range 0–1440 inclusive. Reject fractions, floats, strings and booleans. |
| `incoming_origin_date` | date string | No | Restrict the incoming run to this starting date |
| `onward_origin_date` | date string | No | Restrict the onward run to this starting date |

- **Train identity.** Match the entire string against `[0-9]{1,6}`. Preserve
  all digits, including the zero in `"07221"`. Never pad or convert to a number.
- **Stations.** Match the entire string against `[A-Za-z0-9]{1,10}` and normalize
  to uppercase. All three codes must differ after normalization. Reject spaces
  and punctuation. `TNKU` is valid. The older three-letter fixture list does
  not constrain live input. The timetable must resolve both ordered segments.
- **Dates.** Use real calendar dates in exactly `YYYY-MM-DD` in India Standard
  Time (IST, `Asia/Kolkata`, UTC+05:30). Keep dates as calendar days in the UI.
  Query each timetable by passenger boarding date. The origin date is the day
  that train started its run, calculated by subtracting the one-based boarding
  service day minus one. Boarding on day 2 on January 9 implies a January 8 start.
- **Exact runs.** Each optional origin must be the boarding day or up to 30
  days earlier. When omitted, infer from the timetable only if one valid match
  exists. When given, require that exact start. Never guess between runs. Match
  live events and alerts by train string and origin date. Scheduled onward
  departure must strictly follow scheduled transfer arrival. A positive gap
  shorter than the requested transfer is a valid assessment.
- **Server inputs.** The server supplies the evaluation instant, station
  coordinates, historical artifact, credentials, provider addresses, request
  allowance, recovery limits, cache settings, deadlines and infrastructure
  configuration. Reject client overrides, private paths, debug switches,
  passenger details and `scenario`. A live failure must never trigger simulation.

### Simulation

```json
{
  "mode": "simulation",
  "scenario": "winter-disruption"
}
```

Both fields are required strings. Accept only the exact mode and one of the
case-sensitive names in `backend/application/simulation.py` at `4d5d151`.

| Group | Allowed scenarios |
|---|---|
| Timing | `comfortable`, `tight`, `zero-margin`, `missed-connection`, `delayed-onward` |
| Operations | `cancelled-onward`, `cancelled-incoming`, `partial-cancellation`, `diverted-alternative`, `winter-disruption` |
| Evidence | `severe-fog`, `weather-unavailable`, `history-unavailable`, `stale-live` |
| Recovery | `overnight-recovery`, `no-alternatives` |

Use `scenario_request()` with its fixed clock, fictional journey and in-memory
evidence. Reject all overrides. Never construct live clients, read provider
credentials, load historical files or call external services. Only the HTTP
request ID may vary between identical simulation responses. Keep a simulation
label visible throughout the UI, including when a timing source is scheduled.

## Passenger response

Return a single JSON object. All keys shown in the assessment examples are
required, including nullable fields and empty arrays. No other internal fields
are implied. Numbers are finite and can include fractional minutes. Counts and
transfer duration are integers. All instants use ISO 8601 with an explicit UTC
offset or `Z`. Display railway times in IST. Preserve zero as a measured value.

### Envelope and journey

| Field | Type and meaning |
|---|---|
| `api_version`, `request_id` | Literal string `v1` and opaque correlation string. No saved journey ID. |
| `mode`, `scenario` | Request mode and scenario name. Scenario is null for live. |
| `observed_at` | Assessment instant, mapped from internal `evaluated_at`. Simulation uses the scenario clock. |
| `journey.transfer_station`, `journey.destination_station` | Normalized station strings. |
| `journey.incoming`, `journey.onward` | Objects described below. Both null for unresolved runs. |
| `connection`, `disruptions`, `weather`, `historical`, `recovery`, `data_quality` | Objects defined below. |
| `warnings` | Array of passenger-facing strings, including a simulation warning when applicable. |

Both segment objects contain `train` and `boarding_station` strings, date
strings `boarding_date` and `origin_date`, nullable railway update instant
`observed_at` and nullable evidence code `issue`. The incoming object carries
`arrival_scheduled_at`, `arrival_estimated_at` and `arrival_source`. The onward
object carries `departure_scheduled_at`, `departure_estimated_at` and
`departure_source`. These are the two events at the transfer station.

Scheduled instants are immutable. Estimated instants are the effective values
used in the calculation. Each event has its own source string.

| Source | UI meaning |
|---|---|
| `scheduled` | Timetable fallback. Display as scheduled, even if a stale update timestamp is available. |
| `predicted` | Current upcoming station prediction for this run and call |
| `confirmed` | Verified reported event that already occurred |
| `simulated` | Fictional station evidence |

### Connection and decision precedence

| Field in `connection` | Type and meaning |
|---|---|
| `transfer_minutes` | Required integer duration after defaults |
| `scheduled_gap_minutes` | Scheduled onward departure minus scheduled incoming arrival, in minutes |
| `scheduled_margin_minutes` | Scheduled gap minus transfer duration |
| `ready_estimated_at` | Effective arrival plus transfer duration, mapped from `ready_at` |
| `remaining_margin_minutes` | Signed minutes from readiness to effective onward departure |
| `timing_basis` | `station_events`, `mixed` (one fallback), `schedule_only` (both), `simulated` or `unavailable` |
| `timing_outcome`, `risk_level` | Outcome and severity strings from the engine, including the overrides below. No probability score. |
| `feasibility` | Primary operational decision string |
| `verification_required` | Boolean, true exactly for `VERIFICATION_REQUIRED`. False alone gives no clearance. |
| `reasons`, `explanation` | Array of stable reason strings and a passenger sentence explaining the decision and next action |

| Remaining minutes | Usual timing outcome | Usual risk level |
|---|---|---|
| Greater than 30 | `COMFORTABLE` | `low` |
| Greater than 15 through 30 | `WATCH` | `medium` |
| Greater than 0 through 15 | `TIGHT` | `high` |
| Exactly 0 | `ZERO_MARGIN` | `critical` |
| Below 0 | `PROJECTED_INFEASIBLE` | `critical` |

Use the engine's decision. Do not recompute it from the displayed margin.

1. For `INSUFFICIENT_DATA`, the gap, both margins, readiness, timing outcome
   and risk level are null. The basis is `unavailable`. Explain which run
   needs clarification, for example `ONWARD_RUN_UNRESOLVED`.
2. A cancelled or blocked segment or confirmed onward departure takes priority
   as `OPERATIONALLY_BLOCKED` with critical risk. A bulletin block can coexist
   with comfortable timing. An inline cancelled leg can also make the timing
   outcome itself `OPERATIONALLY_BLOCKED` at a positive margin.
3. Otherwise, unresolved operational impact, a timing issue, a relevant scheduled
   fallback or timing older than a rescheduling notice requires
   `VERIFICATION_REQUIRED`. Preserve the independent timing outcome and risk.
4. Otherwise feasibility equals the timing outcome.

### Disruptions and data quality

`disruptions.incoming` and `disruptions.onward` each contain a string `action`
and a string array `kinds`. Actions are `cancelled`, `segment_blocked`,
`unknown`, `verify_segment`, `refresh_times`, `outside_segment` and
`no_matching_alert`. Preserve normalized kinds such as `DIVERTED`,
`PARTIALLY_CANCELLED` and `RESCHEDULED`. A missing match never guarantees
normal service.

`data_quality` includes boolean `timetable_resolved`, nullable booleans
`incoming_fresh`, `onward_fresh`, `bulletin_fresh` and `bulletin_complete`,
nullable instant `bulletin_observed_at` and string array `limitations`.
Use null for checks not evaluated. A fresh update can still lack usable event
data. For unresolved runs use unknown impacts with empty kinds, unavailable
advisories and `NOT_ASSESSED` recovery.

The following are **proposed HTTP mappings**. The reference can combine stale
and future timestamps as `STALE_OR_FUTURE`, and skipped and failed reads as
`LIVE_UNAVAILABLE`. Preserve causes internally before issuing finer codes.

| Evidence | Public issue or verification reason |
|---|---|
| Update older than 15 minutes or later than evaluation | `STALE_OBSERVATION` or `FUTURE_OBSERVATION` respectively |
| No usable live evidence, including an upcoming run without tracking | `LIVE_UNAVAILABLE` |
| Attempt failed | `PROVIDER_UNAVAILABLE` |
| Check prevented | `CHECK_SKIPPED_BUDGET`, `CHECK_SKIPPED_DEADLINE`, `CHECK_SKIPPED_POLICY` or `PROVIDER_QUOTA_EXHAUSTED` |
| Identity or route uncertain | Preserve applicable codes such as `RUN_MISMATCH`, `AMBIGUOUS_ROUTE`, `UNVERIFIED_STOPS` |
| Previously reported block missing from a newer feed | `DISRUPTION_UNRESOLVED` until reconciled |

A future service date alone says nothing about the age of an observation.
Prefix segment-specific connection reasons with `INCOMING_` or `ONWARD_`.
Include the timing outcome when present. Passengers should see what was
unverified and how to check it. Clients should tolerate additional reason codes.

### Weather and history

Both objects include booleans `available`, `simulated`, a nullable public
`source` string, a passenger `advisory` string and a nullable `reason` code
(null when available). Only expose approved attribution. Both are advisory.

- **Weather** includes `station`, nullable forecast hour `forecast_estimated_at`,
  nullable retrieval instant `observed_at`, nullable nonnegative number
  `visibility_metres`, `visibility_category` and `fog_indication`. Categories
  are `GOOD`, `REDUCED`, `LOW`, `VERY_LOW`, `EXTREMELY_LOW` or `UNKNOWN`.
  Fog codes are `FOG`, `DEPOSITING_RIME_FOG`, `NOT_INDICATED` or `UNKNOWN`.
  Either measurement is useful independently. Missing data maps to null and
  the corresponding `UNKNOWN`. Never infer fog from visibility or add delay.
  Reasons include `NO_COORDINATES`, `WEATHER_UNAVAILABLE` and skipped checks.
- **Historical** includes `incoming` and `paired`, both null when the aggregate
  is unavailable. Reasons include `NO_AGGREGATE`, `SCHEDULE_MISMATCH`,
  `HISTORY_CUTOFF` and `HISTORY_UNAVAILABLE`. Both summaries carry a
  `coverage` string (`UNAVAILABLE`, `LIMITED`, `MODERATE`, `LARGER_SAMPLE`)
  and boolean `incomplete` for missing, rejected or unmatched data.
- **Incoming** reports `accepted_observations`, numeric `median_delay_minutes`,
  numeric `threshold_minutes` equal to the scheduled margin and `exceedances`
  counting delays strictly greater than that threshold. Equality is excluded.
- **Paired** reports boolean `available`, `matched_observations` and counts
  `positive_margins`, `zero_margins`, `negative_margins`. They sum to the
  matched count. Pair by scheduled IST transfer date plus the timetable day
  offset. With valid incoming data but no pairs, use false, zero counts and
  `UNAVAILABLE` paired coverage. Never present sample counts as live odds.

### Recovery

`recovery.status` is a string. `recommended` and `requires_verification` are
always arrays of direct services from the transfer station to the destination.
Keep the two lists separate and preserve domain ordering by earliest effective
destination arrival, then larger margin, then stable identity. The current
defaults search 24 hours from the later of readiness and evaluation, validate
at most three shortlisted candidates and return up to three per group.

| Status | Meaning |
|---|---|
| `NOT_NEEDED` | Comfortable or watch decision requires no search |
| `NOT_ASSESSED` | Unresolved journey |
| `REPLAN_FROM_ORIGIN` | Incoming segment blocked |
| `OPTIONS_FOUND` | At least one eligible option, possibly with provisional options |
| `VERIFY_OPTIONS` | Only provisional options |
| `PARTIAL_SEARCH` | Timetable coverage incomplete. Either array can still contain results. |
| `NO_ELIGIBLE_ALTERNATIVES` | No options identified within the searched window |

Each option has a train string `train`, date strings `boarding_date` and
`origin_date`, both scheduled and estimated departure and arrival instants,
`departure_source`, `arrival_source`, nullable `observed_at` and numeric
`remaining_margin_minutes` and `additional_destination_minutes`. The latter
is the extra time over the original scheduled destination arrival, floored
at zero. Each also includes `verification_status` (`ELIGIBLE` in recommended,
`VERIFICATION_REQUIRED` otherwise), string array `verification_reasons`, a
passenger `explanation` and `seat_availability` fixed to `UNKNOWN`. Never
recommend a blocked, departed or unverified service. Exclusions stay internal.

The proposed `verification_reasons` list is empty for eligible services.
For provisional services, include the known cause, such as `SCHEDULE_ONLY`
for a timetable fallback or `SEGMENT_UNVERIFIED` with the alert kind when
the affected stops are unclear. Report a skipped check only when its cause
is known. A candidate outside the shortlist and a failed provider request
require different explanations.

## Complete assessment examples

These are proposed HTTP 200 bodies for frontend review, never captured HTTP
responses. The five simulations use the named scenarios at `4d5d151`. Request
IDs, public mappings and wording are illustrative. Expand any example to copy
the entire object.

<details>
<summary>Comfortable connection (comfortable)</summary>

```json
{
  "api_version": "v1",
  "request_id": "req_example_1",
  "mode": "simulation",
  "scenario": "comfortable",
  "observed_at": "2026-01-10T08:00:00+05:30",
  "journey": {
    "transfer_station": "BBBB",
    "destination_station": "CCCC",
    "incoming": {
      "train": "00101",
      "boarding_station": "AAAA",
      "boarding_date": "2026-01-09",
      "origin_date": "2026-01-08",
      "arrival_scheduled_at": "2026-01-10T10:00:00+05:30",
      "arrival_estimated_at": "2026-01-10T10:00:00+05:30",
      "arrival_source": "simulated",
      "observed_at": "2026-01-10T08:00:00+05:30",
      "issue": null
    },
    "onward": {
      "train": "00202",
      "boarding_station": "BBBB",
      "boarding_date": "2026-01-10",
      "origin_date": "2026-01-10",
      "departure_scheduled_at": "2026-01-10T11:35:00+05:30",
      "departure_estimated_at": "2026-01-10T11:35:00+05:30",
      "departure_source": "simulated",
      "observed_at": "2026-01-10T08:00:00+05:30",
      "issue": null
    }
  },
  "connection": {
    "transfer_minutes": 15,
    "scheduled_gap_minutes": 95,
    "scheduled_margin_minutes": 80,
    "remaining_margin_minutes": 80,
    "ready_estimated_at": "2026-01-10T10:15:00+05:30",
    "timing_outcome": "COMFORTABLE",
    "timing_basis": "simulated",
    "feasibility": "COMFORTABLE",
    "risk_level": "low",
    "verification_required": false,
    "reasons": [
      "COMFORTABLE"
    ],
    "explanation": "The estimated transfer leaves 80 minutes to spare."
  },
  "disruptions": {
    "incoming": {
      "action": "no_matching_alert",
      "kinds": []
    },
    "onward": {
      "action": "no_matching_alert",
      "kinds": []
    }
  },
  "weather": {
    "available": true,
    "simulated": true,
    "source": "FogBridge simulation",
    "station": "BBBB",
    "forecast_estimated_at": "2026-01-10T10:00:00+05:30",
    "observed_at": null,
    "visibility_metres": 8000,
    "visibility_category": "GOOD",
    "fog_indication": "NOT_INDICATED",
    "advisory": "The simulated forecast indicates good visibility.",
    "reason": null
  },
  "historical": {
    "available": true,
    "simulated": true,
    "source": "FogBridge simulation",
    "incoming": {
      "accepted_observations": 3,
      "median_delay_minutes": 0,
      "threshold_minutes": 80,
      "exceedances": 1,
      "coverage": "LIMITED",
      "incomplete": false
    },
    "paired": {
      "available": true,
      "matched_observations": 3,
      "positive_margins": 2,
      "zero_margins": 0,
      "negative_margins": 1,
      "coverage": "LIMITED",
      "incomplete": false
    },
    "advisory": "Only three fictional dates matched. These observations cannot predict this transfer.",
    "reason": null
  },
  "recovery": {
    "status": "NOT_NEEDED",
    "recommended": [],
    "requires_verification": []
  },
  "data_quality": {
    "timetable_resolved": true,
    "incoming_fresh": true,
    "onward_fresh": true,
    "bulletin_fresh": true,
    "bulletin_complete": true,
    "bulletin_observed_at": "2026-01-10T08:00:00+05:30",
    "limitations": [
      "LIMITED_HISTORICAL_SAMPLE"
    ]
  },
  "warnings": [
    "Simulation only. All journey evidence is fictional.",
    "A missing alert does not guarantee normal service."
  ]
}
```

</details>

<details>
<summary>Mixed timing with verification required (Phase 3E.1 reference with illustrative fields)</summary>

The Phase 3E.1 reference journey supplies the request, transfer times, margins,
stale onward fallback, visibility, fog indication, historical summaries and
count of three provisional services. **Illustrative fields only** include run
origin dates, observation instants, forecast hour, bulletin state and all
candidate details. The three fictional train identifiers and clocks demonstrate
the shape only. Their extra minutes assume a fictional original destination
arrival of 13:00 IST. Never use these options for travel or infer why individual
checks were incomplete from an attempt count.

```json
{
  "api_version": "v1",
  "request_id": "req_example_2",
  "mode": "live",
  "scenario": null,
  "observed_at": "2026-12-18T18:00:00+05:30",
  "journey": {
    "transfer_station": "BZA",
    "destination_station": "TNKU",
    "incoming": {
      "train": "12841",
      "boarding_station": "HWH",
      "boarding_date": "2026-12-18",
      "origin_date": "2026-12-18",
      "arrival_scheduled_at": "2026-12-19T10:10:00+05:30",
      "arrival_estimated_at": "2026-12-19T10:45:00+05:30",
      "arrival_source": "predicted",
      "observed_at": "2026-12-18T17:57:00+05:30",
      "issue": null
    },
    "onward": {
      "train": "07221",
      "boarding_station": "BZA",
      "boarding_date": "2026-12-19",
      "origin_date": "2026-12-19",
      "departure_scheduled_at": "2026-12-19T11:45:00+05:30",
      "departure_estimated_at": "2026-12-19T11:45:00+05:30",
      "departure_source": "scheduled",
      "observed_at": "2026-12-18T17:20:00+05:30",
      "issue": "STALE_OBSERVATION"
    }
  },
  "connection": {
    "transfer_minutes": 15,
    "scheduled_gap_minutes": 95,
    "scheduled_margin_minutes": 80,
    "remaining_margin_minutes": 45,
    "ready_estimated_at": "2026-12-19T11:00:00+05:30",
    "timing_outcome": "COMFORTABLE",
    "timing_basis": "mixed",
    "feasibility": "VERIFICATION_REQUIRED",
    "risk_level": "low",
    "verification_required": true,
    "reasons": [
      "COMFORTABLE",
      "ONWARD_STALE_OBSERVATION",
      "ONWARD_SCHEDULE_ONLY"
    ],
    "explanation": "You have an estimated 45 minutes to spare at BZA. The latest update for 07221 was too old, so we used its scheduled 11:45 IST departure. Verify that departure before relying on the connection."
  },
  "disruptions": {
    "incoming": {
      "action": "no_matching_alert",
      "kinds": []
    },
    "onward": {
      "action": "no_matching_alert",
      "kinds": []
    }
  },
  "weather": {
    "available": true,
    "simulated": false,
    "source": "Open-Meteo",
    "station": "BZA",
    "forecast_estimated_at": "2026-12-19T11:00:00+05:30",
    "observed_at": "2026-12-18T17:55:00+05:30",
    "visibility_metres": 13000,
    "visibility_category": "GOOD",
    "fog_indication": "NOT_INDICATED",
    "advisory": "The forecast near BZA indicates 13 km visibility. Monitor railway updates.",
    "reason": null
  },
  "historical": {
    "available": true,
    "simulated": false,
    "source": "pjay-in/indian-railways-delays",
    "incoming": {
      "accepted_observations": 68,
      "median_delay_minutes": 46.5,
      "threshold_minutes": 80,
      "exceedances": 22,
      "coverage": "LARGER_SAMPLE",
      "incomplete": true
    },
    "paired": {
      "available": true,
      "matched_observations": 7,
      "positive_margins": 7,
      "zero_margins": 0,
      "negative_margins": 0,
      "coverage": "LIMITED",
      "incomplete": true
    },
    "advisory": "22 of 68 incoming delays exceeded 80 minutes. Only seven dates matched both trains, all Saturdays. This limited sample cannot predict the connection.",
    "reason": null
  },
  "recovery": {
    "status": "VERIFY_OPTIONS",
    "recommended": [],
    "requires_verification": [
      {
        "train": "99001",
        "boarding_date": "2026-12-19",
        "origin_date": "2026-12-19",
        "departure_scheduled_at": "2026-12-19T12:30:00+05:30",
        "departure_estimated_at": "2026-12-19T12:30:00+05:30",
        "arrival_scheduled_at": "2026-12-19T14:00:00+05:30",
        "arrival_estimated_at": "2026-12-19T14:00:00+05:30",
        "departure_source": "scheduled",
        "arrival_source": "scheduled",
        "observed_at": null,
        "remaining_margin_minutes": 90,
        "additional_destination_minutes": 60,
        "verification_status": "VERIFICATION_REQUIRED",
        "verification_reasons": [
          "SCHEDULE_ONLY"
        ],
        "seat_availability": "UNKNOWN",
        "explanation": "Only timetable values are available. Verify departure and stops before travel."
      },
      {
        "train": "99002",
        "boarding_date": "2026-12-19",
        "origin_date": "2026-12-19",
        "departure_scheduled_at": "2026-12-19T13:30:00+05:30",
        "departure_estimated_at": "2026-12-19T13:30:00+05:30",
        "arrival_scheduled_at": "2026-12-19T15:00:00+05:30",
        "arrival_estimated_at": "2026-12-19T15:00:00+05:30",
        "departure_source": "scheduled",
        "arrival_source": "scheduled",
        "observed_at": null,
        "remaining_margin_minutes": 150,
        "additional_destination_minutes": 120,
        "verification_status": "VERIFICATION_REQUIRED",
        "verification_reasons": [
          "SCHEDULE_ONLY"
        ],
        "seat_availability": "UNKNOWN",
        "explanation": "Only timetable values are available. Verify departure and stops before travel."
      },
      {
        "train": "99003",
        "boarding_date": "2026-12-19",
        "origin_date": "2026-12-19",
        "departure_scheduled_at": "2026-12-19T14:30:00+05:30",
        "departure_estimated_at": "2026-12-19T14:30:00+05:30",
        "arrival_scheduled_at": "2026-12-19T16:00:00+05:30",
        "arrival_estimated_at": "2026-12-19T16:00:00+05:30",
        "departure_source": "scheduled",
        "arrival_source": "scheduled",
        "observed_at": null,
        "remaining_margin_minutes": 210,
        "additional_destination_minutes": 180,
        "verification_status": "VERIFICATION_REQUIRED",
        "verification_reasons": [
          "SCHEDULE_ONLY"
        ],
        "seat_availability": "UNKNOWN",
        "explanation": "Only timetable values are available. Verify departure and stops before travel."
      }
    ]
  },
  "data_quality": {
    "timetable_resolved": true,
    "incoming_fresh": true,
    "onward_fresh": false,
    "bulletin_fresh": true,
    "bulletin_complete": true,
    "bulletin_observed_at": "2026-12-18T17:56:00+05:30",
    "limitations": [
      "ONWARD_STALE_OBSERVATION",
      "LIMITED_PAIRED_SAMPLE",
      "INCOMPLETE_HISTORY"
    ]
  },
  "warnings": [
    "Verify the onward departure and all three provisional alternatives.",
    "A missing alert does not guarantee normal service."
  ]
}
```

</details>

<details>
<summary>Projected infeasible connection (missed-connection)</summary>

```json
{
  "api_version": "v1",
  "request_id": "req_example_3",
  "mode": "simulation",
  "scenario": "missed-connection",
  "observed_at": "2026-01-10T08:00:00+05:30",
  "journey": {
    "transfer_station": "BBBB",
    "destination_station": "CCCC",
    "incoming": {
      "train": "00101",
      "boarding_station": "AAAA",
      "boarding_date": "2026-01-09",
      "origin_date": "2026-01-08",
      "arrival_scheduled_at": "2026-01-10T10:00:00+05:30",
      "arrival_estimated_at": "2026-01-10T11:30:00+05:30",
      "arrival_source": "simulated",
      "observed_at": "2026-01-10T08:00:00+05:30",
      "issue": null
    },
    "onward": {
      "train": "00202",
      "boarding_station": "BBBB",
      "boarding_date": "2026-01-10",
      "origin_date": "2026-01-10",
      "departure_scheduled_at": "2026-01-10T11:35:00+05:30",
      "departure_estimated_at": "2026-01-10T11:35:00+05:30",
      "departure_source": "simulated",
      "observed_at": "2026-01-10T08:00:00+05:30",
      "issue": null
    }
  },
  "connection": {
    "transfer_minutes": 15,
    "scheduled_gap_minutes": 95,
    "scheduled_margin_minutes": 80,
    "remaining_margin_minutes": -10,
    "ready_estimated_at": "2026-01-10T11:45:00+05:30",
    "timing_outcome": "PROJECTED_INFEASIBLE",
    "timing_basis": "simulated",
    "feasibility": "PROJECTED_INFEASIBLE",
    "risk_level": "critical",
    "verification_required": false,
    "reasons": [
      "PROJECTED_INFEASIBLE"
    ],
    "explanation": "You would be ready 10 minutes after departure. Check the two direct alternatives."
  },
  "disruptions": {
    "incoming": {
      "action": "no_matching_alert",
      "kinds": []
    },
    "onward": {
      "action": "no_matching_alert",
      "kinds": []
    }
  },
  "weather": {
    "available": true,
    "simulated": true,
    "source": "FogBridge simulation",
    "station": "BBBB",
    "forecast_estimated_at": "2026-01-10T11:00:00+05:30",
    "observed_at": null,
    "visibility_metres": 8000,
    "visibility_category": "GOOD",
    "fog_indication": "NOT_INDICATED",
    "advisory": "The simulated forecast indicates good visibility.",
    "reason": null
  },
  "historical": {
    "available": true,
    "simulated": true,
    "source": "FogBridge simulation",
    "incoming": {
      "accepted_observations": 3,
      "median_delay_minutes": 0,
      "threshold_minutes": 80,
      "exceedances": 1,
      "coverage": "LIMITED",
      "incomplete": false
    },
    "paired": {
      "available": true,
      "matched_observations": 3,
      "positive_margins": 2,
      "zero_margins": 0,
      "negative_margins": 1,
      "coverage": "LIMITED",
      "incomplete": false
    },
    "advisory": "Only three fictional dates matched. These observations cannot predict this transfer.",
    "reason": null
  },
  "recovery": {
    "status": "OPTIONS_FOUND",
    "recommended": [
      {
        "train": "00303",
        "boarding_date": "2026-01-10",
        "origin_date": "2026-01-09",
        "departure_scheduled_at": "2026-01-10T12:30:00+05:30",
        "departure_estimated_at": "2026-01-10T12:30:00+05:30",
        "arrival_scheduled_at": "2026-01-10T14:00:00+05:30",
        "arrival_estimated_at": "2026-01-10T14:00:00+05:30",
        "departure_source": "simulated",
        "arrival_source": "simulated",
        "observed_at": "2026-01-10T08:00:00+05:30",
        "remaining_margin_minutes": 45,
        "additional_destination_minutes": 35,
        "verification_status": "ELIGIBLE",
        "verification_reasons": [],
        "seat_availability": "UNKNOWN",
        "explanation": "This direct service leaves after your transfer. Check seats and railway updates."
      },
      {
        "train": "00404",
        "boarding_date": "2026-01-10",
        "origin_date": "2026-01-10",
        "departure_scheduled_at": "2026-01-10T13:00:00+05:30",
        "departure_estimated_at": "2026-01-10T13:00:00+05:30",
        "arrival_scheduled_at": "2026-01-10T14:30:00+05:30",
        "arrival_estimated_at": "2026-01-10T14:30:00+05:30",
        "departure_source": "simulated",
        "arrival_source": "simulated",
        "observed_at": "2026-01-10T08:00:00+05:30",
        "remaining_margin_minutes": 75,
        "additional_destination_minutes": 65,
        "verification_status": "ELIGIBLE",
        "verification_reasons": [],
        "seat_availability": "UNKNOWN",
        "explanation": "This direct service leaves after your transfer. Check seats and railway updates."
      }
    ],
    "requires_verification": []
  },
  "data_quality": {
    "timetable_resolved": true,
    "incoming_fresh": true,
    "onward_fresh": true,
    "bulletin_fresh": true,
    "bulletin_complete": true,
    "bulletin_observed_at": "2026-01-10T08:00:00+05:30",
    "limitations": [
      "LIMITED_HISTORICAL_SAMPLE"
    ]
  },
  "warnings": [
    "Simulation only. All journey evidence is fictional.",
    "A missing alert does not guarantee normal service."
  ]
}
```

</details>

<details>
<summary>Winter disruption simulation (winter-disruption)</summary>

```json
{
  "api_version": "v1",
  "request_id": "req_example_4",
  "mode": "simulation",
  "scenario": "winter-disruption",
  "observed_at": "2026-01-10T08:00:00+05:30",
  "journey": {
    "transfer_station": "BBBB",
    "destination_station": "CCCC",
    "incoming": {
      "train": "00101",
      "boarding_station": "AAAA",
      "boarding_date": "2026-01-09",
      "origin_date": "2026-01-08",
      "arrival_scheduled_at": "2026-01-10T10:00:00+05:30",
      "arrival_estimated_at": "2026-01-10T11:30:00+05:30",
      "arrival_source": "simulated",
      "observed_at": "2026-01-10T08:00:00+05:30",
      "issue": null
    },
    "onward": {
      "train": "00202",
      "boarding_station": "BBBB",
      "boarding_date": "2026-01-10",
      "origin_date": "2026-01-10",
      "departure_scheduled_at": "2026-01-10T11:35:00+05:30",
      "departure_estimated_at": "2026-01-10T11:35:00+05:30",
      "departure_source": "simulated",
      "observed_at": "2026-01-10T08:00:00+05:30",
      "issue": null
    }
  },
  "connection": {
    "transfer_minutes": 15,
    "scheduled_gap_minutes": 95,
    "scheduled_margin_minutes": 80,
    "remaining_margin_minutes": -10,
    "ready_estimated_at": "2026-01-10T11:45:00+05:30",
    "timing_outcome": "PROJECTED_INFEASIBLE",
    "timing_basis": "simulated",
    "feasibility": "VERIFICATION_REQUIRED",
    "risk_level": "critical",
    "verification_required": true,
    "reasons": [
      "PROJECTED_INFEASIBLE",
      "ONWARD_VERIFY_SEGMENT"
    ],
    "explanation": "You would be ready 10 minutes after departure. A partial cancellation may affect your onward stops. Verify both stops and consider a replacement."
  },
  "disruptions": {
    "incoming": {
      "action": "no_matching_alert",
      "kinds": []
    },
    "onward": {
      "action": "verify_segment",
      "kinds": [
        "PARTIALLY_CANCELLED"
      ]
    }
  },
  "weather": {
    "available": true,
    "simulated": true,
    "source": "FogBridge simulation",
    "station": "BBBB",
    "forecast_estimated_at": "2026-01-10T11:00:00+05:30",
    "observed_at": null,
    "visibility_metres": 150,
    "visibility_category": "EXTREMELY_LOW",
    "fog_indication": "FOG",
    "advisory": "Simulated fog with 150 metres of visibility. Monitor railway updates.",
    "reason": null
  },
  "historical": {
    "available": true,
    "simulated": true,
    "source": "FogBridge simulation",
    "incoming": {
      "accepted_observations": 3,
      "median_delay_minutes": 0,
      "threshold_minutes": 80,
      "exceedances": 1,
      "coverage": "LIMITED",
      "incomplete": false
    },
    "paired": {
      "available": true,
      "matched_observations": 3,
      "positive_margins": 2,
      "zero_margins": 0,
      "negative_margins": 1,
      "coverage": "LIMITED",
      "incomplete": false
    },
    "advisory": "Only three fictional dates matched. These observations cannot predict this transfer.",
    "reason": null
  },
  "recovery": {
    "status": "OPTIONS_FOUND",
    "recommended": [
      {
        "train": "00404",
        "boarding_date": "2026-01-10",
        "origin_date": "2026-01-10",
        "departure_scheduled_at": "2026-01-10T13:00:00+05:30",
        "departure_estimated_at": "2026-01-10T13:00:00+05:30",
        "arrival_scheduled_at": "2026-01-10T14:30:00+05:30",
        "arrival_estimated_at": "2026-01-10T14:30:00+05:30",
        "departure_source": "simulated",
        "arrival_source": "simulated",
        "observed_at": "2026-01-10T08:00:00+05:30",
        "remaining_margin_minutes": 75,
        "additional_destination_minutes": 65,
        "verification_status": "ELIGIBLE",
        "verification_reasons": [],
        "seat_availability": "UNKNOWN",
        "explanation": "This direct service leaves after your transfer. Check seats and railway updates."
      }
    ],
    "requires_verification": [
      {
        "train": "00303",
        "boarding_date": "2026-01-10",
        "origin_date": "2026-01-09",
        "departure_scheduled_at": "2026-01-10T12:30:00+05:30",
        "departure_estimated_at": "2026-01-10T12:30:00+05:30",
        "arrival_scheduled_at": "2026-01-10T14:00:00+05:30",
        "arrival_estimated_at": "2026-01-10T14:00:00+05:30",
        "departure_source": "scheduled",
        "arrival_source": "scheduled",
        "observed_at": null,
        "remaining_margin_minutes": 45,
        "additional_destination_minutes": 35,
        "verification_status": "VERIFICATION_REQUIRED",
        "verification_reasons": [
          "DIVERTED",
          "SEGMENT_UNVERIFIED",
          "SCHEDULE_ONLY"
        ],
        "seat_availability": "UNKNOWN",
        "explanation": "A diversion may affect your stops. Confirm both stops and departure time."
      }
    ]
  },
  "data_quality": {
    "timetable_resolved": true,
    "incoming_fresh": true,
    "onward_fresh": true,
    "bulletin_fresh": true,
    "bulletin_complete": true,
    "bulletin_observed_at": "2026-01-10T08:00:00+05:30",
    "limitations": [
      "LIMITED_HISTORICAL_SAMPLE"
    ]
  },
  "warnings": [
    "Simulation only. All journey evidence is fictional.",
    "A missing alert does not guarantee normal service."
  ]
}
```

</details>

<details>
<summary>Operationally blocked connection (cancelled-incoming)</summary>

```json
{
  "api_version": "v1",
  "request_id": "req_example_5",
  "mode": "simulation",
  "scenario": "cancelled-incoming",
  "observed_at": "2026-01-10T08:00:00+05:30",
  "journey": {
    "transfer_station": "BBBB",
    "destination_station": "CCCC",
    "incoming": {
      "train": "00101",
      "boarding_station": "AAAA",
      "boarding_date": "2026-01-09",
      "origin_date": "2026-01-08",
      "arrival_scheduled_at": "2026-01-10T10:00:00+05:30",
      "arrival_estimated_at": "2026-01-10T10:00:00+05:30",
      "arrival_source": "simulated",
      "observed_at": "2026-01-10T08:00:00+05:30",
      "issue": null
    },
    "onward": {
      "train": "00202",
      "boarding_station": "BBBB",
      "boarding_date": "2026-01-10",
      "origin_date": "2026-01-10",
      "departure_scheduled_at": "2026-01-10T11:35:00+05:30",
      "departure_estimated_at": "2026-01-10T11:35:00+05:30",
      "departure_source": "simulated",
      "observed_at": "2026-01-10T08:00:00+05:30",
      "issue": null
    }
  },
  "connection": {
    "transfer_minutes": 15,
    "scheduled_gap_minutes": 95,
    "scheduled_margin_minutes": 80,
    "remaining_margin_minutes": 80,
    "ready_estimated_at": "2026-01-10T10:15:00+05:30",
    "timing_outcome": "COMFORTABLE",
    "timing_basis": "simulated",
    "feasibility": "OPERATIONALLY_BLOCKED",
    "risk_level": "critical",
    "verification_required": false,
    "reasons": [
      "COMFORTABLE",
      "INCOMING_CANCELLED"
    ],
    "explanation": "The incoming train is cancelled. Replan from your starting station."
  },
  "disruptions": {
    "incoming": {
      "action": "cancelled",
      "kinds": [
        "CANCELLED"
      ]
    },
    "onward": {
      "action": "no_matching_alert",
      "kinds": []
    }
  },
  "weather": {
    "available": true,
    "simulated": true,
    "source": "FogBridge simulation",
    "station": "BBBB",
    "forecast_estimated_at": "2026-01-10T10:00:00+05:30",
    "observed_at": null,
    "visibility_metres": 8000,
    "visibility_category": "GOOD",
    "fog_indication": "NOT_INDICATED",
    "advisory": "The simulated forecast indicates good visibility.",
    "reason": null
  },
  "historical": {
    "available": true,
    "simulated": true,
    "source": "FogBridge simulation",
    "incoming": {
      "accepted_observations": 3,
      "median_delay_minutes": 0,
      "threshold_minutes": 80,
      "exceedances": 1,
      "coverage": "LIMITED",
      "incomplete": false
    },
    "paired": {
      "available": true,
      "matched_observations": 3,
      "positive_margins": 2,
      "zero_margins": 0,
      "negative_margins": 1,
      "coverage": "LIMITED",
      "incomplete": false
    },
    "advisory": "Only three fictional dates matched. These observations cannot predict this transfer.",
    "reason": null
  },
  "recovery": {
    "status": "REPLAN_FROM_ORIGIN",
    "recommended": [],
    "requires_verification": []
  },
  "data_quality": {
    "timetable_resolved": true,
    "incoming_fresh": true,
    "onward_fresh": true,
    "bulletin_fresh": true,
    "bulletin_complete": true,
    "bulletin_observed_at": "2026-01-10T08:00:00+05:30",
    "limitations": [
      "LIMITED_HISTORICAL_SAMPLE"
    ]
  },
  "warnings": [
    "Simulation only. All journey evidence is fictional.",
    "A missing alert does not guarantee normal service."
  ]
}
```

</details>

<details>
<summary>Degraded assessment with no weather (weather-unavailable)</summary>

```json
{
  "api_version": "v1",
  "request_id": "req_example_6",
  "mode": "simulation",
  "scenario": "weather-unavailable",
  "observed_at": "2026-01-10T08:00:00+05:30",
  "journey": {
    "transfer_station": "BBBB",
    "destination_station": "CCCC",
    "incoming": {
      "train": "00101",
      "boarding_station": "AAAA",
      "boarding_date": "2026-01-09",
      "origin_date": "2026-01-08",
      "arrival_scheduled_at": "2026-01-10T10:00:00+05:30",
      "arrival_estimated_at": "2026-01-10T10:00:00+05:30",
      "arrival_source": "simulated",
      "observed_at": "2026-01-10T08:00:00+05:30",
      "issue": null
    },
    "onward": {
      "train": "00202",
      "boarding_station": "BBBB",
      "boarding_date": "2026-01-10",
      "origin_date": "2026-01-10",
      "departure_scheduled_at": "2026-01-10T11:35:00+05:30",
      "departure_estimated_at": "2026-01-10T11:35:00+05:30",
      "departure_source": "simulated",
      "observed_at": "2026-01-10T08:00:00+05:30",
      "issue": null
    }
  },
  "connection": {
    "transfer_minutes": 15,
    "scheduled_gap_minutes": 95,
    "scheduled_margin_minutes": 80,
    "remaining_margin_minutes": 80,
    "ready_estimated_at": "2026-01-10T10:15:00+05:30",
    "timing_outcome": "COMFORTABLE",
    "timing_basis": "simulated",
    "feasibility": "COMFORTABLE",
    "risk_level": "low",
    "verification_required": false,
    "reasons": [
      "COMFORTABLE"
    ],
    "explanation": "The estimated transfer leaves 80 minutes to spare. Weather guidance is unavailable."
  },
  "disruptions": {
    "incoming": {
      "action": "no_matching_alert",
      "kinds": []
    },
    "onward": {
      "action": "no_matching_alert",
      "kinds": []
    }
  },
  "weather": {
    "available": false,
    "simulated": true,
    "source": "FogBridge simulation",
    "station": "BBBB",
    "forecast_estimated_at": null,
    "observed_at": null,
    "visibility_metres": null,
    "visibility_category": "UNKNOWN",
    "fog_indication": "UNKNOWN",
    "advisory": "No simulated forecast is available near arrival.",
    "reason": "WEATHER_UNAVAILABLE"
  },
  "historical": {
    "available": true,
    "simulated": true,
    "source": "FogBridge simulation",
    "incoming": {
      "accepted_observations": 3,
      "median_delay_minutes": 0,
      "threshold_minutes": 80,
      "exceedances": 1,
      "coverage": "LIMITED",
      "incomplete": false
    },
    "paired": {
      "available": true,
      "matched_observations": 3,
      "positive_margins": 2,
      "zero_margins": 0,
      "negative_margins": 1,
      "coverage": "LIMITED",
      "incomplete": false
    },
    "advisory": "Only three fictional dates matched. These observations cannot predict this transfer.",
    "reason": null
  },
  "recovery": {
    "status": "NOT_NEEDED",
    "recommended": [],
    "requires_verification": []
  },
  "data_quality": {
    "timetable_resolved": true,
    "incoming_fresh": true,
    "onward_fresh": true,
    "bulletin_fresh": true,
    "bulletin_complete": true,
    "bulletin_observed_at": "2026-01-10T08:00:00+05:30",
    "limitations": [
      "LIMITED_HISTORICAL_SAMPLE",
      "WEATHER_UNAVAILABLE"
    ]
  },
  "warnings": [
    "Simulation only. All journey evidence is fictional.",
    "A missing alert does not guarantee normal service.",
    "No usable transfer weather forecast."
  ]
}
```

</details>

## Errors and degraded results

The following HTTP decisions are proposals. An application error always
contains `error.code`, `error.message` and `error.request_id` as strings.
Validation errors may add `error.fields`, an array of objects with string
`field`, `code` and `message`. Refer only to known field names. Do not echo
submitted values. Gateway-generated failures may lack this envelope, so clients
need a generic fallback.

| HTTP | Code | Condition |
|---|---|---|
| 400 | `INVALID_JSON` | Invalid encoding, malformed JSON, repeated keys or non-finite numbers |
| 400 | `INVALID_REQUEST` | Missing body, non-object body or unexpected query |
| 400 | `UNKNOWN_FIELD` | Unknown input, prohibited override or field from the other mode |
| 404 | `ROUTE_NOT_FOUND` | Unknown route if handled by the application |
| 405 | `METHOD_NOT_ALLOWED` | Unsupported method if handled by the application |
| 413 | `REQUEST_TOO_LARGE` | Decoded request exceeds 8 KiB |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | Missing or unsupported content type |
| 422 | `VALIDATION_ERROR` | Missing required field, null, incorrect type, invalid identifier or out-of-range transfer |
| 422 | `UNSUPPORTED_MODE` | Unrecognized mode string |
| 422 | `UNKNOWN_SCENARIO` | Scenario name outside the allowlist |
| 422 | `INVALID_JOURNEY_DATES` | Invalid calendar dates, boarding order or origin offset |
| 422 | `INVALID_STATION_COMBINATION` | Repeated station after normalization |
| 422 | `INVALID_CONNECTION_CHRONOLOGY` | Resolved scheduled onward departure at or before incoming arrival |
| 429 | `RATE_LIMITED` | Caller exceeds FogBridge access limits |
| 503 | `LIVE_DISABLED` | Server has disabled live assessments |
| 503 | `RAILWAY_UNAVAILABLE` | Essential timetable unavailable, including upstream rate limiting |
| 503 | `PROVIDER_QUOTA_EXHAUSTED` | Monthly provider quota prevents an essential lookup |
| 504 | `ASSESSMENT_DEADLINE_EXCEEDED` | Deadline prevents an essential result |
| 500 | `INTERNAL_ERROR` | Unexpected internal failure |

**Return 200** for an actionable assessment, including a blocked connection,
a labeled timetable fallback, an incomplete search or missing weather or history.
A successful timetable query with no unique match can return 200 with
`INSUFFICIENT_DATA` and guidance to check the run or supply an origin date.
Never replace missing evidence with zero or silently promote provisional trains.

**Return an error** when the input is invalid, live access is disabled or an
essential dependency prevents any useful evaluation. A timetable outage must
not be blamed on the passenger. The current engine can group failed and unmatched
lookups under `INSUFFICIENT_DATA`. Distinguishing them requires structured
failure causes in the future integration. An exhausted allowance that skipped
no work needs no passenger warning.

### Example validation error (422)

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Check the highlighted journey details.",
    "request_id": "req_invalid",
    "fields": [
      {
        "field": "onward_train",
        "code": "INVALID_TRAIN_NUMBER",
        "message": "Enter one to six digits as text, keeping any leading zeroes."
      }
    ]
  }
}
```

### Example essential failure (503)

```json
{
  "error": {
    "code": "RAILWAY_UNAVAILABLE",
    "message": "We could not retrieve the timetable. Please try again later.",
    "request_id": "req_unavailable"
  }
}
```

## Provider policy and privacy

The [architecture](architecture.md#failure-handling-and-live-access-requirements)
distinguishes existing safeguards from work required before unrestricted live use.

- Limit each live assessment to eight railway network attempts, including failed
  attempts. Keep bounded, expiring caches across warm invocations where safe.
  Cache hits cost no attempts. Start fresh request accounting per invocation.
  Track provider monthly quota and short-term limiting separately. Require a
  shared quota safeguard before unrestricted access.
- Enforce an overall monotonic deadline and bound provider operations by remaining
  time. Distinguish skipped checks from attempted failures. Label partial results
  and avoid automatic refresh loops.
- Use one relevant, fresh bulletin across candidates. An incomplete bulletin
  cannot clear an uncertain service. A newer bulletin omitting a known block
  requires reconciliation and fresh corroboration before lifting it.
- Resolve transfer coordinates internally. Select only an approved aggregate
  for the exact train pair, transfer station, scheduled IST clocks and day
  offset. Verify permission and attribution before redistributing historical
  observations. Missing metadata affects only the relevant advisory.
- Build responses from an allowlist. Keep credentials, private paths, raw
  payloads, exception text, stack traces, provider balances, budgets, coordinates,
  excluded services and per-observation history out of public responses. Keep
  diagnostic detail in controlled tooling. Never log secrets or personal data.

---

## Deferred journey management

The remaining sections preserve the original **0.1.0** design of 2026-01-15.
They describe a separate future workflow. Its resource schemas, synthetic CRS
and train rules, status codes, polling and events do not apply to the assessment
MVP. JSONC fragments below use comments as schema annotations and placeholders.
The original EventBridge payloads are unchanged.

## Deferred conventions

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

## Deferred resources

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

## Deferred endpoints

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

## Deferred EventBridge events (async)

The proposed journey workflow would publish these events to the `fogbridge.observations` bus. Consumers must not assume they arrive in order.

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

## Deferred synthetic timetable conventions

All timetable data shipped in `fixtures/` is fictional. Station CRS codes reuse real three-letter codes for realism but carry no live data. Train UIDs follow the pattern `W[0-9]{5}`. No personal data is stored or transmitted.

---

*Original journey design dated 2026-01-15 · white_walkers*
