import { test } from "node:test";
import assert from "node:assert/strict";
import { sourceDecisionDigest, sourceAuthorityManifest } from "../src/source-decision-authority.ts";
import { liveWorkPolicy } from "../src/live-work-policy.ts";
import { postMessageQuarantine, workPreflight, type WorkPolicy } from "../src/work-preflight.ts";
const seed: WorkPolicy = {version:1,source:{url:"https://docs.google.com/spreadsheets/d/test",revision:"old"},items:[]};
const row = ["closed","https://example.com/decision","testing","https://app.factory.ai/sessions/existing-owner","capability","pending",'["capstone homework"]',false,true,'[]'];
const with_=(i:number,v:string|boolean)=>{const r=[...row];r[i]=v;return r;};
const batch = (rows: unknown[][], labels: unknown[][] = []) => ({valueRanges:[{values:rows},{values:labels}]});
test("a throttled owning read recovers before dispatch",async()=>{
 let retries=0;
 const base=reader([row]);
 const policy=await liveWorkPolicy(seed,"unused",async path=>{
  if(path.startsWith("/v4/")&&retries++===0) return new Response("private quota detail",{status:429,headers:{"Retry-After":"0"}});
  return base(path);
 });
 assert.equal(retries,2);
 assert.equal(policy.source.revision,"2");
 assert.equal(workPreflight(policy,{action:"continue",capabilityId:"capability"},"existing-owner").allowed,true);
});
test("trusted source-only rows preserve closure without creating ownership or blocking unrelated posts",async()=>{
 const url="https://docs.google.com/document/d/log/edit";
 const configured: WorkPolicy={...seed,source:{...seed.source,decisionLogUrl:url,companyToolBuilderSession:"builder",
  decisionRecoveryFallback:[{id:"gap-001",recovery:"closed",decisionId:"close",aliases:["Original workshop"],sourceUrl:url}]}};
 const closure=["closed",url,"Source closure only. Implementation unchanged."];
 const partial=with_(5,"");
 let sheetReads=0;
 const read=async(path:string)=>{
  if(!path.includes("/values:batchGet")) return Response.json({version:"2"});
  sheetReads++;
  assert.deepEqual(new URL(`https://sheets.googleapis.com${path}`).searchParams.getAll("ranges"),["'Gap Build List'!K:T","'Gap Build List'!A:B"]);
  return Response.json(batch(
   [[],closure,closure,[...partial.slice(0,3),"https://app.factory.ai/sessions/partial-owner","partial-key",...partial.slice(5)],row],
   [[],["GAP-001","Original workshop"],["GAP-002","Unregistered closure"],["GAP-003","Partial row"],["GAP-004","Complete row"]]));
 };
 const p=await liveWorkPolicy(configured,"unused",read);
 assert.equal(sheetReads,1);
 assert.deepEqual(p.source.decisionAuthority?.sourceOnlyClosures,["gap-001"]);
 assert.equal(workPreflight(p,{action:"source_search",capabilityId:"gap-001"}).code,"SOURCE_RECOVERY_CLOSED");
 assert.equal(workPreflight(p,{action:"continue",capabilityId:"gap-001"},"builder").allowed,false);
 for(const capabilityId of ["gap-002","partial-key"]) {
  assert.equal(workPreflight(p,{action:"continue",capabilityId},"builder").code,"INCOMPLETE_OWNING_DISPOSITION");
 }
 assert.equal(postMessageQuarantine(p,"builder","Release receipt is ready."),undefined);
 assert.equal(postMessageQuarantine(p,"existing-owner","Release receipt is ready."),undefined);
 assert.match(postMessageQuarantine(p,"builder","GAP-002 needs work.")!,/incomplete/);
 assert.match(postMessageQuarantine(p,"partial-owner","Release receipt is ready.")!,/incomplete/);
 assert.equal(postMessageQuarantine(p,"not-listed-in-gaps","Release receipt is ready."),undefined);
 assert.equal(workPreflight(p,{action:"continue",capabilityId:"capability"},"existing-owner").allowed,true);
});
function reader(rows: unknown[][], versions = ["2","2"]) {
 return async (path: string) => Response.json(path.includes("/values:batchGet") ? batch([[],...rows]) : {version:versions.shift()});
}
test("every dispatch reads live ownership, installed state and stable version",async()=>{
 const first = await liveWorkPolicy(seed,"unused",reader([row]));
 assert.equal(first.source.revision,"2");
 assert.equal(workPreflight(first,{action:"source_search",capabilityId:"capability"}).code,"SOURCE_RECOVERY_CLOSED");
 assert.equal(workPreflight(first,{action:"continue",capabilityId:"capability"},"existing-owner").allowed,true);
 const changed = [...row]; changed[7]=true;
 const next = await liveWorkPolicy(seed,"unused",reader([changed],["3","3"]));
 assert.equal(workPreflight(next,{action:"replacement_build",capabilityId:"capability"}).code,"CAPABILITY_EXISTS");
});
test("several Gap rows for one capability merge when they agree on every authority field",async()=>{
 const second=[...row];second[6]='["capstone homework","original capstone"]';second[9]='["https://example.com/more"]';second[2]="different wording only";
 const p=await liveWorkPolicy(seed,"unused",reader([row,second,row]));
 assert.equal(p.items.length,1);
 assert.deepEqual(p.items[0]!.aliases,["capstone homework","original capstone"]);
 assert.deepEqual(p.items[0]!.evidence,["https://example.com/more"]);
 assert.equal(workPreflight(p,{action:"source_search",capabilityId:"capability"}).code,"SOURCE_RECOVERY_CLOSED");
});
test("concurrent writes, incomplete dispositions and unavailable authority cannot fall back to stale policy",async()=>{
 await assert.rejects(liveWorkPolicy(seed,"unused",reader([row],["2","3"])));
 await assert.rejects(liveWorkPolicy(seed,"unused",reader([row,with_(3,"https://app.factory.ai/sessions/another-owner")])),/Conflicting duplicate/);
 await assert.rejects(liveWorkPolicy(seed,"unused",reader([row,with_(7,true)])),/Conflicting duplicate/);
 await assert.rejects(liveWorkPolicy(seed,"unused",reader([row,with_(0,"open")])),/Conflicting duplicate/);
 await assert.rejects(liveWorkPolicy(seed,"unused",reader([[...row.slice(0,7),"false",true,"[]"]])));
 await assert.rejects(liveWorkPolicy(seed,"unused",async()=>new Response("unavailable",{status:503})));
});
test("editing the Gap recovery cell cannot supersede the founder's recorded closure",async()=>{
 const url="https://docs.google.com/document/d/founder-log/edit";
 const quote="Keep the fixture source recovery closed.";
 const heading="January 1, 2026. Fixture source decision";
 const receipt={id:"fixture-close",recordedAt:"2026-01-01T00:00:00.000Z",action:"close",founder:"Founder",supersedes:null,
  capabilities:[{id:"capability",aliases:["capstone homework"]}],provenance:{heading,quote,sourceUrl:url}};
 const text=heading+"\n"+quote+"\nSOURCE RECOVERY DECISION BEGIN v1\n"+JSON.stringify(receipt)+"\nSOURCE RECOVERY DECISION END\n";
 const protectedSeed={...seed,source:{...seed.source,decisionLogUrl:url,founderDecisionActor:"Founder",...await sourceAuthorityManifest(text,url,"Founder")},items:[
  {id:"capability",aliases:["capstone homework"],sourceRecovery:"closed" as const,decisionUrl:url,ownerSession:"existing-owner",implementation:"testing",installed:false,replacementApproved:true,evidence:[]}
 ]};
 const opened=[...row];opened[0]="open";opened[1]="not-a-verified-decision";
 const read=async(path:string)=> path.includes("/export") ? new Response(text) : Response.json(path.includes("/values:batchGet")?batch([[],opened]):{version:path.includes("founder-log")?"9":"2"});
 const p=await liveWorkPolicy(protectedSeed,"unused",read);
 assert.equal(p.items[0]!.sourceRecovery,"closed");
 assert.equal(p.items[0]!.decisionUrl,url);
 assert.equal(workPreflight(p,{action:"continue",capabilityId:"capability"},"existing-owner").allowed,true);
});

