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
const homes = [
	{ scope: "ep-case-studies", folder: "1FckwyfX1PylpBGQLXphp8zPntiETpVJd", parentScope: "ep-core", ceo: "ep-ceo" },
	{ scope: "ag-agi-case-studies", folder: "1NsleA7GXyQRYPe1pQQGqvi47Odr2485A", parentScope: "ag-core", ceo: "ag-ceo" },
] as const;
const added = homes.map(home => home.scope);
const prior = env.ALLOWED_SCOPES.split(",").filter(key => !added.includes(key as any)).join(",");
const leader = { kind: "person", email: "allison@expertpartners.com" } as const;

test("case homes register exact distinct roots without rebinding historical AG or introducing AGRE", async () => {
	assert.equal(BRAIN_FOLDERS["ag-case-studies"], "1bBsS9eFbM3iNvwhpVLrkkNBsphn4VkxN");
	assert.equal(Object.prototype.hasOwnProperty.call(BRAIN_FOLDERS, "ag-agre-case-studies"), false);
	const listed = await runTool("list_scopes", {}, env, async () => { throw Error("No Drive read"); }, leader);
	assert.ok(listed.ok);
	for (const { scope, folder, ceo } of homes) {
		assert.equal(BRAIN_FOLDERS[scope], folder);
		assert.equal(Object.prototype.hasOwnProperty.call(DEPARTMENTS, scope), false);
		assert.ok((listed.result as any).scopes.some((row: any) => row.scope === scope && row.folderId === folder));
		const discovery = await runTool("discover", { scope }, env, withRoots(async path => {
			assert.equal(new URL(path, "https://drive.invalid").searchParams.get("q"), `'${folder}' in parents and trashed=false`);
			return Response.json({ files: [] });
		}), { kind: "department", id: ceo });
		assert.equal(discovery.status, 200);
		assert.equal((discovery as any).result.complete, true);
	}
});

test("case-home routing preserves all prior scopes and adds only existing leader and whole-brain grants", () => {
	for (const id of Object.keys(DEPARTMENTS)) {
		const principal = { kind: "department", id } as const;
		const scopes = effectiveScopes(env.ALLOWED_SCOPES, principal);
		assert.deepEqual(scopes.filter(key => !added.includes(key as any)), effectiveScopes(prior, principal), id);
		for (const home of homes) assert.equal(scopes.includes(home.scope), id === home.ceo, `${id} ${home.scope}`);
	}
	for (const email of ["allison@expertpartners.com", "don@expertpartners.com"]) {
		const principal = { kind: "person", email } as const;
		const scopes = effectiveScopes(env.ALLOWED_SCOPES, principal);
		assert.deepEqual(scopes.filter(key => !added.includes(key as any)), effectiveScopes(prior, principal));
		assert.equal(scopes.includes("ep-case-studies"), true);
		assert.equal(scopes.includes("ag-agi-case-studies"), email === "allison@expertpartners.com");
	}
});

test("direct case-home reads preserve allowlist and withholding boundaries", async () => {
	for (const { scope, folder } of homes) {
		const file = { id: "fixture", name: "Fixture", mimeType: "application/vnd.google-apps.document", version: "1", modifiedTime: "2026-12-08T00:00:00Z" };
		const drive = withRoots(async path => {
			const url = new URL(path, "https://drive.invalid");
			if (url.pathname.endsWith("/export")) return new Response("Fictional test case");
			if (url.pathname === "/drive/v3/files") {
				assert.equal(url.searchParams.get("q"), `'${folder}' in parents and trashed=false`);
				return Response.json({ files: [file] });
			}
			return Response.json(file);
		});
		const read = await runTool("read", { scope, id: file.id }, env, drive, leader);
		assert.equal(read.status, 200);
		assert.equal((read as any).result.text, "Fictional test case");
		assert.equal((read as any).result.nextOffset, null);
		const noContent = async () => { throw Error("Denied call must not fetch content"); };
		const disabled = await runTool("discover", { scope }, { ALLOWED_SCOPES: prior }, noContent, leader);
		assert.equal(disabled.status, 403);
		const withheld = await runTool("read", { scope, id: file.id }, { ...env, WITHHELD_SOURCES: '["fixture"]' }, noContent, leader);
		assert.equal(withheld.status, 403);
	}
});

