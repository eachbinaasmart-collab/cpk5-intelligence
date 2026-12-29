// Run from the repository root under Node 24. No external services.
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import worker from "../cloudflare/d1/src/index.js";

const db = new DatabaseSync(":memory:");
db.exec(readFileSync("cloudflare/d1/migrations/0001_initial.sql", "utf8"));
const env = {
  INGEST_TOKEN: "fake",
  DB: {
    prepare(sql) {
      const statement = db.prepare(sql);
      return {
        bind(...args) {
          return {
            run: () => ({ meta: statement.run(...args) }),
            first: () => statement.get(...args),
            all: () => ({ results: statement.all(...args) }),
          };
        },
      };
    },
  },
};
const headers = { Authorization: "Bearer fake" };
const uri = "https://example.org/v1/snapshots";
async function send(body) {
  const request = new Request(uri, { method: "POST", headers, body: JSON.stringify(body) });
  return (await worker.fetch(request, env)).json();
}
async function query(params) {
  const request = new Request(uri + "?" + new URLSearchParams(params), { headers });
  return (await (await worker.fetch(request, env)).json()).results;
}

const snapshot = {
  snapshot_type: "programme", race_date: "2026-12-26", payload: { ok: true },
  provenance: {
    source_url: "https://online.turfinfo.api.pmu.fr/rest/client/61/programme/26122026",
    http_status: 200, raw_bytes: 11, raw_sha256: "a".repeat(64), payload_sha256: "b".repeat(64),
  },
};
let first, firstId;
for (let n = 0; n < 150; n++) {
  snapshot.provenance.fetched_at = new Date(Date.UTC(2026, 11, 26, 0, 0, n)).toISOString();
  const result = await send(snapshot);
  assert.equal(result.inserted, true);
  if (n === 0) {
    first = structuredClone(snapshot);
    firstId = result.snapshot_id;
  }
}
const duplicate = await send(first);
assert.equal(duplicate.inserted, false);
assert.equal(duplicate.snapshot_id, firstId);
const base = { date: first.race_date, limit: 100 };
assert.equal((await query(base)).some(row => row.snapshot_id === firstId), false);
const found = await query({
  ...base, payload_sha256: first.provenance.payload_sha256, fetched_at: first.provenance.fetched_at,
});
assert.equal(found.length, 1);
assert.equal(found[0].snapshot_id, firstId);
const paged=[];
let after=null;
for (let n=0; n<3; n++) {
  const params=new URLSearchParams({date:first.race_date,type:"programme",order:"id",limit:"100"});
  if (after!==null) params.set("after_id",after);
  const page=await (await worker.fetch(new Request(uri+"?"+params,{headers}),env)).json();
  assert.equal(page.pagination,"snapshot_id_asc_v1");
  paged.push(...page.results.map(r=>r.snapshot_id));
  after=page.next_after_id;
  if (after===null) break;
}
assert.equal(after,null);
assert.equal(paged.length,150);
assert.deepEqual(paged,[...new Set(paged)].sort());
assert.ok(paged.includes(firstId));
db.close();
console.log("SQLite: 150 rows, duplicate ID, oldest snapshot and keyset pagination OK");
