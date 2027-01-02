"""Research-only PMU sports observation adapter (#32/#35).

Reuses the existing read-only client. No archive writes, HTTP route, model,
prediction, freeze, or public dataset. A public capture is NOT D1 evidence.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from app.dev3_source_identity import (IdentityError, MAX_PAIR_SKEW, MAX_VIEW_AGE,
    validate_calendar, validate_embedded_roster, verify_gain_display, epoch_ms, official_surface_ground)

from app import pmu_client

VERSION = "cpk5.sporting-observation.v1"
PROVIDER = "PMU_TURFINFO"
PRE_START = {"PROGRAMMEE", "COURSE_NON_PARTIE", "ROUGE_AUX_PARTANTS", "DEPART_DANS_TROIS_MINUTES"}

# Explicit whitelist; no generic copying of raw objects or market fields.
# class/age eligibility, gain band, opposition and pace are not derived here:
# the already-existing research in #26 owns those semantics.
COURSE_FACTORS = {
    "discipline": ("discipline", "CATEGORY"),
    "speciality": ("specialite", "CATEGORY"),
    "layout": ("parcours", "CATEGORY"),
    "conditions": ("conditions", "CATEGORY"),
    "sex_condition": ("conditionSexe", "CATEGORY"),
}
RUNNER_FACTORS = {
    "age": ("age", "NUMBER"),
    "music": ("musique", "CATEGORY"),
    "driver": ("driver", "CATEGORY"),
    "trainer": ("entraineur", "CATEGORY"),
    "shoeing": ("deferre", "CATEGORY"),
    "starts": ("nombreCourses", "NUMBER"),
    "wins": ("nombreVictoires", "NUMBER"),
    "places": ("nombrePlaces", "NUMBER"),
}
HISTORY_FACTORS = ("normalized_class", "normalized_age_cohort", "gain_band",
                   "course_fit", "opposition_strength", "confrontations", "incident_history", "pace")
FACTOR_TYPES = {**{k: t for k, (_, t) in COURSE_FACTORS.items()},
                **{k: t for k, (_, t) in RUNNER_FACTORS.items()},
                "track": "CATEGORY", "distance_m": "NUMBER", "start_mode": "CATEGORY",
                "position": "NUMBER", "gains_carriere_raw": "NUMBER",
                "gains_carriere_eur": "NUMBER", "sporting_family": "CATEGORY",
                "surface": "CATEGORY", "ground": "CATEGORY",
                "weather_description": "CATEGORY", "weather_forecast_at": "CATEGORY",
                "handicap_distance_raw": "NUMBER", "handicap_weight_raw": "NUMBER",
                "corde": "CATEGORY"}
# A cross-check with two source records cannot be flattened into #43's
# single-source v1 cell without losing the unit evidence.
V1_BATCH_NAMES = tuple(k for k in FACTOR_TYPES if k != "gains_carriere_eur")
# Historical evidence slots are explicit absences, not proposed typed #43 factors.
FACTOR_NAMES = (*FACTOR_TYPES, *HISTORY_FACTORS)


class ObservationError(ValueError):
    """Stable non-sensitive error code suitable for aggregate diagnostics."""


def _fail(code):
    raise ObservationError(code)


def _time(value):
    try:
        t = datetime.fromisoformat(value)
        if t.utcoffset() is None:
            _fail("NAIVE_TIMESTAMP")
        return t.astimezone(timezone.utc)
    except (TypeError, ValueError) as exc:
        raise ObservationError("INVALID_TIMESTAMP") from exc


def _positive(value):
    return type(value) is int and value > 0


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 2000


def _snapshot(snapshot, path):
    """Bind exact official endpoint and canonical payload digest; not authentication."""
    if not isinstance(snapshot, dict):
        _fail("INVALID_SNAPSHOT")
    payload, meta = snapshot.get("payload"), snapshot.get("provenance")
    if not isinstance(payload, dict) or not isinstance(meta, dict):
        _fail("INVALID_SNAPSHOT")
    expected = f"{pmu_client.BASE_URL}/{path}?specialisation=INTERNET"
    if (meta.get("source") != PROVIDER or meta.get("source_url") != expected
            or meta.get("http_status") != 200
            or not isinstance(meta.get("content_type"), str)
            or not meta["content_type"].lower().startswith("application/json")):
        _fail("SOURCE_MISMATCH")
    try:
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError):
        _fail("INVALID_PAYLOAD")
    digest = hashlib.sha256(raw).hexdigest()
    if digest != meta.get("payload_sha256"):
        _fail("PAYLOAD_DIGEST_MISMATCH")
    captured = _time(meta.get("fetched_at"))
    return payload, {"provider": PROVIDER, "provider_version": 1,
                     "reference": expected, "payload_sha256": digest,
                     "available_at": captured.isoformat(), "captured_at": captured.isoformat()}


def _field(value, valid, source, path, *, reason="INVALID_FORMAT"):
    observed = valid(value)
    absent = value is None or value == ""
    return {"value": value if observed else None,
            "status": "OBSERVED" if observed else "MISSING",
            "quality": "SOURCE_REPORTED" if observed else "MISSING",
            "source": {**source, "field": path},
            "missing_reason": None if observed else "NOT_PROVIDED" if absent else reason}


def _missing(reason, source=None, path=None):
    return {"value": None, "status": "MISSING", "quality": "MISSING",
            "source": {**source, "field": path} if source is not None else None,
            "missing_reason": reason}


def _course(payload, meeting, race):
    root = payload.get("programme", payload)
    meetings = root.get("reunions") if isinstance(root, dict) else None
    if not isinstance(meetings, list):
        _fail("INVALID_PROGRAMME")
    ms = [m for m in meetings if isinstance(m, dict) and m.get("numOfficiel") == meeting]
    if len(ms) != 1 or not isinstance(ms[0].get("courses"), list):
        _fail("MEETING_ABSENT_OR_AMBIGUOUS")
    races = [c for c in ms[0]["courses"] if isinstance(c, dict) and c.get("numOrdre") == race]
    if len(races) != 1:
        _fail("RACE_ABSENT_OR_AMBIGUOUS")
    return ms[0], races[0]


def _population(course):
    """Read designation only, not odds: same positive markers as proposed #26."""
    bets = course.get("paris")
    if not isinstance(bets, list) or not bets:
        return "UNKNOWN"
    if any(not isinstance(b, dict) or not _text(b.get("typePari"))
           or b.get("codePari", b.get("typePari")) != b.get("typePari") for b in bets):
        return "UNKNOWN"
    types = {b["typePari"] for b in bets}
    if types & {"E_QUINTE_PLUS", "QUINTE_PLUS"}:
        return "QUINTE_PLUS"
    known = {"E_SIMPLE_GAGNANT", "E_SIMPLE_PLACE", "E_COUPLE_GAGNANT", "E_COUPLE_PLACE",
             "E_COUPLE_ORDRE", "E_DEUX_SUR_QUATRE", "E_MINI_MULTI", "E_MULTI", "E_TIERCE",
             "E_QUARTE_PLUS", "E_REPORT_PLUS", "E_TRIO", "E_TRIO_ORDRE", "E_SUPER_PICK5",
             "E_SUPER_QUATRE", "COUPLE_ORDRE_INTERNATIONAL", "SIMPLE_GAGNANT_INTERNATIONAL",
             "SIMPLE_PLACE_INTERNATIONAL"}
    known |= {k[2:] for k in known if k.startswith("E_")}
    return "ORDINARY" if course.get("hasEParis") is True and types <= known else "UNKNOWN"


