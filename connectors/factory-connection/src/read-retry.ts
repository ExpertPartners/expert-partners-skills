// Bounded recovery for READ-ONLY upstream calls (preflight evidence, recipient verification,
// receipt checks). Never wrap a write with this: a Factory POST is submitted once and its
// uncertain outcome is reconciled by reading the recipient, never by sending again.

const TRANSIENT_STATUSES = new Set([429, 502, 503, 504]);

/** Milliseconds a Retry-After header asks for, or NaN when absent or unparseable. */
export function retryAfterMs(header: string | null | undefined): number {
	const value = header?.trim();
	if (!value) return NaN;
	return /^\d+$/.test(value) ? Number(value) * 1000 : Date.parse(value) - Date.now();
}

/** An error from a read that carries the upstream status and Retry-After, if any. */
export class UpstreamReadError extends Error {
	status: number;
	retryAfter: string | null;
	constructor(message: string, status: number, retryAfter: string | null = null) {
		super(message);
		this.status = status;
		this.retryAfter = retryAfter;
	}
}

type Transient = { status?: number; retryAfter?: string | null };

/** A throttle, an upstream gateway failure or a dropped connection is worth another read. A
 * connection lost under workerd is a plain Error with no status, so any status-less failure is
 * retried except a malformed body (SyntaxError). A definite answer (403, 404) is not retried. */
function transient(error: unknown): error is Transient {
	if (!(error instanceof Error) || error instanceof SyntaxError) return false;
	const { status } = error as Transient;
	return status === undefined || TRANSIENT_STATUSES.has(status);
}

/** Run a read, retrying only transient failures: up to `retries` more attempts inside one
 * overall time budget, honoring Retry-After. A wait that cannot fit the budget fails now,
 * closed, with the original error, so ownership is never assumed while verification is down. */
export async function retryTransientRead<T>(
	attempt: () => Promise<T>,
	options: { retries?: number; budgetMs?: number; sleep?: (ms: number) => Promise<void> } = {},
): Promise<T> {
	const retries = options.retries ?? 2;
	const deadline = Date.now() + (options.budgetMs ?? 2200);
	const sleep = options.sleep ?? ((ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)));
	for (let n = 0; ; n++) {
		try {
			return await attempt();
		} catch (error) {
			if (n >= retries || !transient(error)) throw error;
			const asked = retryAfterMs(error.retryAfter);
			const delay = Math.max(200 * 2 ** n, Number.isFinite(asked) ? asked : 0) + Math.floor(Math.random() * 100);
			if (Date.now() + delay > deadline) throw error;
			await sleep(delay);
		}
	}
}
