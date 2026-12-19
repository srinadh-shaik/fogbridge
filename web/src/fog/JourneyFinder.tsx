import ConnectionPanel from "./ConnectionPanel";
import "./autoRoutes.css";
import "./ranking.css";
import { useState } from "react";
import {
  ArrowRight,
  TrainFront,
  MapPin,
  Search,
  Clock3,
  Route,
  CalendarDays,
  Footprints,
  ChevronDown,
  ArrowLeftRight,
} from "lucide-react";

export type Leg = {
  train_number: string;
  source: string;
  destination: string;
  scheduled_departure: string;
  scheduled_arrival: string;
};
export type Trip = {
  history_runs?: number;
  stress_margin?: number | null;
  p90_delay?: number | null;
  incoming: Leg;
  onward: Leg;
  scheduled_gap_minutes: number;
  remaining_margin_minutes: number;
  transfer_minutes: number;
};
type ResponseData = {
  automatic?: boolean;
  ranking?: string;
  total_count?: number;
  station_count?: number;
  count: number;
  options: Trip[];
};
export type Props = {
  names: Record<string, string>;
  read: (params: Record<string, string>) => Promise<unknown>;
};
const minutes = (n: number) =>
  n < 60
    ? n + " min"
    : Math.floor(n / 60) + "h" + (n % 60 ? " " + (n % 60) + "m" : "");
const time = (s: string) => s.slice(11, 16);
const day = (s: string) =>
  new Date(s).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    timeZone: "Asia/Kolkata",
  });
const duration = (t: Trip) =>
  (Date.parse(t.onward.scheduled_arrival) -
    Date.parse(t.incoming.scheduled_departure)) /
  60000;
