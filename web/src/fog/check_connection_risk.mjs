import assert from "node:assert/strict";
import { assessConnection } from "./riskAssessment.ts";
const good = {
  available: true,
  visibility: 10600,
  fog: "NOT_INDICATED",
  category: "GOOD",
};
const fog = { ...good, visibility: 150, fog: "FOG" };
const history = { history_runs: 49, p90_delay: 15.4, stress_margin: 31.6 };
assert.equal(assessConnection(5, history, good).status, "Tight connection");
assert.equal(assessConnection(-1, history, good).tone, "red");
assert.equal(assessConnection(0, history, good).status, "No time to spare");
assert.equal(assessConnection(30, history, fog).status, "Weather caution");
assert.equal(assessConnection(30, history, fog).recovery, true);
assert.equal(assessConnection(30, history, null).tone, "neutral");
assert.equal(
  assessConnection(30, history, { ...good, visibility: 0 }).warning,
  true,
);
assert.equal(
  assessConnection(
    30,
    { history_runs: 5, stress_margin: 60, p90_delay: 0 },
    good,
  ).history,
  false,
);
assert.equal(assessConnection(undefined, history, fog).recovery, false);
assert.equal(
  assessConnection(30, { ...history, stress_margin: -3 }, good).status,
  "Historical delay caution",
);
assert.equal(assessConnection(30, history, good).tone, "green");
console.log("Connection assessment checks passed");
