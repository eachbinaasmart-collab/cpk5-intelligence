"""Private consultation-only service. Separate ASGI app; never mounts on the engine.
Requires the exact Dev3 handoff in a separate checkout on PYTHONPATH.
"""
from __future__ import annotations
import argparse
import hmac
import json
import os
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app import pmu_client
from app.dev3_sporting_observations import normalize_observation, ObservationError

TTL = timedelta(minutes=5)
MAX_SKEW = timedelta(seconds=120)
LIMIT = 1_500_000
PARIS = ZoneInfo("Europe/Paris")
PHASES = {"OFFICIAL_PUBLIC_CURRENT_UNAUTHENTICATED", "OFFICIAL_PUBLIC_RETROSPECTIVE",
          "OFFICIAL_PUBLIC_PHASE_UNKNOWN"}
EXTRA_FIELDS = ("surface", "terrain", "weather", "handicap", "carried_weight", "career_gains")


class ConsultationError(ValueError):
    pass


def require(ok, code):
    if not ok:
        raise ConsultationError(code)


def instant(v):
    try:
        t = datetime.fromisoformat(v)
        require(t.utcoffset() is not None, "TIMESTAMP_INVALID")
        return t.astimezone(timezone.utc)
    except (ValueError, TypeError):
        raise ConsultationError("TIMESTAMP_INVALID") from None


def check_date(value):
    try:
        d = date.fromisoformat(value)
        require(d.isoformat() == value, "DATE_INVALID")
        return d
    except (ValueError, TypeError):
        raise ConsultationError("DATE_INVALID") from None


def designation(course):
    paris = course.get("paris")
    if not isinstance(paris, list) or not paris:
        return False
    if any(not isinstance(x, dict) or not isinstance(x.get("typePari"), str)
           or x.get("codePari", x["typePari"]) != x["typePari"] for x in paris):
        return False
    return any(x["typePari"] in {"E_QUINTE_PLUS", "QUINTE_PLUS"} for x in paris)


def unique_quinte(programme):
    try:
        root = programme["payload"].get("programme", programme["payload"])
        meetings = root["reunions"]
        matches = [(m["numOfficiel"], c["numOrdre"], c) for m in meetings for c in m["courses"]
                   if designation(c)]
    except (TypeError, KeyError, AttributeError):
        raise ConsultationError("PROGRAMME_INVALID") from None
    require(len(matches) == 1, "QUINTE_ABSENT_OR_AMBIGUOUS")
    meeting, course, row = matches[0]
    require(type(meeting) is int and 1 <= meeting <= 99 and type(course) is int and 1 <= course <= 99,
            "IDENTITY_INVALID")
    return meeting, course, row


def context_kind(factors):
    discipline = factors["discipline"]["value"]
    speciality = factors["speciality"]["value"]
    markers = {"PLAT": "PLAT", "HAIE": "HAIES", "HAIES": "HAIES",
               "STEEPLECHASE": "STEEPLE_CHASE", "STEEPLE_CHASE": "STEEPLE_CHASE",
               "ATTELE": "ATTELE", "TROT_ATTELE": "ATTELE"}
    kinds = {markers[v] for v in (discipline, speciality) if isinstance(v, str) and v in markers}
    if len(kinds) != 1:
        return "INCONNU"
    kind = kinds.pop()
    if kind != "ATTELE":
        return kind
    return {"VOLTE": "ATTELE_VOLTE", "AUTOSTART": "ATTELE_AUTOSTART"}.get(
        factors["start_mode"]["value"], "ATTELE_DEPART_INCONNU")


def missing(reason):
    return {"value": None, "status": "MISSING", "quality": "MISSING", "source": None, "missing_reason": reason}


