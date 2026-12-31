"""Conservative sporting-evidence foundation for attelé, separate autostart and volté strata.

Sporting ability is evaluated only on classified finishes. Incident labels are
separate. No market inputs, default ratings, or uncalibrated mapping to P5.
Historical result capture time, not the race date, determines availability.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from itertools import combinations
from pathlib import Path
import hashlib
import json
import math
import re
import unicodedata

from app.drive_archive import MAX_CAPTURE, validate_capture
from app.ric_history import HistoricalRace, fit_confrontations, graph_coverage, LOOKBACK, _validate_history
from app.ric_postrace import _identity, _reconcile
from app.pmu_sporting_bridge import _roster

VERSION = "cpk5-sporting-foundation-v4"
# Initial research policy, not coefficients learned from any pilot arrival.
MIN_CLASSIFIED = 3
MIN_FERRURE = 2
MIN_POSITION = 2
AUTOSTART = {"AUTOSTART", "EUROPEENNE_AUTOSTART", "INTERNATIONALE_AUTOSTART", "DEPART_AUTOSTART"}
VOLTE = {"VOLTE", "DEPART_VOLTE", "EUROPEENNE_VOLTE", "INTERNATIONALE_VOLTE"}


def start_mode(course):
    """Require explicit evidence. Non-autostart does not mean volté."""
    evidence = set()
    def normalize(value):
        return "".join(c for c in unicodedata.normalize("NFKD", value.upper())
                       if not unicodedata.combining(c))
    for field in ("categorieParticularite", "typeDepart", "modeDepart"):
        value = course.get(field)
        if not isinstance(value, str):
            continue
        value = re.sub(r"[ -]+", "_", normalize(value.strip()))
        if value in AUTOSTART:
            evidence.add("AUTOSTART")
        elif value in VOLTE:
            evidence.add("VOLTE")
    text = course.get("conditions")
    if isinstance(text, str):
        text = normalize(text)
        # Do not interpret a négation or an ambiguous combined mention.
        if re.search(r"\b(?:SANS|PAS D[EU]?|NON)[ -]+(?:DEPART[ -]+)?(?:AUTOSTART|VOLTE)\b", text):
            return "INCONNU"
        if re.search(r"\bDEPART\s+(?:A\s+L['’]?)?AUTOSTART\b", text):
            evidence.add("AUTOSTART")
        if re.search(r"\bDEPART\s+(?:VOLTE|A\s+LA\s+VOLTE)\b", text):
            evidence.add("VOLTE")
    return next(iter(evidence)) if len(evidence) == 1 else "INCONNU"

# Exact documented/observed labels retained as categories; no numerical bonus.
SHOEING = {
    "FERRE", "NON_DEFERRE", "DEFERRE_ANTERIEURS", "DEFERRE_POSTERIEURS",
    "DEFERRE_ANTERIEURS_POSTERIEURS", "PROTEGE_ANTERIEURS", "PROTEGE_POSTERIEURS",
    "PROTEGE_ANTERIEURS_POSTERIEURS", "PROTEGE_ANTERIEURS_DEFERRRE_POSTERIEURS",
    "PROTEGE_ANTERIEURS_DEFERRE_POSTERIEURS", "DEFERRE_ANTERIEURS_PROTEGE_POSTERIEURS",
}


@dataclass(frozen=True)
class Context:
    track: str | None
    layout: str | None
    start: str | None
    distance: int | None
    grade: str | None
    sex: str | None
    # Restrict to the observed eligibility domain when documented.
    condition_age: str | None


# A PMU field often starts with the prize title and even "Course 3", which
# is a race number, not a grade. Only lettered Course or numbered Groupe
# labels in the designation header count, never an eligibility restriction.
_ELIGIBILITY = re.compile(
    r"\b(?:pour|ayant|n['’]ayant|réservé(?:e|s|es)?|sont\s+seuls|"
    r"non\s+(?:classé|placé)|classé|placé|exclu)", re.I)
_GRADE = re.compile(r"\b(?:Course\s+([A-G])|Groupe\s+(III|II|I|[123]))\b", re.I)
_GRADE_RELATION = re.compile(r"(?:\b(?:de|du|des|en|au|aux|sans|hors|non)\s+|\bd['’]\s*)$", re.I)


def _course_grade(conditions):
    header = _ELIGIBILITY.split(conditions, maxsplit=1)[0]
    labels = []
    for match in _GRADE.finditer(header):
        # "Prix du Groupe I", or "sans Groupe I", is not a class label.
        if _GRADE_RELATION.search(header[:match.start()]):
            continue
        letter, group = match.groups()
        labels.append("COURSE_" + letter.upper() if letter else
                      "GROUPE_" + {"I":"1","II":"2","III":"3"}.get(group.upper(), group))
    return labels[0] if len(labels) == 1 else None


_AGE = re.compile(
    r"\b(?:de|pour)\s+(\d{1,2}(?:\s*(?:ans\s*)?(?:,|et\b|ou\b|à)\s*\d{1,2})*)\s+ans\b",
    re.I)
_AGE_LATER_CLAUSE = re.compile(r"\b(?:ayant|n['’]ayant|sont\s+seuls|non\s+(?:classé|placé))", re.I)
_AGE_OPEN_END = re.compile(
    r"^\s*(?:,?\s*(?:et|ou)\s+(?:plus|moins|au[- ]dessus|au[- ]delà|\d)|"
    r"(?:minimum|maximum|au\s+moins|au\s+plus|et\s+\w+))\b", re.I)


def _condition_age(conditions):
    # Ignore past-age statements in the subsequent performance restrictions.
    eligibility = _AGE_LATER_CLAUSE.split(conditions, maxsplit=1)[0]
    domains = set()
    for match in _AGE.finditer(eligibility):
        if _AGE_OPEN_END.match(eligibility[match.end():]):
            return None
        label = re.sub(r"\bans\b", "", match.group(1), flags=re.I)
        values = [int(n) for n in re.findall(r"\d+", label)]
        if not values or not all(1 <= n <= 30 for n in values):
            return None
        if "à" in label.lower():
            # Mixed lists/ranges remain unknown rather than broadening the cohort.
            if len(values) != 2 or values[0] > values[1]:
                return None
            values = list(range(values[0], values[1]+1))
        domains.add(tuple(sorted(set(values))))
    if len(domains) != 1:
        return None
    ages = next(iter(domains))
    if len(ages) == 1:
        return str(ages[0])
    if ages == tuple(range(ages[0], ages[-1]+1)):
        return f"{ages[0]} à {ages[-1]}"
    return ",".join(map(str, ages))


def course_context(course, *, meeting=None):
    conditions = course.get("conditions")
    conditions = conditions if isinstance(conditions, str) else ""
    grade = _course_grade(conditions)
    hipp = course.get("hippodrome")
    track = hipp.get("codeHippodrome") if isinstance(hipp, dict) else None
    # PMU programme identifies the track at meeting level. Accept its explicit
    # code only, and reject contradictions rather than guessing from a label.
    meeting_hipp=meeting.get("hippodrome") if isinstance(meeting,dict) else None
    meeting_code=meeting_hipp.get("code") if isinstance(meeting_hipp,dict) else None
    if isinstance(meeting_code,str) and meeting_code.strip():
        track=meeting_code if track in (None,meeting_code) else None
    # Exact source codes, no guess from a label or race number.
    layout = course.get("parcours")
    sex = course.get("conditionSexe")
    # Only explicit ages; no unrestricted-age inference.
    age = _condition_age(conditions)
    d = course.get("distance")
    return Context(
        track if isinstance(track, str) and track.strip() else None,
        layout if isinstance(layout, str) and layout.strip() else None,
        start_mode(course),
        d if type(d) is int and d > 0 and course.get("distanceUnit") == "METRE" else None,
        grade, sex if isinstance(sex, str) and sex.strip() else None, age,
    )


def runner_context(row, *, start="AUTOSTART"):
    shoe = row.get("deferre")
    pos = row.get("placeCorde")
    return {"shoeing": shoe if isinstance(shoe,str) and shoe in SHOEING else None,
            "position": pos if start == "AUTOSTART" and type(pos) is int and 1 <= pos <= 60 else None}


def comparable(a: Context, b: Context):
    # No inference of a comparable class or track from an omitted field.
    return a.start in {"AUTOSTART", "VOLTE"} and None not in asdict(a).values() and a == b


@dataclass(frozen=True)
class ReviewedCourse:
    history: HistoricalRace
    context: Context
    runners: dict[str, dict]
    feature_phase: str = "FINAL_ONLY"
    declaration_ref: str | None = None


def read_history(paths):
    """Read verified capture pairs; preserve explicit rejects, reject duplicates."""
    accepted, rejected = [], []
    ids = set()
    for path in paths:
        path = Path(path)
        if path.stat().st_size > MAX_CAPTURE:
            raise ValueError("Capture historique trop volumineuse.")
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        validate_capture(path)
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Capture modifiée pendant la vérification.")
        pairs = defaultdict(lambda: defaultdict(list))
        for s in json.loads(raw)["snapshots"]:
            if s["snapshot_type"] in ("participants", "result"):
                pairs[_identity(s)][s["snapshot_type"]].append(s)
        for key, pair in sorted(pairs.items()):
            try:
                if len(pair["participants"]) != 1 or len(pair["result"]) != 1:
                    raise ValueError("Paire historique absente ou ambiguë.")
                p, r = pair["participants"][0], pair["result"][0]
                h, meta = _reconcile(p, r, digest)
                if h.race_id in ids:
                    raise ValueError("Course historique dupliquée entre fichiers.")
                ids.add(h.race_id)
                if meta["discipline"] != "ATTELE":
                    raise ValueError("Discipline hors périmètre du pilote.")
                roster, rows = _roster(p["payload"])
                context = course_context(r["payload"])
                features = {horse: runner_context(rows[n], start=context.start) for n, horse, status in roster if status == "PARTANT"}
                slots = [f["position"] for f in features.values()]
                if None in slots or len(set(slots)) != len(slots):
                    for f in features.values():
                        f["position"] = None
                accepted.append(ReviewedCourse(h, context, features))
            except (ValueError, TypeError, KeyError) as exc:
                rejected.append({"race_id": "/".join((key[0], f"R{key[1]}", f"C{key[2]}")), "reason": str(exc)})
    if any("dupliquée" in r["reason"] for r in rejected):
        raise ValueError("Doublon historique: sélectionner une capture unique avant analyse.")
    return accepted, rejected


def evidence_report(prepared, course, history, *, as_of: datetime, rejected=(), meeting=None):
    if as_of.utcoffset() is None or as_of < prepared.archived_at or as_of >= prepared.scheduled_start:
        raise ValueError("Coupure pré-course invalide.")
    if prepared.discipline != "ATTELE":
        raise ValueError("Périmètre de recherche: trot attelé.")
    target = course_context(course,meeting=meeting)
    eligible, late, old, different = [], [], [], []
    seen = set()
    for item in history:
        r = item.history
        _validate_history(r)
        if r.race_id in seen:
            raise ValueError("Course historique dupliquée.")
        seen.add(r.race_id)
        if r.race_id == prepared.race_id or r.available_at >= as_of:
            late.append(r.race_id)
        elif as_of - r.event_at > LOOKBACK:
            old.append(r.race_id)
        elif not comparable(target, item.context):
            different.append(r.race_id)
        else:
            eligible.append(item)
    raws = {r["numPmu"]: r for r in prepared.raw_starters}
    features = {n: runner_context(row, start=target.start) for n, row in raws.items()}
    positions = [v["position"] for v in features.values()]
    position_valid = target.start == "AUTOSTART" and None not in positions and len(set(positions)) == len(positions)
    target_ids = {n: h for n, h, status in prepared.roster if status == "PARTANT"}
    rows = []
    for n, h in sorted(target_ids.items()):
        f = features[n]
        matches = []
        for e in eligible:
            hist = e.history
            rank = next((i for i, g in enumerate(hist.finish_groups, 1) if h in g), None)
            if rank is not None:
                matches.append((e, rank))
        shoes = sum(e.feature_phase == "PRE_RACE_DECLARED" and e.declaration_ref is not None
                    and f["shoeing"] is not None and e.runners[h]["shoeing"] == f["shoeing"] for e, _ in matches)
        # Exact starting slot, not a guessed first/second line or advantage.
        pos = sum(e.feature_phase == "PRE_RACE_DECLARED" and e.declaration_ref is not None
                  and position_valid and e.runners[h]["position"] == f["position"] for e, _ in matches)
        starts = sum(h in e.runners for e in eligible)
        incidents = sum(h in e.history.incidents for e in eligible)
        missing = []
        if len(matches) < MIN_CLASSIFIED:
            missing.append("CLASSIFIED_COMPARABLE")
        if f["shoeing"] is None or shoes < MIN_FERRURE:
            missing.append("SHOEING_EVIDENCE")
        if target.start == "AUTOSTART" and (not position_valid or pos < MIN_POSITION):
            missing.append("POSITION_EVIDENCE")
        rows.append({"number": n, "horse_id": h, **f, "classified_comparable": len(matches),
                     "same_shoeing_classified": shoes, "same_slot_classified": pos if target.start == "AUTOSTART" else None,
                     "starts_comparable": starts, "incidents_comparable": incidents,
                     "missing": missing})
    # Graph only on explicitly comparable classes and layouts, with separate Q.
    # Connectedness alone never licenses converting log odds into P5.
    fit = None
    if eligible:
        fit = fit_confrontations([e.history for e in eligible], as_of=as_of,
                                 target_distance_m=target.distance, target_race_id=prepared.race_id)
    connectivity = graph_coverage(fit, list(target_ids.values())) if fit else {
        "eligible_graph": False, "missing": list(target_ids.values()), "component_count": 0}
    target_missing = [k for k, v in asdict(target).items() if v is None or k == "start" and v == "INCONNU"]
    coverage = not target_missing and not any(r["missing"] for r in rows) and connectivity["eligible_graph"]
    return {"version": VERSION, "market_policy": "EXCLUDED", "race_id": prepared.race_id,
            "as_of": as_of.isoformat(), "context": asdict(target), "context_missing": target_missing,
            "position_policy": "REQUIRED_AUTOSTART" if target.start == "AUTOSTART" else
                               "NOT_APPLICABLE_VOLTE" if target.start == "VOLTE" else "UNKNOWN_START",
            "policy": {"lookback_days": LOOKBACK.days, "min_classified": MIN_CLASSIFIED,
                       "min_same_shoeing": MIN_FERRURE, "min_same_slot": MIN_POSITION,
                       "require_every_starter": True, "require_connected_graph": True},
            "runners": rows, "covered_starters": sum(not r["missing"] for r in rows),
            "starter_count": len(rows), "comparable_races": len(eligible), "comparable_declared_races":sum(e.feature_phase=="PRE_RACE_DECLARED" and e.declaration_ref is not None for e in eligible), "excluded_late": late,
            "excluded_old": old, "excluded_context": different, "rejected": list(rejected),
            "graph": connectivity, "graph_fit_research_only": fit,
            "coverage_status": "DATA_GATE_SATISFIED" if coverage else "INSUFFICIENT_DATA",
            "selection": None, "status": "ABSTENTION_UNCALIBRATED" if coverage else "ABSTENTION_INSUFFICIENT_DATA",
            "warning": "Seuils provisoires non optimisés. Aucun effet ferrure/position estimé ni P5 calibrée."}


def finish_order_diagnostic(scores: dict[int, float], groups, *, top_k=5):
    """Rank-location diagnostic conditional on both competitors classified.

    Actual ties excluded; predicted ties get half credit. Not P5, and no
    probability conditioning on observed finishers to retroactively predict.
    """
    if (not groups or any(not g for g in groups)
            or any(type(n) is not int for g in groups for n in g)):
        raise ValueError("Ordre officiel invalide.")
    order = {n: i for i, g in enumerate(groups) for n in g}
    if len(order) != sum(len(g) for g in groups) or not set(order) <= scores.keys():
        raise ValueError("Rangs/score incompatibles.")
    if any(not math.isfinite(scores[n]) for n in order):
        raise ValueError("Score sportif non fini.")
    top = set()
    for g in groups:
        if len(top) + len(g) > top_k:
            top = None  # tie crosses boundary: no invented ordering
            break
        top.update(g)
        if len(top) == top_k:
            break
    def metric(pairs):
        vals = []
        for a,b in pairs:
            if order[a] == order[b]:
                continue
            if order[a] > order[b]:
                a,b = b,a
            vals.append(1 if scores[a] > scores[b] else 0 if scores[a] < scores[b] else .5)
        return {"comparisons": len(vals), "concordant": vals.count(1), "discordant": vals.count(0),
                "predicted_ties": vals.count(.5),
                "concordance": sum(vals)/len(vals) if vals else None}
    return {"all_finisher_pairs": metric(combinations(order, 2)),
            "top5_vs_other_finishers": metric((a,b) for a in top for b in order if b not in top)
            if top is not None and len(top) == top_k else None,
            "scope": "FROZEN_SPORTING_LOCATION_ONLY_EXCLUDES_INCIDENTS"}
