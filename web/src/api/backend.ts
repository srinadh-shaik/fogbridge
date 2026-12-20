import { cases, names, type Scenario } from "../fog/model.ts";
import type { BackendAssessment } from "../types/backend";
export type { Scenario };
export const scenarios = names;
const base = (import.meta.env?.VITE_API_BASE_URL || "/api").replace(/\/+$/, "");
type Report = BackendAssessment;
type Option = Report["recovery"]["recommended"][number];
type Run = Pick<
  Option,
  "train" | "origin_date" | "boarding_date" | "observed_at"
>;
const text = (x: unknown): x is string => typeof x === "string" && !!x.trim();
const strings = (x: unknown) => Array.isArray(x) && x.every(text);
const bool = (x: unknown) => typeof x === "boolean";
const count = (x: number) => Number.isSafeInteger(x) && x >= 0;
const nullableText = (x: unknown) => x === null || text(x);
const source = (x: unknown) =>
  text(x) && ["scheduled", "predicted", "confirmed", "simulated"].includes(x);

function day(x: unknown): x is string {
  if (!text(x) || !/^\d{4}-\d{2}-\d{2}$/.test(x) || x.startsWith("0000"))
    return false;
  const ms = Date.parse(x);
  return Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 10) === x;
}
function instant(x: unknown): x is string {
  return (
    text(x) &&
    day(x.slice(0, 10)) &&
    /^.{10}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.test(
      x,
    ) &&
    Number.isFinite(Date.parse(x))
  );
}
const optionalInstant = (x: unknown) => x === null || instant(x);
const station = (x: unknown) => text(x) && /^[A-Z0-9]{1,10}$/.test(x);
function run(x: Run) {
  return (
    text(x?.train) &&
    /^\d{1,6}$/.test(x.train) &&
    day(x.boarding_date) &&
    day(x.origin_date) &&
    x.origin_date <= x.boarding_date &&
    optionalInstant(x.observed_at)
  );
}
// The scheduled boarding day stays fixed even when the estimate crosses midnight.
function boards(x: Run, scheduled: unknown) {
  return (
    instant(scheduled) &&
    new Date(Date.parse(scheduled) + 330 * 60000).toISOString().slice(0, 10) ===
      x.boarding_date
  );
}
function journey(j: Report["journey"], missing: boolean) {
  if (!station(j?.transfer_station) || !station(j.destination_station))
    return false;
  const a = j.incoming,
    b = j.onward;
  if (missing) return a === null && b === null;
  return (
    !!a &&
    !!b &&
    run(a) &&
    run(b) &&
    station(a.boarding_station) &&
    b.boarding_station === j.transfer_station &&
    nullableText(a.issue) &&
    nullableText(b.issue) &&
    instant(a.arrival_scheduled_at) &&
    instant(a.arrival_estimated_at) &&
    source(a.arrival_source) &&
    boards(b, b.departure_scheduled_at) &&
    instant(b.departure_estimated_at) &&
    source(b.departure_source)
  );
}
function decision(c: Report["connection"]) {
  if (
    !count(c?.transfer_minutes) ||
    !strings(c.reasons) ||
    !text(c.explanation) ||
    c.verification_required !== (c.feasibility === "VERIFICATION_REQUIRED")
  )
    return false;
  const minutes = [
    c.scheduled_gap_minutes,
    c.scheduled_margin_minutes,
    c.remaining_margin_minutes,
  ];
  if (c.feasibility === "INSUFFICIENT_DATA")
    return (
      minutes.every((x) => x === null) &&
      c.ready_estimated_at === null &&
      c.timing_outcome === null &&
      c.risk_level === null &&
      c.timing_basis === "unavailable"
    );
  return (
    minutes.every(Number.isFinite) &&
    instant(c.ready_estimated_at) &&
    ["station_events", "mixed", "schedule_only", "simulated"].includes(
      c.timing_basis,
    ) &&
    c.risk_level !== null &&
    ["low", "medium", "high", "critical"].includes(c.risk_level) &&
    c.timing_outcome !== null &&
    [
      "COMFORTABLE",
      "WATCH",
      "TIGHT",
      "ZERO_MARGIN",
      "PROJECTED_INFEASIBLE",
      "OPERATIONALLY_BLOCKED",
    ].includes(c.timing_outcome) &&
    (c.feasibility === "OPERATIONALLY_BLOCKED"
      ? c.risk_level === "critical"
      : c.timing_outcome !== "OPERATIONALLY_BLOCKED" &&
        (c.verification_required || c.feasibility === c.timing_outcome))
  );
}
function option(t: Option, eligible: boolean) {
  return (
    run(t) &&
    boards(t, t.departure_scheduled_at) &&
    instant(t.departure_estimated_at) &&
    instant(t.arrival_scheduled_at) &&
    instant(t.arrival_estimated_at) &&
    Date.parse(t.arrival_scheduled_at) >=
      Date.parse(t.departure_scheduled_at) &&
    Date.parse(t.arrival_estimated_at) >=
      Date.parse(t.departure_estimated_at) &&
    source(t.departure_source) &&
    source(t.arrival_source) &&
    Number.isFinite(t.remaining_margin_minutes) &&
    t.remaining_margin_minutes > 0 &&
    Number.isFinite(t.additional_destination_minutes) &&
    t.additional_destination_minutes >= 0 &&
    text(t.explanation) &&
    t.seat_availability === "UNKNOWN" &&
    strings(t.verification_reasons) &&
    (eligible
      ? t.verification_status === "ELIGIBLE" &&
        t.verification_reasons.length === 0 &&
        !["confirmed", "scheduled"].includes(t.departure_source) &&
        t.arrival_source !== "scheduled"
      : t.verification_status === "VERIFICATION_REQUIRED" &&
        t.verification_reasons.length > 0)
  );
}
function recovery(r: Report["recovery"]) {
  if (!Array.isArray(r?.recommended) || !Array.isArray(r.requires_verification))
    return false;
  const a = r.recommended,
    b = r.requires_verification;
  if (!a.every((t) => option(t, true)) || !b.every((t) => option(t, false)))
    return false;
  const keys = [...a, ...b].map((t) => t.train + "/" + t.origin_date);
  if (new Set(keys).size !== keys.length) return false;
  switch (r.status) {
    case "OPTIONS_FOUND":
      return a.length > 0;
    case "VERIFY_OPTIONS":
      return !a.length && b.length > 0;
    case "PARTIAL_SEARCH":
      return true;
    case "NOT_NEEDED":
    case "NOT_ASSESSED":
    case "REPLAN_FROM_ORIGIN":
    case "NO_ELIGIBLE_ALTERNATIVES":
      return !keys.length;
    default:
      return false;
  }
}
function advisory(x: Report["weather"] | Report["historical"]) {
  return (
    bool(x?.available) &&
    bool(x.simulated) &&
    nullableText(x.source) &&
    text(x.advisory) &&
    nullableText(x.reason) &&
    (!x.available || x.reason === null)
  );
}
function weather(w: Report["weather"]) {
  return (
    advisory(w) &&
    station(w.station) &&
    optionalInstant(w.forecast_estimated_at) &&
    optionalInstant(w.observed_at) &&
    (w.visibility_metres === null ||
      (Number.isFinite(w.visibility_metres) && w.visibility_metres >= 0)) &&
    ["GOOD", "REDUCED", "LOW", "VERY_LOW", "EXTREMELY_LOW", "UNKNOWN"].includes(
      w.visibility_category,
    ) &&
    ["FOG", "DEPOSITING_RIME_FOG", "NOT_INDICATED", "UNKNOWN"].includes(
      w.fog_indication,
    )
  );
}
function history(h: Report["historical"]) {
  if (!advisory(h)) return false;
  const a = h.incoming,
    p = h.paired;
  if (!h.available) return a === null && p === null;
  const coverage = ["UNAVAILABLE", "LIMITED", "MODERATE", "LARGER_SAMPLE"];
  return (
    !!a &&
    !!p &&
    coverage.includes(a.coverage) &&
    coverage.includes(p.coverage) &&
    bool(a.incomplete) &&
    bool(p.incomplete) &&
    bool(p.available) &&
    Number.isFinite(a.median_delay_minutes) &&
    Number.isFinite(a.threshold_minutes) &&
    [
      a.accepted_observations,
      a.exceedances,
      p.matched_observations,
      p.positive_margins,
      p.zero_margins,
      p.negative_margins,
    ].every(count) &&
    a.exceedances <= a.accepted_observations &&
    p.matched_observations ===
      p.positive_margins + p.zero_margins + p.negative_margins
  );
}
function valid(value: unknown, id: Scenario): value is Report {
  const d = value as Report;
  if (
    d?.api_version !== "v1" ||
    d.mode !== "simulation" ||
    d.scenario !== id ||
    !text(d.request_id) ||
    !instant(d.observed_at) ||
    !decision(d.connection)
  )
    return false;
  const q = d.data_quality;
  const missing = d.connection.feasibility === "INSUFFICIENT_DATA";
  return (
    journey(d.journey, missing) &&
    recovery(d.recovery) &&
    (!missing || d.recovery.status === "NOT_ASSESSED") &&
    [d.disruptions?.incoming, d.disruptions?.onward].every(
      (x) =>
        [
          "cancelled",
          "segment_blocked",
          "unknown",
          "verify_segment",
          "refresh_times",
          "outside_segment",
          "no_matching_alert",
        ].includes(x?.action) && strings(x.kinds),
    ) &&
    weather(d.weather) &&
    history(d.historical) &&
    q?.timetable_resolved === !missing &&
    optionalInstant(q.bulletin_observed_at) &&
    [
      q.incoming_fresh,
      q.onward_fresh,
      q.bulletin_fresh,
      q.bulletin_complete,
    ].every((x) => x === null || bool(x)) &&
    strings(q.limitations) &&
    strings(d.warnings)
  );
}
export class SessionExpiredError extends Error {
  constructor() {
    super("Your session has expired. Please sign in again.");
  }
}

