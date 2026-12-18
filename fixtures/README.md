# Fixtures

This directory contains synthetic railway timetable data used during development and testing.

## Files

| File | Contents |
|------|----------|
| `stations.json` | Ten synthetic stations with CRS codes and timezones |
| `services.json` | Six synthetic train services with calling points and scheduled times |

## Important notes

- All data is **entirely fictional**. CRS codes reuse familiar three-letter codes for realism but are not connected to any live rail network or operator.
- Train UIDs follow the pattern `W[0-9]{5}`.
- **No personal data** is present in any fixture file.
- Times in fixture files are local clock times (`HH:MM`). The backend resolves these to timezone-aware datetimes using the station's `timezone` field and the service's `operating_day`.

## Adding services

Add entries to `services.json` following the existing schema. Keep all times consistent within a service (arrival before departure at every intermediate stop). Do not add real passenger data or operational credentials.