test("registration preserves existing Core case reads and descendants for every department without direct-key grants", async () => {
	for (const { scope, folder, parentScope, ceo } of homes) {
		const coreScopes = parentScope === "ag-core" ? [parentScope, "ag-personal-core"] : [parentScope];
		for (const core of coreScopes) {
			const root = BRAIN_FOLDERS[core as keyof typeof BRAIN_FOLDERS];
			const file = { id: "fixture", name: "Fixture", mimeType: "application/vnd.google-apps.document", version: "1", modifiedTime: "2026-12-08T00:00:00Z" };
			let homeParent = "section";
			let homeDrive = "D1";
			const drive = withRoots(async path => {
				const url = new URL(path, "https://drive.invalid");
				if (url.pathname.endsWith("/export")) return new Response("Fictional test case");
				if (url.pathname === "/drive/v3/files") return Response.json({ files: [file] });
				const id = url.pathname.split("/").pop();
				if (id === "fixture") return Response.json(file);
				const parents = id === folder ? [homeParent] : id === "section" ? [root] : [folder];
				return Response.json({ id, mimeType: "application/vnd.google-apps.folder", trashed: false, driveId: homeDrive, parents });
			});
			for (const id of Object.keys(DEPARTMENTS)) {
				const principal = { kind: "department", id } as const;
				assert.equal(effectiveScopes(env.ALLOWED_SCOPES, principal).includes(scope), id === ceo);
				const expected = effectiveScopes(prior, principal).includes(core as any) ? 200 : 403;
				for (const nested of [folder, "descendant"]) {
					const found = await runTool("discover", { scope: core, folder: nested }, env, drive, principal);
					assert.equal(found.status, expected, `${id} ${core} ${nested}`);
					const read = await runTool("read", { scope: core, folder: nested, id: "fixture" }, env, drive, principal);
					assert.equal(read.status, expected, `${id} ${core} ${nested}`);
				}
			}
			for (const email of ["allison@expertpartners.com", "don@expertpartners.com"]) {
				const principal = { kind: "person", email, department: "ep-cco" } as const;
				const expected = effectiveScopes(prior, principal).includes(core as any) ? 200 : 403;
				const read = await runTool("read", { scope: core, folder, id: "fixture" }, env, drive, principal);
				assert.equal(read.status, expected, `${email} narrowed ${core}`);
			}
			// Disabling the new direct key must not revoke the older Core path.
			const oldPath = await runTool("discover", { scope: core, folder }, { ALLOWED_SCOPES: prior }, drive, leader);
			assert.equal(oldPath.status, 200);
			for (const nested of [folder, "descendant"]) {
				const withheld = await runTool("discover", { scope: core, folder: nested }, { ...env, WITHHELD_SOURCES: JSON.stringify([folder]) }, drive, leader);
				assert.equal(withheld.status, 403);
			}
			homeParent = "outside";
			const moved = await runTool("discover", { scope: core, folder }, env, drive, leader);
			assert.equal(moved.status, 403);
			homeParent = "section";
			homeDrive = "D2";
			const otherDrive = await runTool("discover", { scope: core, folder }, env, drive, leader);
			assert.equal(otherDrive.status, 403);
			const wrongCore = parentScope === "ag-core" ? "ep-core" : "ag-core";
			const unrelated = await runTool("discover", { scope: wrongCore, folder }, env, drive, leader);
			assert.equal(unrelated.status, 403);
		}
	}
	const denied = await runTool("discover", { scope: "ag-core", folder: homes[1].folder }, env, async () => { throw Error("Don must not reach AG Drive"); }, { kind: "person", email: "don@expertpartners.com" });
	assert.equal(denied.status, 403);
});

test("unknown people, unrelated departments and Don's AG requests are refused before Drive", async () => {
	for (const { scope, ceo } of homes) {
		const principals = [
			{ kind: "person", email: "unknown@expertpartners.com" },
			...Object.keys(DEPARTMENTS).filter(id => id !== ceo).map(id => ({ kind: "department", id })),
			...(scope.startsWith("ag-") ? [
				{ kind: "person", email: "don@expertpartners.com" },
				{ kind: "person", email: "don@expertpartners.com", department: "ag-ceo" },
			] : []),
		] as const;
		for (const principal of principals) {
			const denied = await runTool("discover", { scope }, env, async () => { throw Error("Unauthorized Drive call"); }, principal as any);
			assert.equal(denied.status, 403, JSON.stringify(principal));
		}
	}
});
