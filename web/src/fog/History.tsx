import { useEffect, useState } from "react";
import { ArrowLeft, Search, TrainFront, Clock3 } from "lucide-react";
import "./history.css";
import JourneyFinder from "./JourneyFinder";
import Valley from "./Valley";
import ConnectionEstimate from "./ConnectionEstimate";
import "./journeys.css";
type Stops = { departures: string[]; arrivals: string[] };
type Data = {
  records: [string, number, number][];
  quality?: {
    evidence_quality: "HIGH" | "MODERATE" | "LOW" | "INSUFFICIENT";
    sample_size: number;
    interval_width_min: number | null;
    fallback_used: boolean;
    validated: false;
  };
  prediction: {
    training_cutoff: string;
    model_version: string;
    fallback_used: boolean;
    sample_size: number;
    predicted_delay_min: number;
    p10_delay_min: number | null;
    p90_delay_min: number | null;
    recovery_percentage: number | null;
    increase_percentage: number | null;
    matching_tolerance_min: number;
    current_delay_min: number;
  };
};
async function read(params: Record<string, string>) {
  if (!import.meta.env.DEV && !import.meta.env.VITE_HISTORY_URL)
    throw Error("Research endpoint unavailable");
  const response = await fetch(
    (import.meta.env.VITE_HISTORY_URL ||
      (import.meta.env.DEV ? "/research/history" : "")) +
      "?" +
      new URLSearchParams(params),
    { signal: AbortSignal.timeout(30000) },
  );
  const data = await response.json();
  if (!response.ok) throw Error(data.error);
  return data;
}
type Directory = { names: Record<string, string>; trains: [string, string][] };
const known: Record<string, string> = {
  AWY: "Aluva",
  ERS: "Ernakulam Junction",
  VN: "Vaniyambadi",
  JTJ: "Jolarpettai Junction",
  CKTD: "Chitrakutdham Karwi",
  MKP: "Manikpur Junction",
  JAT: "Jammu Tawi",
  PTKC: "Pathankot Cantt",
  LDH: "Ludhiana Junction",
  NDLS: "New Delhi",
  BZA: "Vijayawada Junction",
  OGL: "Ongole",
  MAS: "Chennai Central",
  AGC: "Agra Cantt",
  CDG: "Chandigarh",
};
const timing = (n: number) =>
  n === 0 ? "On time" : Math.abs(n) + " min " + (n < 0 ? "early" : "late");
