import { useState, useEffect, useRef } from "react";
import { CloudFog, RefreshCw } from "lucide-react";
import type { Props, Trip } from "./JourneyFinder";
import { useWeather, caution, type Input, type Mode } from "./weatherData";
import "./weather.css";

const modes = [
  ["archive", "Journey date"],
  ["current", "Now"],
  ["forecast", "Next hour"],
  ["demo", "Fog demo"],
] as const;
const format = (s: string) =>
  new Date(s).toLocaleString("en-GB", {
    timeZone: "Asia/Kolkata",
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }) + " IST";
const labels: Record<string, string> = {
  FOG: "Fog indicated",
  DEPOSITING_RIME_FOG: "Rime fog indicated",
  NOT_INDICATED: "Fog not indicated",
  UNKNOWN: "Fog data unavailable",
};
function Conditions({ station, at, read, mode }: Input & { mode: Mode }) {
  const data = useWeather({ station, at, read, mode });
  if (data === undefined) return <p role="status">Checking weather…</p>;
  if (!data?.available)
    return (
      <p role="status">
        {data?.message ||
          "Weather service unavailable. Check the history server."}{" "}
        Journey times are unchanged.
      </p>
    );
  const v = data.visibility;
  const warn = caution(data);
  return (
    <div className="wx-data" role="status" data-alert={warn}>
      <div className="wx-summary">
        <strong>{labels[data.fog]}</strong>
        <span>{format(data.time)}</span>
      </div>
      <div className="wx-metrics">
        {[
          [
            "Visibility",
            v === null
              ? "—"
              : v >= 1000
                ? Number((v / 1000).toFixed(2)) + " km"
                : v + " m",
          ],
          [
            "Temperature",
            data.temperature === null ? "—" : data.temperature + " °C",
          ],
          ["Humidity", data.humidity === null ? "—" : data.humidity + "%"],
        ].map(([label, value]) => (
          <div key={label}>
            {label}
            <b>{value}</b>
          </div>
        ))}
      </div>
      <p>
        {data.category === "UNKNOWN"
          ? "Visibility unavailable."
          : data.category.replaceAll("_", " ").toLowerCase() +
            " visibility."}{" "}
        {warn ? "Check railway updates for any disruption. " : ""}
        {data.retrieved && (
          <>
            Retrieved {format(data.retrieved)} ·{" "}
            <a href="https://open-meteo.com/" target="_blank" rel="noreferrer">
              Open-Meteo
            </a>
          </>
        )}
      </p>
    </div>
  );
}
export function JourneyWeather({
  trip,
  choices,
  read,
  names,
}: Props & { trip: Trip; choices: Trip[] }) {
  const ref = useRef<HTMLDivElement>(null);
  const [visible, show] = useState(false);
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const watch = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          show(true);
          watch.disconnect();
        }
      },
      { rootMargin: "120px" },
    );
    watch.observe(node);
    return () => watch.disconnect();
  }, []);
  const station = trip.incoming.destination;
  const data = useWeather(
    { station, at: trip.incoming.scheduled_arrival, read, mode: "archive" },
    visible,
  );
  const warn = !!data?.available && caution(data);
  const other = warn
    ? choices
        .filter(
          (t) => t.remaining_margin_minutes > trip.remaining_margin_minutes,
        )
        .sort(
          (a, b) =>
            Date.parse(a.onward.scheduled_arrival) -
            Date.parse(b.onward.scheduled_arrival),
        )[0]
    : undefined;
  return (
    <div className="wx-strip" ref={ref} data-alert={warn}>
      <CloudFog size={17} />
      <div>
        {!data?.available ? (
          data === undefined ? (
            "Checking transfer weather…"
          ) : (
            "Archived weather unavailable"
          )
        ) : (
          <>
            <b>
              {labels[data.fog]}
              {data.visibility !== null
                ? " · " + data.visibility + " m visibility"
                : ""}
            </b>
            <span>
              Archived forecast · {format(data.time)} ·{" "}
              <a
                href="https://open-meteo.com/"
                target="_blank"
                rel="noreferrer"
              >
                Open-Meteo
              </a>
            </span>
            {warn &&
              (other ? (
                <button
                  type="button"
                  onClick={() => {
                    const target = document.getElementById(
                      "wx-trip-" + choices.indexOf(other),
                    );
                    target?.focus({ preventScroll: true });
                    target?.scrollIntoView({ block: "center" });
                  }}
                >
                  Compare via{" "}
                  {names[other.incoming.destination] ||
                    other.incoming.destination}{" "}
                  ·{" "}
                  {other.remaining_margin_minutes -
                    trip.remaining_margin_minutes}{" "}
                  more min to change →
                </button>
              ) : (
                <span>
                  Allow extra time. No displayed option has more scheduled time
                  to spare.
                </span>
              ))}
          </>
        )}
      </div>
    </div>
  );
}
export default function WeatherAdvisory(props: Input) {
  const [mode, setMode] = useState<Mode>("archive");
  const [attempt, retry] = useState(0);
  return (
    <section className="wx" aria-label="Station weather">
      <div className="wx-heading">
        <h3>
          <CloudFog size={21} /> Weather near {props.name}
        </h3>
        <button type="button" onClick={() => retry((v) => v + 1)}>
          <RefreshCw size={14} />
          Refresh
        </button>
      </div>
      <div className="wx-switch">
        {modes.map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-pressed={mode === key}
            onClick={() => setMode(key)}
          >
            {label}
          </button>
        ))}
      </div>
      <p>
        {mode === "archive"
          ? "Archived forecast near scheduled arrival · Weather model estimate."
          : mode === "current"
            ? "Current model estimate near this station · Updated every five minutes. Shown separately from the journey date."
            : mode === "forecast"
              ? "Upcoming forecast for this station · Separate from your historical trip."
              : "Simulation only · Fictional fog at scheduled arrival."}
      </p>
      <Conditions
        key={[mode, attempt, props.station, props.at].join("/")}
        {...props}
        mode={mode}
      />
    </section>
  );
}
