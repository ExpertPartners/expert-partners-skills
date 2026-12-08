// One tool registry serves both the MCP connector (/mcp) and the Hub HTTP endpoint (/api/tools).
import { z } from "zod";
import { legacyIntent, postMessageQuarantine, validPolicy, workPreflight } from "./work-preflight.ts";
import { orderedWorkPolicy } from "./ordered-work-policy.ts";
import { retryTransientRead } from "./read-retry.ts";
import { HubHealthRefreshError, refreshHubSystemHealth, type HubHealthRefreshEnv } from "./hub-health-refresh.ts";
import {
	type Computer,
	Factory,
	FactoryError,
	isConversational,
	isOnline,
	listComputers,
	machineLabel,
	messageText,
	READINESS_BASE,
	resolveComputer,
	resolveMachine,
	sleep,
} from "./factory.ts";

export interface ToolEnv extends HubHealthRefreshEnv {
	FACTORY_API_KEY: string;
	AUTOMATION_WEBHOOKS?: string;
	GOOGLE_SA_KEY?: string;
	WORK_POLICY_LIVE?: string;
	OAUTH_KV?: { get(key: string, type: "json"): Promise<unknown> };
}

const workIntent = z.object({
 action: z.enum(["source_search", "replacement_build", "continue", "inspect", "escalate"]),
 capabilityId: z.string().min(1),
 outcome: z.string().min(1).optional(),
 evidence: z.array(z.string().url()).optional(),
 recommendation: z.string().optional(),
});

export interface ToolDef {
	name: string;
	description: string;
	schema: z.ZodObject<any>;
	readOnly?: boolean;
	run: (args: any, f: Factory, env: ToolEnv) => Promise<unknown>;
}

// Defaults set by Allison: Auto Model and High autonomy.
export const DEFAULT_SETTINGS = { model: "auto", autonomyLevel: "high", interactionMode: "auto" } as const;

const effort = z.enum(["none", "dynamic", "off", "minimal", "low", "medium", "high", "xhigh", "max"]);
const tag = z.object({ name: z.string().min(1), metadata: z.record(z.string(), z.string()).optional() });
const machine = z
	.string()
	.describe('Which Mac. "M2" (Ember M2, browser and visible work) or "M4" (Allison M4, invisible background only), a computer name, or a computer id.');

const computer = z
	.string()
	.describe('Any computer the Factory API returns, listed or unlisted: its id or name. "M2" and "M4" also work.');

const settingsShape = {
	model: z.string().optional().describe('Model id. Default "auto" (Auto Model / Factory Router).'),
	reasoningEffort: effort.optional(),
	interactionMode: z.enum(["auto", "spec", "agi", "mission"]).optional().describe('Default "auto". Use "spec" when architecture is unclear, "mission" for multi-feature work.'),
	autonomyLevel: z.enum(["off", "low", "medium", "high"]).optional().describe('Default "high".'),
	specModeModel: z.string().optional(),
	specModeReasoningEffort: effort.optional(),
	tags: z.array(tag).optional(),
	worktree: z
		.object({
			repoRoot: z.string(),
			branch: z.string().optional(),
			lifecycle: z.enum(["ephemeral", "persistent"]).optional(),
			path: z.string().optional(),
			parentWorktreePath: z.string().optional(),
			setupProfileId: z.string().optional(),
		})
		.optional(),
	enabledToolIds: z.array(z.string()).optional(),
	disabledToolIds: z.array(z.string()).optional(),
	restrictToolIds: z.array(z.string()).optional(),
	compactionModel: z.string().optional(),
	compactionThresholdCheckEnabled: z.boolean().optional(),
};
const createOnly = {
	toolExecutionMode: z.enum(["direct_only", "script_only"]).optional(),
	allowSubagentsInScripts: z.boolean().optional(),
	systemPrompt: z.string().optional().describe("Appended to the Droid preset system prompt."),
};

const image = z.object({
	data: z.string().describe("Base64 data"),
	mediaType: z.enum(["image/jpeg", "image/png", "image/gif", "image/webp"]),
});
const file = z.object({
	kind: z.enum(["pdf", "text"]),
	data: z.string().describe("Base64 for pdf, plain text for text"),
	name: z.string().optional(),
});

const operationalHandoff = z.object({
	reference: z.string().uuid().describe("Unique correlation ID; keep it in the existing record for recovery"),
	recordUrl: z.string().refine(value => {
		let url: URL;
		try { url = new URL(value); } catch { return false; }
		if (url.hostname === "hub.expertpartners.com") {
			return /^#[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(url.hash) &&
				value === `https://hub.expertpartners.com/founder-messages${url.hash}`;
		}
		return url.protocol === "https:" && !url.username && !url.password && !url.port &&
			["docs.google.com", "drive.google.com", "github.com"].includes(url.hostname) &&
			url.pathname !== "/";
	}, "Link to an existing Drive or GitHub record, or the exact Hub founder relay request URL").url(),
	nextAction: z.string().trim().min(1).max(1000),
}).strict();

function handoffMessage(a: { text: string; handoff?: z.infer<typeof operationalHandoff> }) {
	if (!a.handoff) return a.text;
	const { reference, recordUrl, nextAction } = a.handoff;
	return [
		`Operational handoff ${reference}`,
		`Existing record: ${recordUrl}`,
		`Next action: ${nextAction}`,
		"Please acknowledge this reference in this recipient session, then record the actual outcome and any blocker in the existing record. Do not send raw operational detail to the founder unless requested.",
		"",
		a.text,
	].join("\n");
}

/** How far back a receipt check reads. Busy owners receive large hook-context user messages (a 100 message
 * page can be over 2 MB), so the window is the 100 newest user messages in pages of 25, within a 6 second
 * budget. A reference is unique and a legitimate retry is always recent. The window is stated, never claimed
 * to be unbounded. Running out of budget narrows the window; a failed read refuses to send. */