function Chart({ rows }: { rows: Data["records"] }) {
  const [index, set] = useState(rows.length - 1);
  const [day, a, b] = rows[index]!;
  const min = Math.min(0, ...rows.flatMap((r) => r.slice(1) as number[])),
    max = Math.max(1, ...rows.flatMap((r) => r.slice(1) as number[]));
  const x = (i: number) =>
      rows.length === 1 ? 330 : 55 + (555 * i) / (rows.length - 1),
    y = (v: number) => 155 - (130 * (v - min)) / (max - min);
  return (
    <section className="box">
      <h3>How did this train run?</h3>
      <p>Delays in minutes · Below zero means early</p>
      <div className="keys">
        <b>● Departure</b>
        <b>● Arrival</b>
      </div>
      <svg
        viewBox="0 0 630 180"
        width="100%"
        aria-label="Departure and arrival delay by journey"
        onPointerMove={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          set(
            Math.max(
              0,
              Math.min(
                rows.length - 1,
                Math.round(
                  ((((e.clientX - box.left) * 630) / box.width - 55) *
                    (rows.length - 1)) /
                    555,
                ),
              ),
            ),
          );
        }}
      >
        {[...new Set([max, 0, min])].map((n) => (
          <g key={n}>
            <text x="46" y={y(n) + 5} textAnchor="end" fill="#665e80">
              {n}
            </text>
            <path d={"M55 " + y(n) + "h555"} stroke="#d5d1e5" />
          </g>
        ))}
        <path
          d={"M" + x(index) + " 15v150"}
          stroke="#837a99"
          strokeDasharray="4 3"
        />
        {([1, 2] as const).map((j) => (
          <g key={j} stroke={j === 1 ? "#7144dc" : "#008571"}>
            <polyline
              fill="none"
              strokeWidth="3"
              points={rows.map((r, i) => x(i) + "," + y(r[j])).join(" ")}
            />
            <circle
              cx={x(index)}
              cy={y(rows[index]![j])}
              r="5"
              strokeWidth="3"
              fill="white"
            />
          </g>
        ))}
      </svg>
      <input
        aria-label="Choose a journey date"
        type="range"
        min="0"
        max={rows.length - 1}
        value={index}
        onChange={(e) => set(+e.target.value)}
      />
      <div className="strip" aria-live="polite">
        <strong>{day}</strong> Departure {timing(a)} · Arrival {timing(b)}
      </div>
      <small>Move the slider to compare journeys by start date.</small>
    </section>
  );
}
function Summary({ data, station }: { data: Data; station: string }) {
  const { prediction: p, records } = data,
    now = p.current_delay_min,
    next = p.predicted_delay_min,
    gain = now - next;
  const matches = records.filter(
    (r) => Math.abs(r[1] - now) <= p.matching_tolerance_min,
  );
  const improved = matches.filter((r) => r[2] < r[1]).length,
    worse = matches.filter((r) => r[2] > r[1]).length;
  return (
    <div aria-live="polite">
      <div className="grid2">
        <section className="box status">
          <strong>At {station}</strong>
          <h2>{p.fallback_used ? "Too few similar trips" : timing(next)}</h2>
          <b>
            {p.fallback_used
              ? "We can only show the timing you entered."
              : gain > 0
                ? "Your train may make up " + gain + " min"
                : gain < 0
                  ? "Your train may lose another " + -gain + " min"
                  : "The delay may stay the same"}
          </b>
          <p>At departure · {timing(now)}</p>
          {!p.fallback_used &&
            p.p10_delay_min !== null &&
            p.p90_delay_min !== null && (
              <p>
                Estimated range · {timing(p.p10_delay_min)} to{" "}
                {timing(p.p90_delay_min)}. Actual times can fall outside this
                range.
              </p>
            )}
        </section>
        <section className="box">
          <h3>What happened on similar trips?</h3>
          <p>
            We found {matches.length} of {records.length} trips within{" "}
            {p.matching_tolerance_min} minutes of your departure delay.
          </p>
          {matches.length > 0 && (
            <>
              <div className="historyBar">
                <i style={{ width: (100 * improved) / matches.length + "%" }} />
                <i style={{ width: (100 * worse) / matches.length + "%" }} />
              </div>
              {[improved, worse, matches.length - improved - worse].map(
                (count, i) => (
                  <div key={i} className="count">
                    <b>{count}</b>
                    {["made up time", "lost time", "stayed the same"][i]}
                  </div>
                ),
              )}
            </>
          )}
        </section>
      </div>
      {data.quality && (
        <section className="box evidence">
          <div className="evidenceTitle">
            <h3>How much evidence supports this estimate?</h3>
            <span
              className={
                "evidencePill " + data.quality.evidence_quality.toLowerCase()
              }
            >
              {
                {
                  HIGH: "Stronger evidence",
                  MODERATE: "Moderate evidence",
                  LOW: "Limited evidence",
                  INSUFFICIENT: "Not enough evidence",
                }[data.quality.evidence_quality]
              }
            </span>
          </div>
          <div className="evidenceGrid">
            <div>
              <small>Similar past trips</small>
              <strong>{data.quality.sample_size}</strong>
            </div>
            <div>
              <small>Difference from your delay</small>
              <strong>Within {p.matching_tolerance_min} min</strong>
            </div>
            <div>
              <small>Spread of estimated range</small>
              <strong>
                {data.quality.interval_width_min === null
                  ? "Unavailable"
                  : `${data.quality.interval_width_min} min`}
              </strong>
            </div>
          </div>
          <p>
            {data.quality.fallback_used
              ? "Too few comparable trips. We cannot estimate how the delay may change."
              : "More similar trips and a narrower range provide stronger historical evidence."}{" "}
            This is not a probability of arriving on time or a measure of
            prediction accuracy.
          </p>
        </section>
      )}
      <Chart rows={records} />
      <details className="box">
        <summary>See all trips and calculation details</summary>
        <p>
          For similar journeys, we add the middle change in delay to your input.
          The range uses the 10th and 90th percentiles and is not calibrated.
          Highlighted rows are similar departures.
        </p>
        <table>
          <thead>
            <tr>
              <th>Trip date</th>
              <th>Departure</th>
              <th>Arrival</th>
            </tr>
          </thead>
          <tbody>
            {[...records].reverse().map((r) => (
              <tr key={r[0]} className={matches.includes(r) ? "matched" : ""}>
                <td>{r[0]}</td>
                <td>{timing(r[1])}</td>
                <td>{timing(r[2])}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <small>
          {p.model_version} · Records before {p.training_cutoff}
        </small>
      </details>
    </div>
  );
}
export default function History({ back }: { back: () => void }) {
  const [discover, setDiscover] = useState(true);
  const [directory, setDirectory] = useState<Directory>(),
    [train, T] = useState("12075"),
    [source, S] = useState(""),
    [target, D] = useState(""),
    [delay, L] = useState("27"),
    [stops, F] = useState<Stops>(),
    [data, R] = useState<Data>(),
    [error, E] = useState(""),
    [busy, B] = useState(false);
  useEffect(() => {
    let active = true;
    read({ directory: "1" })
      .then((d) => {
        if (active && d.trains) setDirectory(d);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);
  function station(code: string) {
    const full = directory?.names[code] || known[code];
    return full ? full + " (" + code + ")" : code;
  }
  const suggestions =
    directory?.trains
      .filter(
        ([n, name]) =>
          n.startsWith(train) ||
          name?.toLowerCase().includes(train.toLowerCase()),
      )
      .slice(0, 12) ?? [];
  async function load() {
    B(true);
    E("");
    R(undefined);
    try {
      if (!stops) {
        const result: Stops = await read({ train });
        if (!result.departures.length || !result.arrivals.length) {
          E("No trips found. Check your five-digit train number.");
          return;
        }
        F(result);
        S(result.departures.includes("AWY") ? "AWY" : result.departures[0]!);
        D(result.arrivals.includes("ERS") ? "ERS" : result.arrivals.at(-1)!);
      } else {
        const result: Data = await read({ train, source, target, delay });
        if (result.records.length) R(result);
        else E("No trips found in this direction. Choose a later stop.");
      }
    } catch {
      E(
        "We could not load past journeys. Check that the local history server is running and try again.",
      );
    } finally {
      B(false);
    }
  }
  return (
    <main className="wrap jf">
      <button className="jf-back" onClick={back}>
        <ArrowLeft size={16} />
        Passenger planner
      </button>
      <div className="jf-banner">
        <Valley />
        <div>
          <h1>{discover ? "Explore past journeys" : "Predict your delay"}</h1>
          <p>
            {discover
              ? "Compare train times and see how long you have to change."
              : "See how late your train might arrive based on past trips."}
          </p>
        </div>
      </div>
      <div className="jf-tabs">
        <button aria-pressed={discover} onClick={() => setDiscover(true)}>
          <TrainFront size={18} />
          Find connections
        </button>
        <button aria-pressed={!discover} onClick={() => setDiscover(false)}>
          <Clock3 size={18} />
          Predict delay
        </button>
      </div>
      <div hidden={!discover}>
        <JourneyFinder names={{ ...known, ...directory?.names }} read={read} />
      </div>
      <div hidden={discover} className="history screen">
        <p className="studyNotice">
          This experiment uses the full training period. It does not replay a
          selected journey or predict a live service.
        </p>
        <form
          className="box"
          onSubmit={(e) => {
            e.preventDefault();
            void load();
          }}
        >
          <fieldset disabled={busy}>
            <label>
              Train number
              <input
                list="matches"
                required
                pattern="[0-9]{5}"
                title="Select a five-digit train number"
                value={train}
                onFocus={(e) => e.target.select()}
                onChange={(e) => {
                  T(e.target.value);
                  F(undefined);
                  R(undefined);
                  E("");
                }}
              />
            </label>
            <datalist id="matches">
              {suggestions.map(([n, name]) => (
                <option key={n} value={n}>
                  {name || n}
                </option>
              ))}
            </datalist>
            {stops && (
              <>
                <label>
                  Leaving from
                  <select
                    value={source}
                    onChange={(e) => {
                      S(e.target.value);
                      R(undefined);
                      E("");
                    }}
                  >
                    {stops.departures.map((v) => (
                      <option key={v} value={v}>
                        {station(v)}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Going to
                  <select
                    value={target}
                    onChange={(e) => {
                      D(e.target.value);
                      R(undefined);
                      E("");
                    }}
                  >
                    {stops.arrivals.map((v) => (
                      <option key={v} value={v}>
                        {station(v)}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Minutes late
                  <input
                    required
                    type="number"
                    min={-1440}
                    max={2880}
                    value={delay}
                    onChange={(e) => {
                      L(e.target.value);
                      R(undefined);
                    }}
                  />
                </label>
              </>
            )}
            <button
              className="cta"
              disabled={busy || (!!stops && source === target)}
            >
              <Search size={18} />
              {busy
                ? "Checking trips…"
                : stops
                  ? "Predict my delay"
                  : "Find stations"}
            </button>
          </fieldset>
          <small>
            {stops
              ? "Enter 0 for on time or a negative number for an early train."
              : "Start typing a train number. Keep any leading zeros, as in 01904."}
          </small>
          {stops && source === target && <p>Select two different stations.</p>}
          {error && <p role="alert">{error}</p>}
        </form>
        {data && (
          <>
            <Summary data={data} station={station(target)} />
            <ConnectionEstimate
              key={[train, source, target, delay].join("-")}
              station={station(target)}
              delay={data.prediction.predicted_delay_min}
              low={data.prediction.p10_delay_min}
              high={data.prediction.p90_delay_min}
              samples={data.prediction.sample_size}
              fallback={data.prediction.fallback_used}
              quality={data.quality?.evidence_quality}
            />
          </>
        )}
      </div>
    </main>
  );
}
