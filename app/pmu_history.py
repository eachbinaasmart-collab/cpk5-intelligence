"""Lecture prudente de la musique PMU. Aucun recours aux cotes ni aux arrivées."""
import re

# Les marqueurs d'année ne comptent pas comme des performances.
_TOKEN = re.compile(r"\(([0-9]{2})\)|([0-9]|[DATJ])([amphsc])")
STATES = ("PARSED", "DEBUT", "MISSING", "INVALID", "CONFLICT")


def read_history(runner: dict) -> dict:
    """Conserver l'ordre source et refuser tout décodage partiel."""
    raw = runner.get("musique")
    debut = runner.get("indicateurInedit") is True
    starts = runner.get("nombreCourses")
    zero = type(starts) is int and starts == 0
    absent = raw is None or (isinstance(raw, str) and not raw.strip())

    def empty(status):
        return {"status": status, "runs": [], "top5_count": None, "dq_count": None}

    if debut:
        contradictory = any(
            type(runner.get(key)) in (int, float) and runner[key] > 0
            for key in ("nombreVictoires", "nombrePlaces")
        )
        if zero and absent and not contradictory:
            return empty("DEBUT")
        if not absent or contradictory or (starts is not None and not zero):
            return empty("CONFLICT")
    if absent:
        return empty("MISSING")
    if zero:
        return empty("CONFLICT")
    if not isinstance(raw, str) or len(raw) > 256:
        return empty("INVALID")

    runs = []
    year = None
    pos = 0
    while pos < len(raw):
        if raw[pos].isspace():
            pos += 1
            continue
        match = _TOKEN.match(raw, pos)
        if not match:
            return empty("INVALID")
        pos = match.end()
        marker, code, discipline = match.groups()
        if marker is not None:
            year = marker
            continue
        runs.append({"code": code, "discipline": discipline, "year_marker": year})
    if not runs:
        return empty("INVALID")
    return {
        "status": "PARSED",
        "runs": runs,
        "top5_count": sum(r["code"] in "12345" for r in runs),
        "dq_count": sum(r["code"] == "D" for r in runs),
    }


def starter_coverage(rows: list) -> dict:
    counts = dict.fromkeys(STATES, 0)
    for row in rows:
        if isinstance(row, dict) and row.get("statut") == "PARTANT":
            counts[read_history(row)["status"]] += 1
    return counts