def _start_mode(course, src):
    # Only explicit structured markers; never infer VOLTE from absent AUTOSTART.
    codes = {"AUTOSTART": "AUTOSTART", "DEPART_AUTOSTART": "AUTOSTART",
             "EUROPEENNE_AUTOSTART": "AUTOSTART", "INTERNATIONALE_AUTOSTART": "AUTOSTART",
             "VOLTE": "VOLTE", "DEPART_VOLTE": "VOLTE",
             "EUROPEENNE_VOLTE": "VOLTE", "INTERNATIONALE_VOLTE": "VOLTE"}
    fields = ("categorieParticularite", "typeDepart", "modeDepart")
    explicit = {codes[course[k]] for k in fields
                if isinstance(course.get(k), str) and course[k] in codes}
    if len(explicit) == 1:
        return _field(next(iter(explicit)), _text, src, "|".join(fields))
    return _missing("CONFLICTING_SOURCE" if explicit else "NOT_PROVIDED", src, "|".join(fields))


def _coverage_v2(shared, active):
    """Dev2 read-only DTO. Legacy coverage counts roster cells, never use it for rates."""
    factors = {}
    for key in FACTOR_NAMES:
        context = key in shared
        cells = [shared[key]] if context else [row["factors"][key] for row in active]
        reasons = Counter(cell["missing_reason"] for cell in cells if cell["status"] == "MISSING")
        na = reasons.pop("NOT_APPLICABLE", 0)
        unknown = reasons.pop("START_UNKNOWN", 0)
        applicable = len(cells) - na - unknown
        missing = sum(reasons.values())
        observed = applicable - missing
        factors[key] = {
            "scope": "RACE" if context else "RUNNER",
            "status": ("NOT_APPLICABLE" if na == len(cells) else
                       "UNKNOWN" if unknown == len(cells) else
                       "MISSING" if not observed else "PARTIAL" if missing else "OBSERVED"),
            "applicable": applicable, "not_applicable": na, "unknown": unknown,
            "observed": observed, "missing": missing, "missing_reasons": dict(reasons),
            "rate": observed / applicable if applicable else None,
        }
    return {"schema_version": "cpk5.sporting-coverage.v2", "factors": factors}


