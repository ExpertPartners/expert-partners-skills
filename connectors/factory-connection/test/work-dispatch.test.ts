import { test } from "node:test";
import assert from "node:assert/strict";
import { runTool } from "../src/tools.ts";
const policy = {version:1,source:{url:"https://example.com/ledger",revision:"r1",companyToolBuilderSession:"builder"},items:[
 {id:"closed-source",aliases:["capstone homework","Build 101"],sourceRecovery:"closed",decisionUrl:"https://example.com/decision",ownerSession:"existing-owner",implementation:"awaiting_test",installed:false,replacementApproved:true,evidence:[]}
],malformed:[{ids:["gap-002"],aliases:["partial capability"],ownerSession:"partial-owner"}]};
const env = {FACTORY_API_KEY:"unused-in-denied-tests",OAUTH_KV:{get:async()=>policy}};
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
