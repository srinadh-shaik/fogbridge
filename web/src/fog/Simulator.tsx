import { useState } from "react";
import { routes } from "./model";
const initial = [30, 0, 15];
const trips = [
  {
    arr: 650,
    dep: 705,
    end: 910,
    first: "Agra Express",
    next: "Himalayan Link",
    options: [
      { name: "10003 · Intercity Express", dep: 750, end: 975 },
      { name: "10004 · Northern Express", dep: 805, end: 1010 },
    ],
  },
  {
    arr: 965,
    dep: 1005,
    end: 1240,
    first: "Krishna Express",
    next: "Coastal Link",
    options: [
      { name: "20003 · Southern Express", dep: 1060, end: 1290 },
      { name: "20004 · Coromandel Link", dep: 1130, end: 1360 },
    ],
  },
];
function clock(n: number) {
  return (
    [Math.floor(n / 60) % 24, n % 60]
      .map((i) => String(i).padStart(2, "0"))
      .join(":") + (n >= 1440 ? " (+1 day)" : "")
  );
}
export default function Simulator({
  route,
  change,
}: {
  route: number;
  change: (i: number) => void;
}) {
  const [values, set] = useState(initial);
  const t = trips[route - 1]!,
    arr = t.arr + values[0]!,
    ready = arr + values[2]!,
    dep = t.dep + values[1]!,
    margin = dep - ready,
    options = t.options.filter((o) => o.dep > ready);
  return (
    <>
      <div className="over">Local simulation · Fictional timings</div>
      <h1>What if my train is late?</h1>
      <div className="grid2">
        <div>
          <section
            className={
              "box status " +
              (margin <= 0 ? "bad" : margin <= 30 ? "watch" : "good")
            }
            aria-live="polite"
          >
            <strong>
              {margin <= 0
                ? "Critical"
                : margin <= 15
                  ? "High"
                  : margin <= 30
                    ? "Medium"
                    : "Low"}{" "}
              risk at {routes[route]![1]}
            </strong>
            <h2>
              {Math.abs(margin)} min {margin >= 0 ? "to spare" : "short"}
            </h2>
            Ready at {clock(ready)} · Departure at {clock(dep)}
          </section>
          <section className="box">
            <h3>Adjust timings</h3>
            <select
              aria-label="Journey"
              value={route}
              onChange={(e) => {
                change(+e.target.value);
                set(initial);
              }}
            >
              {routes.slice(1).map((r, i) => (
                <option value={i + 1} key={i}>
                  {r.join(" → ")}
                </option>
              ))}
            </select>
            {values.map((v, i) => (
              <label key={i} className="slider">
                <span className="row">
                  {["Incoming delay", "Connecting delay", "Walking time"][i]}
                  <strong>{v} min</strong>
                </span>
                <input
                  type="range"
                  value={v}
                  max={[180, 120, 60][i]}
                  step="5"
                  onChange={(e) =>
                    set(values.map((n, j) => (i === j ? +e.target.value : n)))
                  }
                />
              </label>
            ))}
            <button className="link" onClick={() => set(initial)}>
              Reset timings
            </button>
          </section>
        </div>
        <div>
          <section className="box">
            <h3>Journey timeline</h3>
            <div className="stops">
              <div>
                {clock(arr)} · {t.first} arrives
              </div>
              <div>{clock(ready)} · Ready after walking</div>
              <div>
                {clock(dep)} · {t.next} departs
              </div>
              <div>
                {clock(t.end + values[1]!)} · {routes[route]![2]}
              </div>
            </div>
          </section>
          <section className="box">
            <h3>Later trains</h3>
            {options.length ? (
              options.map((o) => (
                <article key={o.name} className="ticket good">
                  <b>{o.name}</b>
                  <p>
                    {clock(o.dep)} → {clock(o.end)} · {o.dep - ready} min margin
                  </p>
                </article>
              ))
            ) : (
              <p>No later trains in this demo.</p>
            )}
            <small>
              Time calculation only. Seats and service status are unknown.
            </small>
          </section>
        </div>
      </div>
    </>
  );
}
