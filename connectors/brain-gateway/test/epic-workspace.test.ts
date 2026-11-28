import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { URL } from "node:url";
import { effectiveScopes } from "../src/access.ts";
import { BRAIN_FOLDERS } from "../src/brain.ts";
import { runTool } from "../src/tools.ts";
import { withRoots } from "./roots.ts";
const config = JSON.parse(readFileSync(new URL("../wrangler.jsonc", import.meta.url), "utf8").replace(/^\s*\/\/.*$/gm, ""));
const env = { ALLOWED_SCOPES: config.vars.ALLOWED_SCOPES as string };
const scope = "ep-epic";
const folder = "1-2N8vju3aIvohmU7hfTsvnCAy-wtSR6m";
test("EPIC workspace is registered and supports complete discovery for both EP leaders and its owner", async () => {
 assert.equal((BRAIN_FOLDERS as Record<string,string>)[scope], folder);
 for (const principal of [{ kind: "person", email: "allison@expertpartners.com" }, { kind: "person", email: "don@expertpartners.com" }, { kind: "department", id: "ep-ceo" }, { kind: "department", id: "ep-epic" }] as const) {
  const listed = await runTool("list_scopes", {}, env, async () => { throw Error("No Drive call"); }, principal);
  assert.ok(listed.ok);
  assert.ok((listed.result as any).scopes.some((s:any) => s.scope === scope && s.folderId === folder));
  const found = await runTool("discover", { scope }, env, withRoots(async path => {
   assert.equal(new URL(path,"https://drive.invalid").searchParams.get("q"), `'${folder}' in parents and trashed=false`);
   return Response.json({ files: [] });
  }), principal);
  assert.ok(found.ok);
  assert.equal((found.result as any).complete, true);
 }
});
test("EPIC remains unavailable to unrelated departments and disabled deployments", async () => {
 for (const principal of [{kind:"department",id:"ep-cro"},{kind:"department",id:"ag-ceo"},{kind:"person",email:"unknown@expertpartners.com"}] as const) {
  const r = await runTool("discover", {scope}, env, async()=>{throw Error("Denied request reached Drive");}, principal);
  assert.equal(r.status,403);
 }
 const r = await runTool("discover",{scope},{ALLOWED_SCOPES:"ep-core"},async()=>{throw Error("Disabled scope reached Drive");},{kind:"person",email:"allison@expertpartners.com"});
 assert.equal(r.status,403);
 assert.ok(effectiveScopes(env.ALLOWED_SCOPES,{kind:"person",email:"don@expertpartners.com"}).every(s=>!s.startsWith("ag-")));
});