const RECEIPT_PAGE = 25;
const RECEIPT_PAGES = 4;
const RECEIPT_BUDGET_MS = 6000;

/** The recipient's stored copy of one handoff, found by its reference on the message's first line.
 * Read-only. A hit proves presence; a miss proves absence only inside the window above. */
async function findHandoffReceipt(f: Pick<Factory, "call">, sessionId: string, reference: string) {
	const marker = `Operational handoff ${reference}`;
	const deadline = Date.now() + RECEIPT_BUDGET_MS;
	let cursor: string | undefined;
	for (let page = 0; page < RECEIPT_PAGES && (page === 0 || Date.now() < deadline); page++) {
		const d = await retryTransientRead(() =>
			f.call<any>("GET", `/api/v0/sessions/${sessionId}/messages`, { query: { limit: RECEIPT_PAGE, role: "user", cursor } }));
		if (!Array.isArray(d?.messages)) throw new Error("Recipient history unavailable");
		for (const m of d.messages) {
			const text = messageText(m, 200000);
			if (text.split("\n")[0].trim() === marker) {
				return { messageId: typeof m.id === "string" ? m.id : undefined, text };
			}
		}
		const next = d.pagination?.nextCursor;
		if (d.pagination?.hasMore !== true || typeof next !== "string" || !next.trim() || next === cursor) break;
		cursor = next;
	}
}

/** One reference in flight at a time per Worker isolate. A synchronous claim, never an await on
 * another request's I/O. It narrows the overlap window; it cannot see another isolate. */
const inFlight = new Set<string>();

function handoffReceipt(status: string, a: { sessionId: string; handoff: z.infer<typeof operationalHandoff> }, messageId?: string) {
	return {
		status,
		acknowledgement: "unverified",
		outcome: "unverified",
		reference: a.handoff.reference,
		recordUrl: a.handoff.recordUrl,
		recipientUrl: `https://app.factory.ai/sessions/${a.sessionId}`,
		...(messageId ? { messageId } : {}),
	};
}

function messageBody(a: { text: string; images?: any[]; files?: any[]; computerId?: string; sender?: any }) {
	const body: any = { text: a.text };
	if (a.images?.length) body.images = a.images.map((i) => ({ type: "base64", data: i.data, mediaType: i.mediaType }));
	if (a.files?.length) {
		body.files = a.files.map((x) =>
			x.kind === "pdf"
				? { type: "base64", mediaType: "application/pdf", data: x.data, ...(x.name ? { name: x.name } : {}) }
				: { type: "text", mediaType: "text/plain", data: x.data, ...(x.name ? { name: x.name } : {}) },
		);
	}
	if (a.computerId) body.computerId = a.computerId;
	if (a.sender) body.sender = a.sender;
	return body;
}

function pickSettings(a: Record<string, unknown>, keys: string[]) {
	const out: Record<string, unknown> = {};
	for (const k of keys) if (a[k] !== undefined) out[k] = a[k];
	return out;
}

function compactMessages(msgs: any[], full: boolean) {
	return msgs
		.filter((m) => full || isConversational(m))
		.map((m) => ({
			id: m.id,
			role: m.role,
			at: new Date(m.createdAt).toISOString(),
			source: m.userMessageSource ?? undefined,
			sender: m.sender ?? undefined,
			text: messageText(m, full ? 20000 : 3000),
		}));
}

async function sessionsPage(f: Factory, limit = 100, cursor?: string, computerId?: string) {
	return f.call<any>("GET", "/api/v0/sessions", { query: { limit, cursor, computerId } });
}

async function recentSessions(f: Factory, pages: number) {
	const all: any[] = [];
	let cursor: string | undefined;
	for (let i = 0; i < pages; i++) {
		const d = await sessionsPage(f, 100, cursor);
		all.push(...(d.sessions ?? []));
		if (!d.pagination?.hasMore || !d.pagination?.nextCursor) break;
		cursor = d.pagination.nextCursor;
	}
	return all;
}

/** Workstream orchestrators and missions are parents whose children carry mission-v2 tags. */
async function childrenOf(f: Factory, id: string) {
	try {
		const d = await f.call<any>("GET", `/api/v0/sessions/${id}/children`, {
			query: { includeAttention: "true", includeUsage: "true" },
		});
		return (d.sessions ?? []) as any[];
	} catch {
		return [];
	}
}

function kindOf(children: any[]): "workstream-or-mission" | "has-subagents" | "single" {
	if (!children.length) return "single";
	const tags = children.flatMap((c) => (c.tags ?? []).map((t: any) => t.name));
	if (tags.includes("mission-v2")) return "workstream-or-mission";
	return "has-subagents";
}

async function lastAssistantText(f: Factory, id: string) {
	const d = await f.call<any>("GET", `/api/v0/sessions/${id}/messages`, { query: { limit: 30, role: "assistant" } });
	// The messages API returns the newest messages first.
	const last = (d.messages ?? []).find((m: any) => messageText(m));
	return last ? messageText(last, 6000) : "";
}

