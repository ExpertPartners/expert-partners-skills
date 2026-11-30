// Factory connection: one Worker serving Claude and ChatGPT (remote MCP at /mcp, OAuth through
// Cloudflare Access, Allison only) and the Expert Partners Hub (bearer HTTP at /api).
import { env } from "cloudflare:workers";
import OAuthProvider from "@cloudflare/workers-oauth-provider";
import { managedAuthorization } from "./managed-auth.ts";
import { McpServer } from "@modelcontextprotocol/server";
import { createMcpHandler, getMcpAuthContext } from "agents/mcp/server";
import { handleAccessRequest } from "./access-handler";
import { isAllowedEmail } from "./allow";
import { handleHubApi, json } from "./hub-api.ts";
import { runTool, TOOLS } from "./tools";
import type { Props } from "./workers-oauth-utils";

const INSTRUCTIONS = `Factory connection for Expert Partners. Before starting new work, call find_owner to see whether a Workstream or session already owns it, and send new work for a Workstream to its orchestrator with post_message. Build routing (Decision Log November 29, 2026). Factory runs Workstreams on Auto Model for continuing, multi-part builds. Bounded one-off jobs go to Claude Code or Codex, not to a Factory session, and Replit's agent never builds because Replit only hosts. When build work comes up, name the lane in one line, an existing Workstream (found here and named), a new Workstream (with the reason and a brief for Allison to start), or a bounded Claude Code or Codex job with the recommended model. Never report subscription balances and never choose between Claude Code and Codex, because Allison decides. Any Factory session that does start is named "Section - Mission" on the first line using an exact sidebar section (Control Room, Cal Library, Weeks 0 and 1, Week 2 Marketing, AG Marketing and Teaching, or the current Cal week). Every session ends with the line Ready to archive and never archives itself; Allison archives. Defaults are Auto Model and High autonomy. Use interactionMode "spec" when architecture is unclear. Ember M2 takes all browser and visible work. Allison M4 takes invisible background work only. Deliverables land in Drive (docs) or GitHub (code), never only in a Factory shared folder. Before you start or resume any work, assume you may be picking up an old job. Read the HQ Change Log from the newest entry down until you reach entries older than your own last turn, and check find_owner for an existing owner. Treat anything logged as done as done. Don't redo it, rerun it or create a duplicate owner. Then continue from where the work actually is. If you are about to report status or counts, follow the full Change Log read rule.`;

function createServer() {
	const server = new McpServer({ name: "Factory connection", version: "1.0.0" }, { instructions: INSTRUCTIONS });
	const props = getMcpAuthContext()?.props as Props | undefined;
	if (!props || !isAllowedEmail(env.ALLOWED_EMAILS, props.email)) return server;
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