def normalize_observation(race_date, meeting, race, programme, participants, *, as_of=None, gain_display=None):
    """Build private complete declared-roster x factor matrix from two snapshots.

    as_of rejects all future inputs including roster; current public pre-race
    observations are for consultation only. Retrospective captures cannot be
    treated as historical pre-course input, even when programme dates are old.
    """
    token = pmu_client._date_token(race_date)
    if not all(_positive(n) and n <= 99 for n in (meeting, race)):
        _fail("INVALID_RACE_ID")
    pp, ps = _snapshot(programme, f"programme/{token}")
    rp, rs = _snapshot(participants, f"programme/{token}/R{meeting}/C{race}/participants")
    pg_at, pr_at = _time(ps["captured_at"]), _time(rs["captured_at"])
    if abs(pg_at-pr_at) > MAX_PAIR_SKEW:
        _fail("SNAPSHOT_SKEW")
    captured = max(pg_at, pr_at)
    if as_of is not None:
        if not isinstance(as_of, datetime) or as_of.utcoffset() is None:
            _fail("INVALID_CUTOFF")
        if captured > as_of:
            _fail("POST_CUTOFF")
    meeting_row, course = _course(pp, meeting, race)
    try:
        scheduled = validate_calendar(race_date, meeting, race, pp, meeting_row, course)
    except IdentityError as exc:
        _fail(str(exc))
    for key, expected in (("numReunion", meeting), ("numOrdre", race)):
        if key in rp and (type(rp[key]) is not int or rp[key] != expected):
            _fail("PARTICIPANTS_IDENTITY_MISMATCH")
    title = course.get("libelle")
    if not _text(title):
        _fail("MISSING_RACE_TITLE")
    rows = rp.get("participants")
    declared = course.get("nombreDeclaresPartants")
    if not isinstance(rows, list) or not rows or type(declared) is not int or declared != len(rows):
        _fail("DECLARED_COUNT_MISMATCH")
    roster, ids, numbers = [], set(), set()
    post_fields = ("ordreArrivee", "place", "tempsObtenu", "reductionKilometrique",
                   "commentaireApresCourse")
    has_result = any(course.get(k) not in (None, False, [], "") for k in
                     ("ordreArrivee", "incidents", "arriveeDefinitive", "isArriveeDefinitive"))
    for row in rows:
        if not isinstance(row, dict):
            _fail("INVALID_RUNNER")
        n, h, name, status = (row.get(k) for k in ("numPmu", "idCheval", "nom", "statut"))
        if (not _positive(n) or n in numbers or type(h) not in (str, int)
                or not str(h).strip() or str(h) in ids or not _text(name)
                or status not in ("PARTANT", "NON_PARTANT")):
            _fail("INVALID_OR_DUPLICATE_RUNNER_IDENTITY")
        numbers.add(n)
        ids.add(str(h))
        roster.append((n, str(h), name, status, row))
        has_result |= any(row.get(k) not in (None, "", 0, [], {}) for k in post_fields)
        has_result |= status == "PARTANT" and row.get("incident") not in (None, "", [], {})
    race_id = f"{race_date}/R{meeting}/C{race}"
    try:
        roster_check = validate_embedded_roster(course, rows)
        attested = verify_gain_display(gain_display, race_id=race_id, participants=rows,
                                       captured_at=captured, as_of=as_of)
    except IdentityError as exc:
        _fail(str(exc))
    if attested is not None:
        roster_check = "PUBLIC_DISPLAY_ROSTER_MATCHED"
        captured = max(captured, _time(attested["source"]["captured_at"]))
    if captured >= scheduled or has_result:
        phase = "OFFICIAL_PUBLIC_RETROSPECTIVE"
    elif course.get("statut") in PRE_START:
        phase = "OFFICIAL_PUBLIC_CURRENT_UNAUTHENTICATED"
    else:
        phase = "OFFICIAL_PUBLIC_PHASE_UNKNOWN"
    for src in (ps, rs):
        src["kind"] = phase
    shared = {k: _field(course.get(raw), _text, ps, raw) for k, (raw, _) in COURSE_FACTORS.items()}
    track = meeting_row.get("hippodrome")
    track = track.get("code") if isinstance(track, dict) else None
    course_track = course.get("hippodrome")
    course_track = course_track.get("codeHippodrome") if isinstance(course_track, dict) else None
    shared["track"] = (_missing("CONFLICTING_SOURCE", ps, "hippodrome.code|codeHippodrome")
                       if track is not None and course_track is not None and track != course_track
                       else _field(track if track is not None else course_track, _text, ps,
                                   "hippodrome.code|codeHippodrome"))
    shared["distance_m"] = (_field(course.get("distance"), _positive, ps, "distance+distanceUnit")
                            if course.get("distanceUnit") == "METRE"
                            else _missing("UNIT_UNVERIFIED", ps, "distance+distanceUnit"))
    shared["start_mode"] = _start_mode(course, ps)
    discipline = course.get("discipline")
    speciality = course.get("specialite")
    family = None
    if (discipline, speciality) == ("ATTELE", "TROT_ATTELE") and shared["start_mode"]["value"] in ("VOLTE", "AUTOSTART"):
        family = "ATTELE_" + shared["start_mode"]["value"]
    elif (discipline, speciality) in {("PLAT", "PLAT"), ("HAIE", "OBSTACLE"), ("STEEPLECHASE", "OBSTACLE"), ("MONTE", "TROT_MONTE")}:
        family = discipline
    shared["sporting_family"] = (_field(family, _text, ps, "discipline|specialite|typeDepart") if family
                                 else _missing("DISCIPLINE_OR_START_UNKNOWN", ps, "discipline|specialite|typeDepart"))
    shared["corde"] = _field(course.get("corde"), _text, ps, "corde")
    # Explicit source codes only; no inference from track, layout or weather.
    sg=official_surface_ground(course,available_at=pg_at)
    shared["surface"] = (_field(sg["surface"], _text, ps, "surface|typePiste|parcours|penetrometre.intitule")
                         if sg["surface"] else _missing(sg["surface_reason"],ps,"surface|typePiste|parcours|penetrometre.intitule"))
    shared["surface"]["source_codes"]=sg["surface_sources"]
    shared["ground"] = (_field(sg["ground"], _text, ps, "etatTerrain|terrain|penetrometre.intitule")
                        if sg["ground"] else _missing(sg["ground_reason"],ps,"etatTerrain|terrain|penetrometre.intitule"))
    shared["ground"]["measured_at"]=sg["ground_measured_at"]
    weather = meeting_row.get("meteo")
    weather = weather if isinstance(weather, dict) else {}
    # datePrevision alone has no verified issue/validity semantics.
    raw_time = weather.get("datePrevision")
    valid_at = issued_at = None
    reason = "FORECAST_TIME_UNVERIFIED"
    try:
        if weather.get("dateEmission") is not None:
            issued_at = epoch_ms(weather["dateEmission"])
        if weather.get("dateValidite") is not None:
            valid_at = epoch_ms(weather["dateValidite"])
        if issued_at and issued_at > pg_at:
            reason = "ISSUED_AFTER_CAPTURE"
        elif pg_at >= scheduled:
            reason = "NOT_PRE_RACE"
        elif valid_at and issued_at and valid_at < issued_at:
            reason = "INVALID_FORECAST_INTERVAL"
        elif valid_at:
            reason = None
    except IdentityError:
        reason = "INVALID_FORECAST_TIME"
    weather_time = valid_at.isoformat() if reason is None else None
    shared["weather_forecast_at"] = (
        _field(weather_time, _text, ps, "meteo.dateValidite") if weather_time else
        _missing(reason, ps, "meteo.datePrevision|dateEmission|dateValidite"))
    shared["weather_forecast_at"].update(
        raw_date_prevision_ms=raw_time if type(raw_time) is int else None,
        raw_time_semantics="UNKNOWN", available_at=pg_at.isoformat(),
        issued_at=issued_at.isoformat() if issued_at else None,
        valid_at=valid_at.isoformat() if valid_at else None)
    shared["weather_description"] = (
        _field(weather.get("nebulositeLibelleLong"), _text, ps, "meteo.nebulositeLibelleLong")
        if weather_time else _missing(reason, ps, "meteo.nebulositeLibelleLong"))
    # Source values are collected with their own provenance but never given a
    # guessed measurement unit or confused with a ground observation.
    shared["weather_description"]["raw_weather"] = {
        key: {**(_field(weather.get(key), valid, ps, "meteo."+key) if weather_time else
                 _missing(reason,ps,"meteo."+key)), "unit":None}
        for key,valid in (("temperature",lambda v:type(v) is int),("forceVent",lambda v:type(v) is int and v>=0),
                          ("directionVent",_text))}
    # The row data is whitelisted; no market, rank, incidents or result fields copied.
    output = []
    for n, h, name, status, row in sorted(roster):
        factors = dict(shared)
        for k, (raw, t) in RUNNER_FACTORS.items():
            valid = _text if t == "CATEGORY" else lambda v: type(v) is int and v >= 0
            if k == "age":
                valid = lambda v: type(v) is int and 1 <= v <= 30
            factors[k] = _field(row.get(raw), valid, rs, raw)
        gains = row.get("gainsParticipant")
        raw = gains.get("gainsCarriere") if isinstance(gains, dict) else None
        factors["gains_carriere_raw"] = _field(raw, lambda v: type(v) is int and v >= 0,
                                              rs, "gainsParticipant.gainsCarriere")
        factors["gains_carriere_raw"]["unit"] = "EUR_CENT" if attested is not None else None
        factors["gains_carriere_raw"]["unit_status"] = "ATTESTED_FOR_THIS_RACE" if attested is not None else "UNIT_UNVERIFIED"
        if attested is not None:
            factors["gains_carriere_raw"]["unit_evidence"] = attested["source"]
            factors["gains_carriere_eur"] = _field(attested["values"][n], lambda v: type(v) is int and v >= 0,
                                                   attested["source"], "Gains (EUR)")
            factors["gains_carriere_eur"]["unit"] = "EUR"
            factors["gains_carriere_eur"]["quality"] = "EXACT_ROSTER_DISPLAY_MATCH"
            factors["gains_carriere_eur"]["raw_source"] = factors["gains_carriere_raw"]["source"]
            factors["gains_carriere_eur"]["available_at"] = max(pr_at,_time(attested["source"]["available_at"])).isoformat()
        else:
            factors["gains_carriere_eur"] = _missing("UNIT_UNVERIFIED", rs, "gainsParticipant.gainsCarriere")
            factors["gains_carriere_eur"]["unit"] = None
        # Handicap quantities are raw, not normalized into guessed kg/metres.
        for k, rawkey, applicable in (("handicap_distance_raw", "handicapDistance", discipline in ("ATTELE", "MONTE")),
                                      ("handicap_weight_raw", "handicapPoids", discipline in ("PLAT","HAIE","STEEPLECHASE"))):
            factors[k] = (_field(row.get(rawkey), lambda v: type(v) is int and v>=0, rs, rawkey)
                          if applicable else _missing("NOT_APPLICABLE", rs, rawkey))
            factors[k]["unit"] = None
        mode = shared["start_mode"]["value"]
        factors["position"] = (_field(row.get("placeCorde"), _positive, rs, "placeCorde")
                               if mode == "AUTOSTART" else
                               _missing("NOT_APPLICABLE" if mode == "VOLTE" else "START_UNKNOWN",
                                        rs, "placeCorde"))
        for k in HISTORY_FACTORS:
            factors[k] = _missing("HISTORICAL_EVIDENCE_NOT_JOINED", None)
        output.append({"number": n, "horse_id": h, "name": name, "status": status,
                       "identity_source": {**rs, "field": "numPmu|idCheval|nom|statut"},
                       "factors": factors})
    active = [r for r in output if r["status"] == "PARTANT"]
    if not active:
        _fail("NO_STARTERS")
    # All-or-nothing slot validity; avoid misleading duplicate slot evidence.
    if shared["start_mode"]["value"] == "AUTOSTART":
        slots = [r["factors"]["position"]["value"] for r in active]
        known = [s for s in slots if s is not None]
        if len(known) != len(set(known)):
            for r in active:
                r["factors"]["position"] = _missing("CONFLICTING_SOURCE", rs, "placeCorde")
    coverage = {}
    for k in FACTOR_NAMES:
        seen = sum(r["factors"][k]["status"] == "OBSERVED" for r in active)
        coverage[k] = {"observed": seen, "denominator": len(active),
                       "missing": dict(Counter(r["factors"][k]["missing_reason"] for r in active
                                               if r["factors"][k]["status"] == "MISSING"))}
    return {"schema_version": VERSION, "race_id": race_id,
            "roster_check": roster_check, "unit_attestation": attested["source"] if attested else None,
            "oldest_snapshot_at": min(pg_at,pr_at).isoformat(),
            "title": title, "title_source": {**ps, "field": "libelle"},
            "scheduled_start": scheduled.isoformat(), "schedule_source": {**ps, "field": "heureDepart"},
            "observed_at": captured.isoformat(), "phase": phase, "authenticated": False,
            "model_eligible": False, "population": _population(course),
            "population_source": {**ps, "field": "paris.typePari"},
            "roster": output, "coverage": coverage,
            "coverage_v2": _coverage_v2(shared, active),
            "excluded": [{"number": r["number"], "reason": "NON_PARTANT"}
                         for r in output if r["status"] == "NON_PARTANT"]}