async function watch(f: Factory, id: string, waitSeconds: number) {
	const deadline = Date.now() + Math.min(Math.max(waitSeconds, 0), 290) * 1000;
	let s = await f.call<any>("GET", `/api/v0/sessions/${id}`);
	// Give a just-posted message a moment to flip the session to pending or running.
	if (s.status === "idle" && waitSeconds > 0) {
		await sleep(3000);
		s = await f.call<any>("GET", `/api/v0/sessions/${id}`);
	}
	while (s.status !== "idle" && Date.now() < deadline) {
		await sleep(5000);
		s = await f.call<any>("GET", `/api/v0/sessions/${id}`);
	}
	const done = s.status === "idle";
	let attention: unknown = null;
	if (!done && s.parent_session_id) {
		const sib = await childrenOf(f, s.parent_session_id);
		attention = sib.find((c) => c.sessionId === id)?.attention ?? null;
	}
	return {
		sessionId: id,
		title: s.title,
		status: s.status,
		done,
		messageCount: s.messageCount,
		attention,
		lastReply: done ? await lastAssistantText(f, id) : undefined,
		next: done ? undefined : "Still running. Call watch_session again with this sessionId.",
		link: `https://app.factory.ai/sessions/${id}`,
	};
}

/** A new session takes a moment to register on its Mac; the first message can 404 until then. */
async function postFirstMessage(f: Factory, sessionId: string, body: unknown) {
	for (let i = 0; ; i++) {
		try {
			return await f.call("POST", `/api/v0/sessions/${sessionId}/messages`, { body });
		} catch (e) {
			if (!(e instanceof FactoryError) || e.status !== 404 || i >= 7) throw e;
			await sleep(1500);
		}
	}
}

function webhooks(env: ToolEnv): Record<string, { url: string; secret: string; description?: string }> {
	if (!env.AUTOMATION_WEBHOOKS) return {};
	try {
		return JSON.parse(env.AUTOMATION_WEBHOOKS);
	} catch {
		return {};
	}
}

const id = z.string().describe("Session id");

