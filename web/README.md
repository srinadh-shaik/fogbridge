# FogBridge Frontend

React and TypeScript passenger dashboard for intelligent
railway connection assessment and recovery.

## Technology stack

- React
- TypeScript
- Vite
- Tailwind CSS
- Lucide React
- Recharts
- React Router
- ESLint

## Current functionality

- Journey selection using synthetic railway data.
- Interactive incoming and onward delay simulation.
- Configurable transfer walking duration.
- Connection risk classification.
- Transfer margin calculation.
- Journey timeline visualization.
- Alternative train recommendations.
- Simulated weather advisory.
- Evidence and assessment explanations.
- Responsive dashboard layout.

## Development setup

Install Node.js compatible with the project dependencies.

From the repository root:

```bash
cd web
npm ci
npm run dev
```

## Validation

```bash
npm run lint
npm run build
```

## Project structure

| Directory      | Responsibility                                 |
| -------------- | ---------------------------------------------- |
| src/api        | Assessment calculations and future API clients |
| src/components | Reusable dashboard components                  |
| src/pages      | Application pages                              |
| src/types      | TypeScript interfaces                          |
| src/data       | Synthetic demonstration data                   |
| src/hooks      | Future reusable React hooks                    |

## Backend integration

The frontend will integrate with the FogBridge assessment API.

| Method | Endpoint        | Purpose                       |
| ------ | --------------- | ----------------------------- |
| GET    | /health         | Service availability          |
| POST   | /v1/assessments | Railway connection assessment |

See [API contract](../docs/api-contract.md).

## Planned integration

- All 16 deterministic backend simulation scenarios.
- Operational feasibility and passenger decisions.
- Railway timing provenance.
- Disruption intelligence.
- Weather advisories.
- Historical evidence visualization.
- Recovery recommendations and verification states.
- Data freshness and evidence limitations.

## Time and identity handling

- Display railway timings in India Standard Time (IST).
- Preserve train numbers as strings, including leading zeros.
- Preserve boarding dates as YYYY-MM-DD calendar dates.
- Handle API timestamps with explicit UTC offsets.
- Preserve zero values and distinguish unavailable evidence.

## Development boundaries

- Current dashboard uses synthetic demonstration data.
- Backend API integration remains pending.
- Live railway execution remains disabled by default.
- Historical conditional predictions remain shadow-only.
- Provider credentials must never be embedded in frontend code.
- The application does not guarantee connections,
  confirm seat availability or provide ticket booking.
