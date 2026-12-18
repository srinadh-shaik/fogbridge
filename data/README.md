# data/

Historical railway delay statistics for FogBridge.

**Owner:** Srinadh

---

## Purpose

This directory is a placeholder for guidance about historical statistics. Raw datasets and processed outputs are **not committed to this repository**. They are:

- Stored locally by Srinadh during preprocessing.
- Uploaded to the S3 bucket defined in `template.yaml` once processed.

---

## What lives here

Only documentation and schema references. No data files.

---

## What does not live here

| What | Where it goes |
|------|---------------|
| Raw historical datasets | Local machine only — never committed |
| Processed statistics artifacts | S3 bucket (`FOGBRIDGE_HISTORICAL_BUCKET`) |
| Synthetic fixture data | `fixtures/` |

The `.gitignore` excludes `data/raw/`, `data/processed/`, `*.csv`, `*.parquet`, and `*.feather`.

---

## Statistics format (to be defined)

The preprocessing scripts in `scripts/` will produce a statistics format consumed by `backend/adapters/historical_store.py`. The format will be documented here once the preprocessing pipeline is designed.

Expected content per route segment:
- Origin CRS and destination CRS
- Time-of-day bucket (e.g. morning peak, off-peak)
- Day-of-week bucket
- Sample size (number of historical services)
- Delay distribution summary (median, p10, p90 — once validated against real data)

Do not populate these fields with fabricated values. If real data is unavailable, the domain layer operates with `confidence: "low"` and surfaces this in the risk output.

---

## Data sources under consideration

| Source | Licence | Status |
|--------|---------|--------|
| Network Rail open data feeds | Open Government Licence | Under evaluation |
| Historic Service Performance (HSP) | National Rail / ATOC | Under evaluation |

No data has been downloaded or committed. Source decisions require team agreement before any data is ingested.

---

## Privacy

No dataset processed for FogBridge may contain passenger names, ticket references, or any personally identifiable information. If a source dataset contains PII, it must be stripped before any processing step.