export const TOOLS: ToolDef[] = [
	{
		name: "refresh_hub_system_health",
		description: "Refresh the Hub's six System health snapshots after saving the existing daily receipt. Uses a fixed destination and a server-held dedicated credential; accepts no inputs. One POST, no retries. A 409 means another refresh is running; timeout means uncertain, not safe to retry. Updated means stored, not healthy.",
		schema: z.object({}).strict(),
		run: (_a, _f, env) => refreshHubSystemHealth(env),
	},
	// ---------- Sessions API, all ten actions ----------
	{
		name: "list_sessions",
		description: "List Factory sessions, newest first, with cursor paging. Optionally only one machine.",
		readOnly: true,
		schema: z.object({
			limit: z.number().int().min(1).max(100).optional(),
			cursor: z.string().optional(),
			machine: machine.optional(),
		}),
		run: async (a, f) => {
			const computers = await listComputers(f, true);
			const c = a.machine ? await resolveComputer(f, a.machine) : undefined;
			const d = await sessionsPage(f, a.limit ?? 50, a.cursor, c?.id);
			return {
				sessions: (d.sessions ?? []).map((s: any) => ({
					...s,
					machine: machineLabel(computers, s.computerId),
					updated: new Date(s.updatedAt).toISOString(),
				})),
				pagination: d.pagination,
			};
		},
	},
	{
		name: "create_session",
		description:
			"Start a Factory session on a named Mac with full settings. Defaults are Auto Model and High autonomy. Bounded one-off jobs go to Claude Code or Codex, not here. Name every session 'Section - Mission' and put that name as the first line of firstMessage. Optional firstMessage sends the work right away.",
		schema: z.object({
			machine,
			cwd: z.string().optional().describe("Working directory on that Mac"),
			firstMessage: z.string().optional(),
			workIntent: workIntent.optional(),
			...settingsShape,
			...createOnly,
		}),
		run: async (a, f) => {
			const c = await resolveMachine(f, a.machine);
			const sessionSettings: any = {
				...DEFAULT_SETTINGS,
				...pickSettings(a, [...Object.keys(settingsShape), "toolExecutionMode", "allowSubagentsInScripts"]),
			};
			if (a.systemPrompt) sessionSettings.systemPrompt = { type: "preset", preset: "droid", append: a.systemPrompt };
			const s = await f.call<any>("POST", "/api/v0/sessions", {
				body: { computerId: c.id, ...(a.cwd ? { cwd: a.cwd } : {}), sessionSettings },
			});
			let message: unknown;
			if (a.firstMessage) {
				message = await postFirstMessage(f, s.sessionId, { text: a.firstMessage });
			}
			return { ...s, machine: c.name, settings: sessionSettings, message, link: `https://app.factory.ai/sessions/${s.sessionId}` };
		},
	},
	{
		name: "get_session",
		description: "Get one session with settings, artifacts (PRs, issues, pages) and credits.",
		readOnly: true,
		schema: z.object({ sessionId: id, computerId: z.string().optional() }),
		run: (a, f) => f.call("GET", `/api/v0/sessions/${a.sessionId}`, { query: { computerId: a.computerId } }),
	},
	{
		name: "update_session",
		description:
			"Change a session's settings, including tags and archivedAt. Allison archives sessions herself, so do not archive one unless she asks. archive=true sets archivedAt to now, archive=false clears it. Tested 2026-11-09, archivedAt set by API is stored by Factory but does not move the session to Archived in the Factory app.",
		schema: z.object({ sessionId: id, archive: z.boolean().optional(), archivedAt: z.string().optional(), ...settingsShape }),
		run: (a, f) => {
			const sessionSettings: any = pickSettings(a, [...Object.keys(settingsShape), "archivedAt"]);
			if (a.archive === true) sessionSettings.archivedAt = new Date().toISOString();
			if (a.archive === false) sessionSettings.archivedAt = "";
			return f.call("PATCH", `/api/v0/sessions/${a.sessionId}`, { body: { sessionSettings } });
		},
	},
	{
		name: "delete_session",
		description: "Permanently delete a session.",
		schema: z.object({ sessionId: id, computerId: z.string().optional() }),
		run: async (a, f) => {
			await f.call("DELETE", `/api/v0/sessions/${a.sessionId}`, { query: { computerId: a.computerId } });
			return { deleted: a.sessionId };
		},
	},
	{
		name: "list_children",
		description:
			"List the sessions a parent started (Workstream agents, mission agents, subagents) with what each waits on (attention) and usage.",
		readOnly: true,
		schema: z.object({
			sessionId: id,
			includeAttention: z.boolean().optional(),
			includeUsage: z.boolean().optional(),
			includeArtifacts: z.boolean().optional(),
		}),
		run: (a, f) =>
			f.call("GET", `/api/v0/sessions/${a.sessionId}/children`, {
				query: {
					includeAttention: String(a.includeAttention ?? true),
					includeUsage: String(a.includeUsage ?? true),
					includeArtifacts: String(a.includeArtifacts ?? false),
				},
			}),
	},
	{
		name: "interrupt_session",
		description: "Stop a running session's current turn. Safe if already idle.",
		schema: z.object({ sessionId: id }),
		run: (a, f) => f.call("POST", `/api/v0/sessions/${a.sessionId}/interrupt`),
	},
	{
		name: "read_messages",
		description:
			"Read one page of the exact recipient's history, newest first. Follow pagination.nextCursor with the same filters even when a page contains no readable turns. For a handoff, verify the stored receipt (get_message by returned ID when possible) and a distinct owner acknowledgement of the same reference. A page miss, failed read, or terminal page alone never proves non-delivery or permits resend. Default shows readable user and assistant turns; full=true includes tool calls, with longer text previews.",
		readOnly: true,
		schema: z.object({
			sessionId: id,
			limit: z.number().int().min(1).max(100).optional(),
			cursor: z.string().optional(),
			role: z.enum(["user", "assistant", "tool"]).optional(),
			full: z.boolean().optional(),
		}),
		run: async (a, f) => {
			const d = await f.call<any>("GET", `/api/v0/sessions/${a.sessionId}/messages`, {
				query: { limit: a.limit ?? 50, cursor: a.cursor, role: a.role },
			});
			const next = d.pagination?.nextCursor;
			const coverage = !Array.isArray(d.messages) ? "unknown"
				: d.pagination?.hasMore === true && typeof next === "string" && next.trim() && next !== a.cursor ? "more"
				: d.pagination?.hasMore === false && next === null ? "end_of_query"
				: "unknown";
			return { messages: compactMessages(d.messages ?? [], !!a.full), pagination: d.pagination, coverage };
		},
	},
	{
		name: "post_message",
		description:
			"Send to the exact existing owner. For operational work include a unique reference, existing record and next action. Submitted is not acknowledged or completed. Before calling an assignment undelivered or resending, check the exact recipient's paginated read_messages and existing record for the stored receipt and a distinct owner acknowledgement. Recover held work first. A handoff reference is sent once: after the first attempt settles, resending the same reference returns the stored copy (already_delivered), and a response lost after storage is reconciled to delivered_receipt_verified. Never resend with a new reference, and never send one reference concurrently.",
		schema: z.object({
			sessionId: id,
			text: z.string(),
			workIntent: workIntent.optional(),
			handoff: operationalHandoff.optional(),
			images: z.array(image).optional(),
			files: z.array(file).optional(),
			computerId: z.string().optional(),
		}),
		run: async (a, f) => {
			if (!a.handoff) return f.call("POST", `/api/v0/sessions/${a.sessionId}/messages`, { body: messageBody(a) });
			const result = await f.call("POST", `/api/v0/sessions/${a.sessionId}/messages`, {
				body: messageBody({ ...a, text: handoffMessage(a) }),
			});
			return handoffReceipt("submitted", { sessionId: a.sessionId, handoff: a.handoff }, typeof result?.messageId === "string" ? result.messageId : undefined);
		},
	},
	{
		name: "get_message",
		description: "Get one message by id.",
		readOnly: true,
		schema: z.object({ sessionId: id, messageId: z.string() }),
		run: (a, f) => f.call("GET", `/api/v0/sessions/${a.sessionId}/messages/${a.messageId}`),
	},

	// ---------- Helpers ----------
	{
		name: "start_and_watch",
		description:
			"Create a session on a Mac, send the work, and wait until it finishes. Name it on the first line as Section - Mission with an exact sidebar section, and ask it to end with Ready to archive (up to waitSeconds, default 45, max 290). Returns the final reply, or the sessionId to keep watching with watch_session. Defaults Auto Model and High autonomy.",
		schema: z.object({
			machine,
			message: z.string().describe("The full brief. First line is the session name, 'Section - Mission'."),
			workIntent: workIntent.optional(),
			cwd: z.string().optional(),
			waitSeconds: z.number().int().min(0).max(290).optional(),
			...settingsShape,
		}),
		run: async (a, f) => {
			const c = await resolveMachine(f, a.machine);
			if (!isOnline(c)) throw new Error(`${c.name} is offline or asleep. Factory cannot reach it, so nothing was started.`);
			const sessionSettings = { ...DEFAULT_SETTINGS, ...pickSettings(a, Object.keys(settingsShape)) };
			const s = await f.call<any>("POST", "/api/v0/sessions", {
				body: { computerId: c.id, ...(a.cwd ? { cwd: a.cwd } : {}), sessionSettings },
			});
			await postFirstMessage(f, s.sessionId, { text: a.message });
			return { machine: c.name, ...(await watch(f, s.sessionId, a.waitSeconds ?? 45)) };
		},
	},
	{
		name: "watch_session",
		description: "Wait for a session to finish (up to waitSeconds, default 45, max 290) and return its final reply.",
		readOnly: true,
		schema: z.object({ sessionId: id, waitSeconds: z.number().int().min(0).max(290).optional() }),
		run: (a, f) => watch(f, a.sessionId, a.waitSeconds ?? 45),
	},
	{
		name: "whats_running",
		description:
			"What every session is doing right now: running or pending sessions, sessions updated in the last N hours, which Mac each is on, whether each Mac is online, and Workstream or mission agents waiting on Allison.",
		readOnly: true,
		schema: z.object({ hours: z.number().min(1).max(168).optional() }),
		run: async (a, f) => {
			const since = Date.now() - (a.hours ?? 12) * 3600_000;
			const [computers, sessions] = await Promise.all([listComputers(f), recentSessions(f, 2)]);
			const recent = sessions.filter((s) => s.updatedAt >= since || s.status !== "idle");
			// Live status comes from the detail call; the list can lag.
			const detailed = await Promise.all(
				recent.slice(0, 25).map(async (s) => {
					try {
						return { ...s, ...(await f.call<any>("GET", `/api/v0/sessions/${s.sessionId}`)) };
					} catch {
						return s;
					}
				}),
			);
			const parents = await Promise.all(
				detailed.slice(0, 12).map(async (s) => ({ s, kids: await childrenOf(f, s.sessionId) })),
			);
			const waiting = parents.flatMap(({ s, kids }) =>
				kids.filter((k) => k.attention).map((k) => ({ parent: s.title, agent: k.title, sessionId: k.sessionId, attention: k.attention })),
			);
			return {
				machines: computers.map((c: Computer) => ({ name: machineLabel(computers, c.id), online: isOnline(c), lastSeen: c.lastSeenAt ? new Date(c.lastSeenAt).toISOString() : null })),
				active: detailed.filter((s) => s.status !== "idle").map((s) => ({ title: s.title, status: s.status, machine: machineLabel(computers, s.computerId), sessionId: s.sessionId })),
				recentlyUpdated: detailed.map((s) => ({
					title: s.title,
					status: s.status,
					machine: machineLabel(computers, s.computerId),
					updated: new Date(s.updatedAt).toISOString(),
					kind: kindOf(parents.find((p) => p.s.sessionId === s.sessionId)?.kids ?? []),
					sessionId: s.sessionId,
				})),
				waitingOnAllison: waiting,
			};
		},
	},
	{
		name: "find_owner",
		description:
			"Find the session or Workstream that already owns a mission before starting new work. Matches titles, marks Workstream orchestrators and missions, and returns each top match's recent assignments so you can tell a new assignment from a duplicate.",
		readOnly: true,
		schema: z.object({
			query: z.string().describe("Mission words, section name or program name"),
			pages: z.number().int().min(1).max(10).optional().describe("How many pages of 100 sessions to search, default 5"),
		}),
		run: async (a, f) => {
			const words = a.query.toLowerCase().split(/[^a-z0-9]+/).filter((w: string) => w.length > 2);
			const [computers, sessions] = await Promise.all([listComputers(f), recentSessions(f, a.pages ?? 5)]);
			const scored = sessions
				.map((s) => {
					const t = (s.title ?? "").toLowerCase();
					const hits = words.filter((w: string) => t.includes(w)).length;
					return { s, score: words.length ? hits / words.length : 0 };
				})
				.filter((x) => x.score > 0)
				.sort((x, y) => y.score - x.score || y.s.updatedAt - x.s.updatedAt)
				.slice(0, 8);
			const out = await Promise.all(
				scored.map(async ({ s, score }) => {
					const kids = await childrenOf(f, s.sessionId);
					const kind = kindOf(kids);
					let recentAssignments: unknown[] = [];
					if (score >= 0.5) {
						const d = await f.call<any>("GET", `/api/v0/sessions/${s.sessionId}/messages`, { query: { limit: 60, role: "user" } });
						recentAssignments = compactMessages(d.messages ?? [], false).slice(0, 5);
					}
					return {
						title: s.title,
						sessionId: s.sessionId,
						score: Math.round(score * 100) / 100,
						kind,
						agents: kids.map((k) => ({ title: k.title, status: k.status, attention: k.attention ?? null })),
						machine: machineLabel(computers, s.computerId),
						updated: new Date(s.updatedAt).toISOString(),
						recentAssignments,
						link: `https://app.factory.ai/sessions/${s.sessionId}`,
					};
				}),
			);
			return {
				matches: out,
				searched: sessions.length,
				hint: "kind workstream-or-mission means a Workstream orchestrator or mission that owns continuing work. Send new work for it there with post_message.",
			};
		},
	},

	// ---------- Computers ----------
	{
		name: "list_computers",
		description: "List Factory computers with online state.",
		readOnly: true,
		schema: z.object({ includeUnlisted: z.boolean().optional() }),
		run: async (a, f) => {
			const d = await f.call<any>("GET", "/api/v0/computers", { query: { includeUnlisted: a.includeUnlisted ? "true" : undefined } });
			const list: Computer[] = d.computers ?? [];
			return list.map((c) => ({ id: c.id, name: c.name, label: machineLabel(list, c.id), status: c.status, online: isOnline(c), providerType: c.providerType, lastSeenAt: c.lastSeenAt ? new Date(c.lastSeenAt).toISOString() : null, remoteUser: c.remoteUser }));
		},
	},
	{
		name: "get_computer",
		description: "Get one computer by id or name, including unlisted Factory cloud computers. M2 and M4 also work.",
		readOnly: true,
		schema: z.object({ machine: computer }),
		run: async (a, f) => f.call("GET", `/api/v0/computers/${(await resolveComputer(f, a.machine)).id}`),
	},
	{
		name: "computer_providers",
		description: "List providers available for new managed computers.",
		readOnly: true,
		schema: z.object({}),
		run: (_a, f) => f.call("GET", "/api/v0/computers/providers"),
	},
	{
		name: "computer_metrics",
		description: "CPU, memory and disk metrics for a Factory-managed computer. Not supported for Macs connected through Remote Control.",
		readOnly: true,
		schema: z.object({ machine: computer, start: z.string().optional() }),
		run: async (a, f) => f.call("GET", `/api/v0/computers/${(await resolveComputer(f, a.machine)).id}/metrics`, { query: { start: a.start } }),
	},
	{
		name: "create_computer",
		description: "Create a Factory-managed Droid Computer. Routine work does not need one, the Macs cover it.",
		schema: z.object({
			name: z.string(),
			provider: z.string().optional(),
			repos: z.array(z.string()).optional(),
			autoInstallDeps: z.boolean().optional(),
		}),
		run: (a, f) => f.call("POST", "/api/v0/computers", { body: a }),
	},
	{
		name: "update_computer",
		description: "Rename a computer or change its remote user.",
		schema: z.object({ machine: computer, name: z.string().optional(), remoteUser: z.string().optional() }),
		run: async (a, f) => {
			const c = await resolveComputer(f, a.machine);
			return f.call("PATCH", `/api/v0/computers/${c.id}`, { body: pickSettings(a, ["name", "remoteUser"]) });
		},
	},
	{
		name: "delete_computer",
		description: "Delete a computer registration.",
		schema: z.object({ machine: computer }),
		run: async (a, f) => f.call("DELETE", `/api/v0/computers/${(await resolveComputer(f, a.machine)).id}`),
	},
	{
		name: "refresh_computer",
		description: "Refresh a managed computer.",
		schema: z.object({ machine: computer }),
		run: async (a, f) => f.call("POST", `/api/v0/computers/${(await resolveComputer(f, a.machine)).id}/refresh`),
	},
	{
		name: "restart_computer",
		description: "Restart a managed computer.",
		schema: z.object({ machine: computer }),
		run: async (a, f) => f.call("POST", `/api/v0/computers/${(await resolveComputer(f, a.machine)).id}/restart`, { body: {} }),
	},
	{
		name: "retry_install_deps",
		description: "Retry the install-dependencies step on a managed computer.",
		schema: z.object({ machine: computer }),
		run: async (a, f) => f.call("POST", `/api/v0/computers/${(await resolveComputer(f, a.machine)).id}/install-deps`),
	},

	// ---------- CI Automations API ----------
	{ name: "ci_scan", description: "Scan repositories for Factory CI workflows.", readOnly: true, schema: z.object({}), run: (_a, f) => f.call("GET", "/api/v0/automations/ci/scan") },
	{ name: "ci_list_jobs", description: "List CI automation jobs.", readOnly: true, schema: z.object({}), run: (_a, f) => f.call("GET", "/api/v0/automations/ci/jobs") },
	{ name: "ci_list_repositories", description: "List CI-eligible repositories.", readOnly: true, schema: z.object({}), run: (_a, f) => f.call("GET", "/api/v0/automations/ci/repositories") },
	{ name: "ci_list_repository_owners", description: "List CI repository owners.", readOnly: true, schema: z.object({}), run: (_a, f) => f.call("GET", "/api/v0/automations/ci/repository-owners") },
	{ name: "ci_list_runs", description: "List GitHub Actions runs for CI automation workflows.", readOnly: true, schema: z.object({}), run: (_a, f) => f.call("GET", "/api/v0/automations/ci/runs") },
	{
		name: "ci_open_workflow_pr",
		description: "Open a pull request that creates, edits or deletes a Factory CI workflow. body is passed to POST /api/v0/automations/ci/edit as is.",
		schema: z.object({ body: z.record(z.string(), z.any()) }),
		run: (a, f) => f.call("POST", "/api/v0/automations/ci/edit", { body: a.body }),
	},

	// ---------- Webhook automation triggers ----------
	{
		name: "list_automation_webhooks",
		description: "List the Factory webhook automations this connection can trigger (names only, never secrets).",
		readOnly: true,
		schema: z.object({}),
		run: async (_a, _f, env) => Object.entries(webhooks(env)).map(([name, w]) => ({ name, description: w.description ?? "" })),
	},
	{
		name: "trigger_automation_webhook",
		description: "Start a Factory webhook automation run by name with a JSON payload. Factory answers 200 when accepted; the run itself shows in the automation's Events feed.",
		schema: z.object({ name: z.string(), payload: z.record(z.string(), z.any()).optional() }),
		run: async (a, _f, env) => {
			const w = webhooks(env)[a.name];
			if (!w) throw new Error(`No webhook automation named "${a.name}". Known: ${Object.keys(webhooks(env)).join(", ") || "none yet"}.`);
			const res = await fetch(w.url, {
				method: "POST",
				headers: { "Content-Type": "application/json", "X-Webhook-Secret": w.secret },
				body: JSON.stringify(a.payload ?? {}),
			});
			return { name: a.name, status: res.status, accepted: res.status === 200 };
		},
	},

	// ---------- Agent Readiness ----------
	{
		name: "list_readiness_reports",
		description: "List Agent Readiness reports for the organization's repositories, newest first.",
		readOnly: true,
		schema: z.object({ repoId: z.string().optional(), limit: z.number().int().min(1).max(100).optional(), startAfter: z.string().optional() }),
		run: (a, f) =>
			f.call("GET", "/api/organization/agent-readiness-reports", { base: READINESS_BASE, query: { repoId: a.repoId, limit: a.limit ?? 10, startAfter: a.startAfter } }),
	},

	// ---------- AutoWiki ----------
	{ name: "wiki_list", description: "List the latest AutoWiki runs.", readOnly: true, schema: z.object({}), run: (_a, f) => f.call("GET", "/api/v0/wiki") },
	{
		name: "wiki_create",
		description: "Create an AutoWiki run. body is passed to POST /api/v0/wiki as is.",
		schema: z.object({ body: z.record(z.string(), z.any()) }),
		run: (a, f) => f.call("POST", "/api/v0/wiki", { body: a.body }),
	},
	{ name: "wiki_get", description: "Get an AutoWiki run.", readOnly: true, schema: z.object({ wikiRunId: z.string() }), run: (a, f) => f.call("GET", `/api/v0/wiki/${a.wikiRunId}`) },
	{
		name: "wiki_history",
		description: "List AutoWiki run history for a repository URL.",
		readOnly: true,
		schema: z.object({ repoUrl: z.string() }),
		run: (a, f) => f.call("GET", `/api/v0/wiki/history/${encodeURIComponent(a.repoUrl)}`),
	},
	{
		name: "wiki_page",
		description: "Get one AutoWiki page.",
		readOnly: true,
		schema: z.object({ wikiRunId: z.string(), pageId: z.string() }),
		run: (a, f) => f.call("GET", `/api/v0/wiki/${a.wikiRunId}/pages/${encodeURIComponent(a.pageId)}`),
	},
	{
		name: "wiki_search",
		description: "Search an AutoWiki run.",
		readOnly: true,
		schema: z.object({ wikiRunId: z.string(), q: z.string() }),
		run: (a, f) => f.call("GET", `/api/v0/wiki/${a.wikiRunId}/search`, { query: { q: a.q, query: a.q } }),
	},
	{
		name: "wiki_privacy",
		description: "Update an AutoWiki run's privacy level. body is passed as is.",
		schema: z.object({ wikiRunId: z.string(), body: z.record(z.string(), z.any()) }),
		run: (a, f) => f.call("POST", `/api/v0/wiki/${a.wikiRunId}/privacy`, { body: a.body }),
	},
	{ name: "wiki_delete", description: "Delete an AutoWiki run.", schema: z.object({ wikiRunId: z.string() }), run: (a, f) => f.call("DELETE", `/api/v0/wiki/${a.wikiRunId}`) },
];

