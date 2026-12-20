import { cases, names, type Scenario } from "../fog/model.ts";
import type { BackendAssessment } from "../types/backend";
export type { Scenario };
export const scenarios = names;
const base = (import.meta.env?.VITE_API_BASE_URL || "/api").replace(/\/+$/, "");
const strings = (value: unknown) =>
  Array.isArray(value) && value.every((v) => typeof v === "string");
function valid(value: unknown, id: Scenario): value is BackendAssessment {
  const d = value as BackendAssessment;
  const c = d?.connection;
  const h = d?.historical;
  const r = d?.recovery;
  return (
    d?.api_version === "v1" &&
    d.mode === "simulation" &&
    d.scenario === id &&
    typeof d.request_id === "string" &&
    Number.isFinite(Date.parse(d.observed_at)) &&
    typeof d.journey?.transfer_station === "string" &&
    typeof d.journey.destination_station === "string" &&
    [d.journey.incoming, d.journey.onward].every(
      (l) => l === null || typeof l?.train === "string",
    ) &&
    [
      "INSUFFICIENT_DATA",
      "VERIFICATION_REQUIRED",
      "OPERATIONALLY_BLOCKED",
      "COMFORTABLE",
      "TIGHT",
      "WATCH",
      "ZERO_MARGIN",
      "PROJECTED_INFEASIBLE",
    ].includes(c?.feasibility) &&
    [null, "high", "medium", "low", "critical"].includes(c.risk_level) &&
    typeof c.explanation === "string" &&
    typeof c.timing_basis === "string" &&
    Number.isFinite(c.transfer_minutes) &&
    [c.remaining_margin_minutes, c.scheduled_margin_minutes].every(
      (v) => v === null || Number.isFinite(v),
    ) &&
    strings(c.reasons) &&
    typeof d.weather?.advisory === "string" &&
    typeof h?.advisory === "string" &&
    (h.incoming === null || typeof h.incoming?.coverage === "string") &&
    [d.disruptions?.incoming, d.disruptions?.onward].every(
      (x) => typeof x?.action === "string" && strings(x.kinds),
    ) &&
    strings(d.data_quality?.limitations) &&
    strings(d.warnings) &&
    typeof r?.status === "string" &&
    [r.recommended, r.requires_verification].every(
      (group) =>
        Array.isArray(group) &&
        group.every(
          (t) =>
            typeof t?.train === "string" &&
            typeof t.explanation === "string" &&
            typeof t.seat_availability === "string" &&
            strings(t.verification_reasons),
        ),
    )
  );
}
async function request(
  path: string,
  init: RequestInit = {},
  signal?: AbortSignal,
) {
  const timeout = AbortSignal.timeout(30000);
  try {
    const res = await fetch(base + path, {
      ...init,
      cache: "no-store",
      signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    });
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
