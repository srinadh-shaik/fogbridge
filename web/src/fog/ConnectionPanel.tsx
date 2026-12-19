import { useState } from "react";
import {
  CircleCheck,
  TriangleAlert,
  CircleX,
  TrainFront,
  Footprints,
  RotateCcw,
  History,
  SlidersHorizontal,
  ArrowRight,
} from "lucide-react";
import type { Trip, Leg, Props } from "./JourneyFinder";
import "./connectionPanel.css";

const minute = 60000;
const ist = (ms: number) => new Date(ms + 330 * minute).toISOString();
const clock = (ms: number) => ist(ms).slice(11, 16);
const day = (ms: number) => ist(ms).slice(0, 10);
const dateLabel = (ms: number) =>
  new Date(ms).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    timeZone: "Asia/Kolkata",
  });

function LaterTrains({
  trip,
  ready,
  read,
  names,
}: Props & { trip: Trip; ready: number }) {
  const [options, setOptions] = useState<Leg[]>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const { source, destination } = trip.onward;
  const date = day(ready);
  async function search() {
    setLoading(true);
    setError(false);
    try {
      const data = (await read({
        discover: "1",
        source,
        target: destination,
        date,
      })) as { options: Leg[] };
      const list = data.options.filter(
        (l) =>
          l.source === source &&
          l.destination === destination &&
          Date.parse(l.scheduled_departure) >
            Math.max(ready, Date.parse(trip.onward.scheduled_departure)) &&
          l.train_number !== trip.incoming.train_number,
      );
      setOptions(
        list
          .sort(
            (a, b) =>
              Date.parse(a.scheduled_arrival) - Date.parse(b.scheduled_arrival),
          )
          .slice(0, 3),
      );
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }
  return (
    <div className="cp-later">
      <button disabled={loading} onClick={search}>
        {loading
          ? "Checking schedules…"
          : error
            ? "Try again"
            : "Find later trains"}
        <ArrowRight size={16} />
      </button>
      <span>
        From {names[source] || source} to {names[destination] || destination} ·{" "}
        {dateLabel(ready)} only
      </span>
      <div role="status">
        {error
          ? "Couldn’t load past schedules."
          : options?.length === 0
            ? "No later trains found in the records for this day."
            : options?.map((l) => (
                <div
                  className="cp-option"
                  key={l.train_number + l.scheduled_departure}
                >
                  <b>Train {l.train_number}</b>{" "}
                  {clock(Date.parse(l.scheduled_departure))} →{" "}
                  {clock(Date.parse(l.scheduled_arrival))} · arrives{" "}
                  {dateLabel(Date.parse(l.scheduled_arrival))}
                </div>
              ))}
      </div>
    </div>
  );
}
type Estimate = {
  predicted_delay_min: number;
  sample_size: number;
  fallback_used: boolean;
};
export default function ConnectionPanel({
  trip,
  read,
  names,
}: Props & { trip: Trip }) {
  const [history, setHistory] = useState(false);
  const [value, setValue] = useState("0");
  const [prediction, setPrediction] = useState<Estimate>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const leg = trip.incoming;
  const station = names[leg.destination] || leg.destination;
  const amount = Number(value);
  const valid =
    value !== "" &&
    Number.isInteger(amount) &&
    amount >= (history ? -1440 : 0) &&
    amount <= 2880;
  const delay = history
    ? prediction?.predicted_delay_min
    : valid
      ? amount
      : undefined;
  const arrival = Date.parse(leg.scheduled_arrival) + (delay ?? 0) * minute;
  const ready = arrival + trip.transfer_minutes * minute;
  const departure = Date.parse(trip.onward.scheduled_departure);
  const left = Number(((departure - ready) / minute).toFixed(2));
  const Icon = left <= 0 ? CircleX : left <= 15 ? TriangleAlert : CircleCheck;
  function update(v: string) {
    setValue(v);
    setPrediction(undefined);
    setError("");
  }
  async function estimate() {
    setBusy(true);
    setError("");
    try {
      const { prediction: p } = (await read({
        train: leg.train_number,
        source: leg.source,
        target: leg.destination,
        delay: value,
      })) as { prediction: Estimate };
      if (
        p.fallback_used ||
        !(p.sample_size > 0) ||
        !Number.isFinite(p.predicted_delay_min)
      )
        setError("Too few similar trips for an estimate. Try a manual delay.");
      else setPrediction(p);
    } catch {
      setError("Couldn’t load past trips. Check the history server and retry.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="cp" aria-label={"Connection at " + station}>
      <div className="cp-top">
        <h3>Changing trains at {station}</h3>
        <button disabled={busy} onClick={() => update("0")}>
          <RotateCcw size={15} />
          Reset
        </button>
      </div>
      <div className="cp-grid">
        <div className="cp-controls">
          <div className="cp-modes">
            {[false, true].map((h) => (
              <button
                key={String(h)}
                disabled={busy}
                aria-pressed={history === h}
                onClick={() => {
                  if (history !== h) {
                    setHistory(h);
                    update("0");
                  }
                }}
              >
                {h ? <History size={16} /> : <SlidersHorizontal size={16} />}
                {h ? "Past trips" : "Manual delay"}
              </button>
            ))}
          </div>
          <label>
            {history
              ? "Departure delay at " + (names[leg.source] || leg.source)
              : "Arrival delay at " + station}
            <span>
              <input
                aria-label="Delay in minutes"
                type="number"
                required
                min={history ? -1440 : 0}
                max={2880}
                value={value}
                disabled={busy}
                onChange={(e) => update(e.target.value)}
              />{" "}
              min
            </span>
          </label>
          <div className="cp-presets">
            {[0, 15, 30, 60].map((n) => (
              <button
                disabled={busy}
                key={n}
                aria-pressed={valid && amount === n}
                onClick={() => update(String(n))}
              >
                {n ? n + " min" : "On time"}
              </button>
            ))}
          </div>
          {!history && (
            <>
              <input
                type="range"
                aria-label="Arrival delay slider"
                min={0}
                max={Math.max(180, valid ? amount : 0)}
                value={valid ? amount : 0}
                onChange={(e) => update(e.target.value)}
              />
              <div className="cp-scale">
                <span>On time</span>
                <span>{Math.max(180, valid ? amount : 0)} min</span>
              </div>
            </>
          )}
          {history && (
            <button
              className="cp-run"
              disabled={busy || !valid}
              onClick={estimate}
            >
              {busy ? "Checking past trips…" : "Estimate from past trips"}
              <ArrowRight size={16} />
            </button>
          )}
          <p>
            {history
              ? "Enter how late train " +
                leg.train_number +
                " leaves. Use a negative number if it leaves early."
              : "Move the slider or type a delay to see how much time you’d have to change trains."}
          </p>
        </div>
        <div
          className="cp-result"
          data-tone={
            delay === undefined
              ? "idle"
              : left <= 0
                ? "red"
                : left <= 15
                  ? "amber"
                  : "green"
          }
        >
          <div role="status">
            {delay === undefined ? (
              <h3>
                {!valid
                  ? "Enter whole minutes from " +
                    (history ? "−1440" : "0") +
                    " to 2880."
                  : error ||
                    (busy
                      ? "Checking past trips…"
                      : "Use past trips to estimate your arrival.")}
              </h3>
            ) : (
              <>
                <div className="cp-number">
                  <Icon size={26} />
                  {left === 0
                    ? "No time to spare"
                    : Math.abs(left) +
                      " min " +
                      (left > 0 ? "to spare" : "short")}
                </div>
                <p>
                  {left < 0
                    ? "You’d be ready after the next train leaves."
                    : left === 0
                      ? "You’d be ready exactly at departure."
                      : left <= 15
                        ? "It’s a tight change. A small delay could cost you the connection."
                        : "You’d have time left after changing trains."}
                </p>
                {prediction && (
                  <p>
                    Estimated arrival ·{" "}
                    {delay === 0
                      ? "On time"
                      : Math.abs(delay) +
                        " min " +
                        (delay > 0 ? "late" : "early")}{" "}
                    from {prediction.sample_size} similar trips
                  </p>
                )}
              </>
            )}
          </div>
          {delay !== undefined && (
            <div className="cp-path">
              {(
                [
                  ["Arrive · " + leg.train_number, arrival, TrainFront],
                  [
                    "Ready after " + trip.transfer_minutes + " min",
                    ready,
                    Footprints,
                  ],
                  [
                    "Depart · " + trip.onward.train_number,
                    departure,
                    TrainFront,
                  ],
                ] as const
              ).map(([label, ms, SymbolIcon]) => (
                <div key={label}>
                  <SymbolIcon size={20} />
                  <strong>{clock(ms)}</strong>
                  <span>{label}</span>
                  <span>{dateLabel(ms)}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
      {delay !== undefined && left <= 15 && (
        <LaterTrains
          key={ready}
          trip={trip}
          names={names}
          read={read}
          ready={ready}
        />
      )}
      <p className="cp-note">
        {history ? "Experimental estimate" : "Manual simulation"} · Assumes
        train {trip.onward.train_number} leaves on time. Past schedules only.
        Verify live times and seats before travel.
      </p>
    </section>
  );
}
