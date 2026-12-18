# Frontend (React + TypeScript)

React + TypeScript frontend — not yet initialised.

## Planned scaffold

```bash
cd web
npm create vite@latest . -- --template react-ts
npm install
npm run dev
```

## Key directories (to be created)

```
web/src/
├── api/        # typed API client matching docs/api-contract.md
├── components/ # reusable UI components
├── hooks/      # custom React hooks (useJourney, useDelayPreview, …)
├── pages/      # route-level components
└── types/      # TypeScript types mirroring the API contract shapes
```

## Timestamp discipline

The frontend always displays times in the user's local timezone but sends
UTC-offset strings (`2026-01-15T08:32:00+01:00`) to the API — never bare
local strings or Unix timestamps.