const codePattern = /^[A-Z0-9]{1,10}$/;
function LegView({ leg, names }: { leg: Leg; names: Props["names"] }) {
  return (
    <div className="jf-leg">
      <div>
        <strong>{time(leg.scheduled_departure)}</strong>
        <span>{names[leg.source] || leg.source}</span>
        <small>
          {day(leg.scheduled_departure)} · {leg.source}
        </small>
      </div>
      <div className="jf-line">
        <b>
          <TrainFront size={15} /> {leg.train_number}
        </b>
        <div />
        <small>
          {minutes(
            (Date.parse(leg.scheduled_arrival) -
              Date.parse(leg.scheduled_departure)) /
              60000,
          )}
        </small>
      </div>
      <div>
        <strong>{time(leg.scheduled_arrival)}</strong>
        <span>{names[leg.destination] || leg.destination}</span>
        <small>
          {day(leg.scheduled_arrival)} · {leg.destination}
        </small>
      </div>
    </div>
  );
}
const modes = [
  [
    "recommended",
    "Recommended",
    "Balances past delays, travel time, spare time and how much history is available.",
  ],
  ["fast", "Fastest", "Shortest total time, including the change."],
  [
    "risk",
    "Lower risk",
    "Most spare time after allowing for a high incoming delay. Requires 10 prior runs.",
  ],
  [
    "wait",
    "Shortest wait",
    "Least time between trains. Check how much time is left after walking.",
  ],
  [
    "overnight",
    "Overnight",
    "Journeys that cross midnight in India, shortest first.",
  ],
  ["early", "Earliest arrival", "First to reach your destination."],
  ["spare", "Most spare time", "Largest scheduled buffer after walking."],
] as const;
function Ticket({ trip: t, names, read }: Props & { trip: Trip }) {
  const [open, toggle] = useState(false);
  const left = t.remaining_margin_minutes;
  return (
    <article className="jf-ticket">
      <div className="jf-main">
        <div className="jf-meta">
          <Clock3 size={16} />
          {minutes(duration(t))} total <span>·</span> via{" "}
          {names[t.incoming.destination] || t.incoming.destination}{" "}
          <span>·</span> {day(t.incoming.scheduled_departure)}
        </div>
        <div className="jf-route">
          <LegView leg={t.incoming} names={names} />
          <div className="jf-wait">
            <ArrowLeftRight size={16} />
            <b>{minutes(t.scheduled_gap_minutes)}</b> between trains
          </div>
          <LegView leg={t.onward} names={names} />
        </div>
        {t.history_runs !== undefined && (
          <details className="jr-proof">
            <summary>
              {t.stress_margin == null
                ? "Limited history · " + t.history_runs + " prior runs"
                : (t.stress_margin > 0
                    ? t.stress_margin + " min left"
                    : t.stress_margin === 0
                      ? "No time left"
                      : Math.abs(t.stress_margin) + " min short") +
                  " with a high delay · " +
                  t.history_runs +
                  " prior runs"}
            </summary>
            <p>
              {t.stress_margin == null
                ? "Fewer than 10 earlier runs. The recommendation gives a neutral delay score and no evidence points."
                : "For train " +
                  t.incoming.train_number +
                  " at " +
                  (names[t.incoming.destination] || t.incoming.destination) +
                  ", the 90th percentile of earlier arrival delays was " +
                  t.p90_delay +
                  " min. We subtract only positive delays from the scheduled spare time and assume the next train leaves on time."}
            </p>
          </details>
        )}
      </div>
      <aside>
        <b className={left <= 15 ? "jf-tight" : ""}>
          <Footprints size={17} />
          {left > 0
            ? minutes(left) + " to spare"
            : left === 0
              ? "No time to spare"
              : minutes(-left) + " short"}
        </b>
        <small>
          Scheduled · After {t.transfer_minutes} min to change at{" "}
          {names[t.incoming.destination] || t.incoming.destination}
        </small>
        <button aria-expanded={open} onClick={() => toggle(!open)}>
          {open ? "Close panel" : "Check my connection"}
          {open ? <ChevronDown size={16} /> : <ArrowRight size={16} />}
        </button>
      </aside>
      {open && <ConnectionPanel trip={t} read={read} names={names} />}
    </article>
  );
}
export default function JourneyFinder({ names, read }: Props) {
  const [rank, setRank] = useState("recommended");
  const [auto, setAuto] = useState(true);
  const [via, setVia] = useState("");
  function changeMode(next: boolean) {
    if (next === auto) return;
    setAuto(next);
    setResult(undefined);
    setError("");
  }
  const [fields, setFields] = useState({
    source: "BZA",
    transfer: "OGL",
    target: "MAS",
    date: "2026-11-29",
    transfer_minutes: "15",
  });
  const [result, setResult] = useState<ResponseData>(),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [sort, setSort] = useState("default");
  function update(key: keyof typeof fields, v: string) {
    setFields({ ...fields, [key]: v });
    setResult(undefined);
    setError("");
  }
  function resolve(v: string) {
    return (
      Object.keys(names).find(
        (k) => names[k]?.toLowerCase() === v.trim().toLowerCase(),
      ) || v.trim().toUpperCase()
    );
  }
  async function search(mode = rank) {
    const [source, transfer, target] = [
      fields.source,
      fields.transfer,
      fields.target,
    ].map(resolve);
    const codes = auto ? [source, target] : [source, transfer, target];
    if (
      new Set(codes).size !== codes.length ||
      !codes.every((code) => codePattern.test(code))
    )
      return setError(
        "Choose different stations. Enter a station code if the name isn’t listed.",
      );
    setBusy(true);
    setError("");
    setResult(undefined);
    try {
      const data = (await read({
        source,
        target,
        date: fields.date,
        transfer_minutes: fields.transfer_minutes,
        ...(auto
          ? { auto_connections: "1", ranking: mode }
          : { connections: "1", transfer }),
      })) as ResponseData;
      if (
        !Array.isArray(data.options) ||
        (auto && (!data.automatic || data.ranking !== mode))
      )
        throw Error();
      setVia("");
      setResult(data);
      setSort("default");
    } catch {
      setError(
        "Couldn’t find journeys. Check the station codes and make sure the local history server is running.",
      );
    } finally {
      setBusy(false);
    }
  }
  const all = result?.options ?? [];
  const stations = [...new Set(all.map((t) => t.incoming.destination))];
  const options = all.filter((t) => !via || t.incoming.destination === via);
  if (sort === "fast") options.sort((a, b) => duration(a) - duration(b));
  if (sort === "early")
    options.sort(
      (a, b) =>
        Date.parse(a.onward.scheduled_arrival) -
        Date.parse(b.onward.scheduled_arrival),
    );
  if (sort === "spare")
    options.sort(
      (a, b) => b.remaining_margin_minutes - a.remaining_margin_minutes,
    );
  return (
    <>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void search();
        }}
      >
        <div className="ar-choice">
          <div>
            {[true, false].map((a) => (
              <button
                key={String(a)}
                type="button"
                disabled={busy}
                aria-pressed={auto === a}
                onClick={() => changeMode(a)}
              >
                {a ? <Route size={16} /> : <MapPin size={16} />}
                {a ? "Find a change station" : "Choose my own"}
              </button>
            ))}
          </div>
          <span>
            {auto
              ? "One change · Up to 24 hours between trains"
              : "Enter the station where you want to change."}
          </span>
        </div>
        <fieldset
          disabled={busy}
          className={auto ? "jf-fields ar-auto" : "jf-fields"}
        >
          {(["source", "transfer", "target"] as const).map((key, i) =>
            auto && key === "transfer" ? null : (
              <label key={key}>
                <span>
                  {i === 1 ? <Route size={16} /> : <MapPin size={16} />}
                  {["From", "Change at", "To"][i]}
                </span>
                <input
                  list="jf-stations"
                  required
                  value={fields[key]}
                  onFocus={(e) => e.target.select()}
                  onChange={(e) => update(key, e.target.value)}
                  placeholder="Station or code"
                />
                <small>{names[resolve(fields[key])] || "Station code"}</small>
              </label>
            ),
          )}
          <datalist id="jf-stations">
            {Object.entries(names).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </datalist>
          <label>
            <span>
              <CalendarDays size={16} />
              Travel date
            </span>
            <input
              required
              type="date"
              min="2026-10-07"
              max="2026-11-30"
              value={fields.date}
              onChange={(e) => update("date", e.target.value)}
            />
            <small>Oct – Nov 2026</small>
          </label>
          <label>
            <span>
              <Footprints size={16} />
              Change time
            </span>
            <input
              required
              type="number"
              min={0}
              max={1440}
              value={fields.transfer_minutes}
              onChange={(e) => update("transfer_minutes", e.target.value)}
            />
            <small>Minutes needed</small>
          </label>
          <button className="cta" disabled={busy}>
            <Search size={18} />
            {busy ? "Searching…" : "Find trains"}
          </button>
        </fieldset>
        {error && <div role="alert">{error}</div>}
      </form>
      <div className="jf-note">
        Past schedules only · All times in IST · Delays and seat availability
        aren’t included
      </div>
      {auto && (
        <section className="jr-rank">
          <div role="group" aria-label="Rank all journeys">
            {modes.map(([id, label]) => (
              <button
                key={id}
                disabled={busy}
                aria-pressed={rank === id}
                onClick={() => {
                  if (rank === id) return;
                  setRank(id);
                  if (result) void search(id);
                }}
              >
                {label}
              </button>
            ))}
          </div>
          <p>{modes.find((m) => m[0] === rank)?.[2]}</p>
          {rank === "recommended" && (
            <details>
              <summary>How are journeys recommended?</summary>
              <p>
                40% for time left after a high delay, 30% for shorter travel,
                20% for scheduled spare time and 10% for the number of earlier
                runs. These are comparison weights, not odds of catching your
                train.
              </p>
            </details>
          )}
        </section>
      )}
      {result && (
        <>
          <div className="jf-heading">
            <div role="status">
              <h2>
                {result.count}{" "}
                {result.count === 1 ? "connection" : "connections"} found
              </h2>
              {result.automatic && !!result.station_count && (
                <p className="ar-summary">
                  {result.station_count} possible change{" "}
                  {result.station_count === 1 ? "station" : "stations"} · Ranked
                  before selecting the top 20
                </p>
              )}
              {options.length > 0 && (
                <small>
                  Showing {options.length} of {result.count} ·{" "}
                  {auto
                    ? "Station filters cover the " +
                      all.length +
                      " displayed results."
                    : "Sorting covers the displayed results."}
                </small>
              )}
            </div>
            {!auto && options.length > 0 && (
              <select
                aria-label="Sort displayed journeys"
                value={sort}
                onChange={(e) => setSort(e.target.value)}
              >
                <option value="default">Original order</option>
                <option value="fast">Shortest journey</option>
                <option value="early">Earliest arrival</option>
                <option value="spare">Most time to change</option>
              </select>
            )}
          </div>
          {result.automatic && stations.length > 1 && (
            <div className="ar-filters">
              <button aria-pressed={!via} onClick={() => setVia("")}>
                All stations
              </button>
              {stations.map((code) => (
                <button
                  key={code}
                  aria-pressed={code === via}
                  onClick={() => setVia(code)}
                >
                  {names[code] || code} ·{" "}
                  {all.filter((t) => t.incoming.destination === code).length}
                </button>
              ))}
            </div>
          )}
          {!options.length && (
            <p>
              {auto && rank === "risk" && result.total_count
                ? "No connections have 10 earlier runs. Try Fastest or Recommended."
                : auto && rank === "overnight" && result.total_count
                  ? "No overnight journeys found. Try Fastest."
                  : "Try another date or station. Some dates have limited records."}
            </p>
          )}
          {options.map((t) => (
            <Ticket
              key={JSON.stringify(t)}
              trip={t}
              names={names}
              read={read}
            />
          ))}
        </>
      )}
    </>
  );
}
