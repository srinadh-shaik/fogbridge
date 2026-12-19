# Offline railway delay prediction

The model estimates the arrival delay at a later stop on the same train. It does not determine whether a passenger should change trains. Shadow results must stay separate from live timing, connection decisions and recovery ranking.

## Reproduce a run

Use Python 3.12 from the repository root. The reported benchmark used DuckDB 2.0.1. Keep the 67 original raw Parquet files under the configured raw/data directory. A different snapshot may produce different counts.

```powershell
$env:FOGBRIDGE_DATA_DIR = 'D:/fogbridge-data'
$env:FOGBRIDGE_TRAINING_CUTOFF = '2026-12-01T00:00:00+05:30'
python scripts/preprocess.py
python scripts/station_pairs.py
python scripts/network_backtest.py
python scripts/export_artifacts.py
python scripts/verify_artifacts.py
python -m pytest tests/ -q
```

If the raw files are traceable to one verified dataset commit, set FOGBRIDGE_DATASET_REVISION to that exact 40-character lowercase SHA before exporting. Otherwise leave it unset. Do not substitute the current dataset head. The existing run has no verified revision. Rebuild training files when changing the cutoff or snapshot.

## Model

Keep train numbers as strings. Match a departure and a later arrival on the same run using the requested stations in travel order. Both observed events must precede the exclusive cutoff. An actual timestamp is a proxy for when data became available. The archive does not establish publication time.

For current delay d, select observations with absolute departure delay difference at most 5, 10, 20 or 30 minutes. Use the first window with at least 10 observations. Add the median historical change (arrival minus departure delay) to d. Add the inclusive 10th and 90th percentiles of those changes to d for the estimated range. Otherwise return d unchanged with no interval. Negative values mean early arrival.

## Reported holdout results

Training observations ended before December 1, 2026 IST. The test window covered December 8 through 17 IST. The baseline carries the current delay forward. All errors are in minutes.

| Sample | Count | Baseline MAE | Model MAE | Baseline RMSE | Model RMSE |
|---|---:|---:|---:|---:|---:|
| All observations including fallback | 1,971 | 15.240 | 10.368 | 32.051 | 26.111 |
| Conditional predictions | 1,803 | 13.653 | 8.327 | 26.521 | 18.047 |

The reported overall MAE reduction was 31.97%. Of 300 sampled routes, 173 improved, 50 worsened and 77 were unchanged. There were 168 fallbacks. Only 74.49% of the 1,803 intervals contained the outcome, below nominal 80% coverage. These results describe this sample and time period. The five example exports matched the offline predictor in 85 comparisons. Agreement measures reproducibility, not future accuracy.

## Integration review

Agree on route identity, dataset pinning and fallback semantics with the backend owner. Compare predictions against persistence offline and then in shadow mode. Track errors by route, sample count, tolerance and delay range. Keep raw files and generated outputs outside version control.
