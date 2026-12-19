export const scenarios = [
  "comfortable",
  "tight",
  "zero-margin",
  "missed-connection",
  "delayed-onward",
  "severe-fog",
  "cancelled-onward",
  "partial-cancellation",
  "diverted-alternative",
  "weather-unavailable",
  "history-unavailable",
  "stale-live",
  "overnight-recovery",
  "no-alternatives",
  "winter-disruption",
  "cancelled-incoming",
] as const

export type Scenario = (typeof scenarios)[number]

const API_BASE = (
  import.meta.env.VITE_API_BASE_URL ?? "/api"
).replace(/\/+$/, "")

async function request(
  path: string,
  options: RequestInit = {},
): Promise<unknown> {
  const timeout = AbortSignal.timeout(30000)

  const signal = options.signal
    ? AbortSignal.any([options.signal, timeout])
    : timeout

  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    signal,
    cache: "no-store",
  })

  if (!response.ok) {
    throw new Error(
      `Backend request failed (${response.status})`,
    )
  }

  return response.json()
}

export async function checkHealth() {
  const result = await request("/health")

  if (
    typeof result !== "object" ||
    result === null ||
    !("status" in result) ||
    !("service" in result) ||
    !("api_version" in result) ||
    result.status !== "ok" ||
    result.service !== "fogbridge" ||
    result.api_version !== "v1"
  ) {
    throw new Error("Invalid backend health response")
  }

  return result
}

export async function fetchAssessment(
  scenario: Scenario,
  signal?: AbortSignal,
): Promise<unknown> {
  return request("/v1/assessments", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      mode: "simulation",
      scenario,
    }),
    signal,
  })
}