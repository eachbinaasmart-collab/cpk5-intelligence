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
  const configured = env.INGEST_TOKEN;
  const supplied = (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "");
  if (!supplied) return false;
  if (configured && await constantTimeEqual(configured, supplied)) return true;
  // Optional separate token: read access only, cannot ingest or mutate.
  return request.method === "GET" && Boolean(env.READ_TOKEN) &&
    await constantTimeEqual(env.READ_TOKEN, supplied);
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

    // Private, one commitment per race. D1 sets the clock, never the client.
    if (url.pathname === "/v1/shadow-forecasts" && ["GET", "POST"].includes(request.method)) {
      const write = request.method === "POST";
      let body;
      try {
        body = write ? await request.json() : {
          race_date: url.searchParams.get("race_date"),
          meeting: Number(url.searchParams.get("meeting")),
          race: Number(url.searchParams.get("race"))
        };
      } catch {
        return json({ error: "invalid_json" }, 400);
      }
      if (!validDate(body?.race_date) || ![body.meeting, body.race].every(n => Number.isInteger(n) && n >= 1 && n <= 99)
          || (write && (!isSha256(body.forecast_sha256) ||
              typeof body.scheduled_start !== "string" ||
              !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)$/.test(body.scheduled_start) ||
              !Number.isFinite(Date.parse(body.scheduled_start)) || "created_at" in body))) {
        return json({ error: "invalid_commitment" }, 422);
      }
      const identity = [body.race_date, body.meeting, body.race];
      try {
        // The deadline check and timestamp are evaluated by D1 in the INSERT,
        // including the 60s guard. No update on conflict and no backdating.
        if (write) {
          await env.DB.prepare(
            `INSERT OR IGNORE INTO shadow_forecast_commitments
             (race_date, meeting, race, forecast_sha256, scheduled_start)
             SELECT ?, ?, ?, ?, ? WHERE julianday('now') < julianday(?) - 60.0/86400.0`
          ).bind(...identity, body.forecast_sha256.toLowerCase(), body.scheduled_start, body.scheduled_start).run();
        }
        const row = await env.DB.prepare(
          "SELECT race_date, meeting, race, forecast_sha256, scheduled_start, created_at FROM shadow_forecast_commitments WHERE race_date = ? AND meeting = ? AND race = ?"
        ).bind(...identity).first();
        if (!row) return json({ error: write ? "deadline_elapsed" : "commitment_missing" }, write ? 409 : 404);
        if (write && (row.forecast_sha256 !== body.forecast_sha256.toLowerCase() ||
                      row.scheduled_start !== body.scheduled_start)) {
          return json({ error: "commitment_conflict" }, 409);
        }
        return json(row);
      } catch {
        return json({ error: "commitment_database_unavailable" }, 503);
      }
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

      let payloadJson = JSON.stringify(payload);
      // Legacy clients remain accepted, but a new client sends the exact
      // canonical text so Python's float representation is not lost.
      if (body.payload_canonical_json !== undefined) {
        const canonical = body.payload_canonical_json;
        try {
          if (typeof canonical !== "string" ||
              JSON.stringify(stableValue(JSON.parse(canonical))) !== JSON.stringify(stableValue(payload)) ||
              await shaHex(canonical) !== provenance.payload_sha256.toLowerCase()) {
            return json({ error: "payload_integrity_mismatch" }, 422);
          }
          payloadJson = canonical;
        } catch {
          return json({ error: "payload_integrity_mismatch" }, 422);
        }
      }
      if (encoder.encode(payloadJson).length > 1_900_000) {
        return json({ error: "payload_too_large", max_bytes: 1900000 }, 413);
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

        const inserted = result.meta?.changes === 1;
        const saved = inserted ? { snapshot_id: snapshotId } : await env.DB.prepare(
          "SELECT snapshot_id FROM pmu_snapshots WHERE source_url = ? AND fetched_at = ? AND raw_sha256 = ?"
        ).bind(provenance.source_url, provenance.fetched_at, provenance.raw_sha256).first();
        if (!saved?.snapshot_id) return json({ error: "snapshot_not_found" }, 503);
        return json({ status: "stored", inserted, snapshot_id: saved.snapshot_id }, inserted ? 201 : 200);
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