def project(date_string, programme, participants, *, now):
    """Validate #48 at the boundary; never call its permissive project_mobile.
    Uses existing normalization only after independent date/freshness checks.
    No proof of pre-gel or model validity is asserted.
    """
    requested = check_date(date_string)
    meeting, race, course = unique_quinte(programme)
    stamp = course.get("heureDepart")
    require(type(stamp) is int and 1_000_000_000_000 <= stamp <= 4_102_444_800_000, "START_INVALID")
    start = datetime.fromtimestamp(stamp / 1000, timezone.utc)
    programme_root = programme["payload"].get("programme", programme["payload"])
    matches = [m for m in programme_root["reunions"] if m["numOfficiel"] == meeting]
    require(len(matches) == 1, "MEETING_AMBIGUOUS")
    meeting_row = matches[0]
    for value in (programme_root.get("date"), meeting_row.get("dateReunion"), stamp):
        require(type(value) is int and 1_000_000_000_000 <= value <= 4_102_444_800_000, "PROGRAMME_DATE_MISSING")
        require(datetime.fromtimestamp(value / 1000, timezone.utc).astimezone(PARIS).date() == requested,
                "PROGRAMME_DATE_MISMATCH")
    try:
        captures = [instant(s["provenance"]["fetched_at"]) for s in (programme, participants)]
    except (KeyError, TypeError):
        raise ConsultationError("SNAPSHOT_INVALID") from None
    require(all(t <= now and now - t <= TTL for t in captures), "CAPTURE_EXPIRED_OR_FUTURE")
    require(max(captures) - min(captures) <= MAX_SKEW, "CAPTURE_SKEW")
    try:
        obs = normalize_observation(date_string, meeting, race, programme, participants, as_of=now)
    except (ObservationError, ValueError, TypeError, KeyError, AttributeError):
        raise ConsultationError("HANDOFF_REJECTED") from None
    require(obs["race_id"] == f"{date_string}/R{meeting}/C{race}" and obs["population"] == "QUINTE_PLUS"
            and obs["phase"] in PHASES and not obs["authenticated"] and not obs["model_eligible"],
            "HANDOFF_IDENTITY_OR_STATE")
    roster = obs["roster"]
    require(type(course.get("nombreDeclaresPartants")) is int
            and course["nombreDeclaresPartants"] == len(roster) and len(roster) <= 100,
            "ROSTER_DIVERGENT")
    active = [r for r in roster if r["status"] == "PARTANT"]
    inactive = [r for r in roster if r["status"] == "NON_PARTANT"]
    require(bool(active) and len(active) + len(inactive) == len(roster), "ROSTER_DIVERGENT")
    # Explicit missing slots for fields not mapped/units not attested in handoff.
    # Never infer weather, terrain, handicap, kilograms, PSF or currency from prose.
    for row in active:
        for k in EXTRA_FIELDS:
            row["factors"][k] = missing("UNIT_UNVERIFIED" if k in {"carried_weight", "career_gains"}
                                        else "MAPPING_NOT_VERIFIED")
    # Exact official weather keys observed in PMU programme/reunions. A forecast
    # is labelled as a forecast, not measured weather; no unit assumptions.
    weather = meeting_row.get("meteo")
    if isinstance(weather, dict):
        label, stamp = weather.get("nebulositeLibelleLong"), weather.get("datePrevision")
        if (isinstance(label, str) and 0 < len(label.strip()) <= 200
                and type(stamp) is int and 1_000_000_000_000 <= stamp <= 4_102_444_800_000):
            issued = datetime.fromtimestamp(stamp / 1000, timezone.utc)
            if issued <= captures[0]:
                cell = {"value": f"Prévision PMU : {label} (émise {issued.isoformat()})",
                        "status": "OBSERVED", "quality": "SOURCE_REPORTED",
                        "source": {**obs["title_source"], "field": "reunions.meteo.nebulositeLibelleLong|datePrevision"},
                        "missing_reason": None}
                for row in active:
                    row["factors"]["weather"] = cell
    coverage = dict(obs["coverage"])
    for k in EXTRA_FIELDS:
        cell = active[0]["factors"][k]
        seen = len(active) if cell["status"] == "OBSERVED" else 0
        coverage[k] = {"observed": seen, "denominator": len(active),
                       "missing": {} if seen else {cell["missing_reason"]: len(active)}}
    return {
        "schema_version": "1", "race_id": obs["race_id"], "date": date_string, "title": obs["title"],
        "model_version": "observations-only-v1", "mode": "RESEARCH", "status": "ABSTAIN",
        "provenance_verified": False, "frozen_at": None, "candidates": [],
        "abstention_reason": "Consultation officielle publique non authentifiée D1 ; aucun pronostic.",
        "expected_runners": len(active),
        "runners": [{"number": r["number"], "name": r["name"], "rank": None, "p5": None,
                     "explanation": "Faits déclarés par la source, aucun effet appris.",
                     "missing_factors": [k for k, v in r["factors"].items() if v["status"] == "MISSING"]} for r in active],
        "sporting_facts_v1": {
            "contract_revision": "consultation-1", "declared_count": len(roster),
            "observed_at": obs["observed_at"], "expires_at": (min(captures) + TTL).isoformat(),
            "population": obs["population"], "phase": obs["phase"], "scheduled_start": obs["scheduled_start"],
            "schedule_source": obs["schedule_source"], "title_source": obs["title_source"],
            "population_source": obs["population_source"], "discipline_context": context_kind(active[0]["factors"]),
            "coverage": coverage, "excluded": [{"number": r["number"], "name": r["name"],
                                                 "reason": "NON_PARTANT", "identity_source": r["identity_source"]}
                                                for r in inactive],
            "runners": [{"number": r["number"], "identity_source": r["identity_source"], "factors": r["factors"]}
                        for r in active],
        },
    }


