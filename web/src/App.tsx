import History from "./fog/History";
import { useState, useEffect } from "react";
import {
  TrainFront,
  ArrowRight,
  ChevronDown,
  ArrowUpRight,
  SlidersHorizontal,
  CloudSnow,
  CloudFog,
  Clock3,
  CircleOff,
  MoonStar,
  CircleCheck,
  Route,
  MapPin,
  GitFork,
  ArrowLeft,
  FlaskConical,
  RotateCcw,
  Search,
  X,
} from "lucide-react";
import Valley from "./fog/Valley";
import Results from "./fog/Results";
import Simulator from "./fog/Simulator";
import { cases, names, routes, preview, type Scenario } from "./fog/model";
import "./fog/style.css";

const icons = [CloudSnow, Clock3, CircleOff, MoonStar, CircleCheck, CloudFog];
const notes = [
  "Fog and a partial cancellation",
  "Just 10 minutes to spare",
  "Find another onward train",
  "A delay across midnight",
  "A smooth change of trains",
  "Extremely low visibility",
  "Arrive just as the train leaves",
  "Explore later departures",
  "Extra time to change trains",
  "Check affected stops",
  "Check the replacement route",
  "Travel without weather data",
  "Plan without past records",
  "Check old updates",
  "When no later train fits",
  "Replan from your origin",
];
function Pick({ id, onPick }: { id: Scenario; onPick: (i: Scenario) => void }) {
  return (
    <label className="pick">
      <CloudFog />
      <span>
        Scenario
        <select
          aria-label="Scenario"
          value={id}
          onChange={(e) => onPick(e.target.value as Scenario)}
        >
          {names.map((n) => (
            <option key={n} value={n}>
              {cases[n]}
            </option>
          ))}
        </select>
      </span>
      <ChevronDown size={16} />
    </label>
  );
}
export default function App() {
  const [page, setPage] = useState("home"),
    [id, setId] = useState<Scenario>("winter-disruption"),
    [route, setRoute] = useState(0),
    [all, setAll] = useState(false),
    [retry, setRetry] = useState(0);
  function go(p: string) {
    setPage(p);
    window.scrollTo(0, 0);
  }
  function run(n: Scenario) {
    setId(n);
    setRoute(0);
    go("result");
  }
  function section(s: string) {
    go("home");
    requestAnimationFrame(() => document.getElementById(s)?.scrollIntoView());
  }
  useEffect(() => {
    document.title = "FogBridge • Rail connection planner";
  }, []);
  return (
    <div id="fb">
      <header>
        <div className="wrap row">
          <button className="brand" onClick={() => go("home")}>
            <i>
              <TrainFront />
            </i>
            FogBridge
          </button>
          <nav>
            <button onClick={() => go("history")}>Predict delay</button>
            <button
              className={page === "home" ? "active" : ""}
              onClick={() => go("home")}
            >
              Plan my journey
            </button>
            <button
              onClick={() => {
                setAll(true);
                section("library");
              }}
            >
              Examples
            </button>
            <button onClick={() => section("guide")}>How it works</button>
          </nav>
          <button
            className="pill"
            onClick={() => {
              setRoute(route || 1);
              go("local");
            }}
          >
            <SlidersHorizontal size={16} /> Try different delays
          </button>
        </div>
      </header>
      {page === "history" ? (
        <History back={() => go("home")} />
      ) : page === "home" ? (
        <main>
          <section className="sky">
            <Valley />
            <div className="wrap intro">
              <div className="badge">
                <FlaskConical size={14} />
                {preview ? "Offline preview" : "Simulation mode"} · 16 scenarios
              </div>
              <h1>
                Will you make your <em>connection?</em>
              </h1>
              <p>
                Check your transfer time, spot disruptions and find another
                train.
              </p>
              <div className="planner">
                {[MapPin, GitFork, TrainFront].map((Icon, i) => (
                  <label key={i}>
                    <Icon />
                    <span>
                      {["From", "Change at", "To"][i]}
                      <select
                        aria-label={["From", "Change at", "To"][i]}
                        value={route}
                        onChange={(e) => setRoute(+e.target.value)}
                      >
                        {routes.map((r, j) => (
                          <option key={j} value={j}>
                            {r[i]}
                          </option>
                        ))}
                      </select>
                    </span>
                    <ChevronDown size={15} />
                  </label>
                ))}
                {route === 0 ? (
                  <Pick id={id} onPick={setId} />
                ) : (
                  <div className="localTag">
                    <SlidersHorizontal />
                    Local sliders
                  </div>
                )}
                <button
                  className="cta"
                  onClick={() => (route ? go("local") : run(id))}
                >
                  <Search size={19} />
                  {route ? "Simulate" : "Check connection"}
                </button>
              </div>
              <small>
                Demo journeys only. Choosing a station updates the whole route.
              </small>
            </div>
          </section>
          <section className="wrap library" id="library">
            <button
              className="cta"
              style={{ marginBottom: 24 }}
              onClick={() => go("history")}
            >
              Plan with historical data <ArrowRight size={18} />
            </button>
            <div className="row">
              <h2>Explore scenarios</h2>
              <button className="link" onClick={() => setAll(!all)}>
                {all ? "Show fewer" : "View all 16"}{" "}
                {all ? <X size={18} /> : <ArrowRight size={18} />}
              </button>
            </div>
            <div className="cards">
              {names.slice(0, all ? 16 : 4).map((n, i) => {
                const Icon = icons[i % 6] ?? Route;
                return (
                  <button
                    className={"tile t" + (i % 4)}
                    key={n}
                    onClick={() => run(n)}
                  >
                    <div className="row">
                      <i>
                        <Icon />
                      </i>
                      <ArrowUpRight size={19} />
                    </div>
                    <b>{cases[n]}</b>
                    <small>{notes[i]}</small>
                  </button>
                );
              })}
            </div>
          </section>
          <section className="wrap guide" id="guide">
            <div>
              <h2>How it works</h2>
              <p>
                Example journeys are fictional. Historical estimates use past records. Check official railway updates
                before travelling.
              </p>
            </div>
            {[
              [
                "Choose a journey",
                "The first route uses all 16 scenarios. The other two let you adjust delays yourself.",
              ],
              [
                "Check the transfer",
                "We subtract walking time from the gap between trains. A cancellation can block even a comfortable transfer.",
              ],
              [
                "Compare your options",
                "Review later departures and check any diverted services. Seats are always unconfirmed.",
              ],
            ].map(([title, body], i) => (
              <article key={title}>
                <strong>0{i + 1}</strong>
                <h3>{title}</h3>
                <p>{body}</p>
              </article>
            ))}
          </section>
        </main>
      ) : (
        <main className="wrap screen">
          <div className="row tools">
            <button className="link" onClick={() => go("home")}>
              <ArrowLeft size={18} /> Plan my journey
            </button>
            {page === "result" ? (
              <>
                <Pick id={id} onPick={setId} />
                <button
                  className="link"
                  aria-label="Reload"
                  onClick={() => setRetry(retry + 1)}
                >
                  <RotateCcw size={18} />
                </button>
              </>
            ) : null}
          </div>
          {page === "result" ? (
            <Results
              key={id + retry}
              id={id}
              retry={() => setRetry(retry + 1)}
            />
          ) : (
            <Simulator route={route} change={setRoute} />
          )}
        </main>
      )}
      <footer>
        <div className="wrap row">
          <strong>FogBridge</strong>
          <small>Research demo · Times in IST</small>
        </div>
      </footer>
    </div>
  );
}
