# Onboarding — Frontend developer

**Workstream:** `web/`  
**Stack:** React 18, TypeScript (strict), Vite, Node 22 LTS

---

## What you own

Everything under `web/`. The frontend consumes the HTTP API defined in `docs/api-contract.md`. It does not import or call any Python code directly.

You do **not** own `backend/`, `infra/`, or `fixtures/`. Changes to `docs/api-contract.md` or `docs/architecture.md` require agreement from all three owners.

---

## First-time setup

```bash
# Node 22 LTS — use nvm or install directly
nvm install   # reads .nvmrc (node 22)
nvm use

# Initialise the Vite scaffold (run once)
cd web
npm create vite@latest . -- --template react-ts
npm install
npm run dev   # starts dev server on http://localhost:5173
```

After scaffolding, add these scripts to `web/package.json` so CI can call them:

```json
{
  "scripts": {
    "dev": "vite",
    "build": "tsc && vite build",
    "type-check": "tsc --noEmit",
    "lint": "eslint src --ext ts,tsx --report-unused-disable-directives --max-warnings 0",
    "preview": "vite preview"
  }
}
```

Also add the Node version constraint so CI and teammates know what to use:

```json
{
  "engines": {
    "node": ">=22"
  }
}
```

---

## Directory structure to create

```
web/src/
├── api/
│   ├── client.ts       # base fetch wrapper (sets Content-Type, reads VITE_API_BASE_URL)
│   ├── journeys.ts     # createJourney, getJourney, previewDelay, listAlternatives
│   └── observations.ts # submitObservation
├── types/
│   └── api.ts          # TypeScript interfaces matching docs/api-contract.md shapes
├── components/
├── hooks/
│   ├── useJourney.ts
│   ├── useDelayPreview.ts
│   └── useAlternatives.ts
└── pages/
```

---

## Working without a deployed backend

The backend API is not yet deployed. You have two options for local development:

### Option 1 — Mock service worker (recommended)

Use [msw](https://mswjs.io/) to intercept fetch calls and return fixture-shaped responses. Add it as a dev dependency:

```bash
npm install --save-dev msw
```

Create `web/src/mocks/handlers.ts` with responses that match the shapes in `docs/api-contract.md`. Use the JSON in `fixtures/services.json` and `fixtures/stations.json` as the source of realistic timetable values.

### Option 2 — Point at the sandbox

Once Rudra deploys the sandbox, set `VITE_API_BASE_URL` in your local `.env` file:

```
VITE_API_BASE_URL=https://xxxxxxxxxx.execute-api.eu-west-2.amazonaws.com/v1
```

`.env` is gitignored. Use `.env.example` as the reference for all variable names.

---

## API contract — key points

Read `docs/api-contract.md` before writing any API client code. The most important points:

### Timestamps

Always send timestamps with a UTC offset — never bare local strings or Unix numbers:

```ts
// Correct
"2026-01-15T08:32:00+01:00"
"2026-01-15T08:32:00Z"

// Wrong
"2026-01-15 08:32"       // no offset
1737030720               // Unix timestamp
```

Display times in the user's local timezone (use `Intl.DateTimeFormat` or a library like `date-fns`), but always convert back to an offset string before sending to the API.

### Uncertainty bands

`p10_minutes` and `p90_minutes` are assumed bounds, not statistically calibrated percentiles. UI copy should say "estimated range" or "uncertainty band" — not "10th/90th percentile" or "confidence interval".

### Error shape

All errors follow:

```ts
interface ApiError {
  error: {
    code: string;       // machine-readable, e.g. "JOURNEY_NOT_FOUND"
    message: string;    // human-readable
    request_id: string;
  };
}
```

Check the HTTP status code, then parse the error body for `code` to decide how to display the failure.

---

## TypeScript rules

- `strict: true` in `tsconfig.json` (Vite's react-ts template sets this by default).
- No `any` without a comment explaining why it is unavoidable.
- Derive types from `docs/api-contract.md`. When the contract changes (requires team approval), update `web/src/types/api.ts` to match.

---

## CI checks

The CI workflow (`.github/workflows/ci.yml`) runs `npm run type-check` and `npm run lint` on every PR once `web/package.json` exists. Both must pass before a PR can be merged.

---

## Coordinating with teammates

- **Srinadh (domain)** owns the data shapes you display. If you need a new field on a response, propose it in `docs/api-contract.md` first — that PR needs all three approvals before you code against it.
- **Rudra (infra)** deploys the API you call. After each sandbox deploy, Rudra will share the updated `VITE_API_BASE_URL`. Until then, use msw mocks.
- Use the mock data in `fixtures/` as your canonical source of realistic station names, CRS codes, train UIDs, and timetable times when building UI components.