test("authority outage stops recovery while retaining current approved implementation owner",async()=>{
 const opened=[...row];opened[0]="open";
 const configured={...seed,source:{...seed.source,decisionLogUrl:"https://docs.google.com/document/d/log/edit",founderDecisionActor:"Founder"}};
 const read=async(path:string)=>path.includes("/files/log")?new Response("unavailable",{status:503}):Response.json(path.includes("/values:batchGet")?batch([[],opened]):{version:"2"});
 const p=await liveWorkPolicy(configured,"unused",read);
 assert.equal(p.source.decisionAuthority?.status,"unverified");
 assert.equal(workPreflight(p,{action:"source_search",capabilityId:"capability"}).code,"SOURCE_AUTHORITY_UNVERIFIED");
 assert.equal(workPreflight(p,{action:"continue",capabilityId:"capability"},"existing-owner").allowed,true);
});
test("deleting a Gap implementation row cannot delete its recorded closure or invent an owner",async()=>{
 const url="https://docs.google.com/document/d/log/edit",heading="January 1, 2026. Closure",quote="Keep original closed.";
 const receipt={id:"close",recordedAt:"2026-01-01T00:00:00.000Z",action:"close",founder:"Founder",supersedes:null,capabilities:[{id:"missing",aliases:["missing original"]}],provenance:{heading,quote,sourceUrl:url}};
 const text=`${heading}\n${quote}\nSOURCE RECOVERY DECISION BEGIN v1\n${JSON.stringify(receipt)}\nSOURCE RECOVERY DECISION END\n`;
 const configured={...seed,source:{...seed.source,decisionLogUrl:url,founderDecisionActor:"Founder",...await sourceAuthorityManifest(text,url,"Founder")}};
 const read=async(path:string)=>path.includes("/export")?new Response(text):Response.json(path.includes("/values:batchGet")?batch([[]]):{version:"2"});
 const p=await liveWorkPolicy(configured,"unused",read);
 assert.equal(workPreflight(p,{action:"source_search",capabilityId:"missing"}).code,"SOURCE_RECOVERY_CLOSED");
 assert.equal(workPreflight(p,{action:"continue",capabilityId:"missing"},"existing-owner").allowed,false);
 assert.deepEqual(p.source.decisionAuthority?.sourceOnlyClosures,["missing"]);
});