def faq_context_v1(left, right):
    """Compare two normalized runner rows for Dev1 evidence only, never select a cohort.

    Exact raw handicap equality is not proof of equal weight or setback.
    No proximity thresholds, unit inference or retrospective eligibility.
    """
    if any(row["status"] != "PARTANT" for row in (left, right)):
        _fail("NON_PARTANT")
    a, b = left["factors"], right["factors"]
    axes = {}
    for key in ("sporting_family", "discipline", "start_mode", "distance_m",
                "track", "layout", "corde", "handicap_weight_raw", "handicap_distance_raw",
                "weather_description", "ground", "surface"):
        x, y = a[key], b[key]
        if (key.startswith("handicap_") and
                all(cell["missing_reason"] == "NOT_APPLICABLE" for cell in (x, y))
                and a["sporting_family"]["value"]
                and a["sporting_family"]["value"] == b["sporting_family"]["value"]):
            axes[key] = "NOT_APPLICABLE"
        elif any(cell["status"] != "OBSERVED" or not cell["source"] for cell in (x, y)):
            axes[key] = "UNKNOWN"
        elif key.startswith("handicap_") and (not x.get("unit") or x["unit"] != y.get("unit")):
            axes[key] = "UNIT_UNVERIFIED"
        else:
            axes[key] = "EQUAL" if x["value"] == y["value"] else "DIFFERENT"
    return {"schema_version": "cpk5.faq-context.v1", "axes": axes,
            "model_eligible": False,
            "strict_match": all(v in ("EQUAL", "NOT_APPLICABLE") for v in axes.values())}


