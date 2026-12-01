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
const scope = "ep-coaching";
const folder = "1Rs_3NqU_nRCRjg1Jj8BdL_63d9pMAopo";
const own = ["ep-core", scope, "hq-core", "hq-experience"].sort();

test("Coaching registers its delivery home for its workspace, EP CCO, EP CEO and existing EP leaders only", async () => {
	assert.equal(BRAIN_FOLDERS[scope], folder);
	for (const principal of [
		{ kind: "person", email: "allison@expertpartners.com" },
		{ kind: "person", email: "don@expertpartners.com" },
		{ kind: "department", id: scope },
		{ kind: "department", id: "ep-cco" },
		{ kind: "department", id: "ep-ceo" },
		{ kind: "person", email: "allison@expertpartners.com", department: scope },
		{ kind: "person", email: "don@expertpartners.com", department: scope },
		{ kind: "person", email: "don@expertpartners.com", department: "ep-cco" },
	] as const) {
		const listed = await runTool("list_scopes", {}, env, async () => { throw Error("No Drive call"); }, principal);
		assert.ok(listed.ok);
		assert.ok((listed.result as any).scopes.some((s: any) => s.scope === scope && s.folderId === folder), JSON.stringify(principal));
		const found = await runTool("discover", { scope }, env, withRoots(async path => {
			assert.equal(new URL(path, "https://drive.invalid").searchParams.get("q"), `'${folder}' in parents and trashed=false`);
			return Response.json({ files: [] });
		}), principal);
		assert.ok(found.ok, JSON.stringify(principal));
		assert.equal((found.result as any).complete, true);
	}
});

test("Coaching workspace reads EP/HQ Cores, governance and its own home only", async () => {
	const workspace = { kind: "department", id: scope } as const;
	assert.deepEqual(effectiveScopes(env.ALLOWED_SCOPES, workspace).sort(), own);
	for (const email of ["allison@expertpartners.com", "don@expertpartners.com"])
		assert.deepEqual(effectiveScopes(env.ALLOWED_SCOPES, { kind: "person", email, department: scope }).sort(), own);
	for (const other of ["ag-core", "ag-client-experience", "ep-client-experience", "ep-private", "ep-marketing", "ep-mortgage-ventures", "ep-authority-engine", "ep-outputs"]) {
		const r = await runTool("discover", { scope: other }, env, async () => { throw Error("Denied request reached Drive"); }, workspace);
		assert.equal(r.status, 403, other);
	}
	const disabled = await runTool("discover", { scope }, { ALLOWED_SCOPES: "ep-core" }, async () => { throw Error("Disabled scope reached Drive"); }, workspace);
	assert.equal(disabled.status, 403);
});

test("Coaching home cannot be traversed through Client Experience and reads only from its root", async () => {
	const file = { id: "session-prep", name: "Session prep", mimeType: "application/vnd.google-apps.document", version: "1", modifiedTime: "2026-12-01T00:00:00Z" };
	const drive = withRoots(async path => {
		const url = new URL(path, "https://drive.invalid");
		if (url.pathname.endsWith("/export")) return new Response("Coaching method");
		if (url.pathname === "/drive/v3/files") {
			assert.equal(url.searchParams.get("q"), `'${folder}' in parents and trashed=false`);
			return Response.json({ files: [file] });
		}
		assert.equal(url.pathname, "/drive/v3/files/session-prep");
		return Response.json(file);
	});
	const read = await runTool("read", { scope, id: file.id }, env, drive, { kind: "department", id: scope });
	assert.ok(read.ok);
	assert.equal((read.result as any).text, "Coaching method");
	for (const id of ["ep-cco", "ep-ceo"]) {
		const enclosing = await runTool("discover", { scope: "ep-client-experience", folder }, env, withRoots(async () => {
			throw Error("Registered root must be refused before listing its contents");
		}), { kind: "department", id });
		assert.equal(enclosing.status, 403, id);
	}
});

test("Coaching adds only its own scope to EP CCO and denies every other identity", async () => {
	const without = env.ALLOWED_SCOPES.split(",").filter(key => key !== scope).join(",");
	for (const [id, profile] of Object.entries(DEPARTMENTS)) {
		if (id === scope) continue;
		assert.deepEqual(
			effectiveScopes(env.ALLOWED_SCOPES, { kind: "department", id }).filter(key => key !== scope),
			effectiveScopes(without, { kind: "department", id }),
			`${id} keeps its prior grants`,
		);
		if (id !== "ep-mortgage-ventures") assert.equal(profile.companyCores, undefined, `${id} keeps its default Cores`);
	}
	assert.deepEqual(effectiveScopes(env.ALLOWED_SCOPES, { kind: "department", id: "ep-cco" }).sort(),
		["ag-core", "ep-client-experience", "ep-coaching", "ep-core", "ep-outputs", "hq-core", "hq-experience"]);
	assert.equal(DEPARTMENTS[scope].exceptions.length, 0);
	assert.equal(DEPARTMENTS[scope].fileExceptions, undefined);
	const denied = [
		...Object.keys(DEPARTMENTS).filter(id => ![scope, "ep-cco", "ep-ceo"].includes(id)).map(id => ({ kind: "department" as const, id })),
		...["joyce@expertpartners.com", "ember@expertpartners.com", "client@example.com", "unknown@expertpartners.com"].map(email => ({ kind: "person" as const, email, department: scope })),
		{ kind: "person" as const, email: "joyce@expertpartners.com" },
		{ kind: "person" as const, email: "client@example.com" },
	];
	for (const principal of denied) {
		for (const tool of ["discover", "read"]) {
			const r = await runTool(tool, { scope, id: "file" }, env, async () => { throw Error("Denied request reached Drive"); }, principal);
			assert.equal(r.status, 403, JSON.stringify(principal));
		}
	}
});
