## What this PR does

<!-- One paragraph. What changed and why. Link to any related issue or discussion. -->

## Workstream(s) affected

- [ ] `backend/domain/` — Srinadh
- [ ] `backend/adapters/` — Rudra
- [ ] `infra/` — Rudra
- [ ] `web/` — Frontend teammate
- [ ] `docs/` — shared (requires all three approvals)
- [ ] Tooling / config only

## Changes to shared contracts

Does this PR modify `docs/api-contract.md`, `docs/architecture.md`, or any EventBridge event schema?

- [ ] No
- [ ] Yes — I have opened a separate contract-change PR and it was merged first

<!-- If yes, describe what changed and confirm all three owners approved the contract PR. -->

## Tests

- [ ] Existing unit tests pass locally (`pytest tests/unit/ -v`)
- [ ] New tests added or updated to cover this change
- [ ] No tests needed — explain why:

<!-- If this touches backend/domain/, there must be a matching test change. -->

## Timestamp discipline

For any code that creates or passes `datetime` values:

- [ ] All datetimes are timezone-aware (not applicable)
- [ ] All datetimes are timezone-aware ✓

## Security and privacy

- [ ] No credentials, account IDs, ARNs, or secrets in this diff
- [ ] No personal data in fixtures, logs, or test data
- [ ] No AWS SDK calls added to `backend/domain/`

## Uncertainty model

If this PR touches `p10_minutes`, `p90_minutes`, or `confidence`:

- [ ] Not applicable
- [ ] Values are described as assumed bounds, not statistically calibrated percentiles ✓

## Reviewer notes

<!-- Anything the reviewer should pay particular attention to, or any known limitations. -->
