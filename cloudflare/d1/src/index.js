import { isShadowRoute, shadowJournal } from "./shadow_journal.js";

const encoder = new TextEncoder();

function json(data, status = 200) {
  return Response.json(data, {
    status,
    headers: { "Cache-Control": "no-store" },
  });
}

function isSha256(value) {
  return typeof value === "string" && /^[a-f0-9]{64}$/i.test(value);
}

async function digest(value) {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", encoder.encode(value)));
}

function stableValue(value) {
  if (Array.isArray(value)) return value.map(stableValue);
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.keys(value).sort().map(k => [k, stableValue(value[k])]));
  }
  return value;
}

async function shaHex(value) {
  return Array.from(await digest(value), b => b.toString(16).padStart(2, "0")).join("");
}

async function constantTimeEqual(left, right) {
  const a = await digest(left);
  const b = await digest(right);
  let mismatch = 0;
  for (let i = 0; i < a.length; i += 1) mismatch |= a[i] ^ b[i];
  return mismatch === 0;
}

async function authorized(request, env) {
  const supplied = (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "");
  if (!supplied) return false;
  // Give the reader restriction priority in case the two secrets are
  // accidentally identical. That configuration fails closed for writes.
  if (env.READ_TOKEN && await constantTimeEqual(env.READ_TOKEN, supplied)) {
    const path = new URL(request.url).pathname;
    return request.method === "GET" && (path === "/v1/snapshots" || path === "/v1/ordinary-index" || isShadowRoute(path));
  }
  return Boolean(env.INGEST_TOKEN) && await constantTimeEqual(env.INGEST_TOKEN, supplied);
}

