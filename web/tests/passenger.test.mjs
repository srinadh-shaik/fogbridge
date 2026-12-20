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
