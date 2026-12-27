"""Relecture technique des musiques. Aucun résultat officiel utilisé comme entrée."""
import argparse
from collections import Counter
import json
from pathlib import Path
from app.capture import capture_status

from app.sporting_engine import analyze_sport
from app.sport_context import add_context
from scripts.pmu_live_audit import extract_meetings
from scripts.replay_history import replay
from scripts.sport_archive import before, build_index


def _programmes(report):
    courses = {}
    for snapshot in report["snapshots"]:
        if snapshot["snapshot_type"] != "programme":
            continue
        for meeting in extract_meetings(snapshot["payload"]):
            for course in meeting.get("courses", []):
                key = (snapshot["race_date"], meeting.get("numOfficiel"),
                       course.get("numOrdre") or course.get("numCourse"))
                if key in courses:
                    raise ValueError(f"Programme ambigu pour {key}")
                courses[key] = course, snapshot["provenance"].get("fetched_at")
    return courses


def run(report, archives=()):
    index = build_index(archives)
    totals = Counter()
    # Vérifier les empreintes, les doublons de course et la structure de l'archive.
    verified = replay(report)
    programmes = _programmes(report)
    timing = Counter()
    profiles = Counter()
    categories = {}
    for date, checks in (("race_date", "checks"), ("historical_date", "historical_checks")):
        for check in report.get(checks, []):
            key = (report[date], check["meeting"], check["race"])
            if key in categories:
                raise ValueError(f"Catégorie ambiguë pour {key}")
            categories[key] = check["category"]
    results = []
    for snapshot in report["snapshots"]:
        if snapshot["snapshot_type"] != "participants":
            continue
        key = (snapshot["race_date"], snapshot["meeting"], snapshot["race"])
        if key not in categories:
            raise ValueError(f"Catégorie absente pour {key}")
        history = before(index, snapshot) if index else {}
        analysis = analyze_sport(snapshot["payload"]["participants"], categories[key],
                                 verified_history=history)
        course, programme_at = programmes.get(key, ({}, None))
        timing_status = capture_status(course, programme_at, snapshot["provenance"].get("fetched_at"))
        timing[timing_status] += 1
        add_context(analysis, snapshot["payload"]["participants"], course, history)
        profiles.update(analysis["context"]["profiles"])
        analysis["capture_status"] = timing_status
        totals.update(analysis["coverage"])
        results.append({"date": key[0], "meeting": key[1], "race": key[2],
                        "fetched_at": snapshot["provenance"].get("fetched_at"), **analysis})
    return {"mode": "RETROSPECTIVE_ONLY", "validation": False,
            "capture_counts": dict(timing), "profiles": dict(profiles),
            "sport_coverage": dict(totals), "coverage": verified["totals"], "races": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--history", type=Path, action="append", default=[],
                        help="Rapport PMU de référence, option répétable")
    args = parser.parse_args()
    archives = (json.loads(path.read_text(encoding="utf-8")) for path in args.history)
    report = json.loads(args.report.read_text(encoding="utf-8"))
    print(json.dumps(run(report, archives), ensure_ascii=False, indent=2))