async function request(
  path: string,
  init: RequestInit = {},
  signal?: AbortSignal,
) {
  const timeout = AbortSignal.timeout(30000);
  try {
    // CloudFront origin access control needs a payload hash for Lambda URL POSTs.
    if (import.meta.env?.VITE_DEMO_OAC === "true" && typeof init.body === "string") {
      const digest = await crypto.subtle.digest(
        "SHA-256",
        new TextEncoder().encode(init.body),
      );
      const hash = Array.from(new Uint8Array(digest), (b) =>
        b.toString(16).padStart(2, "0"),
      ).join("");
      init = { ...init, headers: { ...init.headers, "x-amz-content-sha256": hash } };
    }
    const res = await fetch(base + path, {
      ...init,
      cache: "no-store",
      signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    });
    if (res.status === 401) throw new SessionExpiredError();
    const body = await res.json().catch((e) => {
      if (timeout.aborted || signal?.aborted) throw e;
      return null;
    });
    if (!res.ok) {
      const error = body?.error;
      const ref =
        typeof error?.request_id === "string"
          ? " Reference " + error.request_id
          : "";
      const fields = Array.isArray(error?.fields)
        ? error.fields
            .map((f: { message?: string }) => f?.message)
            .filter((v: unknown) => typeof v === "string")
            .join(" ")
        : "";
      const wait = res.headers.get("Retry-After");
      const message =
        res.status === 403
          ? "Access denied. Check your sign-in and permissions."
          : res.status === 429
            ? "Too many requests. " +
              (wait && /^\d+$/.test(wait)
                ? "Try again in " + wait + " seconds."
                : "Please wait and retry.")
            : typeof error?.message === "string"
              ? error.message + " " + fields
              : "Assessment service returned " + res.status + ". Please retry.";
      throw new Error(message.trim() + ref);
    }
    return body as unknown;
  } catch (e) {
    if (signal?.aborted) throw e;
    if (timeout.aborted || (e instanceof Error && e.name === "TimeoutError"))
      throw new Error("The assessment timed out. Please retry.", { cause: e });
    if (e instanceof TypeError)
      throw new Error(
        "Cannot reach the assessment service. Check your connection and retry.",
        { cause: e },
      );
    throw e;
  }
}
export async function checkHealth() {
  const d = (await request("/health")) as Record<string, unknown>;
  if (d?.status !== "ok" || d.service !== "fogbridge" || d.api_version !== "v1")
    throw Error("Invalid backend health response");
  return d;
}
export async function fetchAssessment(
  scenario: Scenario,
  signal?: AbortSignal,
): Promise<BackendAssessment> {
  if (!Object.hasOwn(cases, scenario))
    throw Error("Choose a supported scenario.");
  const d = await request(
    "/v1/assessments",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "simulation", scenario }),
    },
    signal,
  );
  if (!valid(d, scenario))
    throw Error("Incomplete or mismatched assessment. Please retry.");
  return d;
}
