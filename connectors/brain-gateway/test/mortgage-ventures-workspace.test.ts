import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { URL } from "node:url";
import { BRAIN_FOLDERS } from "../src/brain.ts";
import { DEPARTMENTS, effectiveScopes } from "../src/access.ts";
import { runTool } from "../src/tools.ts";
import { withRoots } from "./roots.ts";

const config = JSON.parse(readFileSync(new URL("../wrangler.jsonc", import.meta.url), "utf8").replace(/^\s*\/\/.*$/gm, ""));
const env = { ALLOWED_SCOPES: config.vars.ALLOWED_SCOPES as string };
const scope = "ep-mortgage-ventures";
const folder = "1LaTaLpAdDSuGjNLKDop4egKsicmcgcjx";

test("Mortgage Ventures registers its product home for existing EP leaders, CEO and its workspace only", async () => {
	assert.equal(BRAIN_FOLDERS[scope], folder);
	for (const principal of [
		{ kind: "person", email: "allison@expertpartners.com" },
		{ kind: "person", email: "don@expertpartners.com" },
		{ kind: "department", id: "ep-ceo" },
		{ kind: "department", id: scope },
		{ kind: "person", email: "allison@expertpartners.com", department: scope },
		{ kind: "person", email: "don@expertpartners.com", department: scope },
	] as const) {
		const listed = await runTool("list_scopes", {}, env, async () => { throw Error("No Drive call"); }, principal);
		assert.ok(listed.ok);
		assert.ok((listed.result as any).scopes.some((s: any) => s.scope === scope && s.folderId === folder));
		const found = await runTool("discover", { scope }, env, withRoots(async path => {
			assert.equal(new URL(path, "https://drive.invalid").searchParams.get("q"), `'${folder}' in parents and trashed=false`);
			return Response.json({ files: [] });
		}), principal);
		assert.ok(found.ok);
		assert.equal((found.result as any).complete, true);
	}
});

test("Mortgage Ventures reads only its registered home and cannot be traversed through Product Discovery", async () => {
	const file = { id: "venture", name: "Venture", mimeType: "application/vnd.google-apps.document", version: "1", modifiedTime: "2026-12-01T00:00:00Z" };
	const drive = withRoots(async path => {
		const url = new URL(path, "https://drive.invalid");
		if (url.pathname.endsWith("/export")) return new Response("Exploratory venture knowledge");
		if (url.pathname === "/drive/v3/files") {
			assert.equal(url.searchParams.get("q"), `'${folder}' in parents and trashed=false`);
			return Response.json({ files: [file] });
		}
		assert.equal(url.pathname, "/drive/v3/files/venture");
		return Response.json(file);
	});
	const read = await runTool("read", { scope, id: file.id }, env, drive, { kind: "department", id: scope });
	assert.ok(read.ok);
	assert.equal((read.result as any).text, "Exploratory venture knowledge");
	assert.equal((read.result as any).nextOffset, null);
	const enclosing = await runTool("discover", { scope: "ep-discovery", folder }, env, withRoots(async () => {
		throw Error("Registered root must be refused before listing its contents");
	}), { kind: "department", id: "ep-ceo" });
	assert.equal(enclosing.status, 403);
});

test("Mortgage Ventures preserves all other profiles and intersects existing human identities", async () => {
	const priorAllowlist = env.ALLOWED_SCOPES.split(",").filter(key => key !== scope).join(",");
	for (const [id, profile] of Object.entries(DEPARTMENTS)) {
		if (id === scope) continue;
		if (id !== "ep-coaching") assert.equal(profile.companyCores, undefined, `${id} keeps its default Cores`);
		assert.deepEqual(
			effectiveScopes(env.ALLOWED_SCOPES, { kind: "department", id }).filter(key => key !== scope),
			effectiveScopes(priorAllowlist, { kind: "department", id }),
			`${id} keeps its prior grants`,
		);
	}
	const denied = [
		...Object.keys(DEPARTMENTS).filter(id => id !== scope && id !== "ep-ceo").map(id => ({ kind: "department" as const, id })),
		...["joyce@expertpartners.com", "ember@expertpartners.com", "unknown@expertpartners.com"].map(email => ({ kind: "person" as const, email, department: scope })),
	];
	for (const principal of denied) {
		for (const tool of ["discover", "read"]) {
			const result = await runTool(tool, { scope, id: "file" }, env, async () => { throw Error("Denied request reached Drive"); }, principal);
			assert.equal(result.status, 403, JSON.stringify(principal));
		}
	}
	const workspace = { kind: "department", id: scope } as const;
	assert.deepEqual(effectiveScopes(env.ALLOWED_SCOPES, workspace).sort(), ["ep-core", scope, "hq-core", "hq-experience"].sort());
	for (const email of ["allison@expertpartners.com", "don@expertpartners.com"]) {
		assert.deepEqual(effectiveScopes(env.ALLOWED_SCOPES, { kind: "person", email, department: scope }).sort(),
			["ep-core", scope, "hq-core", "hq-experience"].sort());
	}
	for (const other of ["ep-marketing", "ep-client-experience", "ep-private", "ep-authority-engine", "ag-core", "ag-marketing"]) {
		const result = await runTool("discover", { scope: other }, env, async () => { throw Error("Denied request reached Drive"); }, workspace);
		assert.equal(result.status, 403);
	}
	const disabled = await runTool("discover", { scope }, { ALLOWED_SCOPES: "ep-core" }, async () => { throw Error("Disabled scope reached Drive"); }, workspace);
	assert.equal(disabled.status, 403);
});
