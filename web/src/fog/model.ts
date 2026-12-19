export const cases = {
  "winter-disruption": "Winter disruption",
  tight: "Tight transfer",
  "cancelled-onward": "Train cancelled",
  "overnight-recovery": "Overnight delay",
  comfortable: "Easy connection",
  "severe-fog": "Severe fog",
  "zero-margin": "No spare time",
  "missed-connection": "Missed connection",
  "delayed-onward": "Late onward train",
  "partial-cancellation": "Partial cancellation",
  "diverted-alternative": "Diverted alternative",
  "weather-unavailable": "Missing forecast",
  "history-unavailable": "Missing history",
  "stale-live": "Outdated timings",
  "no-alternatives": "No alternatives",
  "cancelled-incoming": "Incoming cancellation",
};
export type Scenario = keyof typeof cases;
export const names = Object.keys(cases) as Scenario[];
export const routes = [
  ["Ashapur", "Birpur Jn", "Chandipur"],
  ["Agra Cantt", "New Delhi", "Chandigarh"],
  ["Vijayawada", "Ongole", "Chennai Central"],
];
export const clean = (s?: string | null) =>
  s
    ? s
        .replaceAll("_", " ")
        .toLowerCase()
        .replace(/^./, (v) => v.toUpperCase())
    : "Unknown";
export const mins = (n: number | null) => (n == null ? "Unknown" : n + " min");
export function time(s?: string | null) {
  return s
    ? new Date(s).toLocaleString("en-GB", {
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
        timeZone: "Asia/Kolkata",
      })
    : "Unavailable";
}
interface Leg {
  train: string;
  arrival_estimated_at?: string;
  departure_estimated_at?: string;
  arrival_scheduled_at?: string;
  departure_scheduled_at?: string;
  issue?: string | null;
}
interface Option extends Leg {
  origin_date: string;
  remaining_margin_minutes: number | null;
  additional_destination_minutes: number | null;
  explanation: string;
  verification_reasons: string[];
  seat_availability: string;
}
export interface Report {
  scenario: Scenario;
  request_id: string;
  observed_at: string;
  journey: {
    incoming: Leg | null;
    onward: Leg | null;
    transfer_station: string;
    destination_station: string;
  };
  connection: {
    feasibility: string;
    risk_level: string | null;
    remaining_margin_minutes: number | null;
    scheduled_margin_minutes: number | null;
    transfer_minutes: number;
    ready_estimated_at: string | null;
    explanation: string;
    reasons: string[];
    timing_basis: string;
  };
  disruptions: Record<string, { action: string; kinds: string[] }>;
  historical: {
    advisory: string;
    incoming: null | {
      accepted_observations: number;
      median_delay_minutes: number | null;
      coverage: string;
    };
    paired: null | {
      available: boolean;
      positive_margins: number;
      negative_margins: number;
      zero_margins: number;
    };
  };
  weather: {
    available: boolean;
    visibility_metres: number | null;
    fog_indication: string;
    advisory: string;
  };
  data_quality: {
    limitations: string[];
    incoming_fresh: boolean | null;
    onward_fresh: boolean | null;
    bulletin_complete: boolean | null;
    bulletin_fresh: boolean | null;
    timetable_resolved: boolean;
  };
  warnings: string[];
  recovery: {
    status: string;
    recommended: Option[];
    requires_verification: Option[];
  };
}
// Only the standalone preview embeds recorded responses.
export const preview = (
  window as Window & { fogExamples?: Record<Scenario, Report> }
).fogExamples;
export async function assess(
  id: Scenario,
  signal: AbortSignal,
): Promise<Report> {
  if (preview) return preview[id];
  const base = (import.meta.env.VITE_API_BASE_URL || "/api").replace(
    /\/+$/,
    "",
  );
  const res = await fetch(base + "/v1/assessments", {
    method: "POST",
    signal: AbortSignal.any([signal, AbortSignal.timeout(30000)]),
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode: "simulation", scenario: id }),
  });
  if (!res.ok) throw Error("Assessment service returned " + res.status);
  const d = await res.json();
  if (
    d?.scenario !== id ||
    d.mode !== "simulation" ||
    d.api_version !== "v1" ||
    !d.connection?.feasibility ||
    !d.journey ||
    !d.weather ||
    !d.historical ||
    !d.disruptions ||
    !Array.isArray(d.data_quality?.limitations) ||
    ![
      d.warnings,
      d.recovery?.recommended,
      d.recovery?.requires_verification,
    ].every(Array.isArray)
  )
    throw Error("Unexpected assessment response");
  return d;
}
