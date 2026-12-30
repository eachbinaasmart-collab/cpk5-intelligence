import test from "node:test";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { readFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createHash } from "node:crypto";
import worker from "../src/index.js";

const migration = readFileSync(new URL("../migrations/0002_shadow_forecast_commitments.sql",import.meta.url),"utf8");
const sha = s => createHash("sha256").update(s).digest("hex");
const text = x => JSON.stringify(x)+"\n";
const now = offset => new Date(Date.now()+offset).toISOString();
const date = "2026-12-31";
const id = {race_date:date,meeting:1,race:5};
const q = new URLSearchParams(id).toString();
function dbAdapter(db) {
  return {prepare(sql) {return {bind(...args) {const statement=db.prepare(sql);return {
    async first(){return statement.get(...args)??null;},
    async all(){return {results:statement.all(...args)};},
    async run(){return {meta:{changes:Number(statement.run(...args).changes)}};}
  };}};}};
}
const env = db => ({DB:dbAdapter(db), INGEST_TOKEN:"writer", READ_TOKEN:"reader"});
const doc = (changes={}) => ({
  ...id,race_id:`${date}/R1/C5`,status:"FROZEN_SHADOW_RESEARCH",public_status:"ABSTENTION",
  private_research_only:true,scheduled_start:now(600_000),frozen_at:now(-5000),
  archive_refs:[{snapshot_type:"programme",verified:true},{snapshot_type:"participants",verified:true}],
  ...changes
});
function forecast(f) {
  const encoded=text(f);
  return {...id,scheduled_start:f.scheduled_start,forecast_sha256:sha(encoded),forecast_json:encoded};
}
function settlement(f,changes={}) {
  const s={race_id:`${date}/R1/C5`,forecast_sha256:f.forecast_sha256,
    status:"SETTLED_SHADOW_RESEARCH",public_status:"ABSTENTION",available_at:now(-5000),
    archive_refs:[{snapshot_type:"participants",verified:true},{snapshot_type:"result",verified:true}],
    ...changes};
  const encoded=text(s);
  return {...id,forecast_sha256:f.forecast_sha256,settlement_sha256:sha(encoded),settlement_json:encoded};
}
async function request(db,path,{token="reader",body}={}) {
  const r=await worker.fetch(new Request("https://archive.example"+path,{
    method:body===undefined?"GET":"POST",headers:token?{Authorization:"Bearer "+token,"Content-Type":"application/json"}:{},
    ...(body===undefined?{}:{body:JSON.stringify(body)})
  }),env(db));
  return {status:r.status,body:await r.json(),cache:r.headers.get("Cache-Control")};
}
function memory(t){const db=new DatabaseSync(":memory:");db.exec(migration);t.after(()=>db.close());return db;}
test("forecast and proof are persisted atomically, re-readable after process restart, immutable",async t=>{
  const dir=mkdtempSync(join(tmpdir(),"shadow-journal-"));t.after(()=>rmSync(dir,{recursive:true,force:true}));
  const filename=join(dir,"ledger.sqlite");
  let db=new DatabaseSync(filename);db.exec(migration);
  const f=forecast(doc());
  const written=await request(db,"/v1/shadow-forecasts",{token:"writer",body:f});
  assert.equal(written.status,200);
  assert.equal(written.body.forecast_sha256,f.forecast_sha256);
  assert.ok(Date.parse(written.body.created_at)<Date.parse(f.scheduled_start)-60000);
  assert.ok(!("forecast_json" in written.body));
  assert.equal(written.cache,"no-store");
  db.close();
  db=new DatabaseSync(filename);t.after(()=>db.close());
  const proof=await request(db,"/v1/shadow-forecasts?"+q);
  assert.deepEqual(proof.body,written.body);
  const restored=await request(db,"/v1/shadow-journal?"+q);
  assert.equal(restored.body.forecast_json,f.forecast_json);
  assert.equal(sha(restored.body.forecast_json),f.forecast_sha256);
  assert.equal(restored.body.settlement_json,null);
  const retry=await request(db,"/v1/shadow-forecasts",{token:"writer",body:f});
  assert.deepEqual(retry.body,written.body);
  const different=forecast({...JSON.parse(f.forecast_json),different:true});
  assert.equal((await request(db,"/v1/shadow-forecasts",{token:"writer",body:different})).status,409);
  assert.throws(()=>db.exec("UPDATE shadow_forecast_commitments SET forecast_json='{}'"));
  assert.throws(()=>db.exec("DELETE FROM shadow_forecast_commitments"));
});
test("authorization denies anonymous reads and all reader writes including cycles",async t=>{
  const db=memory(t);
  for(const path of ["/v1/shadow-forecasts","/v1/shadow-settlements","/v1/shadow-journal","/v1/shadow-cycles"]){
    assert.equal((await request(db,path,{token:null})).status,401);
    assert.equal((await request(db,path,{body:{}})).status,401);
  }
  const response=await worker.fetch(new Request("https://archive.example/v1/shadow-forecasts",{
    method:"POST",headers:{Authorization:"Bearer same"},body:JSON.stringify(forecast(doc()))
  }),{...env(db),INGEST_TOKEN:"same",READ_TOKEN:"same"});
  assert.equal(response.status,401);
});
test("server rejects late forecast, future freeze, tampering and false labels",async t=>{
  const db=memory(t);
  for(const [body,status] of [
    [forecast(doc({scheduled_start:now(30_000)})),409],
    [forecast(doc({scheduled_start:now(-1000)})),409],
    [forecast(doc({frozen_at:now(60_000)})),409],
    [{...forecast(doc()),forecast_sha256:"b".repeat(64)},422],
    [{...forecast(doc()),created_at:now(-900_000)},422],
    [forecast(doc({private_research_only:false})),422],
    [forecast(doc({race_id:"other"})),422]
  ])assert.equal((await request(db,"/v1/shadow-forecasts",{token:"writer",body})).status,status);
  assert.equal(db.prepare("SELECT COUNT(*) n FROM shadow_forecast_commitments").get().n,0);
});
test("settlement ties exact forecast to durable official document; cannot settle before start",async t=>{
  const db=memory(t);
  const future=forecast(doc());
  assert.equal((await request(db,"/v1/shadow-forecasts",{token:"writer",body:future})).status,200);
  assert.equal((await request(db,"/v1/shadow-settlements",{token:"writer",body:settlement(future)})).status,409);
  // Independent synthetic fixture represents a commitment from a past run.
  // No production data is touched or backfilled.
  const pastId={...id,race:6};
  const f=doc({...pastId,race_id:`${date}/R1/C6`,scheduled_start:now(-1_200_000),frozen_at:now(-1_800_000)});
  const raw=text(f), digest=sha(raw);
  db.prepare("INSERT INTO shadow_forecast_commitments (race_date,meeting,race,forecast_sha256,scheduled_start,forecast_json,created_at) VALUES (?,?,?,?,?,?,?)")
    .run(date,1,6,digest,f.scheduled_start,raw,now(-1_700_000));
  const body={...settlement({forecast_sha256:digest},{race_id:f.race_id}),...pastId};
  const written=await request(db,"/v1/shadow-settlements",{token:"writer",body});
  assert.equal(written.status,200);
  const restored=await request(db,"/v1/shadow-journal?"+new URLSearchParams(pastId));
  assert.equal(restored.body.settlement_json,body.settlement_json);
  assert.equal(sha(restored.body.settlement_json),body.settlement_sha256);
  assert.deepEqual((await request(db,"/v1/shadow-settlements",{token:"writer",body})).body,written.body);
  const changed={...JSON.parse(body.settlement_json),available_at:now(-10000)};
  const value=text(changed);
  assert.equal((await request(db,"/v1/shadow-settlements",{token:"writer",body:{...body,settlement_json:value,settlement_sha256:sha(value)}})).status,409);
  assert.throws(()=>db.exec("UPDATE shadow_settlements SET settlement_json='{}'"));
  assert.throws(()=>db.exec("DELETE FROM shadow_settlements"));
  const page=await request(db,"/v1/shadow-journal?limit=1");
  assert.equal(page.body.results.length,1);
  assert.ok(!("forecast_json" in page.body.results[0]));
  const next=await request(db,"/v1/shadow-journal?limit=1&after="+encodeURIComponent(page.body.next_after));
  assert.equal(next.body.results[0].race,6);
  assert.equal((await request(db,"/v1/shadow-journal?after=broken")).status,422);
});
test("all cycle outcomes including misses are durably recorded without a fabricated forecast",async t=>{
  const db=memory(t);
  const raw=text({race_date:date,mode:"SHADOW_RESEARCH_CYCLE",entries:[
    {race_id:`${date}/R1/C5`,status:"MISSED_PRE_START"}]});
  const body={race_date:date,cycle_sha256:sha(raw),cycle_json:raw};
  const written=await request(db,"/v1/shadow-cycles",{token:"writer",body});
  assert.equal(written.status,200);
  assert.deepEqual((await request(db,"/v1/shadow-cycles",{token:"writer",body})).body,written.body);
  const listing=await request(db,"/v1/shadow-cycles?race_date="+date);
  assert.equal(listing.body.results.length,1);
  assert.ok(!("cycle_json" in listing.body.results[0]));
  const restored=await request(db,"/v1/shadow-cycles?race_date="+date+"&cycle_sha256="+body.cycle_sha256);
  assert.equal(restored.body.cycle_json,raw);
  assert.equal(db.prepare("SELECT COUNT(*) n FROM shadow_forecast_commitments").get().n,0);
  assert.throws(()=>db.exec("DELETE FROM shadow_cycles"));
});
test("PMU retries return existing snapshot identity and reject conflicting content",async t=>{
  const db=memory(t);
  db.exec(readFileSync(new URL("../migrations/0001_initial.sql",import.meta.url),"utf8"));
  const payload={programme:{reunions:[]}}, canonical=JSON.stringify(payload);
  const snapshot={snapshot_type:"programme",race_date:date,meeting:null,race:null,payload,
    payload_canonical_json:canonical,provenance:{
      source_url:"https://online.turfinfo.api.pmu.fr/rest/client/61/programme/31122026",
      fetched_at:now(-1000),http_status:200,raw_bytes:canonical.length,
      raw_sha256:sha(canonical),payload_sha256:sha(canonical)}};
  const first=await request(db,"/v1/snapshots",{token:"writer",body:snapshot});
  const retry=await request(db,"/v1/snapshots",{token:"writer",body:snapshot});
  assert.equal(first.status,201);assert.equal(retry.status,200);
  assert.equal(retry.body.inserted,false);assert.equal(first.body.snapshot_id,retry.body.snapshot_id);
  const changed={programme:{reunions:[1]}},changedText=JSON.stringify(changed);
  assert.equal((await request(db,"/v1/snapshots",{token:"writer",body:{...snapshot,payload:changed,
    payload_canonical_json:changedText,provenance:{...snapshot.provenance,payload_sha256:sha(changedText)}}})).status,409);
  assert.equal(db.prepare("SELECT COUNT(*) n FROM pmu_snapshots").get().n,1);
});
