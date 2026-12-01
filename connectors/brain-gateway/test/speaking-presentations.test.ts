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
const scope = "ep-speaking-presentations";
const folder = "1LzxBsHO3n8YSgXAB1Qe6Ikyv0yclAuI2";

test("Speaking registers its Marketing child home for existing EP leaders, CGO and CEO without a new profile", async () => {
	assert.equal(BRAIN_FOLDERS[scope], folder);
	assert.equal(Object.prototype.hasOwnProperty.call(DEPARTMENTS, scope), false);
	for (const principal of [
		{ kind: "person", email: "allison@expertpartners.com" },
		{ kind: "person", email: "don@expertpartners.com" },
		{ kind: "department", id: "ep-cgo" },
		{ kind: "department", id: "ep-ceo" },
		{ kind: "person", email: "don@expertpartners.com", department: "ep-cgo" },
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

test("Speaking direct reads work and registered-root routing uses the canonical scope", async () => {
	const file = { id: "talk", name: "Talk", mimeType: "application/vnd.google-apps.document", version: "1", modifiedTime: "2026-12-01T00:00:00Z" };
	const drive = withRoots(async path => {
		const url = new URL(path, "https://drive.invalid");
		if (url.pathname.endsWith("/export")) return new Response("Speaking preparation");
		if (url.pathname === "/drive/v3/files") {
			assert.equal(url.searchParams.get("q"), `'${folder}' in parents and trashed=false`);
			return Response.json({ files: [file] });
		}
		return Response.json(file);
	});
	for (const principal of [{ kind: "person", email: "don@expertpartners.com" }, { kind: "department", id: "ep-cgo" }] as const) {
		const read = await runTool("read", { scope, id: file.id }, env, drive, principal);
		assert.ok(read.ok);
		assert.equal((read.result as any).text, "Speaking preparation");
		assert.equal((read.result as any).nextOffset, null);
		const rootCalls: string[] = [];
		const nested = await runTool("discover", { scope: "ep-marketing", folder }, env, withRoots(async () => { throw Error("Use canonical scope"); }, { calls: rootCalls }), principal);
		assert.equal(nested.status, 403);
		assert.equal(rootCalls.length, 1);
		assert.equal(new URL(rootCalls[0]!, "https://drive.invalid").pathname, `/drive/v3/files/${BRAIN_FOLDERS["ep-marketing"]}`);
	}
});

test("Speaking changes no prior authorization or department profiles and preserves the human AG boundary", async () => {
	const prior = env.ALLOWED_SCOPES.split(",").filter(key => key !== scope).join(",");
	for (const id of Object.keys(DEPARTMENTS)) {
		const principal = { kind: "department", id } as const;
		assert.deepEqual(effectiveScopes(env.ALLOWED_SCOPES, principal).filter(key => key !== scope), effectiveScopes(prior, principal), id);
		assert.equal(effectiveScopes(env.ALLOWED_SCOPES, principal).includes(scope), ["ep-cgo", "ep-ceo"].includes(id), id);
	}
	for (const email of ["allison@expertpartners.com", "don@expertpartners.com"]) {
		const principal = { kind: "person", email } as const;
		assert.deepEqual(effectiveScopes(env.ALLOWED_SCOPES, principal).filter(key => key !== scope), effectiveScopes(prior, principal));
	}
	assert.ok(effectiveScopes(env.ALLOWED_SCOPES, { kind: "person", email: "don@expertpartners.com" }).every(key => !key.startsWith("ag-")));
	const unknown = await runTool("discover", { scope }, env, async () => { throw Error("Unknown person must not reach Drive"); }, { kind: "person", email: "unknown@expertpartners.com" });
	assert.equal(unknown.status, 403);
	const disabled = await runTool("discover", { scope }, { ALLOWED_SCOPES: prior }, async () => { throw Error("Disabled scope must not reach Drive"); }, { kind: "person", email: "allison@expertpartners.com" });
	assert.equal(disabled.status, 403);
});