export function findTool(name: string) {
	return TOOLS.find((t) => t.name === name);
}

TOOLS.push({
 name: "work_preflight",
 description: "Check current source-recovery closure, installed capability and existing ownership before any course source search or replacement build, for every week. No Factory work is started. Closed recovery is refused, duplicate builds route to their owner, approved implementation continues and evidence-backed recommendations can reach Allison. Use the returned owner rather than starting another session.",
 readOnly: true,
 schema: z.object({workIntent, sessionId: z.string().optional()}),
 run: async () => { throw new Error("Preflight must run through the shared dispatch check."); },
});

/** Run a tool by name with validated args. Errors come back as data, never with secrets. */
export async function runTool(name: string, args: unknown, env: ToolEnv) {
	const t = findTool(name);
	if (!t) return { ok: false as const, status: 404, error: `Unknown tool ${name}` };
	const parsed = t.schema.safeParse(args ?? {});
	if (!parsed.success) return { ok: false as const, status: 400, error: parsed.error.message };
	const factory = new Factory(env.FACTORY_API_KEY);
	const handoff = name === "post_message" ? parsed.data.handoff as z.infer<typeof operationalHandoff> | undefined : undefined;
	let submissionStarted = false;
	let claim: string | undefined;
	try {
		if (["create_session", "post_message", "start_and_watch", "work_preflight"].includes(name)) {
			const a = parsed.data as any;
			const seed = await env.OAUTH_KV?.get("work-preflight-policy:v1", "json");
			if (!validPolicy(seed)) return { ok: false as const, status: 503, error: "Current work-preflight policy unavailable. Recover its derived view from the existing owning records before dispatch." };
			let policy = seed;
			if (env.WORK_POLICY_LIVE === "required" && !env.GOOGLE_SA_KEY) return {ok: false as const, status: 503, error: "Live policy credentials unavailable; stale policy is never used."};
			if (env.GOOGLE_SA_KEY) {
				try { policy = await orderedWorkPolicy(seed, env.GOOGLE_SA_KEY, factory, undefined, undefined, { evidence: name !== "post_message" }); }
				catch (e) {
					// Name the refusal when it is one of this check's own fixed messages, so a data fault is not mistaken for an outage. No upstream bodies or secrets are echoed.
					const own = e instanceof Error && /^(Incomplete owning|Conflicting duplicate|Owning record|Invalid live|Invalid owning|Existing )/.test(e.message) ? ` Reason: ${e.message}.` : "";
					return {ok: false as const, status: 503, error: `Live owning dispositions unavailable or changing.${own} Retry preflight; stale policy is never used.`};
				}
			}
			const text = [a.firstMessage, a.handoff?.nextAction, a.text, a.message, ...(a.files ?? []).filter((x: any) => x.kind === "text").map((x: any) => x.data)].filter(Boolean).join("\n");
			const legacy = legacyIntent(policy, text, name === "post_message");
			// A detected legacy request cannot be disguised by less restrictive metadata.
			const intent = legacy ?? a.workIntent;
			if (intent) {
				const result = workPreflight(policy, intent, a.sessionId);
				if (name === "work_preflight") return { ok: true as const, status: 200, result: {...result, ...(intent.action === "inspect" ? {policy} : {})} };
				if (!result.allowed) return { ok: false as const, status: 409, error: result.reason, detail: result };
			}
			if (name === "post_message") {
				if (legacy?.action === "continue" && a.workIntent) {
					const explicit = workPreflight(policy, a.workIntent, a.sessionId);
					if (!explicit.allowed) return {ok:false as const,status:409,error:explicit.reason,detail:explicit};
				}
				const refusal = postMessageQuarantine(policy, a.sessionId, text);
				if (refusal) return {ok:false as const,status:409,error:refusal};
				if (!/^[\w-]+$/.test(a.sessionId)) return {ok:false as const,status:400,error:"Invalid Factory session ID."};
				// Gap dispositions establish capability ownership, not whether a recipient exists.
				// Look up the exact ID, including CTB, without depending on a title or a recent-list window.
				const target = await retryTransientRead(() => factory.call("GET", `/api/v0/sessions/${a.sessionId}`));
				if (target?.sessionId !== a.sessionId)
					return {ok:false as const,status:503,error:"Factory did not verify the requested session."};
				if (target.sessionSettings?.archivedAt || target.archivedAt)
					return {ok:false as const,status:409,error:"The target Factory session is archived."};
				if (handoff) {
					// One reference is one handoff. A stored copy is returned, never sent again; if the
					// recipient cannot be read, nothing is sent, so a retry cannot duplicate.
					claim = `${a.sessionId}\n${handoff.reference}`;
					if (inFlight.has(claim)) {
						claim = undefined;
						return {ok:false as const,status:409,error:"This handoff reference is already being sent. Do not send it concurrently; read the recipient thread for its receipt.",
							detail:{status:"in_progress",reference:handoff.reference,recordUrl:handoff.recordUrl,recipientUrl:`https://app.factory.ai/sessions/${a.sessionId}`}};
					}
					inFlight.add(claim);
					try {
						const prior = await findHandoffReceipt(factory, a.sessionId, handoff.reference);
						if (prior) {
							const lines = prior.text.split("\n").map(line => line.trim());
							if (!lines.includes(`Existing record: ${handoff.recordUrl}`) || !lines.includes(`Next action: ${handoff.nextAction}`))
								return {ok:false as const,status:409,error:"This reference is already stored with a different record or next action. Use a new reference for changed work.",
									detail:{status:"reference_conflict",reference:handoff.reference,recordUrl:handoff.recordUrl,recipientUrl:`https://app.factory.ai/sessions/${a.sessionId}`,messageId:prior.messageId}};
							return {ok:true as const,status:200,result:handoffReceipt("already_delivered", a, prior.messageId)};
						}
					} catch (e) {
						// Name the failing read by status or error class only. Upstream bodies never come back.
						const cause = e instanceof FactoryError ? `Factory ${e.status}` : e instanceof Error ? e.name : "unknown";
						return {ok:false as const,status:503,error:"Could not confirm this handoff reference is unused in the recipient thread. Nothing was sent. Retry; a stored copy is never duplicated.",
							detail:{status:"not_sent",reason:"receipt_check_unavailable",cause,reference:handoff.reference,recordUrl:handoff.recordUrl,recipientUrl:`https://app.factory.ai/sessions/${a.sessionId}`}};
					}
				}
			}
			if (!intent && ["create_session", "start_and_watch"].includes(name) && [a.firstMessage, a.message].some(x => typeof x === "string" && x.trim())) {
				return {ok:false as const,status:409,error:"New assignments require an explicit reconciled work intent before a session starts.",detail:{code:"NEW_WORK_PREFLIGHT_REQUIRED",checks:policy.checks}};
			}
		}
		submissionStarted = name === "post_message";
		const result = await t.run(parsed.data, factory, env);
		return { ok: true as const, status: 200, result };
	} catch (e) {
		// A definite Factory rejection (4xx other than a timeout) stored nothing. Anything else after
		// the POST began may have been stored, so it is reconciled by reading, never by resending.
		const rejected = e instanceof FactoryError && e.status >= 400 && e.status < 500 && e.status !== 408;
		const uncertain = submissionStarted && !rejected;
		if (handoff) {
			const sessionId = parsed.data.sessionId as string;
			if (uncertain) {
				try {
					const stored = await findHandoffReceipt(factory, sessionId, handoff.reference);
					if (stored) return { ok: true as const, status: 200, result: handoffReceipt("delivered_receipt_verified", { sessionId, handoff }, stored.messageId) };
				} catch { /* Still unverified; the retry-safe check above protects a later resend. */ }
			}
			const status = e instanceof FactoryError && e.status !== 401 ? e.status : 502;
			return {
				ok: false as const, status,
				error: uncertain
					? "Factory did not confirm submission. Read the exact recipient thread for this reference before acting. Once this attempt has settled, resending the same reference returns a stored copy instead of sending again."
					: submissionStarted
						? "Factory rejected the handoff and stored nothing. Correct the cause, then resend the same reference."
						: "Factory could not verify the recipient. No handoff was sent.",
				detail: { status: uncertain ? "uncertain" : "not_sent",
					reference: handoff.reference, recordUrl: handoff.recordUrl,
					recipientUrl: `https://app.factory.ai/sessions/${sessionId}` },
			};
		}
		if (uncertain && !(e instanceof HubHealthRefreshError)) {
			return {
				ok: false as const, status: e instanceof FactoryError && e.status !== 401 ? e.status : 502,
				error: "Factory did not confirm submission. Read the recipient's recent messages for this text before resending.",
				detail: { status: "uncertain", recipientUrl: `https://app.factory.ai/sessions/${parsed.data.sessionId}` },
			};
		}
		if (e instanceof HubHealthRefreshError) {
			return { ok: false as const, status: e.status, error: e.message,
				...(e.upstreamStatus === undefined ? {} : { detail: { upstreamStatus: e.upstreamStatus } }) };
		}
		if (e instanceof FactoryError) {
			return { ok: false as const, status: e.status === 401 ? 502 : e.status, error: e.message, detail: e.body };
		}
		return { ok: false as const, status: 500, error: (e as Error).message };
	} finally {
		if (claim) inFlight.delete(claim);
	}
}