def collect_public_observation(race_date, meeting, race, *, gain_display=None):
    """Two GETs only via existing client, no publication or archival side effects."""
    pmu_client._date_token(race_date)
    if not all(_positive(n) and n <= 99 for n in (meeting, race)):
        _fail("INVALID_RACE_ID")
    programme = pmu_client.get_programme_snapshot(race_date)
    participants = pmu_client.get_participants_snapshot(race_date, meeting, race)
    return normalize_observation(race_date, meeting, race, programme, participants, gain_display=gain_display)


def project_mobile(observation, *, now=None, allow_history=False, facts_version=1):
    """Proposed compatible #46 v1 research DTO plus explicitly versioned facts.

    Request facts_version=2 for the additive sporting_facts_v2.coverage_v2 extension.
    The default preserves the strict legacy envelope, including legacy missing_factors.
    Private API/auth/cache must be handled by #41; no route is introduced.
    Include only active starters; exclusions are separate. Never imply a gel.
    """
    if observation.get("schema_version") != VERSION or observation.get("authenticated") is not False:
        _fail("INVALID_OBSERVATION")
    if observation.get("population") != "QUINTE_PLUS":
        _fail("TARGET_NOT_VERIFIED_QUINTE_PLUS")
    now = datetime.now(timezone.utc) if now is None else now
    if not isinstance(now, datetime) or now.utcoffset() is None or now < _time(observation["observed_at"]):
        _fail("INVALID_VIEW_TIME")
    phase = observation.get("phase")
    if phase == "OFFICIAL_PUBLIC_CURRENT_UNAUTHENTICATED":
        if (now - _time(observation["oldest_snapshot_at"]) > MAX_VIEW_AGE
                or now >= _time(observation["scheduled_start"])):
            _fail("STALE_CURRENT_OBSERVATION")
    elif not (allow_history and phase == "OFFICIAL_PUBLIC_RETROSPECTIVE"):
        _fail("TARGET_PHASE_NOT_CURRENT")
    active = [row for row in observation["roster"] if row["status"] == "PARTANT"]
    if type(facts_version) is not int or facts_version not in (1, 2):
        _fail("UNSUPPORTED_FACTS_VERSION")
    dto = {"schema_version": "1", "race_id": observation["race_id"],
            "date": observation["race_id"].split("/")[0], "title": observation["title"],
            "model_version": "observations-only-v1", "mode": "RESEARCH", "status": "ABSTAIN",
            "provenance_verified": False, "frozen_at": None,
            "abstention_reason": "Consultation officielle non authentifiée D1 ; aucune prédiction.",
            "expected_runners": len(active), "candidates": [],
            "runners": [{"number": row["number"], "name": row["name"], "rank": None, "p5": None,
                         "explanation": "Faits sportifs déclarés ; aucune probabilité calculée.",
                         "missing_factors": [k for k, v in row["factors"].items() if v["status"] == "MISSING"]}
                        for row in active],
            "sporting_facts_v1": {"observed_at": observation["observed_at"], "phase": observation["phase"],
                                 "population": observation["population"],
                                 "roster_check": observation["roster_check"],
                                 "is_history": phase == "OFFICIAL_PUBLIC_RETROSPECTIVE",
                                 "non_partants": [{"number": r["number"], "name": r["name"],
                                                   "identity_source": r["identity_source"]}
                                                  for r in observation["roster"] if r["status"] == "NON_PARTANT"],
                                 "scheduled_start": observation["scheduled_start"],
                                 "schedule_source": observation["schedule_source"],
                                 "title_source": observation["title_source"],
                                 "population_source": observation["population_source"],
                                 "excluded": observation["excluded"], "coverage": observation["coverage"],
                                 "runners": [{"number": r["number"], "factors": r["factors"],
                                              "identity_source": r["identity_source"]} for r in active]}}
    if facts_version == 2:
        coverage = observation.get("coverage_v2")
        if (not isinstance(coverage, dict)
                or coverage.get("schema_version") != "cpk5.sporting-coverage.v2"
                or not isinstance(coverage.get("factors"), dict)
                or set(coverage["factors"]) != set(FACTOR_NAMES)):
            _fail("INVALID_COVERAGE_V2")
        dto["sporting_facts_v2"] = {
            "schema_version": "cpk5.sporting-facts.v2",
            "coverage_v2": coverage,
        }
    return dto


