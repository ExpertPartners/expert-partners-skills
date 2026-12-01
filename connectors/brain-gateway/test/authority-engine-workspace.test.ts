import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { URL } from "node:url";
import { BRAIN_FOLDERS } from "../src/brain.ts";
import { effectiveScopes } from "../src/access.ts";
import { runTool } from "../src/tools.ts";
import { withRoots } from "./roots.ts";

const config = JSON.parse(readFileSync(new URL("../wrangler.jsonc", import.meta.url), "utf8").replace(/^\s*\/\/.*$/gm, ""));
const env = { ALLOWED_SCOPES: config.vars.ALLOWED_SCOPES as string };
const scope = "ep-authority-engine";
const folder = "1xyEuB9LZ-64PItecwi6W6jsket9YdJ0i";

test("Authority Engine reads stay in its registered product home, not the enclosing discovery scope", async () => {
	const file = { id: "method", name: "Method", mimeType: "application/vnd.google-apps.document", version: "1", modifiedTime: "2026-12-01T00:00:00Z" };
	const drive = withRoots(async path => {
		const url = new URL(path, "https://drive.invalid");
		if (url.pathname.endsWith("/export")) return new Response("Product knowledge");
		if (url.pathname === "/drive/v3/files") {
			assert.equal(url.searchParams.get("q"), `'${folder}' in parents and trashed=false`);
			return Response.json({ files: [file] });
		}
		assert.equal(url.pathname, "/drive/v3/files/method");
		return Response.json(file);
	});
	const principal = { kind: "department", id: scope } as const;
	const read = await runTool("read", { scope, id: file.id }, env, drive, principal);
	assert.ok(read.ok);
	assert.equal((read.result as any).text, "Product knowledge");
	assert.equal((read.result as any).nextOffset, null);
	const enclosing = await runTool("discover", { scope: "ep-discovery", folder }, env, withRoots(async () => {
		throw Error("Registered root must be refused before listing its contents");
	}), { kind: "department", id: "ep-ceo" });
	assert.equal(enclosing.status, 403);
});

test("Authority Engine registers the existing product home for EP leaders, CEO and its workspace", async () => {
	assert.equal(BRAIN_FOLDERS[scope], folder);
	for (const principal of [
		{ kind: "person", email: "allison@expertpartners.com" },
		{ kind: "person", email: "don@expertpartners.com" },
		{ kind: "department", id: "ep-ceo" },
		{ kind: "department", id: scope },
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

test("Authority Engine does not widen department, methodology, private or AG access", async () => {
	for (const principal of [
		{ kind: "department", id: "ep-cro" },
		{ kind: "department", id: "ep-cgo" },
		{ kind: "department", id: "ag-ceo" },
		{ kind: "person", email: "unknown@expertpartners.com" },
	] as const) {
		for (const tool of ["discover", "read"]) {
			const r = await runTool(tool, { scope, id: "file" }, env, async () => { throw Error("Denied request reached Drive"); }, principal);
			assert.equal(r.status, 403);
		}
	}
	const workspace = { kind: "department", id: scope } as const;
	assert.deepEqual(effectiveScopes(env.ALLOWED_SCOPES, workspace).sort(), ["ag-core", "ep-authority-engine", "ep-core", "hq-core", "hq-experience"]);
	for (const denied of ["ep-marketing", "ep-client-experience", "ep-private", "ag-marketing"]) {
		const r = await runTool("discover", { scope: denied }, env, async () => { throw Error("Denied request reached Drive"); }, workspace);
		assert.equal(r.status, 403);
	}
	const disabled = await runTool("discover", { scope }, { ALLOWED_SCOPES: "ep-core" }, async () => { throw Error("Disabled scope reached Drive"); }, workspace);
	assert.equal(disabled.status, 403);
	assert.ok(effectiveScopes(env.ALLOWED_SCOPES, { kind: "person", email: "don@expertpartners.com", department: scope }).every(s => !s.startsWith("ag-")));
});
