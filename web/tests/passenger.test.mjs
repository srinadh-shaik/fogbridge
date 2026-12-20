import { fileURLToPath } from "node:url";
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fetchAssessment, scenarios } from "../src/api/backend.ts";
const fixtures = JSON.parse(
  readFileSync(new URL("./scenarios.json", import.meta.url), "utf8"),
);
test("all backend scenarios have selectable identifiers", () =>
  assert.deepEqual([...scenarios].sort(), Object.keys(fixtures).sort()));
for (const [id, report] of Object.entries(fixtures)) {
  test(id, async (t) => {
    t.mock.method(globalThis, "fetch", async (url, init) => {
      assert.equal(url, "/api/v1/assessments");
      assert.equal(init.method, "POST");
      assert.equal(new Headers(init.headers).has("x-amz-content-sha256"), false);
      assert.deepEqual(JSON.parse(init.body), {
        mode: "simulation",
        scenario: id,
      });
      return Response.json(report);
    });
    assert.deepEqual(await fetchAssessment(id), report);
  });
}
for (const [name, reply, expected] of [
  [
    "expired session",
    () => new Response("Sign in again.", { status: 401 }),
    /^Error: Your session has expired\. Please sign in again\.$/,
  ],
  ["denied", () => new Response("Forbidden", { status: 403 }), /Access denied/],
  [
    "quota",
    () => new Response(null, { status: 429, headers: { "Retry-After": "12" } }),
    /12 seconds/,
  ],
  [
    "validation",
    () =>
      Response.json(
        {
          error: {
            code: "VALIDATION_ERROR",
            message: "Check route",
            request_id: "abc",
            fields: [{ message: "Invalid date" }],
          },
        },
        { status: 400 },
      ),
    /Invalid date.*abc/,
  ],
  ["server failure", () => new Response("failure", { status: 503 }), /503/],
  [
    "network",
    () => {
      throw new TypeError("offline");
    },
    /Cannot reach/,
  ],
  [
    "timeout",
    () => {
      throw new DOMException("timeout", "TimeoutError");
    },
    /timed out/,
  ],
  ["malformed", () => new Response("bad"), /Incomplete/],
  ["wrong scenario", () => Response.json(fixtures.tight), /mismatched/],
  [
    "invalid recovery",
    () => Response.json({ ...fixtures.comfortable, recovery: {} }),
    /Incomplete/,
  ],
  [
    "unexpected live",
    () => Response.json({ ...fixtures.comfortable, mode: "live" }),
    /Incomplete/,
  ],
])
  test(name, async (t) => {
    const f = t.mock.method(globalThis, "fetch", async () => reply());
    await assert.rejects(fetchAssessment("comfortable"), expected);
    assert.equal(f.mock.callCount(), 1);
  });
test("aborting a request does not retry", async (t) => {
  const controller = new AbortController();
  controller.abort();
  const f = t.mock.method(globalThis, "fetch", async (_, init) => {
    init.signal.throwIfAborted();
  });
  await assert.rejects(fetchAssessment("tight", controller.signal), {
    name: "AbortError",
  });
  assert.equal(f.mock.callCount(), 1);
});

async function checked(t, id, change) {
  const report = structuredClone(fixtures[id]);
  change(report);
  t.mock.method(globalThis, "fetch", async () => Response.json(report));
  return fetchAssessment(id);
}

for (const [label, change] of [
  [
    "diverted 00303 moved to recommended",
    (d) => d.recovery.recommended.push(d.recovery.requires_verification.pop()),
  ],
  [
    "unverified status in recommended",
    (d) =>
      (d.recovery.recommended[0].verification_status = "VERIFICATION_REQUIRED"),
  ],
  [
    "eligible status in provisional",
    (d) =>
      (d.recovery.requires_verification[0].verification_status = "ELIGIBLE"),
  ],
  [
    "missing provisional reasons",
    (d) => (d.recovery.requires_verification[0].verification_reasons = []),
  ],
  [
    "eligible but diverted",
    (d) => (d.recovery.recommended[0].verification_reasons = ["DIVERTED"]),
  ],
  [
    "unsupported seat promise",
    (d) => (d.recovery.recommended[0].seat_availability = "AVAILABLE"),
  ],
  [
    "missing scheduled arrival",
    (d) => delete d.recovery.requires_verification[0].arrival_scheduled_at,
  ],
  [
    "invalid event source",
    (d) => (d.recovery.recommended[0].departure_source = "live-ish"),
  ],
  [
    "reversed estimates",
    (d) => (d.recovery.recommended[0].arrival_estimated_at = d.observed_at),
  ],
  [
    "invalid margin",
    (d) => (d.recovery.recommended[0].remaining_margin_minutes = null),
  ],
  ["missing origin date", (d) => delete d.recovery.recommended[0].origin_date],
  [
    "impossible calendar day",
    (d) => (d.journey.incoming.boarding_date = "2026-02-30"),
  ],
  [
    "wrong boarding day",
    (d) => (d.journey.onward.boarding_date = "2026-01-11"),
  ],
  ["missing timezone", (d) => (d.observed_at = "2026-01-10T08:00:00")],
  ["invalid timing outcome", (d) => (d.connection.timing_outcome = "SAFE")],
  [
    "inconsistent verification flag",
    (d) => (d.connection.verification_required = true),
  ],
  [
    "null timing on resolved journey",
    (d) => (d.connection.ready_estimated_at = null),
  ],
  ["absent nullable time", (d) => delete d.data_quality.bulletin_observed_at],
  ["wrong freshness type", (d) => (d.data_quality.incoming_fresh = "true")],
  ["invalid disruption", (d) => (d.disruptions.incoming = null)],
  ["unknown object in alert list", (d) => (d.disruptions.onward.kinds = [{}])],
  ["null alternative", (d) => (d.recovery.recommended = [null])],
  ["bad paired history", (d) => (d.historical.paired.zero_margins = 22)],
  ["negative visibility", (d) => (d.weather.visibility_metres = -1)],
  ["malformed weather object", (d) => (d.weather.fog_indication = {})],
  ["malformed advisory", (d) => (d.historical.advisory = {})],
])
  test("rejects " + label, async (t) => {
    await assert.rejects(
      checked(t, "diverted-alternative", change),
      /Incomplete or mismatched assessment/,
    );
  });

