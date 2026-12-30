"""Indicateurs PMU descriptifs, séparés du score et des décisions de sélection."""
from collections import Counter, defaultdict
from math import isfinite

from app.pmu_history import read_history


def label(value):
    return " ".join(value.upper().split()) if isinstance(value, str) and value.strip() else None


def course_features(course):
    track = course.get("hippodrome")
    distance = course.get("distance")
    return {
        "track": label(track.get("codeHippodrome")) if isinstance(track, dict) else None,
        "distance_m": distance if course.get("distanceUnit") == "METRE"
                      and type(distance) is int and distance > 0 else None,
    }


def _record(runs):
    n = len(runs)
    hits = sum(r["code"] in "12345" for r in runs)
    return {"starts": n, "top5": hits if n else None,
            "top5_rate": round(hits / n, 5) if n else None,
            "dq": sum(r["code"] == "D" for r in runs) if n else None}


def _career(runner):
    starts = runner.get("nombreCourses")
    wins = runner.get("nombreVictoires")
    gains = runner.get("gainsParticipant")
    earnings = gains.get("gainsCarriere") if isinstance(gains, dict) else None
    if type(starts) is not int or starts < 0:
        starts = None
    if type(wins) is not int or starts is None or not 0 <= wins <= starts:
        wins = None
    if type(earnings) not in (int, float) or not 0 <= earnings <= 1e18 or not isfinite(earnings):
        earnings = None
    return {"starts": starts, "wins": wins,
            "win_rate": round(wins / starts, 5) if starts and wins is not None else None,
            "earnings_per_start_raw": round(earnings / starts, 2) if starts and earnings is not None else None}


def add_context(analysis, runners, course=None, history=None):
    """Enrichir une analyse déjà calculée, sans modifier scores, P5 ou tickets."""
    allowed = analysis["matching_codes"]
    location = course_features(course or {})
    history = history or {}
    professionals = defaultdict(list)
    for records in history.values():
        for record in records:
            if record["discipline"] in allowed:
                for role in ("trainer", "rider"):
                    if record.get(role):
                        professionals[role, record[role]].append(record)

    by_number = {r["numPmu"]: r for r in runners}
    counts = Counter()
    for row in analysis["rows"]:
        if row["status"] == "NON_PARTANT":
            continue
        runner = by_number[row["number"]]
        raw = read_history(runner)
        other = defaultdict(list)
        for performance in raw["runs"]:
            if performance["discipline"] not in allowed:
                other[performance["discipline"]].append(performance)
        horse = str(runner.get("idCheval") or "").strip()
        same = [r for r in history.get(horse, []) if r["discipline"] in allowed]
        conflict = bool(same) and raw["status"] == "DEBUT"
        if conflict:
            same = []
        career = _career(runner)
        if raw["status"] == "DEBUT":
            profile = "DEBUT"
        elif row["score"] is not None:
            profile = "FULL"
        elif row["provisional_score"] is not None:
            profile = "SHORT"
        elif other and not row.get("matching_runs"):
            profile = "OTHER_DISCIPLINE_ONLY"
        else:
            profile = "UNASSESSED"
        counts[profile] += 1
        data = {"profile": profile, "career": career, "archive_debut_conflict": conflict,
                "other_disciplines": {k: _record(v) for k, v in sorted(other.items())},
                "rider_role": "driver" if allowed == "a" else "jockey"}
        for key, field in (("trainer", "entraineur"), ("rider", "driver")):
            name = label(runner.get(field))
            data[key] = {"name": name, **_record(professionals.get((key, name), []))}
        for field, value in location.items():
            data[field] = _record([r for r in same if value is not None and r.get(field) == value])
        row["context"] = data
    analysis["context"] = {**location, "profiles": dict(counts), "used_for_scoring": False}
    return analysis
