import { fetchAssessment as assess } from "../api/backend";
import type { BackendAssessment as Report } from "../types/backend";
import { useState, useEffect } from "react";
import {
  CloudFog,
  TrainFront,
  Signpost,
  TriangleAlert,
  ChartColumn,
  Footprints,
  LoaderCircle,
} from "lucide-react";
import { cases, clean, time, mins, type Scenario } from "./model";
export default function Results({
  id,
  retry,
}: {
  id: Scenario;
  retry: () => void;
}) {
  const [data, setData] = useState<Report>(),
    [error, setError] = useState("");
  useEffect(() => {
    const c = new AbortController();
    assess(id, c.signal)
      .then((d) => {
        if (!c.signal.aborted) setData(d);
      })
      .catch((cause: unknown) => {
        if (!c.signal.aborted)
          setError(
            cause instanceof Error
              ? cause.message
              : "Unable to assess this journey.",
          );
      });
    return () => c.abort();
  }, [id]);
  if (error)
    return (
      <div role="alert" className="box">
        <p>{error}</p>
        <button className="cta" onClick={retry}>
          Retry
        </button>
      </div>
    );
  if (!data)
    return (
      <p role="status">
        <LoaderCircle className="spinner" /> Checking your connection…
      </p>
    );
  const {
    connection: c,
    journey: j,
    recovery: r,
    historical: h,
    weather: w,
    data_quality: q,
  } = data;
  const m = c.remaining_margin_minutes,
    blocked = c.feasibility === "OPERATIONALLY_BLOCKED",
    verify = c.feasibility === "VERIFICATION_REQUIRED";
  const tone =
    blocked || c.risk_level === "critical"
      ? "bad"
      : verify || c.risk_level !== "low"
        ? "watch"
        : "good";
  const p = h.paired;
  return (
    <>
      <div className="over">
        Passenger simulation · {time(data.observed_at)} IST
      </div>
      <h1>{cases[id]}</h1>
      <div className="grid2">
        <div>
          <section className={"box status " + tone} aria-live="polite">
            <strong>
              {clean(c.feasibility)} ·{" "}
              {c.risk_level ? clean(c.risk_level) + " risk" : "Risk unknown"}
            </strong>
            <h2>
              {blocked
                ? "Connection blocked"
                : verify
                  ? "Verify before travelling"
                  : m == null
                    ? "Timing unavailable"
                    : m === 0
                      ? "No time to spare"
                      : Math.abs(m) + " min " + (m < 0 ? "short" : "to spare")}
            </h2>
            <p>{c.explanation}</p>
          </section>
          <section className="box">
            <h3>
              <TrainFront /> Change at Birpur Jn · {j.transfer_station}
            </h3>
            <div className="stops">
              <div>
                <b>Arrival · {time(j.incoming?.arrival_estimated_at)}</b>
                <p>
                  Train {j.incoming?.train ?? "unresolved"} from Ashapur ·
                  Scheduled {time(j.incoming?.arrival_scheduled_at)}
                </p>
              </div>
              <div>
                <b>
                  <Footprints size={17} /> {c.transfer_minutes} min walk
                </b>
                <p>Ready by {time(c.ready_estimated_at)}</p>
              </div>
              <div>
                <b>Departure · {time(j.onward?.departure_estimated_at)}</b>
                <p>
                  Train {j.onward?.train ?? "unresolved"} to Chandipur ·
                  Scheduled {time(j.onward?.departure_scheduled_at)}
                </p>
              </div>
            </div>
            <div className="strip">
              Scheduled margin <b>{mins(c.scheduled_margin_minutes)}</b>{" "}
              Remaining <b>{mins(m)}</b>
            </div>
            <small>
              Fictional station names for AAAA → BBBB → CCCC. Times in IST.
            </small>
          </section>
          <section className="box">
            <h3>
              <Signpost /> Alternative trains
            </h3>
            <p>{clean(r.status)}</p>
            {[r.recommended, r.requires_verification].map((group, i) =>
              group.map((t) => (
                <article
                  className={"ticket " + (i ? "watch" : "good")}
                  key={t.train + t.origin_date}
                >
                  <div className="row">
                    <b>Train {t.train}</b>
                    <strong>{i ? "Verify first" : "Recommended"}</strong>
                  </div>
                  <h4>
                    {time(t.departure_estimated_at)} →{" "}
                    {time(t.arrival_estimated_at)}
                  </h4>
                  <p>
                    {mins(t.remaining_margin_minutes)} margin ·{" "}
                    {mins(t.additional_destination_minutes)} extra to
                    destination
                  </p>
                  <p>{t.explanation}</p>
                  <small>
                    Seats {clean(t.seat_availability).toLowerCase()}{" "}
                    {t.verification_reasons.map(clean).join(" · ")}
                  </small>
                </article>
              )),
            )}
          </section>
        </div>
        <div>
          <section className="box">
            <h3>
              <TriangleAlert /> Service updates
            </h3>
            {Object.entries(data.disruptions).map(([leg, v]) => (
              <p key={leg}>
                <b>{clean(leg)}</b> · {clean(v.action)}{" "}
                {v.kinds.map(clean).join(", ")}
              </p>
            ))}
          </section>
          <section className="box">
            <h3>
              <CloudFog /> Transfer weather
            </h3>
            <h2>
              {w.available && w.visibility_metres != null
                ? w.visibility_metres + " m visibility"
                : "Forecast unavailable"}
            </h2>
            <p>{w.advisory}</p>
          </section>
          <section className="box">
            <h3>
              <ChartColumn /> Past connections
            </h3>
            {h.incoming && (
              <p>
                Median delay <b>{mins(h.incoming.median_delay_minutes)}</b> ·{" "}
                {clean(h.incoming.coverage)} coverage
              </p>
            )}
            {p?.available &&
              [p.positive_margins, p.zero_margins, p.negative_margins].map(
                (n, i) => (
                  <div className="bar" key={i}>
                    {["Time left", "No buffer", "Short"][i]}
                    <span>
                      <i
                        style={{
                          width:
                            (n /
                              Math.max(
                                1,
                                p.positive_margins +
                                  p.zero_margins +
                                  p.negative_margins,
                              )) *
                              100 +
                            "%",
                          background: ["#128270", "#dc982c", "#d35169"][i],
                        }}
                      />
                    </span>
                    {n}
                  </div>
                ),
              )}
            <p>{h.advisory}</p>
          </section>
          <details className="box">
            <summary>Data quality and sources</summary>
            <p>Timing basis · {clean(c.timing_basis)}</p>
            {[
              q.timetable_resolved,
              q.incoming_fresh,
              q.onward_fresh,
              q.bulletin_fresh,
              q.bulletin_complete,
            ].map((v, i) => (
              <p key={i}>
                {
                  [
                    "Timetable resolved",
                    "Incoming current",
                    "Onward current",
                    "Bulletin current",
                    "Bulletin complete",
                  ][i]
                }{" "}
                · {v == null ? "Unknown" : v ? "Yes" : "No"}
              </p>
            ))}
            {q.limitations.map((v) => (
              <p key={v}>{clean(v)}</p>
            ))}
            <small>{data.request_id}</small>
          </details>
          {data.warnings.map((v) => (
            <p key={v}>{v}</p>
          ))}
        </div>
      </div>
    </>
  );
}