// Render the production components through Vite's JSX transform without a browser or a port.
test("passenger presentation", async (t) => {
  const { createServer } = await import("vite");
  const { createElement } = await import("react");
  const { renderToStaticMarkup } = await import("react-dom/server");
  const server = await createServer({
    configFile: false,
    root: fileURLToPath(new URL("../", import.meta.url)),
    oxc: { jsx: { runtime: "automatic" } },
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  t.after(() => server.close());
  const { AssessmentReport, AssessmentView } = await server.ssrLoadModule(
    "/src/fog/Results.tsx",
  );
  const client = await server.ssrLoadModule("/src/api/backend.ts");
  const view = (result) =>
    renderToStaticMarkup(
      createElement(AssessmentView, { id: "comfortable", result, retry() {} }),
    );
  await t.test("expired session replaces the assessment with a manual same-origin sign-in", async (t) => {
    assert.match(view(fixtures.comfortable), /Connection decision/);
    const fetch = t.mock.method(globalThis, "fetch", async () =>
      Response.json(
        { error: { message: "Untrusted", request_id: "ignored" } },
        { status: 401, headers: { Location: "https://other.invalid" } },
      ),
    );
    const result = await client.fetchAssessment("comfortable").catch((e) => e);
    assert.ok(result instanceof client.SessionExpiredError);
    const html = view(result);
    assert.match(html, /Your session has expired\. Please sign in again\./);
    assert.match(html, /href="\/">Sign in again<\/a>/);
    assert.doesNotMatch(html, /Connection decision|Retry|other\.invalid|Untrusted|ignored/);
    assert.equal(fetch.mock.callCount(), 1);
  });
  for (const status of [403, 429]) {
    await t.test(`HTTP ${status} keeps retry without a sign-in link`, async (t) => {
      t.mock.method(globalThis, "fetch", async () => new Response(null, { status }));
      const result = await client.fetchAssessment("comfortable").catch((e) => e);
      assert.match(view(result), /Retry/);
      assert.doesNotMatch(view(result), /Sign in again|session has expired/);
    });
  }
  const render = async (t, id, change = () => {}) =>
    renderToStaticMarkup(
      createElement(AssessmentReport, {
        id,
        data: await checked(t, id, change),
      }),
    );
  for (const id of ["partial-cancellation", "stale-live"])
    await t.test(id + " prioritizes verification", async (t) => {
      const html = await render(t, id);
      assert.match(html, /<h2>Verification required<\/h2>.*Timing risk: Low/s);
      assert.doesNotMatch(html, /Low risk|You have time to change/);
    });
  await t.test("additional null summary is ignored", async (t) => {
    const html = await render(
      t,
      "comfortable",
      (d) => (d.disruptions.summary = null),
    );
    assert.match(html, /Incoming/);
    assert.match(html, /Onward/);
    assert.doesNotMatch(html, />Summary</);
  });
  await t.test("diversion needs verification", async (t) => {
    const html = await render(t, "diverted-alternative");
    assert.match(html, /Train 00303<\/b><strong>Verify first/);
    assert.match(html, /Train 00404<\/b><strong>Recommended/);
  });
  await t.test("fog remains visible without a reading", async (t) => {
    const html = await render(t, "severe-fog", (d) => {
      d.weather.visibility_metres = null;
      d.weather.visibility_category = "UNKNOWN";
      d.weather.advisory = "Fog is forecast.";
    });
    assert.match(html, /Fog indicated.*Visibility unavailable/s);
    assert.doesNotMatch(html, /Forecast unavailable/);
  });
  await t.test("zero visibility is a measurement", async (t) => {
    assert.match(
      await render(t, "severe-fog", (d) => (d.weather.visibility_metres = 0)),
      />0 m visibility</,
    );
  });
  await t.test("unavailable forecast", async (t) => {
    assert.match(
      await render(t, "weather-unavailable"),
      /Forecast unavailable/,
    );
  });
});

test("hosted build hashes exactly the body sent to CloudFront", async (t) => {
  const { createHash } = await import("node:crypto");
  const { createServer } = await import("vite");
  const vite = await createServer({
    configFile: false,
    root: fileURLToPath(new URL("../", import.meta.url)),
    define: { "import.meta.env.VITE_DEMO_OAC": JSON.stringify("true") },
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  t.after(() => vite.close());
  const hosted = await vite.ssrLoadModule("/src/api/backend.ts");
  t.mock.method(globalThis, "fetch", async (url, init) => {
    assert.equal(url, "/api/v1/assessments");
    const headers = new Headers(init.headers);
    assert.equal(headers.get("x-amz-content-sha256"),
      createHash("sha256").update(init.body).digest("hex"));
    assert.equal(headers.has("authorization"), false);
    assert.equal(headers.has("x-amz-security-token"), false);
    return Response.json(fixtures.tight);
  });
  assert.deepEqual(await hosted.fetchAssessment("tight"), fixtures.tight);
});
