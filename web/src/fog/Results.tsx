import Brief from "./Brief";
import { fetchAssessment as assess, SessionExpiredError } from "../api/backend";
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
  const [result, setResult] = useState<Report | Error>();
  useEffect(() => {
    const c = new AbortController();
    assess(id, c.signal)
      .then((data) => {
        if (!c.signal.aborted) setResult(data);
      })
      .catch((cause: unknown) => {
        if (!c.signal.aborted)
          setResult(
            cause instanceof Error
              ? cause
              : new Error("Unable to assess this journey."),
          );
      });
    return () => c.abort();
  }, [id]);
  return <AssessmentView result={result} id={id} retry={retry} />;
}

export function AssessmentView({
  result,
  id,
  retry,
}: {
  result: Report | Error | undefined;
  id: Scenario;
  retry: () => void;
}) {
  if (result instanceof Error)
    return (
      <div role="alert" className="box">
        <p>{result.message}</p>
        {result instanceof SessionExpiredError ? (
          <a className="cta" href="/">Sign in again</a>
        ) : (
          <button className="cta" onClick={retry}>
            Retry
          </button>
        )}
      </div>
    );
  if (!result)
    return (
      <p role="status" className="checking">
        <LoaderCircle className="spinner" /> Checking your connection…
      </p>
    );
  return <AssessmentReport data={result} id={id} />;
}

export function AssessmentReport({ data, id }: { data: Report; id: Scenario }) {
  const {
    connection: c,
    journey: j,
    recovery: r,
    historical: h,
    weather: w,
    data_quality: q,
  } = data;
  const m = c.remaining_margin_minutes;
  const p = h.paired;
  return (
    <>
      <div className="over">
        Fictional journey · No live tracking · {time(data.observed_at)} IST
      </div>
      <h1>{cases[id]}</h1>
      <div className="grid2">
        <div>
          <Brief data={data} title={cases[id]} />
          <section className="box">
            <h3>
              <TrainFront /> Change at Birpur Jn · {j.transfer_station}
            </h3>
            <div className="stops">
              <div>
                <b>Arrival · {time(j.incoming?.arrival_estimated_at)}</b>
                <p>
                  Train {j.incoming?.train ?? "unconfirmed"} from Ashapur ·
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
              Planned spare time <b>{mins(c.scheduled_margin_minutes)}</b>{" "}
              Estimated spare time <b>{mins(m)}</b>
            </div>
            <small>
              Fictional station names for AAAA → BBBB → CCCC. Times in IST.
            </small>
          </section>
          <section className="box">
            <h3 id="later">
              <Signpost /> Alternative trains
            </h3>
            <p>
              {r.status === "NOT_NEEDED"
                ? "No change of train is suggested."
                : r.status === "REPLAN_FROM_ORIGIN"
                  ? "Look for a different first train."
                  : r.status === "NO_ELIGIBLE_ALTERNATIVES"
                    ? "No suitable departures found."
                    : "Times are simulated. Seat availability is unknown."}
            </p>
            {[r.recommended, r.requires_verification].map((group, i) =>
              group.map((t) => (
                <article
                  className={"ticket " + (i ? "watch" : "good")}
                  key={t.train + t.origin_date}
                >
                  <div className="row">
                    <b>Train {t.train}</b>
                    <strong>
                      {i === 0 && t.verification_status === "ELIGIBLE"
                        ? "Recommended"
                        : "Verify first"}
                    </strong>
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
            <h3 id="updates">
              <TriangleAlert /> Service updates
            </h3>
            {(["incoming", "onward"] as const).map((leg) => (
              <p key={leg}>
                <b>{clean(leg)}</b> · {clean(data.disruptions[leg].action)}{" "}
                {data.disruptions[leg].kinds.map(clean).join(", ")}
              </p>
            ))}
          </section>
          <section className="box">
            <h3>
              <CloudFog /> Transfer weather
            </h3>
            {w.available ? (
              <>
                <h2>
                  {w.fog_indication === "FOG"
                    ? "Fog indicated"
                    : w.fog_indication === "DEPOSITING_RIME_FOG"
                      ? "Freezing fog indicated"
                      : w.fog_indication === "NOT_INDICATED"
                        ? "Fog not indicated"
                        : "Fog information unavailable"}
                </h2>
                <p>
                  {w.visibility_metres === null
                    ? "Visibility unavailable"
                    : w.visibility_metres + " m visibility"}
                </p>
              </>
            ) : (
              <h2>Forecast unavailable</h2>
            )}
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
            <summary>Where these results come from</summary>
            <p>
              FogBridge uses a fictional timetable and simulated updates for
              this example. Check official railway information before
              travelling.
            </p>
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
