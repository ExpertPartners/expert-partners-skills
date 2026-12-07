import { test } from "node:test";
import assert from "node:assert/strict";
import { generateKeyPairSync } from "node:crypto";
import { runTool } from "../src/tools.ts";
import { handleHubApi } from "../src/hub-api.ts";
const policy = {version:1,source:{url:"https://example.com/ledger",revision:"r1",companyToolBuilderSession:"builder"},items:[
 {id:"closed-source",aliases:["capstone homework","Build 101"],sourceRecovery:"closed",decisionUrl:"https://example.com/decision",ownerSession:"existing-owner",implementation:"awaiting_test",installed:false,replacementApproved:true,evidence:[]}
],malformed:[{ids:["gap-002"],aliases:["partial capability"],ownerSession:"partial-owner"}]};
const env = {FACTORY_API_KEY:"unused-in-denied-tests",OAUTH_KV:{get:async()=>policy}};

test("receipt recovery follows an empty first page and retains distinct recipient evidence", async () => {
 const previous = globalThis.fetch;
 const reference = "bbd57b9e-a4f7-4b52-9d81-7ea80cacf700";
 const row = (id: string, role: string, text: string) => ({id, role, createdAt: 0, content:[{type:"text",text}]});
 const calls: (string | null)[] = [];
 globalThis.fetch = async (input, init) => {
  const url = new URL(input.toString());
  assert.equal(init?.method, "GET");
  assert.equal(url.pathname, "/api/v0/sessions/exact-owner/messages");
  assert.equal(url.searchParams.get("limit"), "1");
  const cursor = url.searchParams.get("cursor");
  calls.push(cursor);
  if (!cursor) return Response.json({messages:[row("noise","tool","irrelevant")],pagination:{hasMore:true,nextCursor:"older"}});
  if (cursor === "older") return Response.json({messages:[row("ack","assistant",`I acknowledge ${reference}`)],pagination:{hasMore:true,nextCursor:"receipt"}});
  if (cursor === "receipt") return Response.json({messages:[row("stored","user",`Operational handoff ${reference}`)],pagination:{hasMore:false,nextCursor:null}});
  if (cursor === "refused") return Response.json({}, {status:403});
  return Response.json({messages:[],pagination:{hasMore:true,nextCursor:cursor}});
 };
 const call = async (cursor?: string, bearer = "fixture") => handleHubApi(new Request("https://worker.example/api/tools/read_messages",{
  method:"POST",headers:{authorization:`Bearer ${bearer}`},body:JSON.stringify({sessionId:"exact-owner",limit:1,cursor}),
 }), {...env,HUB_API_TOKEN:"fixture"});
 const read = async (cursor?: string) => {
  const response = await call(cursor);
  assert.equal(response.status,200);
  return (await response.json() as {result:{messages:{role:string;text:string;id:string}[];pagination:{nextCursor:string | null};coverage:string}}).result;
 };
 try {
  assert.equal((await call(undefined,"wrong")).status,401);
  const first = await read();
  assert.deepEqual(first,{messages:[],pagination:{hasMore:true,nextCursor:"older"},coverage:"more"});
  assert.ok(first.pagination.nextCursor);
  const second = await read(first.pagination.nextCursor);
  assert.equal(second.coverage,"more");
  assert.equal(second.messages[0].role,"assistant");
  assert.equal(second.messages[0].text,`I acknowledge ${reference}`);
  assert.ok(second.pagination.nextCursor);
  const third = await read(second.pagination.nextCursor);
  assert.equal(third.coverage,"end_of_query");
  assert.equal(third.messages[0].role,"user");
  assert.equal(third.messages[0].text,`Operational handoff ${reference}`);
  assert.notEqual(third.messages[0].id,second.messages[0].id);
  assert.equal((await read("stalled")).coverage,"unknown");
  assert.equal((await call("refused")).status,403);
  assert.deepEqual(calls,[null,"older","receipt","stalled","refused"]);
 } finally { globalThis.fetch = previous; }
});

