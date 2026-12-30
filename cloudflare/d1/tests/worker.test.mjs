import test from "node:test";
import assert from "node:assert/strict";
import worker from "../src/index.js";

const encoder = new TextEncoder();
async function sha(value) {
  const bytes = await crypto.subtle.digest("SHA-256", encoder.encode(value));
  return Array.from(new Uint8Array(bytes), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function fakeDb(changes = 1) {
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
              return { meta: { changes } };
            },
            async all() {
              return { results: [] };
            },
            async first() {
              return { snapshot_id: "existing" };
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
  const duplicate = await worker.fetch(request.clone(), { DB: fakeDb(0), INGEST_TOKEN: "test-token" });
  assert.equal(duplicate.status, 200);
  assert.deepEqual(await duplicate.json(), { status: "stored", inserted: false, snapshot_id: "existing" });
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

test("GET filters before LIMIT by fingerprint and collection time", async () => {
  const db = fakeDb();
  const digest = "a".repeat(64);
  const stamp = "2026-12-26T08:00:00+00:00";
  const params = new URLSearchParams({ payload_sha256: digest, fetched_at: stamp });
  const req = new Request("https://example.org/v1/snapshots?" + params, {
    headers: { Authorization: "Bearer fake" }
  });
  const res = await worker.fetch(req, { DB: db, INGEST_TOKEN: "fake" });
  assert.equal(res.status, 200);
  assert.match(db.state.sql, /payload_sha256 = \? AND fetched_at = \?.*LIMIT/);
  assert.deepEqual(db.state.values, [digest, stamp, 50]);
  assert.equal(db.state.writes, 0);
});

test("POST preserves verified canonical numeric representation and rejects mismatch", async () => {
  const db = fakeDb();
  const canonical = '{"rapport":2.0,"x":true}';
  const snapshot = {
    snapshot_type: "participants", race_date: "2026-12-25", meeting: 1, race: 1,
    provenance: {
      source_url: "https://online.turfinfo.api.pmu.fr/rest/client/61/programme/25122026/R1/C1/participants",
      fetched_at: "2026-12-25T12:00:00Z", http_status: 200,
      raw_bytes: encoder.encode(canonical).length,
      raw_sha256: await sha(canonical), payload_sha256: await sha(canonical)
    },
    payload: { x: true, rapport: 2 },
    payload_canonical_json: canonical
  };
  const make = body => new Request("https://archive.example.workers.dev/v1/snapshots", {
    method: "POST", headers: { Authorization: "Bearer test-token" }, body: JSON.stringify(body)
  });
  const ok = await worker.fetch(make(snapshot), {DB: db, INGEST_TOKEN: "test-token"});
  assert.equal(ok.status, 201);
  assert.equal(db.state.values[12], canonical);
  const bad = await worker.fetch(make({...snapshot,payload_canonical_json:'{"rapport":3.0,"x":true}'}),
                                 {DB: db, INGEST_TOKEN:"test-token"});
  assert.equal(bad.status,422);
  assert.equal(db.state.writes,1);
});

test("separate read token can read but cannot write", async () => {
  const db = fakeDb();
  const env = {DB: db, INGEST_TOKEN: "writer", READ_TOKEN: "reader"};
  const get = new Request("https://archive.example/v1/snapshots?date=2026-12-25",
                          {headers: {Authorization: "Bearer reader"}});
  assert.equal((await worker.fetch(get,env)).status,200);
  const post = new Request("https://archive.example/v1/snapshots",
                           {method:"POST", headers:{Authorization:"Bearer reader"},body:"{}"});
  assert.equal((await worker.fetch(post,env)).status,401);
  assert.equal(db.state.writes,0);
});

test("optional keyset metadata paging filters by date and snapshot id", async () => {
  const db = fakeDb();
  const req = new Request("https://example.org/v1/snapshots?date=2026-12-29&type=participants&order=id&after_id=abc-123&limit=100",
    { headers: { Authorization: "Bearer read-token" } });
  const response = await worker.fetch(req, { DB: db, READ_TOKEN: "read-token" });
  assert.equal(response.status, 200);
  assert.match(db.state.sql, /race_date = \? AND snapshot_type = \? AND snapshot_id > \? ORDER BY snapshot_id ASC LIMIT/);
  assert.deepEqual(db.state.values, ["2026-12-29", "participants", "abc-123", 100]);
  assert.deepEqual(await response.json(), {results:[],count:0,pagination:"snapshot_id_asc_v1",next_after_id:null});
  const bad = new Request("https://example.org/v1/snapshots?order=id&after_id=abc", {headers:{Authorization:"Bearer read-token"}});
  assert.equal((await worker.fetch(bad,{DB:db,READ_TOKEN:"read-token"})).status,422);
});

test("shadow commitment endpoint authenticates, is immutable, and forbids client timestamps", async () => {
  let saved = null, writes = 0;
  const db = {
    prepare(sql) {
      return {bind(...args) {
        return {
          async run() {
            assert.match(sql, /julianday\('now'\)/);
            assert.match(sql, /INSERT OR IGNORE/);
            writes++;
            if (!saved) {
              const [race_date, meeting, race, forecast_sha256, scheduled_start] = args;
              saved = {race_date, meeting, race, forecast_sha256, scheduled_start,
                       created_at: "2026-12-30T12:00:00.000Z"};
            }
            return {meta:{changes:1}};
          },
          async first() { return saved; }
        };
      }};
    }
  };
  const env = {DB:db, INGEST_TOKEN:"writer", READ_TOKEN:"reader"};
  const url = "https://example.org/v1/shadow-forecasts";
  const body = {race_date:"2026-12-30", meeting:1, race:1,
                forecast_sha256:"a".repeat(64), scheduled_start:"2026-12-30T13:00:00+00:00"};
  const post = (b, token="writer") => new Request(url, {method:"POST",
      headers:{Authorization:"Bearer "+token},body:JSON.stringify(b)});
  assert.equal((await worker.fetch(post(body,"reader"),env)).status,401);
  assert.equal((await worker.fetch(post({...body,created_at:"fake"}),env)).status,422);
  assert.equal(writes,0);
  const first = await worker.fetch(post(body),env);
  assert.equal(first.status,200);
  assert.equal((await first.json()).created_at,saved.created_at);
  assert.equal((await worker.fetch(post({...body,forecast_sha256:"b".repeat(64)}),env)).status,409);
  const params = new URLSearchParams({race_date:body.race_date, meeting:"1",race:"1"});
  const response = await worker.fetch(new Request(url+"?"+params,{headers:{Authorization:"Bearer reader"}}),env);
  assert.equal(response.status,200);
  assert.equal((await response.json()).forecast_sha256,body.forecast_sha256);
});