def collect(day):
    check_date(day)
    programme = pmu_client.get_programme_snapshot(day)
    m, r, _ = unique_quinte(programme)
    participants = pmu_client.get_participants_snapshot(day, m, r)
    return project(day, programme, participants, now=datetime.now(timezone.utc))


HEADERS = {"Cache-Control": "no-store", "Pragma": "no-cache", "X-Content-Type-Options": "nosniff"}


def create_app(token=None, collector=collect):
    # Token is only consultation scope; not archival/motor credentials.
    api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    @api.get("/api/mobile/v1/quinte")
    def quinte(request: Request, date: str):
        key = token if token is not None else os.getenv("CPK5_MOBILE_READ_TOKEN", "")
        if len(key) < 32 or not key.isascii():
            return JSONResponse({"error": "SERVICE_NOT_CONFIGURED"}, status_code=503, headers=HEADERS)
        provided = request.headers.get("authorization", "")
        if not provided.isascii() or not hmac.compare_digest(provided, "Bearer " + key):
            return JSONResponse({"error": "UNAUTHORIZED"}, status_code=401, headers=HEADERS)
        try:
            check_date(date)
            dto = collector(date)
            data = json.dumps(dto, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
            require(len(data) <= LIMIT, "RESPONSE_TOO_LARGE")
            return JSONResponse(dto, headers=HEADERS)
        except ConsultationError:
            return JSONResponse({"error": "CONSULTATION_UNAVAILABLE"}, status_code=422, headers=HEADERS)
        except Exception:
            # No upstream exception detail, names, token or payload in logs/responses.
            return JSONResponse({"error": "SOURCE_UNAVAILABLE"}, status_code=503, headers=HEADERS)
    return api


app = create_app()


def smoke(day):
    from fastapi.testclient import TestClient
    import secrets
    token = secrets.token_urlsafe(32)
    with TestClient(create_app(token)) as client:
        response = client.get("/api/mobile/v1/quinte", params={"date": day},
                              headers={"Authorization": "Bearer " + token})
        require(response.status_code == 200 and response.headers.get("Cache-Control") == "no-store",
                "LIVE_HTTP_FAILED")
        dto = response.json()
    facts = dto["sporting_facts_v1"]
    # CI output is only aggregates: no identities, payloads, timestamps of individual facts or selection.
    print(json.dumps({"status": dto["status"], "population": facts["population"],
                      "partants": dto["expected_runners"], "declared_count": facts["declared_count"],
                      "excluded_count": len(facts["excluded"]),
                      "factor_count": len(facts["coverage"]),
                      "complete_factor_count": sum(x["observed"] == x["denominator"]
                                                   for x in facts["coverage"].values())}))
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--smoke", required=True)
    args = p.parse_args()
    try:
        raise SystemExit(smoke(args.smoke))
    except (ConsultationError, pmu_client.PMUError, ValueError, OSError):
        print("CONSULTATION_UNAVAILABLE (no private details)")
        raise SystemExit(1)
