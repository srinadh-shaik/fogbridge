import { useEffect, useState } from "react"

import {
  AlertTriangle,
  CloudFog,
  Database,
  RefreshCw,
  ShieldCheck,
  TrainFront,
  Clock3,
  WifiOff,
} from "lucide-react"

import {
  fetchAssessment,
  scenarios,
} from "../api/backend"

import type { Scenario } from "../api/backend"

import type {
  BackendAssessment,
  RecoveryTrain,
} from "../types/backend"

function label(value: string | null | undefined) {
  if (!value) return "Unavailable"

  return value
    .replaceAll("_", " ")
    .replaceAll("-", " ")
    .toLowerCase()
    .replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function time(value: string | null | undefined) {
  if (!value) return "Unavailable"

  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return "Unavailable"
  }

  return new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata",
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(date)
}

function minutes(value: number | null) {
  return value === null ? "Unavailable" : `${value} min`
}

function freshness(value: boolean | null) {
  if (value === null) return "Unavailable"

  return value ? "Current" : "Not current"
}

function RecoveryList({
  trains,
  verification,
}: {
  trains: RecoveryTrain[]
  verification: boolean
}) {
  if (!trains.length) return null

  return (
    <div className="mt-5 space-y-4">
      <h3 className="font-semibold">
        {verification
          ? "Requires verification"
          : "Recommended trains"}
      </h3>

      {trains.map((train) => (
        <div
          key={`${train.train}-${train.origin_date}`}
          className={`rounded-xl border p-4 ${
            verification
              ? "border-amber-200 bg-amber-50"
              : "border-teal-200 bg-teal-50"
          }`}
        >
          <div className="flex flex-wrap justify-between gap-2">
            <strong>Train {train.train}</strong>

            <span className="text-sm font-medium">
              {minutes(train.remaining_margin_minutes)} margin
            </span>
          </div>

          <p className="mt-3 text-sm">
            {time(train.departure_estimated_at)}
            {" → "}
            {time(train.arrival_estimated_at)}
          </p>

          <p className="mt-2 text-sm">
            Additional journey time:{" "}
            {minutes(train.additional_destination_minutes)}
          </p>

          <p className="mt-2 text-sm">
            Seats: {label(train.seat_availability)}
          </p>

          <p className="mt-3 text-xs leading-5 text-slate-600">
            {train.explanation}
          </p>

          {train.verification_reasons.length > 0 && (
            <p className="mt-2 text-xs font-medium text-amber-800">
              {train.verification_reasons.map(label).join(" · ")}
            </p>
          )}
        </div>
      ))}
    </div>
  )
}

