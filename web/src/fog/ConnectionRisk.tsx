import { useEffect, useState } from "react";
import {
  ArrowRight,
  CloudFog,
  History,
  Clock3,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";
import type { Trip, Leg, Props } from "./JourneyFinder";
import { useWeather } from "./weatherData";
import { assessConnection, type HistoryEvidence } from "./riskAssessment";
import "./connectionRisk.css";

const date = (ms: number) =>
  new Date(ms + 330 * 60000).toISOString().slice(0, 10);
const time = (ms: number) =>
  new Date(ms).toLocaleString("en-GB", {
    timeZone: "Asia/Kolkata",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
function Recovery({
  trip,
  ready,
  read,
  names,
}: Props & { trip: Trip; ready: number }) {
  const day = date(ready);
  const { source, destination } = trip.onward;
  const [attempt, retry] = useState(0);
  const [state, setState] = useState<{
    key: string;
    options?: Leg[];
    error?: boolean;
  }>();
  const key = [source, destination, day, attempt].join("/");
  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      read({ discover: "1", source, target: destination, date: day })
        .then((v) => {
          const result = v as { options: Leg[] };
          if (!Array.isArray(result.options)) throw Error("Invalid response");
          if (active) setState({ key, options: result.options });
        })
        .catch(() => {
          if (active) setState({ key, error: true });
        });
    }, 350);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [day, source, destination, read, key]);
  const current = state?.key === key ? state : undefined;
  const cutoff = Math.max(ready, Date.parse(trip.onward.scheduled_departure));
  const options = current?.options
    ?.filter(
      (l) =>
        l.source === source &&
        l.destination === destination &&
        l.train_number !== trip.incoming.train_number &&
        Date.parse(l.scheduled_departure) > cutoff &&
        Date.parse(l.scheduled_arrival) > Date.parse(l.scheduled_departure),
    )
    .sort(
      (a, b) =>
        Date.parse(a.scheduled_arrival) - Date.parse(b.scheduled_arrival),
    )
    .slice(0, 3);
  return (
    <div className="cr-recovery" aria-live="polite">
      <div className="cr-recovery-heading">
        <h4>Later trains you could take</h4>
        <small>
          {names[source] || source} → {names[destination] || destination} ·{" "}
          {day}
        </small>
      </div>
      {current?.error ? (
        <p>
          Could not load alternatives.{" "}
          <button type="button" onClick={() => retry((n) => n + 1)}>
            Try again
          </button>
        </p>
      ) : !options ? (
        <p>Searching recorded schedules…</p>
      ) : !options.length ? (
        <p>
          No later departures found for this date. Try another connection. The
          archive may be incomplete.
        </p>
      ) : (
        options.map((l, i) => (
          <div
            className="cr-option"
            key={l.train_number + l.scheduled_departure}
          >
            <div>
              <b>Train {l.train_number}</b>
              {i === 0 && <small>Earliest arrival among matches</small>}
            </div>
            <div>
              <small>Departs</small>
              <strong>{time(Date.parse(l.scheduled_departure))}</strong>
            </div>
            <ArrowRight size={16} />
            <div>
              <small>Arrives</small>
              <strong>{time(Date.parse(l.scheduled_arrival))}</strong>
            </div>
            <span className="cr-extra">
              {Math.floor((Date.parse(l.scheduled_departure) - ready) / 60000)}{" "}
              min after you are ready
            </span>
          </div>
        ))
      )}
      <small>
        Past schedules on the date you are ready. Availability and live running
        times are unverified.
      </small>
    </div>
  );
}
export default function ConnectionRisk({
  trip,
  read,
  names,
  left,
  ready,
}: Props & { trip: Trip; left?: number; ready: number }) {
  const station = trip.incoming.destination;
  const weather = useWeather({
    station,
    at: trip.incoming.scheduled_arrival,
    read,
    mode: "archive",
  });
  const [extra, setExtra] = useState<HistoryEvidence | null>();
  const train = trip.incoming.train_number;
  const board = date(Date.parse(trip.incoming.scheduled_departure));
  const origin = trip.incoming.origin_date;
  const supplied = trip.history_runs !== undefined;
  const margin = trip.remaining_margin_minutes;
  useEffect(() => {
    if (supplied) return;
    let active = true;
    read({ connection_evidence: "1", train, station, origin, date: board })
      .then((v) => {
        const e = v as HistoryEvidence;
        const stress =
          typeof e.p90_delay === "number" && Number.isFinite(e.p90_delay)
            ? Math.round((margin - Math.max(0, e.p90_delay)) * 10) / 10
            : null;
        if (active) setExtra({ ...e, stress_margin: stress });
      })
      .catch(() => {
        if (active) setExtra(null);
      });
    return () => {
      active = false;
    };
  }, [supplied, train, station, origin, board, margin, read]);
  const evidence = supplied ? trip : extra || {};
  const risk = assessConnection(left, evidence, weather);
  return (
    <section className="cr" aria-label="Connection assessment">
      <div className="cr-hero" data-tone={risk.tone} role="status">
        {risk.tone === "green" ? (
          <ShieldCheck size={25} />
        ) : (
          <TriangleAlert size={25} />
        )}
        <div>
          <small>Connection assessment</small>
          <h3>{risk.status}</h3>
          <p>
            {left === undefined
              ? "Enter a delay or estimate it from past trips to assess your connection."
              : risk.missed
                ? "Consider a later departure. There is no allowance for any further delay."
                : risk.tight
                  ? "A small additional delay could make you miss your train. Compare later departures."
                  : risk.warning
                    ? "Fog or poor visibility is indicated near the scheduled transfer time. Consider more time between trains."
                    : risk.tightHistory
                      ? "High past delays leave little or no time to change. Consider a larger buffer."
                      : "Your selected delay leaves time to change. Check the evidence below before relying on this connection."}
          </p>
        </div>
      </div>
      <div className="cr-factors">
        <div>
          <span>
            <Clock3 size={17} />
            Transfer time
          </span>
          <strong>
            {left === undefined
              ? "Awaiting estimate"
              : left === 0
                ? "No time left"
                : Math.abs(left) + " min " + (left > 0 ? "to spare" : "short")}
          </strong>
          <small>
            After {trip.transfer_minutes} minutes to change, assuming the next
            train is on time.
          </small>
        </div>
        <div>
          <span>
            <History size={17} />
            Past delays
          </span>
          <strong>
            {risk.history
              ? risk.historicalMargin! >= 0
                ? risk.historicalMargin + " min left"
                : Math.abs(risk.historicalMargin!) + " min short"
              : "Limited evidence"}
          </strong>
          <small>
            {risk.history
              ? evidence.history_runs +
                " prior runs · With a high historical arrival delay. Uses scheduled timings."
              : evidence.history_runs === undefined
                ? extra === undefined && !supplied
                  ? "Checking earlier runs…"
                  : "Historical margin unavailable for this journey."
                : evidence.history_runs +
                  " prior runs · High-delay comparison requires 10 or more usable runs."}
          </small>
        </div>
        <div>
          <span>
            <CloudFog size={17} />
            Transfer weather
          </span>
          <strong>
            {risk.warning
              ? "Fog / low visibility"
              : weather === undefined
                ? "Checking…"
                : risk.unknown
                  ? "Incomplete weather data"
                  : weather?.category === "GOOD"
                    ? "Good visibility"
                    : "Visibility " +
                      weather?.category?.replaceAll("_", " ").toLowerCase()}
          </strong>
          <small>
            {risk.visibility !== null
              ? risk.visibility + " m visibility · "
              : ""}
            {weather?.available
              ? "Archived model forecast at scheduled arrival."
              : "Weather unavailable or loading."}
          </small>
        </div>
      </div>
      {risk.recovery && (
        <Recovery trip={trip} ready={ready} names={names} read={read} />
      )}
      <p className="cr-note">
        Weather and historical delay evidence provide guidance. The selected
        delay and scheduled times determine the transfer margin. No
        weather-adjusted delay or connection probability is estimated.
      </p>
    </section>
  );
}