test("live preflight reduces Google reads, bounds throttling and never repeats a Factory POST", async () => {
 const previous = globalThis.fetch;
 const {privateKey} = generateKeyPairSync("rsa",{modulusLength:2048,privateKeyEncoding:{type:"pkcs8",format:"pem"},publicKeyEncoding:{type:"spki",format:"pem"}});
 const liveEnv = {
  ...env, WORK_POLICY_LIVE:"required",
  GOOGLE_SA_KEY:JSON.stringify({client_email:"fixture@example.com",private_key:privateKey}),
  OAUTH_KV:{get:async()=>({...policy,source:{...policy.source,url:"https://docs.google.com/spreadsheets/d/fixture"}})},
 };
 let version="2", sheetReads=0, versionReads=0, posts=0;
 let throttle=1, metadataThrottle=0, retryAfter="0", changeAfter=false;
 const args={sessionId:"actual-recipient",text:"Check the fixture receipt."};
 globalThis.fetch=async(input,init)=>{
  const url=new URL(input.toString());
  if(url.hostname==="oauth2.googleapis.com") return Response.json({access_token:"fixture-token"});
  if(url.hostname==="www.googleapis.com") {
   versionReads++;
   if(metadataThrottle-->0) return new Response("private quota detail",{status:429,headers:{"Retry-After":retryAfter}});
   return Response.json({version:changeAfter&&versionReads%2===0?"changed":version});
  }
  if(url.hostname==="sheets.googleapis.com") {
   sheetReads++;
   assert.equal(init?.method,"GET");
   assert.equal(url.pathname,"/v4/spreadsheets/fixture/values:batchGet");
   if(throttle-->0) return new Response("private quota detail",{status:429,headers:{"Retry-After":retryAfter}});
   return Response.json({valueRanges:[{values:[[],["closed","https://example.com/decision","repairing",
    "https://app.factory.ai/sessions/actual-recipient","capability","pending",'["fixture repair"]',false,true,'[]']]},{values:[[]]}]});
  }
  if(url.hostname==="raw.githubusercontent.com") return Response.json({nodes:[{id:"fixture"}]});
  assert.equal(url.hostname,"api.factory.ai");
  if(init?.method==="POST") {posts++;return Response.json({messageId:"fixture-receipt"});}
  return Response.json(url.pathname.endsWith("/messages")?{messages:[]}:{sessionId:args.sessionId});
 };
 try {
  assert.equal((await runTool("post_message",args,liveEnv)).ok,true);
  assert.deepEqual([sheetReads,versionReads,posts],[2,2,1]);
  const concurrent=await Promise.all([1,2].map(()=>runTool("post_message",args,liveEnv)));
  assert.ok(concurrent.every(r=>r.ok));
  assert.deepEqual([sheetReads,versionReads,posts],[2,6,3]);
  // A version change invalidates the settled values. Even with a warm cache,
  // persistent throttling never dispatches using the prior version.
  version="3"; throttle=10;
  const exhausted=await runTool("post_message",args,liveEnv);
  assert.equal(exhausted.status,503);
  assert.match(JSON.stringify(exhausted),/429.*Gap Sheets values/);
  assert.doesNotMatch(JSON.stringify(exhausted),/private quota detail/);
  assert.deepEqual([sheetReads,versionReads,posts],[5,7,3]);
  retryAfter="60";
  assert.equal((await runTool("post_message",args,liveEnv)).status,503);
  assert.deepEqual([sheetReads,versionReads,posts],[6,8,3]);
  version="2"; changeAfter=true; versionReads=0;
  assert.equal((await runTool("post_message",args,liveEnv)).status,503);
  assert.deepEqual([sheetReads,versionReads,posts],[6,2,3]);
  changeAfter=false; metadataThrottle=1;
  const unverifiable=await runTool("post_message",args,liveEnv);
  assert.equal(unverifiable.status,503);
  assert.match(JSON.stringify(unverifiable),/429.*Gap Drive version before/);
  assert.deepEqual([sheetReads,versionReads,posts],[6,3,3]);
  version="3"; throttle=0;
  assert.ok((await runTool("post_message",args,liveEnv)).ok);
  assert.deepEqual([sheetReads,versionReads,posts],[7,5,4]);
 } finally {globalThis.fetch=previous;}
});
test("all three dispatch entry points refuse before any Factory request",async()=>{
 let calls=0;
 const previous=globalThis.fetch;
 globalThis.fetch=async()=>{calls++;throw new Error("Unexpected external request");};
 try {
  for(const [name,args] of [
   ["create_session",{machine:"M4",firstMessage:"Find the original capstone homework"}],
   ["start_and_watch",{machine:"M4",message:"Find the Build 101 original videos"}],
   ["post_message",{sessionId:"other-owner",text:"Commission the capstone homework build"}],
   ["post_message",{sessionId:"other-owner",text:"Search for the missing original for week 99"}],
  ] as const) {
   const r=await runTool(name,args,env); assert.equal(r.ok,false); assert.equal(r.status,409);
  }
  assert.equal(calls,0);
 } finally {globalThis.fetch=previous;}
});

