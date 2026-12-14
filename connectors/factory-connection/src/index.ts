// Factory connection: one Worker serving Claude and ChatGPT (remote MCP at /mcp, OAuth through
// Cloudflare Access, Allison only) and the Expert Partners Hub (bearer HTTP at /api).
import { env } from "cloudflare:workers";
import OAuthProvider from "@cloudflare/workers-oauth-provider";
import { managedAuthorization } from "./managed-auth.ts";
import { McpServer } from "@modelcontextprotocol/server";
import { createMcpHandler, getMcpAuthContext } from "agents/mcp/server";
import { z } from "zod";
import { handleAccessRequest } from "./access-handler";
import { isAllowedEmail } from "./allow";
import { Factory } from "./factory.ts";
import { getFactoryUsageLimits } from "./factory-usage.ts";
import { handleHubApi, json } from "./hub-api.ts";
import { runTool, TOOLS } from "./tools";
import type { Props } from "./workers-oauth-utils";

const INSTRUCTIONS = `Factory connection for Expert Partners. Before starting new work, call find_owner to see whether a Workstream or session already owns it, and send new work for a Workstream to its orchestrator with post_message. Build routing (Decision Log December 1 and 2, 2026). The responsible AI owner chooses the implementation tool for routine work among existing authorized capabilities. Prefer direct Codex execution when capable. Allison retains additional spending and founder-reserved matters. The Expert Partners Hub runs on Google Cloud Run. For Hub incidents, verify the revision serving traffic and the time window covered by its logs. Use Replit only for a confirmed dependency, historical comparison or authorized rollback. Its agent remains available for other authorized work. Use Factory Auto Model for Workstreams and name the selected lane and model. Any Factory session that does start is named "Section - Mission" on the first line using an exact sidebar section (Control Room, Cal Library, Weeks 0 and 1, Week 2 Marketing, AG Marketing and Teaching, or the current Cal week). Every session ends with the line Ready to archive and never archives itself; Allison archives. Defaults are Auto Model and High autonomy. Use interactionMode "spec" when architecture is unclear. Ember M2 takes all browser and visible work. Allison M4 takes invisible background work only. Deliverables land in Drive (docs) or GitHub (code), never only in a Factory shared folder. Before you start or resume any work, assume you may be picking up an old job. Read the HQ Change Log from the newest entry down until you reach entries older than your own last turn, and check find_owner for an existing owner. Treat anything logged as done as done. Don't redo it, rerun it or create a duplicate owner. Then continue from where the work actually is. If you are about to report status or counts, follow the full Change Log read rule.`;

const HANDOFF_INSTRUCTIONS = `Separate founder decisions, founder briefings, and AI operational handoffs. Use post_message with handoff for operational work: find the accountable owner, use their exact existing session, link the existing Drive, GitHub, or Hub founder relay request record, and send the next action and technical detail to that owner. A submitted tool result is not acknowledgement or a completed outcome. Before claiming Factory is unavailable, discover authorized tools on this surface and attempt the relevant authorized operation. If the tool is not exposed, say so for this surface only; distinguish access refusal, wrong request or target, provider failure, and unverified access. Configured is not proven; active is not production proof. For an apparent delivery miss, paginate the exact recipient history and check the existing record for the stored receipt and a separate owner acknowledgement of the same reference. An incomplete read or missing acknowledgement is not non-delivery. Never resend a delivered or unresolved handoff under a new reference; once the first attempt has settled, resending the same reference returns the stored copy instead of sending again. Never send one reference concurrently. Recover the requested work first, then record the cause and actual evidence. Keep material failures visible. A founder briefing gives the material result, implication, no action or one founder decision with your recommendation, exact record link, and whether the conversation can close. Keep raw detail retrievable on request with the existing record or an explicit read_messages/get_message call; do not include it by default.`;

function createServer() {
	const server = new McpServer({ name: "Factory connection", version: "1.0.0" }, { instructions: `${INSTRUCTIONS}\n\n${HANDOFF_INSTRUCTIONS}` });
	const props = getMcpAuthContext()?.props as Props | undefined;
	if (!props || !isAllowedEmail(env.ALLOWED_EMAILS, props.email)) return server;
	// This read includes the organization prepaid balance when Factory grants it to the connector principal.
	// Keep it on the existing founder OAuth surface, outside the shared Hub bearer tool registry.
	server.registerTool("get_factory_usage_limits", {
		description: "Read current Factory allowance and reset times for Standard and Droid Core and the organization prepaid extra-usage balance when available. Uses the existing connector's Factory principal. Null fields are unavailable or unmetered as indicated. Read-only.",
		inputSchema: z.strictObject({}),
		annotations: { readOnlyHint: true, openWorldHint: true },
	}, async () => {
		const r = await getFactoryUsageLimits(new Factory(env.FACTORY_API_KEY));
		return { content: [{ type: "text" as const, text: JSON.stringify(r.result) }], isError: !r.ok };
	});
	for (const t of TOOLS) {
		server.registerTool(
			t.name,
			{
				description: t.description,
				inputSchema: t.schema,
				annotations: { readOnlyHint: !!t.readOnly, openWorldHint: true },
			},
			async (args: unknown) => {
				const r = await runTool(t.name, args, env);
				const payload = r.ok ? r.result : { error: r.error, status: r.status, detail: (r as any).detail };
				return { content: [{ type: "text" as const, text: JSON.stringify(payload, null, 2) }], isError: !r.ok };
			},
		);
	}
	return server;
}

const mcpHandler = createMcpHandler(createServer);

const defaultHandler = {
	async fetch(request: Request, bindings: Env, ctx: ExecutionContext) {
		const { pathname } = new URL(request.url);
		if (pathname === "/health") return json({ ok: true, service: "factory-connection", tools: TOOLS.length });
		if (pathname.startsWith("/api/")) return handleHubApi(request, bindings);
		return handleAccessRequest(request, bindings as any, ctx);
	},
};

export default new OAuthProvider<Env>({
	apiHandler: { fetch: (req: Request, b: Env, ctx: ExecutionContext) => mcpHandler(req, b, ctx) },
	apiRoute: "/mcp",
	authorizeEndpoint: "/authorize",
	clientRegistrationEndpoint: "/register",
	defaultHandler: defaultHandler as any,
	tokenEndpoint: "/token",
	scopesSupported: ["mcp"],
	resourceMetadata: { resource: env.MCP_RESOURCE, scopes_supported: ["mcp"] },
	clientIdMetadataDocumentEnabled: true,
	enterpriseManagedAuthorization: managedAuthorization,
	onError: ({ code, internal }) => {
		const detail = internal.detail as { expected?: unknown; got?: unknown } | undefined;
        const kind = (value: unknown) => value === "https://claude.ai/oauth/mcp-oauth-client-metadata" ? "claude-metadata" : value === "https://claude.ai" ? "claude-origin" : typeof value;
        console.warn("[oauth]", JSON.stringify({ code, category: internal.category, reason: internal.reason,
          ...(internal.reason === "client_id_mismatch" ? { expectedKind: kind(detail?.expected), gotKind: kind(detail?.got) } : {}) }));
	},
});
