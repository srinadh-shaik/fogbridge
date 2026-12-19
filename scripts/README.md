# scripts/

Historical data preprocessing scripts for FogBridge.

**Owner:** Srinadh

---

## Purpose

This directory contains scripts that transform raw historical railway delay data into the statistics format consumed by `backend/adapters/historical_store.py`. Processed outputs are uploaded to S3; raw inputs are never committed to the repository.

---

## Planned scripts

| Script | Purpose |
|--------|---------|
| `preprocess_delays.py` | Reads raw historical delay data, strips PII, computes per-route delay summaries |
| `upload_to_s3.py` | Uploads processed statistics artifacts to `FOGBRIDGE_HISTORICAL_BUCKET` |
| `validate_statistics.py` | Checks that the output format matches the schema expected by `historical_store.py` |

None of these scripts exist yet. This README documents their intended purpose.

---

## Rules

1. No script may read from or write to the production AWS account without explicit team agreement.
2. No script may commit raw datasets or processed outputs to the repository.
3. All scripts must accept the S3 bucket name via an environment variable or CLI argument — no hardcoded bucket names.
4. Scripts must strip or never read PII from source data before any processing step.
5. Scripts that call AWS must use the same `AWS_REGION` and endpoint configuration as the rest of the project.

---

## Running locally

Scripts in this directory are run manually by Srinadh on a local machine with the raw dataset present. They do not run as part of the CI pipeline or as part of `pytest`.

```bash
# Example (not yet implemented)
python scripts/preprocess_delays.py \
  --input data/raw/hsp_2025_q3.csv \
  --output data/processed/delay_stats_2025_q3.json

python scripts/upload_to_s3.py \
  --source data/processed/delay_stats_2025_q3.json \
  --bucket $FOGBRIDGE_HISTORICAL_BUCKET
```

---

## Output format

The output format consumed by `backend/adapters/historical_store.py` will be defined here once the preprocessing pipeline is designed. See `data/README.md` for the expected content per route segment.
