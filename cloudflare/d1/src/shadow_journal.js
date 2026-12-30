// Private research only. The API preserves byte-level proof and never publishes predictions.
const encoder = new TextEncoder();
const MAX_DOCUMENT = 1_500_000;
const ROUTES = new Set(["/v1/shadow-forecasts", "/v1/shadow-settlements",
  "/v1/shadow-journal", "/v1/shadow-cycles"]);
const HASH = /^[a-f0-9]{64}$/;
const ISO = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)$/;
const PROOF = "race_date, meeting, race, forecast_sha256, scheduled_start, created_at";
const SETTLEMENT = "race_date, meeting, race, forecast_sha256, settlement_sha256, created_at";
const INDEX = `f.race_date, f.meeting, f.race, f.forecast_sha256,
  f.scheduled_start, f.created_at, s.settlement_sha256, s.created_at AS settlement_created_at`;
const JOIN = `FROM shadow_forecast_commitments f LEFT JOIN shadow_settlements s
  ON s.race_date=f.race_date AND s.meeting=f.meeting AND s.race=f.race`;
export const isShadowRoute = (path) => ROUTES.has(path);
const json = (body, status=200) => Response.json(body, {status, headers:{"Cache-Control":"no-store"}});
const error = (code, status=422) => json({error:code},status);

function validDate(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const d = new Date(value+"T00:00:00Z");
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0,10) === value;
}
function time(value) { return typeof value === "string" && ISO.test(value) && Number.isFinite(Date.parse(value)); }
function raceNumber(n) { return Number.isInteger(n) && n>=1 && n<=99; }
function identity(body) {
  return body && validDate(body.race_date) && raceNumber(body.meeting) && raceNumber(body.race) ?
    [body.race_date, body.meeting, body.race] : null;
}
function queryIdentity(url) {
  return identity({race_date:url.searchParams.get("race_date"), meeting:Number(url.searchParams.get("meeting")),
    race:Number(url.searchParams.get("race"))});
}
const raceId = id => `${id[0]}/R${id[1]}/C${id[2]}`;
const sameRace = (doc,id) => doc.race_id===raceId(id);
async function verifiedDocument(text,hash) {
  if(typeof text!=="string" || !HASH.test(hash ?? "") || encoder.encode(text).length>MAX_DOCUMENT) return null;
  try {
    const bytes=new Uint8Array(await crypto.subtle.digest("SHA-256",encoder.encode(text)));
    if(Array.from(bytes,b=>b.toString(16).padStart(2,"0")).join("")!==hash) return null;
    const document=JSON.parse(text);
    return document && typeof document==="object" && !Array.isArray(document) ? document : null;
  } catch {return null;}
}
async function bodyOf(request) {
  try {const body=await request.json(); return body && typeof body==="object" && !Array.isArray(body) ? body:null;}
  catch {return null;}
}
function pageLimit(url) {
  const s=url.searchParams.get("limit")??"50";
  return /^\d{1,3}$/.test(s) && Number(s)>=1 && Number(s)<=100 ? Number(s):null;
}
function cursorOf(row) {return `${row.race_date}|${row.meeting}|${row.race}`;}
function parseCursor(value) {
  if(value===null) return null;
  const parts=value.split("|");
  return parts.length===3 && identity({race_date:parts[0],meeting:Number(parts[1]),race:Number(parts[2])});
}