def retrospective_batch_v1(observation):
    """Shape compatible with #44 SourceBatchV1, for retrospective study only.

    Never emit from current unauthenticated captures: #44 has no corresponding
    provenance kind. The caller must NOT feed this into a past pre-race matrix.
    Missing cells retain attempted-source details in the observation, not batch.
    """
    if (observation.get("schema_version") != VERSION or observation.get("authenticated") is not False
            or observation.get("phase") != "OFFICIAL_PUBLIC_RETROSPECTIVE"):
        _fail("RETROSPECTIVE_ONLY")
    cells = []
    for row in observation["roster"]:
        if row["status"] != "PARTANT":
            continue
        for factor in V1_BATCH_NAMES:
            cell = row["factors"][factor]
            src = cell["source"]
            if cell["status"] == "OBSERVED":
                source = {k: src[k] for k in ("provider", "provider_version", "kind", "reference",
                                             "payload_sha256", "available_at", "captured_at")}
                reason = None
            else:
                source = None
                reason = cell["missing_reason"]
                if reason not in {"NOT_PROVIDED", "NOT_APPLICABLE", "INVALID_FORMAT"}:
                    reason = "UNVERIFIED"
            cells.append({"number": row["number"], "factor": factor, "factor_version": 1,
                          "status": cell["status"], "value": cell["value"],
                          "source": source, "missing_reason": reason})
    return {"schema_version": "cpk5.source-batch.v1", "race_id": observation["race_id"],
            "provider": PROVIDER, "provider_version": 1, "cells": cells}