function validDate(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/health") {
      try {
        await env.DB.prepare("SELECT 1 AS ok").first();
        return json({ status: "ok", service: "cpk5-pmu-archive" });
      } catch {
        return json({ status: "unavailable", service: "cpk5-pmu-archive" }, 503);
      }
    }

    if (!(await authorized(request, env))) {
      return json({ error: "unauthorized" }, 401);
    }

    if (isShadowRoute(url.pathname)) return shadowJournal(request,env);

    // Metadata only; the reader still verifies raw D1 payloads independently.
    if (url.pathname === "/v1/ordinary-index" && request.method === "GET") {
      const day=url.searchParams.get("date"), cursor=url.searchParams.get("after") || "0";
      if (!validDate(day) || !/^\d{1,15}$/.test(cursor) || !Number.isSafeInteger(Number(cursor))) {
        return json({error:"invalid_ordinary_cursor"},422);
      }
      try {
        const result=await env.DB.prepare(
          `SELECT i.seq,i.meeting AS indexed_meeting,i.race AS indexed_race,
                  s.snapshot_id,s.race_date,s.snapshot_type,s.meeting,s.race,s.fetched_at,s.payload_sha256
           FROM ordinary_programme_refs i JOIN pmu_snapshots s ON s.snapshot_id=i.snapshot_id
           WHERE i.race_date=? AND i.seq>? ORDER BY i.seq LIMIT 100`
        ).bind(day,Number(cursor)).all();
        const rows=result.results || [];
        return json({results:rows,pagination:"ordinary_seq_v1",next_after:rows.length===100?rows[99].seq:null});
      } catch { return json({error:"ordinary_index_unavailable"},503); }
    }



    if (request.method === "POST" && url.pathname === "/v1/snapshots") {
      let body;
      try {
        body = await request.json();
      } catch {
        return json({ error: "invalid_json" }, 400);
      }

      const provenance = body?.provenance;
      const payload = body?.payload;
      const allowedTypes = ["programme", "participants", "result"];
      if (!allowedTypes.includes(body?.snapshot_type)
        || !validDate(body?.race_date)
        || typeof provenance?.source_url !== "string"
        || !provenance.source_url.startsWith("https://online.turfinfo.api.pmu.fr/rest/client/")
        || typeof provenance?.fetched_at !== "string"
        || provenance.http_status !== 200
        || !isSha256(provenance.raw_sha256)
        || !isSha256(provenance.payload_sha256)
        || !Number.isInteger(provenance.raw_bytes) || provenance.raw_bytes < 0
        || !payload || typeof payload !== "object") {
        return json({ error: "invalid_snapshot" }, 422);
      }

      // Preserve the source canonical text instead of normalizing numbers in JS.
      // Legacy clients are allowed only when the exact stored bytes match their hash.
      const suppliedCanonical = body.payload_canonical_json;
      if (suppliedCanonical !== undefined && typeof suppliedCanonical !== "string") {
        return json({ error: "invalid_canonical_payload" }, 422);
      }
      const payloadJson = suppliedCanonical === undefined ? JSON.stringify(payload) : suppliedCanonical;
      if (encoder.encode(payloadJson).length > 1_900_000) {
        return json({ error: "payload_too_large", max_bytes: 1900000 }, 413);
      }
      try {
        if (suppliedCanonical !== undefined &&
            JSON.stringify(stableValue(JSON.parse(payloadJson))) !== JSON.stringify(stableValue(payload))) {
          return json({ error: "divergent_canonical_payload" }, 422);
        }
        if (await shaHex(payloadJson) !== provenance.payload_sha256.toLowerCase()) {
          return json({ error: "payload_hash_mismatch" }, 422);
        }
      } catch {
        return json({ error: "invalid_canonical_payload" }, 422);
      }

      const snapshotId = crypto.randomUUID();
      try {
        const result = await env.DB.prepare(
          `INSERT OR IGNORE INTO pmu_snapshots
          (snapshot_id, snapshot_type, race_date, meeting, race, fetched_at,
           source_url, http_status, content_type, raw_bytes, raw_sha256, payload_sha256, payload_json)
          VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
        ).bind(
          snapshotId,
          body.snapshot_type,
          body.race_date,
          Number.isInteger(body.meeting) ? body.meeting : null,
          Number.isInteger(body.race) ? body.race : null,
          provenance.fetched_at,
          provenance.source_url,
          provenance.http_status,
          String(provenance.content_type || "application/json"),
          provenance.raw_bytes,
          provenance.raw_sha256,
          provenance.payload_sha256,
          payloadJson,
        ).run();

        const inserted = (result.meta?.changes || 0) === 1;
        let storedId = snapshotId;
        if (!inserted) {
          // An idempotent retry must return the original row, not a fabricated UUID.
          const existing = await env.DB.prepare(
            `SELECT snapshot_id, snapshot_type, race_date, meeting, race, payload_sha256, payload_json
             FROM pmu_snapshots WHERE source_url=? AND fetched_at=? AND raw_sha256=?`
          ).bind(provenance.source_url, provenance.fetched_at, provenance.raw_sha256).first();
          if (!existing || existing.snapshot_type !== body.snapshot_type ||
              existing.race_date !== body.race_date ||
              existing.meeting !== (Number.isInteger(body.meeting) ? body.meeting : null) ||
              existing.race !== (Number.isInteger(body.race) ? body.race : null) ||
              existing.payload_sha256 !== provenance.payload_sha256 || existing.payload_json !== payloadJson) {
            return json({error:"snapshot_conflict"},409);
          }
          storedId = existing.snapshot_id;
        }
        return json({status:"stored", inserted, snapshot_id:storedId}, inserted ? 201 : 200);
      } catch {
        return json({ error: "database_write_failed" }, 503);
      }
    }

    if (request.method === "GET" && url.pathname === "/v1/snapshots") {
      const conditions = [];
      const values = [];
      const raceDate = url.searchParams.get("date");
      const snapshotType = url.searchParams.get("type");
      const meeting = url.searchParams.get("meeting");
      const race = url.searchParams.get("race");
      if (raceDate) {
        if (!validDate(raceDate)) return json({ error: "invalid_date" }, 422);
        conditions.push("race_date = ?");
        values.push(raceDate);
      }
      if (snapshotType) {
        if (!["programme", "participants", "result"].includes(snapshotType)) {
          return json({ error: "invalid_type" }, 422);
        }
        conditions.push("snapshot_type = ?");
        values.push(snapshotType);
      }
      if (meeting && /^\d+$/.test(meeting)) {
        conditions.push("meeting = ?");
        values.push(Number(meeting));
      }
      if (race && /^\d+$/.test(race)) {
        conditions.push("race = ?");
        values.push(Number(race));
      }
      const fingerprint = url.searchParams.get("payload_sha256");
      if (fingerprint !== null) {
        if (!isSha256(fingerprint)) return json({ error: "invalid_hash" }, 422);
        conditions.push("payload_sha256 = ?");
        values.push(fingerprint);
      }
      const fetched = url.searchParams.get("fetched_at");
      if (fetched !== null) {
        conditions.push("fetched_at = ?");
        values.push(fetched);
      }
      // Opt-in stable metadata pagination for bounded archival jobs. Legacy
      // clients still see the original fetched_at ordering and exact filters.
      const byId = url.searchParams.get("order") === "id";
      const after = url.searchParams.get("after_id");
      if (byId && (!raceDate || url.searchParams.get("include_payload") === "1" || fingerprint !== null || fetched !== null) ||
          after !== null && (!byId || !/^[A-Za-z0-9_-]{1,100}$/.test(after))) {
        return json({ error: "invalid_snapshot_pagination" }, 422);
      }
      if (after !== null) {
        conditions.push("snapshot_id > ?");
        values.push(after);
      }
      const requestedLimit = Number.parseInt(url.searchParams.get("limit") || "50", 10);
      const limit = Number.isFinite(requestedLimit)
        ? Math.min(100, Math.max(1, requestedLimit))
        : 50;
      const includePayload = url.searchParams.get("include_payload") === "1";
      const columns = includePayload ? "*" :
        "snapshot_id, schema_version, snapshot_type, race_date, meeting, race, fetched_at, source_url, http_status, content_type, raw_bytes, raw_sha256, payload_sha256, created_at";
      const where = conditions.length ? `WHERE ${conditions.join(" AND ")}` : "";
      const statement = env.DB.prepare(
        `SELECT ${columns} FROM pmu_snapshots ${where} ORDER BY ${byId ? "snapshot_id ASC" : "fetched_at DESC"} LIMIT ?`
      ).bind(...values, limit);
      const result = await statement.all();
      const rows = result.results || [];
      return json({ results: rows, count: rows.length,
        ...(byId ? { pagination: "snapshot_id_asc_v1", next_after_id: rows.length === limit ? rows[rows.length - 1].snapshot_id : null } : {})
      });
    }

    return json({ error: "not_found" }, 404);
  },
};

