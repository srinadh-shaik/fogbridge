# FogBridge passenger planner

Use Node 22.18 or newer in the Node 22 line. From web run npm ci, npm run type-check, npm run lint, npm test and npm run build. Stop Vite before npm ci on Windows. Start the site with npm run dev on port 5173.

## Passenger mode

The default screen offers 16 fictional backend simulations. No local history service, Parquet data or weather key is needed. Vite forwards /api to the local assessment service on port 3100. Set VITE_API_BASE_URL to an approved assessment API base for other environments. The client appends /v1/assessments. A reachable authorized service is necessary for results. Keep IAM enabled. Authentication and request signing belong to the infrastructure integration. Never put credentials in Vite variables.

Operational feasibility, risk, disruption actions and both groups of alternatives come directly from the backend. Failed requests show a retry action. A failed service call never substitutes local estimates. The browser cancels superseded requests. The simulation examples in tests are offline test inputs only.

## Research mode

Development enables the separate Research menu by default. Set VITE_RESEARCH_MODE=false to hide it. Production hides it by default. For an intentional research build set VITE_RESEARCH_MODE=true and VITE_HISTORY_URL to the full approved history endpoint. A UI flag is not an authentication boundary. Keep the single-user history service local. Development uses /research/history through the local Vite proxy. Set FOGBRIDGE_HISTORY_PROXY in the terminal before starting Vite to override the default http://127.0.0.1:8765 target. Restart Vite after changes. Run python scripts/history_server.py from the project root using the project virtual environment. The station index, discovery, weather, delay experiments, local sliders and rankings remain here.

For selected journeys, estimates require a run origin and use observations before midnight IST on the boarding date, capped at the training cutoff. Only earlier run dates are included. Standalone train exploration summarizes the training period. Historical timetables, archived forecasts and retrospective route selection are research evidence. They do not constitute a leakage-free network backtest. Weather requests may share station coordinates and dates with Open-Meteo.

## Regression checks

npm test covers the 16 scenarios, errors, malformed replies and cancellation. From the root run python scripts/check_research_window.py and the existing ranking, weather and connection evidence checks. With history stopped, exercise the passenger menu at 320px and desktop widths. Verify that a cancellation blocks a connection even with a positive margin, and that no history request is made. For research, restart the updated history server and check an overnight train. Validate deployment auth separately with the infrastructure owner.