export default function BackendDashboard() {
  const [scenario, setScenario] =
    useState<Scenario>("winter-disruption")

  const [data, setData] =
    useState<BackendAssessment | null>(null)

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function load() {
      try {
        const result = await fetchAssessment(
          scenario,
          controller.signal,
        )

        if (
          !result ||
          typeof result !== "object" ||
          !("api_version" in result) ||
          result.api_version !== "v1" ||
          !("mode" in result) ||
          result.mode !== "simulation" ||
          !("scenario" in result) ||
          result.scenario !== scenario ||
          !("connection" in result) ||
          !("journey" in result) ||
          !("recovery" in result) ||
          !("weather" in result) ||
          !("historical" in result) ||
          !("disruptions" in result) ||
          !("data_quality" in result) ||
          !("warnings" in result)
        ) {
          throw new Error("Invalid assessment response")
        }

        if (!controller.signal.aborted) {
          setData(result as BackendAssessment)
        }
      } catch (cause) {
        if (!controller.signal.aborted) {
          setError(
            cause instanceof Error
              ? cause.message
              : "Unable to load assessment",
          )
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      }
    }

    void load()

    return () => controller.abort()
  }, [scenario, refreshKey])

  function reload() {
    setLoading(true)
    setError("")
    setData(null)
    setRefreshKey((value) => value + 1)
  }

  function changeScenario(value: Scenario) {
    setLoading(true)
    setError("")
    setData(null)
    setScenario(value)
  }

  const connection = data?.connection

  const margin =
    connection?.remaining_margin_minutes ?? null

  const risk = connection?.risk_level?.toLowerCase()

  const blocked =
    connection?.feasibility === "OPERATIONALLY_BLOCKED"

  const riskStyle =
    blocked || risk === "critical"
      ? "bg-red-50 border-red-200 text-red-900"
      : connection?.verification_required || risk === "high"
        ? "bg-orange-50 border-orange-200 text-orange-900"
        : risk === "medium"
          ? "bg-yellow-50 border-yellow-200 text-yellow-900"
          : risk === "low"
            ? "bg-emerald-50 border-emerald-200 text-emerald-900"
            : "bg-slate-50 border-slate-200 text-slate-900"

  return (
    <main className="mx-auto max-w-7xl px-5 py-8">
      <div className="mb-7 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">
            Connection intelligence
          </h1>

          <p className="mt-2 text-sm text-slate-500">
            Explore 16 fictional railway scenarios using the
            assessment API.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <select
            aria-label="Simulation scenario"
            value={scenario}
            onChange={(event) =>
              changeScenario(event.target.value as Scenario)
            }
            className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm"
          >
            {scenarios.map((item) => (
              <option key={item} value={item}>
                {label(item)}
              </option>
            ))}
          </select>

          <button
            onClick={reload}
            disabled={loading}
            aria-label="Refresh assessment"
            className="rounded-xl bg-teal-700 p-3 text-white hover:bg-teal-800"
          >
            <RefreshCw
              size={20}
              className={loading ? "animate-spin" : ""}
            />
          </button>
        </div>
      </div>

      {loading && (
        <section
          role="status"
          className="card py-16 text-center"
        >
          <RefreshCw
            className="mx-auto animate-spin text-teal-700"
            size={32}
          />

          <p className="mt-4">
            Assessing railway connection…
          </p>
        </section>
      )}

      {error && (
        <section
          role="alert"
          className="card text-center"
        >
          <WifiOff
            className="mx-auto text-red-600"
            size={36}
          />

          <h2 className="mt-4 text-xl font-semibold">
            Assessment unavailable
          </h2>

          <p className="mt-2 text-sm text-slate-600">
            {error}
          </p>

          <p className="mt-2 text-sm text-slate-500">
            Check the backend server and try again.
          </p>

          <button
            onClick={reload}
            className="mt-5 rounded-xl bg-teal-700 px-6 py-3 text-white"
          >
            Try again
          </button>
        </section>
      )}

      {data && connection && (
        <>
          <div className="mb-5 flex flex-wrap items-center justify-between gap-2 text-sm">
            <span className="font-medium text-teal-700">
              Assessment API connected
            </span>

            <span className="text-slate-500">
              Simulation time: {time(data.observed_at)} IST
            </span>
          </div>

          <div className="grid gap-6 lg:grid-cols-5">
            <div className="space-y-6 lg:col-span-3">
              <section
                aria-live="polite"
                className={`rounded-2xl border p-7 ${riskStyle}`}
              >
                <div className="flex items-center gap-2 font-semibold">
                  <AlertTriangle size={20} />
                  {label(connection.feasibility)}
                </div>

                <h2 className="mt-5 text-4xl font-bold">
                  {blocked
                    ? "Connection blocked"
                    : margin === null
                      ? "Timing unavailable"
                      : margin > 0
                        ? `${margin} min to spare`
                        : margin === 0
                          ? "No time to spare"
                          : `${Math.abs(margin)} min short`}
                </h2>

                <p className="mt-3 text-sm">
                  Transfer at {data.journey.transfer_station}
                  {" · "}
                  {connection.transfer_minutes} minutes required
                </p>

                <p className="mt-5 leading-7">
                  {connection.explanation}
                </p>

                <div className="mt-5 flex flex-wrap gap-3">
                  <span className="rounded-full bg-white/80 px-4 py-2 text-xs font-bold">
                    {connection.risk_level
                      ? `${connection.risk_level.toUpperCase()} RISK`
                      : "RISK UNAVAILABLE"}
                  </span>

                  <span className="rounded-full bg-white/80 px-4 py-2 text-xs font-semibold">
                    {label(connection.timing_outcome)}
                  </span>
                </div>

                {connection.verification_required && (
                  <p className="mt-4 font-semibold">
                    Verify railway timings and stops before travel.
                  </p>
                )}
              </section>

              <section className="card">
                <h2 className="section-title flex items-center gap-2">
                  <TrainFront
                    size={21}
                    className="text-teal-700"
                  />
                  Journey timeline
                </h2>

                <div className="mt-6 space-y-5">
                  <div className="border-l-2 border-teal-500 pl-5">
                    <p className="font-semibold">
                      Incoming train{" "}
                      {data.journey.incoming?.train ?? "Unavailable"}
                    </p>

                    <p className="mt-2 text-sm text-slate-500">
                      {data.journey.incoming?.boarding_station}
                      {" → "}
                      {data.journey.transfer_station}
                    </p>

                    <p className="mt-2 text-sm">
                      Scheduled arrival:{" "}
                      {time(
                        data.journey.incoming?.arrival_scheduled_at,
                      )}
                    </p>

                    <p className="mt-1 font-medium">
                      Estimated arrival:{" "}
                      {time(
                        data.journey.incoming?.arrival_estimated_at,
                      )}
                    </p>
                  </div>

                  <div className="rounded-xl bg-teal-50 p-4 text-teal-900">
                    Ready to transfer at{" "}
                    {time(connection.ready_estimated_at)}
                  </div>

                  <div className="border-l-2 border-teal-500 pl-5">
                    <p className="font-semibold">
                      Connecting train{" "}
                      {data.journey.onward?.train ?? "Unavailable"}
                    </p>

                    <p className="mt-2 text-sm text-slate-500">
                      {data.journey.transfer_station}
                      {" → "}
                      {data.journey.destination_station}
                    </p>

                    <p className="mt-2 text-sm">
                      Scheduled departure:{" "}
                      {time(
                        data.journey.onward?.departure_scheduled_at,
                      )}
                    </p>

                    <p className="mt-1 font-medium">
                      Estimated departure:{" "}
                      {time(
                        data.journey.onward?.departure_estimated_at,
                      )}
                    </p>
                  </div>
                </div>

                <div className="mt-6 grid grid-cols-2 gap-4">
                  <div className="rounded-xl bg-slate-50 p-4">
                    <p className="text-xs text-slate-500">
                      Scheduled margin
                    </p>

                    <strong className="mt-1 block text-xl">
                      {minutes(
                        connection.scheduled_margin_minutes,
                      )}
                    </strong>
                  </div>

                  <div className="rounded-xl bg-slate-50 p-4">
                    <p className="text-xs text-slate-500">
                      Remaining margin
                    </p>

                    <strong className="mt-1 block text-xl">
                      {minutes(margin)}
                    </strong>
                  </div>
                </div>

                <p className="mt-4 text-xs text-slate-500">
                  All displayed times are in IST.
                </p>
              </section>

              <section className="card">
                <h2 className="section-title flex items-center gap-2">
                  <Database
                    size={20}
                    className="text-teal-700"
                  />
                  Historical evidence
                </h2>

                {data.historical.available &&
                  data.historical.incoming && (
                    <div className="mt-5 grid grid-cols-2 gap-4">
                      <div>
                        <p className="text-sm text-slate-500">
                          Observations
                        </p>

                        <strong className="text-2xl">
                          {
                            data.historical.incoming
                              .accepted_observations
                          }
                        </strong>
                      </div>

                      <div>
                        <p className="text-sm text-slate-500">
                          Median delay
                        </p>

                        <strong className="text-2xl">
                          {minutes(
                            data.historical.incoming
                              .median_delay_minutes,
                          )}
                        </strong>
                      </div>

                      <div>
                        <p className="text-sm text-slate-500">
                          Sample coverage
                        </p>

                        <strong>
                          {label(
                            data.historical.incoming.coverage,
                          )}
                        </strong>
                      </div>

                      <div>
                        <p className="text-sm text-slate-500">
                          Matched journeys
                        </p>

                        <strong>
                          {data.historical.paired
                            ?.matched_observations ??
                            "Unavailable"}
                        </strong>
                      </div>
                    </div>
                  )}

                {data.historical.paired?.available && (
                  <div className="mt-5 grid grid-cols-3 gap-2 text-center text-sm">
                    <div className="rounded-xl bg-green-50 p-3">
                      <strong className="block text-lg text-green-800">
                        {data.historical.paired.positive_margins}
                      </strong>
                      Positive
                    </div>

                    <div className="rounded-xl bg-amber-50 p-3">
                      <strong className="block text-lg text-amber-800">
                        {data.historical.paired.zero_margins}
                      </strong>
                      Zero
                    </div>

                    <div className="rounded-xl bg-red-50 p-3">
                      <strong className="block text-lg text-red-800">
                        {data.historical.paired.negative_margins}
                      </strong>
                      Negative
                    </div>
                  </div>
                )}

                <p className="mt-5 rounded-xl bg-slate-50 p-4 text-sm leading-6 text-slate-600">
                  {data.historical.advisory}
                </p>
              </section>
            </div>

            <div className="space-y-6 lg:col-span-2">
              <section className="card">
                <h2 className="section-title flex items-center gap-2">
                  <AlertTriangle
                    size={20}
                    className="text-orange-600"
                  />
                  Railway disruptions
                </h2>

                {(["incoming", "onward"] as const).map(
                  (leg) => {
                    const disruption = data.disruptions[leg]

                    return (
                      <div
                        key={leg}
                        className="mt-4 rounded-xl bg-slate-50 p-4"
                      >
                        <p className="font-semibold">
                          {label(leg)} train
                        </p>

                        <p className="mt-2 text-sm">
                          {label(disruption.action)}
                        </p>

                        {disruption.kinds.length > 0 && (
                          <p className="mt-2 text-sm font-medium text-orange-700">
                            {disruption.kinds
                              .map(label)
                              .join(" · ")}
                          </p>
                        )}
                      </div>
                    )
                  },
                )}
              </section>

              <section className="card">
                <h2 className="section-title flex items-center gap-2">
                  <CloudFog
                    size={22}
                    className="text-blue-600"
                  />
                  Weather advisory
                </h2>

                {data.weather.available ? (
                  <div className="mt-5 grid grid-cols-2 gap-4">
                    <div>
                      <p className="text-sm text-slate-500">
                        Visibility
                      </p>

                      <strong className="text-2xl">
                        {data.weather.visibility_metres === null
                          ? "Unavailable"
                          : `${data.weather.visibility_metres} m`}
                      </strong>
                    </div>

                    <div>
                      <p className="text-sm text-slate-500">
                        Forecast
                      </p>

                      <strong className="text-lg">
                        {label(data.weather.fog_indication)}
                      </strong>
                    </div>

                    <p className="col-span-2 text-sm font-medium">
                      {label(data.weather.visibility_category)}
                      {" visibility"}
                    </p>
                  </div>
                ) : (
                  <p className="mt-4 font-medium text-amber-700">
                    Weather unavailable
                  </p>
                )}

                <p className="mt-4 rounded-xl bg-blue-50 p-4 text-sm leading-6 text-blue-900">
                  {data.weather.advisory}
                </p>
              </section>

              <section className="card">
                <h2 className="section-title flex items-center gap-2">
                  <Clock3
                    size={20}
                    className="text-teal-700"
                  />
                  Recovery options
                </h2>

                <p className="mt-3 text-sm font-medium text-slate-600">
                  {label(data.recovery.status)}
                </p>

                <RecoveryList
                  trains={data.recovery.recommended}
                  verification={false}
                />

                <RecoveryList
                  trains={data.recovery.requires_verification}
                  verification={true}
                />

                <p className="mt-5 text-xs leading-5 text-slate-500">
                  Seat availability is unknown. Confirm with
                  railway services before travelling.
                </p>
              </section>

              <section className="card">
                <h2 className="section-title flex items-center gap-2">
                  <ShieldCheck
                    size={20}
                    className="text-teal-700"
                  />
                  Data quality
                </h2>

                <div className="mt-5 space-y-3 text-sm">
                  <div className="flex justify-between">
                    <span>Timetable</span>
                    <strong>
                      {data.data_quality.timetable_resolved
                        ? "Resolved"
                        : "Unresolved"}
                    </strong>
                  </div>

                  <div className="flex justify-between">
                    <span>Incoming timing</span>
                    <strong>
                      {freshness(
                        data.data_quality.incoming_fresh,
                      )}
                    </strong>
                  </div>

                  <div className="flex justify-between">
                    <span>Onward timing</span>
                    <strong>
                      {freshness(
                        data.data_quality.onward_fresh,
                      )}
                    </strong>
                  </div>

                  <div className="flex justify-between">
                    <span>Disruption bulletin</span>
                    <strong>
                      {freshness(
                        data.data_quality.bulletin_fresh,
                      )}
                    </strong>
                  </div>
                </div>

                {data.data_quality.limitations.map(
                  (limitation) => (
                    <p
                      key={limitation}
                      className="mt-3 rounded-lg bg-amber-50 p-3 text-xs text-amber-800"
                    >
                      {label(limitation)}
                    </p>
                  ),
                )}
              </section>
            </div>
          </div>

          <section className="mt-6 rounded-2xl border border-amber-200 bg-amber-50 p-5">
            <h2 className="font-semibold text-amber-900">
              Important information
            </h2>

            {data.warnings.map((warning) => (
              <p
                key={warning}
                className="mt-2 text-sm text-amber-900"
              >
                {warning}
              </p>
            ))}
          </section>

          <footer className="mt-8 break-all text-center text-xs text-slate-500">
            FogBridge API {data.api_version}
            {" · "}
            Request ID: {data.request_id}
          </footer>
        </>
      )}
    </main>
  )
}