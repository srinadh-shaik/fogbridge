# Conditional prediction artifact v1

Proposed exchange format for offline evaluation and shadow inference. The exporter writes one UTF-8 JSON object per route under processed/artifacts/v1. Example path for train 01904 is `v1/01904/JAT_PTKC_departure_arrival.json`.

| Field | Meaning and constraints |
|---|---|
| schema_version, model_version | Integer 1 and conditional-median-v1 |
| artifact_type, deployment_mode | conditional_delay_prediction and shadow_only |
| training_cutoff, generated_at | ISO 8601 timestamps with offsets. Generation must be at or after the configured cutoff. |
| cutoff_policy, timezone | exclusive and Asia/Kolkata |
| source | dataset pjay-in/indian-railways-delays, config 2026-10-10_, split train, attribution URL and optional revision |
| route | train_number as an ASCII digit string, distinct uppercase alphanumeric source_station and target_station, source_event departure and target_event arrival |
| model_parameters | minimum_samples 10, delay_tolerances_min [5,10,20,30], aggregation median, fallback persistence_baseline |
| columns | Ordered start_date, source_delay_min, target_delay_min |
| observations | Array of rows such as ["2026-11-02",23,46]. One canonical ISO date per run, followed by two signed integer delays in minutes. |
| sample_count | Integer equal to the number of rows before conditional filtering |
| uncertainty_scope | unconditional_route_delay_change |
| uncertainty | p10_change_min, median_change_min and p90_change_min across the entire route, rounded to two decimals. All three are null below the minimum. |
| sha256 | Lowercase hex digest of the object excluding sha256, serialized using canonical_json in the exporter |

## Reader responsibilities

The offline read_artifact helper rejects duplicate JSON keys, files over 1 MiB, malformed content, incompatible policies, inconsistent route statistics and checksum failures. Missing or null source.revision means unknown. A configured revision must match. The revision is supplied by the operator and the exporter cannot verify that it describes the raw files. The checksum detects inconsistent content but does not authenticate the publisher.

The date check rules out journeys starting at or after the cutoff. Independent verification of both event timestamps requires the original rows because v1 omits event times. Check those times during export.

A future runtime adapter must match the complete requested route and event roles against the artifact, enforce its approved snapshot and evaluation cutoff, and reject untrusted files before calling predict_from_artifact. Keep offline scripts outside the Lambda import path. Treat a rejected or missing artifact as unavailable. With a valid artifact and too few matched observations, the predictor returns persistence_baseline with null interval bounds. Always use the predictor's conditional interval for shadow comparisons. Never replace passenger-facing outputs with these estimates.
