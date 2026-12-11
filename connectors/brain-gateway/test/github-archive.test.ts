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
const scope = "hq-github-archive";
const folder = "1_AsF7Op2NbdDb8u6wZztQlNGFcJZxNWa";
const doc = { id: "map", name: "[HQ][V1.0] Repository Map", mimeType: "application/vnd.google-apps.document", version: "50", modifiedTime: "2026-11-24T00:00:00Z" };

test("GitHub Archive is listed, discovered and fully read for the HQ leaders only", async () => {
	assert.equal(BRAIN_FOLDERS[scope], folder);
	const drive = withRoots(async path => {
		const url = new URL(path, "https://drive.invalid");
		if (url.pathname.endsWith("/export")) return new Response("Repository Map body");
		if (url.pathname === "/drive/v3/files") {
			assert.equal(url.searchParams.get("q"), `'${folder}' in parents and trashed=false`);
			return Response.json({ files: [doc] });
		}
		return Response.json(doc);
	});
	for (const email of ["allison@expertpartners.com", "don@expertpartners.com"]) {
		const principal = { kind: "person", email } as const;
		const listed = await runTool("list_scopes", {}, env, async () => { throw Error("No Drive call"); }, principal);
		assert.ok(listed.ok && (listed.result as any).scopes.some((s: any) => s.scope === scope && s.folderId === folder));
		const found = await runTool("discover", { scope }, env, drive, principal);
		assert.ok(found.ok);
		assert.deepEqual((found.result as any).files.map((f: any) => f.id), ["map"]);
		const read = await runTool("read", { scope, id: "map" }, env, drive, principal);
		assert.ok(read.ok);
		assert.equal((read.result as any).text, "Repository Map body");
		assert.equal((read.result as any).nextOffset, null);
	}
});

test("GitHub Archive adds no department, CEO or whole-brain profile grant", async () => {
	const prior = env.ALLOWED_SCOPES.split(",").filter(key => key !== scope).join(",");
	for (const id of Object.keys(DEPARTMENTS)) {
		const principal = { kind: "department", id } as const;
		assert.equal(effectiveScopes(env.ALLOWED_SCOPES, principal).includes(scope), false, id);
		assert.deepEqual(effectiveScopes(env.ALLOWED_SCOPES, principal), effectiveScopes(prior, principal), id);
		const r = await runTool("discover", { scope }, env, async () => { throw Error("Department must not reach Drive"); }, principal);
		assert.equal(r.status, 403, id);
	}
	const narrowed = await runTool("discover", { scope }, env, async () => { throw Error("Narrowed session must not reach Drive"); }, { kind: "person", email: "allison@expertpartners.com", department: "hq-chro" });
	assert.equal(narrowed.status, 403);
	const unknown = await runTool("discover", { scope }, env, async () => { throw Error("Unknown person must not reach Drive"); }, { kind: "person", email: "unknown@expertpartners.com" });
	assert.equal(unknown.status, 403);
});

test("GitHub Archive serves its root only, never the archived repository folders beneath it", async () => {
	for (const tool of ["discover", "read"]) {
		const calls: string[] = [];
		const r = await runTool(tool, { scope, id: "map", folder: "boxes" }, env, withRoots(async path => { calls.push(path); throw Error("Nested archive folders must not be walked"); }), { kind: "person", email: "allison@expertpartners.com" });
		assert.equal(r.status, 403, tool);
		assert.equal(calls.length, 0, tool);
	}
});

test("a withheld scope root is refused before any listing, so registration cannot unhide it", async () => {
	for (const key of ["WITHHELD_ARCHIVE_ROOTS", "WITHHELD_SOURCES"]) {
		const calls: string[] = [];
		for (const tool of ["discover", "read"]) {
			const r = await runTool(tool, { scope, id: "map" }, { ...env, [key]: JSON.stringify([folder]) }, withRoots(async path => { calls.push(path); return Response.json({ files: [doc] }); }), { kind: "person", email: "allison@expertpartners.com" });
			assert.equal(r.status, 403, `${key} ${tool}`);
		}
		assert.ok(calls.every(path => new URL(path, "https://drive.invalid").pathname !== "/drive/v3/files"), key);
	}
});