test("receipt deletion or replay cannot advance the trusted history manifest",async()=>{
 const url="https://docs.google.com/document/d/log/edit",heading="January 1, 2026. Close",quote="Keep sources closed.";
 const receipt={id:"close",recordedAt:"2026-01-01T00:00:00.000Z",action:"close",founder:"Founder",supersedes:null,capabilities:[{id:"capability",aliases:["capstone homework"]}],provenance:{heading,quote,sourceUrl:url}};
 const original=`${heading}\n${quote}\nSOURCE RECOVERY DECISION BEGIN v1\n${JSON.stringify(receipt)}\nSOURCE RECOVERY DECISION END\n`;
 const configured={...seed,source:{...seed.source,decisionLogUrl:url,founderDecisionActor:"Founder",...await sourceAuthorityManifest(original,url,"Founder")},items:[{id:"capability",aliases:["capstone homework"],sourceRecovery:"closed" as const,decisionUrl:url,ownerSession:"existing-owner",implementation:"testing",installed:false,replacementApproved:true,evidence:[]}]};
 const modified=original.replaceAll('"capability"','"unrelated"');
 for(const rows of [[{...row,0:"open"}],[]]) {
  const values=rows.length?[["open",...row.slice(1)]]:[];
  const read=async(path:string)=>path.includes("/export")?new Response(modified):Response.json(path.includes("/values:batchGet")?batch([[],...values]):{version:"99"});
  const p=await liveWorkPolicy(configured,"unused",read);
  assert.equal(p.source.decisionAuthority?.status,"unverified");
  assert.equal(workPreflight(p,{action:"source_search",capabilityId:"capability"}).code,"SOURCE_RECOVERY_CLOSED");
 }
});

test("trusted fallback protects future closures after row loss and authority outage on a cold start",async()=>{
 const url="https://docs.google.com/document/d/log/edit",heading="January 1, 2026. Future closure",quote="Keep the future class source closed.";
 const receipt={id:"future-close",recordedAt:"2026-01-01T00:00:00.000Z",action:"close",founder:"Founder",supersedes:null,capabilities:[{id:"future",aliases:["new class handout"]}],provenance:{heading,quote,sourceUrl:url}};
 const text=`${heading}\n${quote}\nSOURCE RECOVERY DECISION BEGIN v1\n${JSON.stringify(receipt)}\nSOURCE RECOVERY DECISION END\n`;
 const configured={...seed,source:{...seed.source,decisionLogUrl:url,founderDecisionActor:"Founder",...await sourceAuthorityManifest(text,url,"Founder")}};
 const read=async(path:string)=>path.includes("/files/log")?new Response("unavailable",{status:503}):Response.json(path.includes("/values:batchGet")?batch([[]]):{version:"2"});
 const p=await liveWorkPolicy(configured,"unused",read);
 assert.equal(p.items[0]!.id,"future");assert.deepEqual(p.items[0]!.aliases,["new class handout"]);
 assert.equal(workPreflight(p,{action:"source_search",capabilityId:"future"}).code,"SOURCE_RECOVERY_CLOSED");
 assert.equal(workPreflight(p,{action:"continue",capabilityId:"future"},"existing-owner").allowed,false);
});
