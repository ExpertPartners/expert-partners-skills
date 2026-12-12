import { z } from "zod";
import { FactoryError, type Factory } from "./factory.ts";
import { retryTransientRead } from "./read-retry.ts";

const windowSchema = z.object({
	usedPercent: z.number().int().min(0).max(100),
	windowEnd: z.iso.datetime({ offset: true }).nullable(),
	secondsRemaining: z.number().int().positive().nullable(),
	unlimited: z.literal(true).optional(),
});
const poolSchema = z.object({ fiveHour: windowSchema, weekly: windowSchema, monthly: windowSchema });
const usageSchema = z.object({
	usesTokenRateLimitsBilling: z.boolean(),
	hasActiveSubscription: z.boolean(),
	limits: z.object({ standard: poolSchema, core: poolSchema }).optional(),
	canManageOverage: z.boolean(),
	extraUsageBalanceCents: z.number().int().optional(),
});

function remainingWindow({ usedPercent, unlimited, windowEnd, secondsRemaining }: z.infer<typeof windowSchema>) {
	return { usedPercent, remainingPercent: unlimited ? null : 100 - usedPercent,
		unlimited: unlimited === true, resetAt: windowEnd, secondsUntilReset: secondsRemaining };
}

function remainingPool({ fiveHour, weekly, monthly }: z.infer<typeof poolSchema>) {
	return { fiveHour: remainingWindow(fiveHour), weekly: remainingWindow(weekly), monthly: remainingWindow(monthly) };
}

export async function getFactoryUsageLimits(factory: { call: (...args: Parameters<Factory["call"]>) => Promise<unknown> }) {
	try {
		const signal = AbortSignal.timeout(5000);
		const response = await retryTransientRead(() => factory.call("GET", "/api/billing/limits", { redirect: "manual", signal }));
		const parsed = usageSchema.safeParse(response);
		if (!parsed.success || parsed.data.usesTokenRateLimitsBilling !== Boolean(parsed.data.limits)) {
			return { ok: false as const, result: { error: "Factory returned an unsupported usage response." } };
		}
		const { limits, hasActiveSubscription, canManageOverage, extraUsageBalanceCents } = parsed.data;
		return { ok: true as const, result: {
			source: "Factory Organization Management API",
			observedAt: new Date().toISOString(),
			allowanceScope: "Factory API principal on Teams, organization on other paid tiers",
			hasActiveSubscription,
			standard: limits ? remainingPool(limits.standard) : null,
			core: limits ? remainingPool(limits.core) : null,
			extraUsageBalanceCents: limits && canManageOverage ? extraUsageBalanceCents ?? null : null,
		} };
	} catch (error) {
		return { ok: false as const, result: { error: "Factory usage is unavailable.",
			...(error instanceof FactoryError ? { upstreamStatus: error.status } : {}),
		} };
	}
}