test("Hub handoffs accept only the canonical founder relay record link without fetching it", async () => {
 const previous = globalThis.fetch;
 const calls: string[] = [];
 const sessionId = "hub-orchestrator";
 const reference = "bbd57b9e-a4f7-4b52-9d81-7ea80cacf700";
 const rowId = "52074cda-ad55-4f7e-a671-daf10bf15e3d";
 const page = "https://hub.expertpartners.com/founder-messages";
 const recordUrl = `${page}#${rowId}`;
 const send = (url: string) => runTool("post_message", {
  sessionId, text: "Verify the repair.", handoff: { reference, recordUrl: url, nextAction: "Check its result." },
 }, env);
 globalThis.fetch = async (input, init) => {
  const url = new URL(input.toString());
  calls.push(`${init?.method} ${url.pathname}`);
  assert.equal(url.origin, "https://api.factory.ai");
  if (init?.method === "POST") {
   assert.ok(JSON.parse(String(init.body)).text.includes(`Existing record: ${recordUrl}`));
   return Response.json({ messageId: "message" });
  }
  return Response.json({ sessionId });
 };
 try {
  const submitted = await send(recordUrl);
  assert.deepEqual(submitted, { ok: true, status: 200, result: {
   status: "submitted", acknowledgement: "unverified", outcome: "unverified", reference, recordUrl,
   recipientUrl: `https://app.factory.ai/sessions/${sessionId}`, messageId: "message",
  } });
  assert.equal(calls.filter(call => call.startsWith("POST ")).length, 1);
  calls.length = 0;
  for (const invalid of [
   page, `${page}#`, `${page}#not-a-uuid`, `${page}#${rowId.toUpperCase()}`, `${page}#%35${rowId.slice(1)}`,
   `${page}?id=${rowId}#${rowId}`, `${page}?#${rowId}`, `${recordUrl}?next=other`,
   recordUrl.replace("https:", "http:"), recordUrl.replace("https://", "https://user:pass@"),
   recordUrl.replace(".com/", ".com:8443/"), recordUrl.replace(".com/", ".com:443/"),
   recordUrl.replace(".com/", ".com.evil.example/"), recordUrl.replace("/founder-messages", "/another-page"),
   recordUrl.replace("/founder-messages", "/founder-messages/"), recordUrl.replace("/founder-messages", "/a/../founder-messages"),
   recordUrl + "\n",
  ]) {
   assert.equal((await send(invalid)).status, 400, invalid);
  }
  assert.deepEqual(calls, []);
 } finally { globalThis.fetch = previous; }
});

