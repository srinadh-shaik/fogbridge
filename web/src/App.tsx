import { lazy, Suspense } from "react";

const research =
  import.meta.env.VITE_RESEARCH_MODE === "true" ||
  (import.meta.env.DEV && import.meta.env.VITE_RESEARCH_MODE !== "false");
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
  Menu,
  ArrowLeft,
  FlaskConical,
  RotateCcw,
  Search,
  X,
} from "lucide-react";
import Valley from "./fog/Valley";
import Results from "./fog/Results";

import { cases, names, routes, type Scenario } from "./fog/model";
import "./fog/style.css";
import "./fog/passenger.css";
import "./fog/finish.css";

const History = research ? lazy(() => import("./fog/History")) : null;
const Simulator = research ? lazy(() => import("./fog/Simulator")) : null;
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
  const [menu, show] = useState(false);
  function go(p: string) {
    show(false);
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
          <button
            type="button"
            className="navToggle"
            aria-expanded={menu}
            aria-controls="mainNav"
            aria-label={menu ? "Close menu" : "Open menu"}
            onClick={() => show(!menu)}
          >
            {menu ? <X /> : <Menu />}
          </button>
          <nav
            id="mainNav"
            aria-label="Main navigation"
            data-open={menu}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                show(false);
                document
                  .querySelector<HTMLButtonElement>(".navToggle")
                  ?.focus();
              }
            }}
          >
            <button
              className={page === "home" || page === "result" ? "active" : ""}
              onClick={() => go("home")}
            >
              Passenger planner
            </button>
            <button
              onClick={() => {
                setAll(true);
                section("library");
              }}
            >
              Scenarios
            </button>
            <button onClick={() => section("guide")}>How it works</button>
            {import.meta.env?.VITE_DEMO_OAC === "true" && <a href="/logout">Sign out</a>}
            {research && (
              <button
                className={
                  page === "history" || page === "local" ? "active" : ""
                }
                onClick={() => go("history")}
              >
                <FlaskConical size={16} />
                Research
              </button>
            )}
          </nav>
        </div>
      </header>
      <Suspense
        fallback={
          <main className="wrap screen" role="status">
            Opening workspace…
          </main>
        }
      >
        {History && page === "history" ? (
          <>
            <div className="labBar">
              <div className="wrap">
                <div>
                  <strong>Research mode</strong>
                  <span>Experimental estimates · Past journeys only</span>
                </div>
                <button
                  onClick={() => {
                    setRoute(1);
                    go("local");
                  }}
                >
                  <SlidersHorizontal size={17} />
                  Delay simulator
                </button>
              </div>
            </div>
            <History back={() => go("home")} />
          </>
        ) : page === "home" ? (
          <main>
            <section className="sky">
              <Valley />
              <div className="wrap intro">
                <div className="badge">
                  <FlaskConical size={14} />
                  Passenger simulation · 16 scenarios
                </div>
                <h1>
                  Will you make your <em>connection?</em>
                </h1>
                <p>
                  See how much time you have to change trains and what to do if you’re late.
                </p>
                <div className="planner">
                  {[MapPin, GitFork, TrainFront].map((Icon, i) => (
                    <div key={i} className="station">
                      <Icon size={19} />
                      <div>
                        <small>{["From", "Change at", "To"][i]}</small>
                        <b>{routes[0]![i]}</b>
                      </div>
                    </div>
                  ))}
                  <Pick id={id} onPick={setId} />
                  <button className="cta" onClick={() => run(id)}>
                    <Search size={18} />
                    Check connection
                  </button>
                </div>
                <small>
                  Fictional journey · Pick a scenario to see what changes.
                </small>
              </div>
            </section>
            <section className="wrap library" id="library">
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
            {research && <section className="wrap researchDoor">
              <div><h2>Looking for a real route?</h2><p>Explore recorded journeys by station and compare up to three connections. Past schedules only.</p></div>
              <button className="cta" onClick={()=>go("history")}>Explore past journeys <ArrowRight size={18}/></button>
            </section>}
            <section className="wrap guide" id="guide">
              <div>
                <h2>How it works</h2>
                <p>
                  All journeys are fictional. Check official railway updates
                  before travelling.
                </p>
              </div>
              {[
                [
                  "Choose a journey",
                  "Choose a scenario to see how a delay, cancellation or diversion affects the same journey.",
                ],
                [
                  "Check the transfer",
                  "Check whether both trains can be used before looking at the time between them.",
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
              <>
                <button className="link" onClick={() => go("history")}>
                  Back to research
                </button>
                {Simulator && <Simulator route={route} change={setRoute} />}
              </>
            )}
          </main>
        )}
      </Suspense>
      <details className="wrap trust"><summary>About FogBridge · Data and privacy</summary>
        <p>FogBridge is an independent research project. Passenger examples use simulated train times, disruptions and weather. This site cannot book tickets or confirm live departures.</p>
        {research && <p>Research uses past railway records. Saved searches and recent stations stay in this browser. Weather lookups may send station coordinates and dates to Open-Meteo. Estimates can be wrong.</p>}
        </details>
      <footer>
        <div className="wrap row">
          <strong>FogBridge</strong>
          <small>
            {page === "history" || page === "local"
              ? "Experimental research"
              : "Passenger simulation"}{" "}
            · Times in IST
          </small>
        </div>
      </footer>
    </div>
  );
}
