import { test } from "node:test";
import assert from "node:assert/strict";
import { retryAfterMs, retryTransientRead, UpstreamReadError } from "../src/read-retry.ts";
import { FactoryError } from "../src/factory.ts";

const fast = { sleep: async () => {} };

test("transient reads recover within the retry limit and a definite answer is not retried", async () => {
 let n = 0;
 assert.equal(await retryTransientRead(async () => { if (n++ < 2) throw new FactoryError(429, {}, "GET /x"); return "ok"; }, fast), "ok");
 assert.equal(n, 3);
 n = 0;
 await assert.rejects(retryTransientRead(async () => { n++; throw new FactoryError(503, {}, "GET /x"); }, fast), /503/);
 assert.equal(n, 3);
 for (const status of [400, 403, 404, 409]) {
  n = 0;
  await assert.rejects(retryTransientRead(async () => { n++; throw new FactoryError(status, {}, "GET /x"); }, fast));
  assert.equal(n, 1, String(status));
 }
 n = 0;
 await assert.rejects(retryTransientRead(async () => { n++; throw new SyntaxError("bad body"); }, fast));
 assert.equal(n, 1);
 n = 0;
 assert.equal(await retryTransientRead(async () => { if (n++ < 1) throw new TypeError("fetch failed"); return "ok"; }, fast), "ok");
 // workerd reports a lost connection as a plain Error with no status.
 n = 0;
 assert.equal(await retryTransientRead(async () => { if (n++ < 1) throw new Error("Network connection lost."); return "ok"; }, fast), "ok");
});

test("Retry-After is honored inside the budget and a wait that cannot fit fails closed at once", async () => {
 const waits: number[] = [];
 let n = 0;
 await retryTransientRead(async () => { if (n++ < 1) throw new UpstreamReadError("busy", 429, "1"); return 1; },
  { sleep: async (ms) => { waits.push(ms); } });
 assert.ok(waits[0] >= 1000 && waits[0] < 1200, String(waits));
 n = 0;
 await assert.rejects(retryTransientRead(async () => { n++; throw new UpstreamReadError("busy", 429, "60"); }, fast), /busy/);
 assert.equal(n, 1);
 assert.ok(Number.isNaN(retryAfterMs(null)));
 assert.equal(retryAfterMs("2"), 2000);
});
