import test from "node:test";
import assert from "node:assert/strict";
import worker from "../src/index.js";

const encoder = new TextEncoder();
async function sha(value) {
  const bytes = await crypto.subtle.digest("SHA-256", encoder.encode(value));
  return Array.from(new Uint8Array(bytes), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function fakeDb() {
  const state = { sql: "", values: [], writes: 0 };
  return {
    state,
    prepare(sql) {
      state.sql = sql;
      return {
        bind(...values) {
          state.values = values;
          return {
            async run() {
              state.writes += 1;
              return { meta: { changes: 1 } };
            },
            async all() {
              return { results: [] };
            },
            async first() {
              return { ok: 1 };
            },
          };
        },
        async first() {
          return { ok: 1 };
        },
      };
    },
  };
}

test("POST stores a validated PMU result snapshot with raw byte metadata", async () => {
  const db = fakeDb();
  const payload = { arriveeDefinitive: true, ordreArrivee: [[3], [1]] };
  const raw = JSON.stringify(payload);
  const snapshot = {
    snapshot_type: "result",
    race_date: "2026-12-25",
    meeting: 1,
    race: 5,
    provenance: {
      source_url: "https://online.turfinfo.api.pmu.fr/rest/client/61/programme/25122026/R1/C5",
      fetched_at: "2026-12-26T00:00:00.000Z",
      http_status: 200,
      content_type: "application/json",
      raw_bytes: encoder.encode(raw).length,
      raw_sha256: await sha(raw),
      payload_sha256: await sha(raw),
    },
    payload,
  };
  const request = new Request("https://archive.example.workers.dev/v1/snapshots", {
    method: "POST",
    headers: {
      Authorization: "Bearer test-token",
      "Content-Type": "application/json",
    },
    body: JSON.stringify(snapshot),
  });
  const response = await worker.fetch(request, { DB: db, INGEST_TOKEN: "test-token" });
  const result = await response.json();

  assert.equal(response.status, 201);
  assert.equal(result.status, "stored");
  assert.equal(result.inserted, true);
  assert.equal(db.state.writes, 1);
  assert.match(db.state.sql, /raw_bytes/);
  assert.equal(db.state.values.length, 13);
  assert.equal(db.state.values[9], snapshot.provenance.raw_bytes);
});

test("POST rejects a request without the archive token", async () => {
  const db = fakeDb();
  const request = new Request("https://archive.example.workers.dev/v1/snapshots", {
    method: "POST",
    body: "{}",
  });
  const response = await worker.fetch(request, { DB: db, INGEST_TOKEN: "test-token" });
  assert.equal(response.status, 401);
  assert.equal(db.state.writes, 0);
});

test("GET health checks D1 without exposing archive data", async () => {
  const db = fakeDb();
  const request = new Request("https://archive.example.workers.dev/health");
  const response = await worker.fetch(request, { DB: db });
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { status: "ok", service: "cpk5-pmu-archive" });
});

test("reader token restores snapshots via exact filters but cannot write", async () => {
  const db = fakeDb();
  const env = { DB: db, INGEST_TOKEN:"writer", READ_TOKEN:"reader" };
  const digest = "a".repeat(64);
  const params = new URLSearchParams({date:"2026-12-26",type:"participants",meeting:"1",race:"5",
    payload_sha256:digest,fetched_at:"2026-12-26T12:00:00+00:00",include_payload:"1"});
  const get = new Request("https://archive.example/v1/snapshots?"+params,{headers:{Authorization:"Bearer reader"}});
  assert.equal((await worker.fetch(get,env)).status,200);
  assert.match(db.state.sql,/payload_sha256 = \? AND fetched_at = \?/);
  assert.deepEqual(db.state.values,["2026-12-26","participants",1,5,digest,"2026-12-26T12:00:00+00:00",50]);
  const post = new Request("https://archive.example/v1/snapshots",{method:"POST",headers:{Authorization:"Bearer reader"},body:"{}"});
  assert.equal((await worker.fetch(post,env)).status,401);
  assert.equal(db.state.writes,0);
});

test("reader token must never authorize a write, even when misconfigured equal to writer", async () => {
  const db = fakeDb();
  const env = { DB: db, INGEST_TOKEN:"same", READ_TOKEN:"same" };
  const post = new Request("https://archive.example/v1/snapshots",{method:"POST",headers:{Authorization:"Bearer same"},body:"{}"});
  assert.equal((await worker.fetch(post,env)).status,401);
  assert.equal(db.state.writes,0);
});

test("bounded metadata inventory supports stable id pagination; reject invalid cursor", async () => {
  const db = fakeDb();
  const env = { DB: db, INGEST_TOKEN:"writer", READ_TOKEN:"reader" };
  const request = q => new Request("https://archive.example/v1/snapshots?"+q,{headers:{Authorization:"Bearer reader"}});
  const received = await worker.fetch(request("date=2026-12-26&type=result&order=id&after_id=abc-123&limit=100"),env);
  assert.equal(received.status,200);
  assert.match(db.state.sql,/snapshot_id > \? ORDER BY snapshot_id ASC LIMIT/);
  assert.deepEqual(db.state.values,["2026-12-26","result","abc-123",100]);
  assert.deepEqual(await received.json(),{results:[],count:0,pagination:"snapshot_id_asc_v1",next_after_id:null});
  assert.equal((await worker.fetch(request("date=2026-12-26&after_id=abc"),env)).status,422);
  assert.equal(db.state.writes,0);
});

function canonicalSnapshot(payload, canonical, fingerprint) {
  return {
    snapshot_type: "participants", race_date: "2026-12-26", meeting: 1, race: 5,
    provenance: {source_url:"https://online.turfinfo.api.pmu.fr/rest/client/61/programme/26122026/R1/C5/participants",
      fetched_at:"2026-12-26T12:00:00Z", http_status:200, raw_bytes:128, raw_sha256:"a".repeat(64),
      payload_sha256:fingerprint},
    payload, ...(canonical === undefined ? {} : {payload_canonical_json: canonical}),
  };
}
function post(snapshot) {
  return new Request("https://archive.example/v1/snapshots", {
    method:"POST", headers:{Authorization:"Bearer writer","Content-Type":"application/json"},
    body:JSON.stringify(snapshot),
  });
}
test("canonical Python float text survives D1 ingestion byte for byte", async () => {
  const db = fakeDb(), canonical = '{"a":2.0,"z":1e-07}';
  const response = await worker.fetch(post(canonicalSnapshot({z:1e-7,a:2},canonical,await sha(canonical))),
                                     {DB:db,INGEST_TOKEN:"writer"});
  assert.equal(response.status,201);
  assert.equal(db.state.writes,1);
  assert.equal(db.state.values[12],canonical);
  assert.equal(await sha(db.state.values[12]),await sha(canonical));
});
test("legacy normalization that changes the declared hash must never be stored", async () => {
  const db = fakeDb();
  const response = await worker.fetch(post(canonicalSnapshot({a:2},undefined,await sha('{"a":2.0}'))),
                                     {DB:db,INGEST_TOKEN:"writer"});
  assert.equal(response.status,422);
  assert.equal((await response.json()).error,"payload_hash_mismatch");
  assert.equal(db.state.writes,0);
});
test("canonical text with correct hash but divergent data must never be stored", async () => {
  const db = fakeDb(), canonical = '{"a":3.0}';
  const response = await worker.fetch(post(canonicalSnapshot({a:2},canonical,await sha(canonical))),
                                     {DB:db,INGEST_TOKEN:"writer"});
  assert.equal(response.status,422);
  assert.equal((await response.json()).error,"divergent_canonical_payload");
  assert.equal(db.state.writes,0);
});
test("malformed or incorrect canonical input fails closed", async () => {
  const db = fakeDb();
  for (const [canonical, hash] of [["not-json","a".repeat(64)], ['{"a":2.0}',"b".repeat(64)]]) {
    const response = await worker.fetch(post(canonicalSnapshot({a:2},canonical,hash)),{DB:db,INGEST_TOKEN:"writer"});
    assert.equal(response.status,422);
  }
  assert.equal(db.state.writes,0);
});

test("ordinary index is metadata-only, read-authorized, paginated and fail-closed", async () => {
  const db=fakeDb(), env={DB:db,READ_TOKEN:"reader",INGEST_TOKEN:"writer"};
  const req=(method,token,query)=>new Request("https://archive.example/v1/ordinary-index?"+query,
    {method,headers:{Authorization:"Bearer "+token}});
  const r=await worker.fetch(req("GET","reader","date=2026-12-26&after=23"),env);
  assert.equal(r.status,200);
  assert.equal((await r.json()).pagination,"ordinary_seq_v1");
  assert.match(db.state.sql,/i.seq>\? ORDER BY i.seq LIMIT 100/);
  assert.deepEqual(db.state.values,["2026-12-26",23]);
  assert.doesNotMatch(db.state.sql,/payload_json/);
  assert.equal((await worker.fetch(req("POST","reader","date=2026-12-26"),env)).status,401);
  assert.equal((await worker.fetch(req("GET","wrong","date=2026-12-26"),env)).status,401);
  assert.equal((await worker.fetch(req("GET","reader","date=2026-12-26&after=-1"),env)).status,422);
});
