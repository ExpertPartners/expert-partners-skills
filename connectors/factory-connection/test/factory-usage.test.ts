import assert from "node:assert/strict";
import { test } from "node:test";
import { FactoryError, type Factory } from "../src/factory.ts";
import { getFactoryUsageLimits } from "../src/factory-usage.ts";
import { handleHubApi } from "../src/hub-api.ts";

const inactive = { usedPercent: 0, windowEnd: null, secondsRemaining: null };
const week = { usedPercent: 100, windowEnd: "2027-01-02T00:00:00Z", secondsRemaining: 500 };
const pool = { fiveHour: inactive, weekly: week, monthly: { ...inactive, unlimited: true } };
const active = {
	usesTokenRateLimitsBilling: true,
	hasActiveSubscription: true,
	canManageOverage: true,
	limits: { standard: pool, core: pool },
	extraUsageBalanceCents: 0,
};

test("reads a fixed GET and keeps exhaustion, zero balance and unlimited distinct", async (t) => {
	const call = t.mock.fn(async (..._args: Parameters<Factory["call"]>) => active);
	const r = await getFactoryUsageLimits({ call });
	assert.equal(call.mock.callCount(), 1);
	const [method, path, options] = call.mock.calls[0].arguments;
	assert.equal(method, "GET");
	assert.equal(path, "/api/billing/limits");
	assert.equal(options?.redirect, "manual");
	assert.equal(options?.signal?.aborted, false);
	assert.ok(r.ok);
	assert.equal(r.result.standard?.weekly.remainingPercent, 0);
	assert.equal(r.result.standard?.weekly.resetAt, week.windowEnd);
	assert.equal(r.result.standard?.fiveHour.remainingPercent, 100);
	assert.equal(r.result.standard?.monthly.unlimited, true);
	assert.equal(r.result.standard?.monthly.remainingPercent, null);
	assert.equal(r.result.extraUsageBalanceCents, 0);
	assert.ok(Number.isFinite(Date.parse(r.result.observedAt)));
});

test("keeps an unavailable pool and restricted prepaid balance nullable", async () => {
	const r = await getFactoryUsageLimits({ call: async () => ({
		usesTokenRateLimitsBilling: false, hasActiveSubscription: true, canManageOverage: false,
	}) });
	assert.ok(r.ok);
	assert.equal(r.result.standard, null);
	assert.equal(r.result.core, null);
	assert.equal(r.result.extraUsageBalanceCents, null);
	const restricted = await getFactoryUsageLimits({ call: async () => ({ ...active, canManageOverage: false }) });
	assert.ok(restricted.ok);
	assert.equal(restricted.result.extraUsageBalanceCents, null);
});

test("rejects a malformed provider response and suppresses provider error bodies", async () => {
	const malformed = await getFactoryUsageLimits({ call: async () => ({ ...active, limits: undefined }) });
	assert.equal(malformed.ok, false);
	const refused = await getFactoryUsageLimits({ call: async () => {
		throw new FactoryError(403, { privateDetail: "provider diagnostic" }, "GET /api/billing/limits");
	} });
	assert.deepEqual(refused, { ok: false, result: { error: "Factory usage is unavailable.", upstreamStatus: 403 } });
});

test("the Hub bearer cannot discover or call the founder OAuth capacity tool", async () => {
	const env = { HUB_API_TOKEN: "test-hub-token", FACTORY_API_KEY: "test-factory-key" };
	const headers = { Authorization: "Bearer test-hub-token" };
	const list = await handleHubApi(new Request("https://test.invalid/api/tools", { headers }), env);
	assert.equal(list.status, 200);
	assert.equal((await list.text()).includes("get_factory_usage_limits"), false);
	const call = await handleHubApi(new Request("https://test.invalid/api/tools/get_factory_usage_limits", {
		method: "POST", headers, body: "{}",
	}), env);
	assert.equal(call.status, 404);
});
