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