def aggregate_report(observation):
    """Share only denominators/statuses, not identity, snapshots, or factor values."""
    return {"schema_version": VERSION, "race_id": observation["race_id"],
            "phase": observation["phase"], "authenticated": False, "model_eligible": False,
            "population": observation["population"],
            "roster_check": observation["roster_check"],
            "gain_unit_attested": observation["unit_attestation"] is not None,
            "declared_count": len(observation["roster"]),
            "active_count": sum(r["status"] == "PARTANT" for r in observation["roster"]),
            "coverage_v2": observation.get("coverage_v2"),
            "excluded_count": len(observation["excluded"]), "coverage": observation["coverage"]}


def collect_coverage(races):
    """Bounded historical/current roster audit via existing client; aggregate only."""
    races = list(races)
    if not 1 <= len(races) <= 10:
        _fail("INVALID_BATCH")
    for identity in races:
        if (not isinstance(identity, tuple) or len(identity) != 3
                or not isinstance(identity[0], str)
                or not all(_positive(n) and n <= 99 for n in identity[1:])):
            _fail("INVALID_BATCH")
        try:
            pmu_client._date_token(identity[0])
        except ValueError:
            _fail("INVALID_BATCH")
    if len(set(races)) != len(races):
        _fail("INVALID_BATCH")
    reports, rejected, exclusions = [], Counter(), []
    for identity in races:
        race_id = f"{identity[0]}/R{identity[1]}/C{identity[2]}"
        try:
            reports.append(aggregate_report(collect_public_observation(*identity)))
            continue
        except pmu_client.PMUError:
            reason = "SOURCE_UNAVAILABLE"
        except ObservationError as exc:
            reason = str(exc)
        except (TypeError, ValueError):
            reason = "INVALID_INPUT"
        rejected[reason] += 1
        exclusions.append({"race_id": race_id, "reason": reason})
    return {"reports": reports, "attempted": len(races), "accepted": len(reports),
            "rejected": dict(rejected), "excluded_races": exclusions}


def main(argv=None):
    """Run a bounded coverage audit; stdout contains only the aggregate report."""
    import argparse
    import re

    parser = argparse.ArgumentParser(description="Audit de couverture PMU en lecture seule (agrégats uniquement).")
    parser.add_argument("--race", action="append", required=True, metavar="YYYY-MM-DD/R1/C1")
    args = parser.parse_args(argv)
    races = []
    for value in args.race:
        m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})/R([1-9]\d?)/C([1-9]\d?)", value)
        if not m:
            parser.error("Identité de course invalide.")
        races.append((m[1], int(m[2]), int(m[3])))
    try:
        report = collect_coverage(races)
    except ObservationError:
        parser.error("Lot invalide (1 à 10 courses uniques).")
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return int(report["accepted"] != report["attempted"])


if __name__ == "__main__":
    raise SystemExit(main())