async function forecasts(request,url,db) {
  if(request.method==="GET") {
    const id=queryIdentity(url);
    if(!id)return error("invalid_race");
    const row=await db.prepare(`SELECT ${PROOF} FROM shadow_forecast_commitments
      WHERE race_date=? AND meeting=? AND race=?`).bind(...id).first();
    return row?json(row):error("commitment_missing",404);
  }
  if(request.method!=="POST")return error("method_not_allowed",405);
  const b=await bodyOf(request),id=identity(b);
  if(!id || !time(b.scheduled_start) || "created_at" in b) return error("invalid_commitment");
  const f=await verifiedDocument(b.forecast_json,b.forecast_sha256);
  if(!f || !sameRace(f,id) || f.race_date!==id[0] || f.meeting!==id[1] || f.race!==id[2] ||
     f.scheduled_start!==b.scheduled_start || !time(f.frozen_at) || f.status!=="FROZEN_SHADOW_RESEARCH" ||
     f.private_research_only!==true || f.public_status!=="ABSTENTION" ||
     !Array.isArray(f.archive_refs) || f.archive_refs.length!==2 ||
     new Set(f.archive_refs.map(ref=>ref?.snapshot_type)).size!==2 ||
     !f.archive_refs.some(ref=>ref?.snapshot_type==="programme") ||
     !f.archive_refs.some(ref=>ref?.snapshot_type==="participants") ||
     f.archive_refs.some(ref=>ref?.verified!==true)) return error("invalid_forecast_document");
  // The payload and the commitment share a single immutable INSERT. A lost client
  // response can be recovered through GET, including after the deadline.
  await db.prepare(`INSERT OR IGNORE INTO shadow_forecast_commitments
    (race_date,meeting,race,forecast_sha256,scheduled_start,forecast_json)
    SELECT ?,?,?,?,?,? WHERE julianday('now') < julianday(?) - 60.0/86400.0
      AND julianday(?) <= julianday('now')`)
    .bind(...id,b.forecast_sha256,b.scheduled_start,b.forecast_json,b.scheduled_start,f.frozen_at).run();
  const row=await db.prepare(`SELECT ${PROOF}, forecast_json FROM shadow_forecast_commitments
    WHERE race_date=? AND meeting=? AND race=?`).bind(...id).first();
  if(!row)return error("deadline_elapsed_or_future_freeze",409);
  if(row.forecast_sha256!==b.forecast_sha256 || row.scheduled_start!==b.scheduled_start ||
     row.forecast_json!==b.forecast_json)return error("commitment_conflict",409);
  const {forecast_json,...proof}=row;
  return json(proof);
}

async function settlements(request,url,db) {
  if(request.method==="GET") {
    const id=queryIdentity(url);
    if(!id)return error("invalid_race");
    const row=await db.prepare(`SELECT ${SETTLEMENT} FROM shadow_settlements
      WHERE race_date=? AND meeting=? AND race=?`).bind(...id).first();
    return row?json(row):error("settlement_missing",404);
  }
  if(request.method!=="POST")return error("method_not_allowed",405);
  const b=await bodyOf(request),id=identity(b);
  if(!id || !HASH.test(b.forecast_sha256??"") || "created_at" in b)return error("invalid_settlement");
  const s=await verifiedDocument(b.settlement_json,b.settlement_sha256);
  if(!s || !sameRace(s,id) || s.forecast_sha256!==b.forecast_sha256 || !time(s.available_at) ||
     s.status!=="SETTLED_SHADOW_RESEARCH" || s.public_status!=="ABSTENTION" ||
     !Array.isArray(s.archive_refs) || s.archive_refs.length!==2 ||
     !s.archive_refs.some(ref=>ref?.snapshot_type==="participants") ||
     !s.archive_refs.some(ref=>ref?.snapshot_type==="result") ||
     s.archive_refs.some(ref=>ref?.verified!==true))return error("invalid_settlement_document");
  await db.prepare(`INSERT OR IGNORE INTO shadow_settlements
    (race_date,meeting,race,forecast_sha256,settlement_sha256,settlement_json)
    SELECT f.race_date,f.meeting,f.race,f.forecast_sha256,?,?
    FROM shadow_forecast_commitments f
    WHERE f.race_date=? AND f.meeting=? AND f.race=? AND f.forecast_sha256=?
      AND julianday(?) > julianday(f.scheduled_start)
      AND julianday(?) <= julianday('now')`)
    .bind(b.settlement_sha256,b.settlement_json,...id,b.forecast_sha256,s.available_at,s.available_at).run();
  const row=await db.prepare(`SELECT ${SETTLEMENT}, settlement_json FROM shadow_settlements
    WHERE race_date=? AND meeting=? AND race=?`).bind(...id).first();
  if(!row)return error("forecast_missing_or_settlement_not_available",409);
  if(row.forecast_sha256!==b.forecast_sha256 || row.settlement_sha256!==b.settlement_sha256 ||
     row.settlement_json!==b.settlement_json)return error("settlement_conflict",409);
  const {settlement_json,...proof}=row;
  return json(proof);
}