test("operational handoffs retain details in the recipient thread and separate send from receipt", async () => {
 const previous = globalThis.fetch;
 const calls: string[] = [];
 const reference = "bbd57b9e-a4f7-4b52-9d81-7ea80cacf700";
 const recordUrl = "https://docs.google.com/document/d/existing-record/edit";
 const text = "Synthetic repair trace: parser receipt hash 123.";
 const nextAction = "Verify the repair with the held fixture.";
 const sessionId = "hub-orchestrator";
 const args = { sessionId, text, handoff: { reference, recordUrl, nextAction } };
 let stored = "";
 let loseResponse = false;
 globalThis.fetch = async (input, init) => {
  const url = new URL(input.toString());
  calls.push(`${init?.method} ${url.pathname}`);
  if (url.pathname.endsWith("/missing")) return Response.json({ providerDetail: "not for briefing" }, { status: 404 });
  if (url.pathname.endsWith("/messages") && init?.method === "POST") {
   stored = JSON.parse(String(init.body)).text;
   if (loseResponse) throw new Error("Synthetic provider internals");
   return Response.json({ messageId: "stored-message", providerDetail: "not for briefing" });
  }
  if (url.pathname.endsWith("/messages")) return Response.json({ messages: [
   { id: "stored-message", role: "user", createdAt: 0, content: [{ type: "text", text: stored }] },
  ] });
  return Response.json({ sessionId });
 };
 try {
  const success = await runTool("post_message", args, env);
  assert.deepEqual(success, { ok: true, status: 200, result: {
   status: "submitted", acknowledgement: "unverified", outcome: "unverified", reference, recordUrl,
   recipientUrl: `https://app.factory.ai/sessions/${sessionId}`, messageId: "stored-message",
  } });
  for (const part of [reference, recordUrl, nextAction, text, "acknowledge", "actual outcome"]) assert.ok(stored.includes(part));
  const missing = await runTool("post_message", { ...args, sessionId: "missing" }, env);
  assert.equal(missing.status, 404);
  assert.equal((missing as any).detail.status, "not_sent");
  assert.doesNotMatch(JSON.stringify(missing), /providerDetail/);
  loseResponse = true;
  calls.length = 0;
  const uncertain = await runTool("post_message", args, env);
  assert.equal((uncertain as any).detail.status, "uncertain");
  assert.doesNotMatch(JSON.stringify(uncertain), /provider internals/);
  const recovered = await runTool("read_messages", { sessionId }, env);
  assert.ok((recovered as any).result.messages[0].text.includes(reference));
  assert.ok((recovered as any).result.messages[0].text.includes(text));
  assert.equal(calls.filter(call=>call.startsWith("POST ")).length, 1);
  calls.length = 0;
  const noRecord = await runTool("post_message", { ...args, handoff: { reference, nextAction } }, env);
  assert.equal(noRecord.status, 400);
  const restricted = await runTool("post_message", { ...args, handoff: { ...args.handoff, nextAction: "Find the original capstone homework" } }, env);
  assert.equal(restricted.status, 409);
  assert.deepEqual(calls, []);
 } finally { globalThis.fetch = previous; }
});
test("preflight keeps approved work and genuine recommendations usable",async()=>{
 const continued=await runTool("work_preflight",{sessionId:"existing-owner",workIntent:{action:"continue",capabilityId:"closed-source"}},env);
 assert.equal(continued.ok,true); assert.equal((continued as any).result.allowed,true);
 const escalated=await runTool("work_preflight",{workIntent:{action:"escalate",capabilityId:"unresolved",recommendation:"Use held teaching",evidence:["https://example.com/held"]}},env);
 assert.equal((escalated as any).result.allowed,true);
});
test("missing policy refuses dispatch rather than losing closures",async()=>{
 const r=await runTool("post_message",{sessionId:"existing-owner",text:"Continue"},{FACTORY_API_KEY:"unused"});
 assert.equal(r.status,503);
});
test("production refuses a missing live credential instead of evaluating its saved seed",async()=>{
 const r=await runTool("post_message",{sessionId:"existing-owner",text:"Continue"},{...env,WORK_POLICY_LIVE:"required"});
 assert.equal(r.status,503);
});
test("differently named new assignments cannot omit preflight metadata",async()=>{
 const r=await runTool("create_session",{machine:"M4",firstMessage:"A completely differently named new assignment"},env);
 assert.equal(r.status,409);assert.equal((r as any).detail.code,"NEW_WORK_PREFLIGHT_REQUIRED");
});
test("post_message verifies the exact active recipient and preserves capability checks",async()=>{
 const calls: string[] = [];
 const previous=globalThis.fetch;
 globalThis.fetch=async(input,init)=>{
  const url=new URL(input.toString());
  calls.push(`${init?.method} ${url.pathname}`);
  assert.equal(url.origin,"https://api.factory.ai");
  if (init?.method==="POST") return Response.json({id:"message"});
  const sessionId=url.pathname.split("/").pop();
  if (sessionId==="missing") return Response.json({}, {status:404});
  if (sessionId==="unavailable") return Response.json({}, {status:503});
  if (sessionId==="archived") return Response.json({sessionId,sessionSettings:{archivedAt:"2026-12-01T01:00:00Z"}});
  if (sessionId==="archived-child") return Response.json({sessionId,archivedAt:"2026-12-01T01:00:00Z"});
  if (sessionId==="mismatch") return Response.json({sessionId:"different-id"});
  return Response.json({sessionId,status:"idle"});
 };
 try {
  const continueIntent=(capabilityId:string)=>({action:"continue",capabilityId});
  for(const [id,intent] of [["hub-orchestrator",undefined],["hub-orchestrator",continueIntent("unlisted-work")],
   ["builder",undefined],["existing-owner",continueIntent("closed-source")]] as const) {
   calls.length=0;
   const r=await runTool("post_message",{sessionId:id,text:"Release receipt is ready.",workIntent:intent},env);
   assert.equal(r.status,200);
   assert.deepEqual(calls,[`GET /api/v0/sessions/${id}`,`POST /api/v0/sessions/${id}/messages`]);
  }
  for(const [id,status] of [["missing",404],["archived",409],["archived-child",409],["mismatch",503],["unavailable",503]] as const) {
   calls.length=0;
   const r=await runTool("post_message",{sessionId:id,text:"Release receipt is ready."},env);
   assert.equal(r.status,status);
   assert.deepEqual(calls,[`GET /api/v0/sessions/${id}`]);
  }
  const unapproved={...env,OAUTH_KV:{get:async()=>({...policy,items:policy.items.map(i=>({...i,replacementApproved:false}))})}};
  calls.length=0;
  for(const [sessionId,text,workIntent,config] of [
   ["hub-orchestrator","Continue the approved work.",continueIntent("closed-source"),env],
   ["hub-orchestrator","Continue the capstone homework.",continueIntent("unlisted-work"),env],
   ["hub-orchestrator","Resume the capstone homework.",undefined,env],
   ["builder","Continue the approved work.",continueIntent("closed-source"),env],
   ["existing-owner","Continue the unapproved work.",continueIntent("closed-source"),unapproved],
   ["hub-orchestrator","Release receipt is ready.",continueIntent("gap-002"),env],
   ["hub-orchestrator","GAP-002 needs work.",undefined,env],
   ["partial-owner","Release receipt is ready.",undefined,env],
  ] as const) {
   const r=await runTool("post_message",{sessionId,text,workIntent},config);
   assert.equal(r.status,409);
  }
  assert.deepEqual(calls,[]);
 } finally {globalThis.fetch=previous;}
});