async function journal(request,url,db) {
  if(request.method!=="GET")return error("method_not_allowed",405);
  if(["race_date","meeting","race"].some(key=>url.searchParams.has(key))) {
    const id=queryIdentity(url);
    if(!id)return error("invalid_race");
    const row=await db.prepare(`SELECT ${INDEX}, f.forecast_json, s.settlement_json ${JOIN}
      WHERE f.race_date=? AND f.meeting=? AND f.race=?`).bind(...id).first();
    return row?json(row):error("journal_missing",404);
  }
  const limit=pageLimit(url), after=url.searchParams.get("after"), cursor=parseCursor(after);
  if(!limit || (after!==null&&!cursor))return error("invalid_cursor");
  const where=cursor?"WHERE (f.race_date,f.meeting,f.race)>(?,?,?)":"";
  const result=await db.prepare(`SELECT ${INDEX} ${JOIN} ${where}
    ORDER BY f.race_date,f.meeting,f.race LIMIT ?`).bind(...(cursor??[]),limit).all();
  const rows=result.results??[];
  return json({results:rows,next_after:rows.length===limit?cursorOf(rows[rows.length-1]):null});
}

async function cycles(request,url,db) {
  if(request.method==="POST") {
    const b=await bodyOf(request);
    if(!b || !validDate(b.race_date) || "created_at" in b)return error("invalid_cycle");
    const c=await verifiedDocument(b.cycle_json,b.cycle_sha256);
    if(!c || c.mode!=="SHADOW_RESEARCH_CYCLE" || c.race_date!==b.race_date ||
       !Array.isArray(c.entries))return error("invalid_cycle_document");
    await db.prepare(`INSERT OR IGNORE INTO shadow_cycles (race_date,cycle_sha256,cycle_json)
      VALUES (?,?,?)`).bind(b.race_date,b.cycle_sha256,b.cycle_json).run();
    const row=await db.prepare(`SELECT race_date,cycle_sha256,created_at,cycle_json FROM shadow_cycles
      WHERE race_date=? AND cycle_sha256=?`).bind(b.race_date,b.cycle_sha256).first();
    if(!row || row.cycle_json!==b.cycle_json)return error("cycle_conflict",409);
    const {cycle_json,...proof}=row;
    return json(proof);
  }
  if(request.method!=="GET")return error("method_not_allowed",405);
  const day=url.searchParams.get("race_date"), hash=url.searchParams.get("cycle_sha256");
  if(!validDate(day))return error("invalid_date");
  if(hash!==null) {
    if(!HASH.test(hash))return error("invalid_hash");
    const row=await db.prepare(`SELECT race_date,cycle_sha256,created_at,cycle_json FROM shadow_cycles
      WHERE race_date=? AND cycle_sha256=?`).bind(day,hash).first();
    return row?json(row):error("cycle_missing",404);
  }
  const limit=pageLimit(url),after=url.searchParams.get("after");
  if(!limit || (after!==null&&!HASH.test(after)))return error("invalid_cursor");
  const result=await db.prepare(`SELECT race_date,cycle_sha256,created_at FROM shadow_cycles
    WHERE race_date=? ${after!==null?"AND cycle_sha256>?":""} ORDER BY cycle_sha256 LIMIT ?`)
    .bind(day,...(after===null?[]:[after]),limit).all();
  const rows=result.results??[];
  return json({results:rows,next_after:rows.length===limit?rows[rows.length-1].cycle_sha256:null});
}

export async function shadowJournal(request,env) {
  const url=new URL(request.url);
  try {
    if(url.pathname==="/v1/shadow-forecasts")return await forecasts(request,url,env.DB);
    if(url.pathname==="/v1/shadow-settlements")return await settlements(request,url,env.DB);
    if(url.pathname==="/v1/shadow-journal")return await journal(request,url,env.DB);
    if(url.pathname==="/v1/shadow-cycles")return await cycles(request,url,env.DB);
    return error("not_found",404);
  } catch {return error("shadow_database_unavailable",503);}
}
