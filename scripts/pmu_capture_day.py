"""Pilote de couverture PMU : toutes les courses d'une catégorie dans un budget.

Lecture seule par défaut; pas de workflow automatique ni de déploiement.
Un archivage éventuel doit être déclenché explicitement sur main, après revue.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.pmu_client import get_programme_snapshot, get_participants_snapshot, get_course_result_snapshot, PMUError
from app.pmu_archive import archive_snapshot, PMUArchiveError
from app.pmu_archive_reader import utc_time
from scripts.pmu_live_audit import classify_course, extract_meetings


def capture_day(race_date, mode, *, category="trot_attele", max_races=30,
                programme_reader=get_programme_snapshot, participants_reader=get_participants_snapshot,
                result_reader=get_course_result_snapshot, clock=lambda: datetime.now(timezone.utc)):
    if mode not in {"pre", "results"} or not 1 <= max_races <= 100:
        raise ValueError("Mode ou budget de courses invalide.")
    programme = programme_reader(race_date)
    def snapshot(kind, row, meeting=None, race=None):
        return {"snapshot_type": kind, "race_date": race_date, "meeting": meeting,
                "race": race, "provenance": row["provenance"], "payload": row["payload"]}
    snapshots = [snapshot("programme", programme)]
    candidates, checks = [], []
    for meeting in extract_meetings(programme["payload"]):
        if not isinstance(meeting, dict):
            continue
        for course in meeting.get("courses") or []:
            if not isinstance(course, dict):
                continue
            c = classify_course(course)
            if c == "unknown" or category != "all" and c != category:
                continue
            m, n, ms = meeting.get("numOfficiel"), course.get("numOrdre"), course.get("heureDepart")
            if (type(m) is not int or type(n) is not int or not (1 <= m <= 99 and 1 <= n <= 99)
                    or type(ms) is not int or not 1_000_000_000_000 <= ms <= 4_102_444_800_000):
                checks.append({"meeting": m, "race": n, "status": "INVALID_PROGRAMME"})
                continue
            candidates.append((datetime.fromtimestamp(ms/1000, timezone.utc), m, n))
    if len({(m,n) for _,m,n in candidates}) != len(candidates):
        raise ValueError("Doublons de courses du programme.")
    attempted = 0
    for start, m, n in sorted(candidates):
        row = {"meeting": m, "race": n, "scheduled_start": start.isoformat()}
        now = clock()
        if mode == "pre" and (now >= start - timedelta(seconds=60) or utc_time(programme["provenance"]["fetched_at"]) >= start):
            checks.append({**row, "status": "TOO_LATE"})
            continue
        if mode == "results" and now <= start:
            checks.append({**row, "status": "NOT_STARTED"})
            continue
        if attempted >= max_races:
            checks.append({**row, "status": "BUDGET_EXCLUDED"})
            continue
        attempted += 1
        try:
            participants = participants_reader(race_date, m, n)
            stamp = utc_time(participants["provenance"]["fetched_at"])
            if mode == "pre":
                if stamp >= start - timedelta(seconds=60):
                    checks.append({**row, "status": "TOO_LATE_AFTER_FETCH"})
                    continue
                snapshots.append(snapshot("participants", participants, m, n))
            else:
                if stamp <= start:
                    checks.append({**row, "status": "NOT_POST_RACE"})
                    continue
                result = result_reader(race_date, m, n)
                if utc_time(result["provenance"]["fetched_at"]) <= start:
                    raise ValueError("Résultat non post-course.")
                snapshots.extend([snapshot("participants", participants, m, n), snapshot("result", result, m, n)])
            checks.append({**row, "status": "CAPTURED"})
        except (PMUError, ValueError) as exc:
            checks.append({**row, "status": "FETCH_FAILED", "reason": str(exc)})
    return {"race_date": race_date, "mode": mode, "category": category,
            "candidate_races": len(candidates), "attempted": attempted,
            "captured": sum(r["status"] == "CAPTURED" for r in checks),
            "checks": checks, "snapshots": snapshots}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", required=True)
    parser.add_argument("--mode", choices=["pre","results"], required=True)
    parser.add_argument("--category", choices=["trot_attele","trot_monte","plat","obstacle","all"], default="trot_attele")
    parser.add_argument("--max-races", type=int, default=30)
    parser.add_argument("--output", required=True)
    parser.add_argument("--archive", action="store_true", help="Main seulement, explicitement autorisé")
    args = parser.parse_args()
    archive_url = os.environ.get("CPK5_ARCHIVE_URL")
    token = os.environ.get("CPK5_ARCHIVE_TOKEN")
    if args.archive and (os.environ.get("GITHUB_REF") != "refs/heads/main" or not archive_url or not token):
        parser.exit(1, "Archivage verrouillé: main et secrets requis.\n")
    try:
        report = capture_day(args.date, args.mode, category=args.category, max_races=args.max_races)
        report["archive"] = {"status": "DISABLED", "stored": 0}
        if args.archive:
            failures = []
            for s in report["snapshots"]:
                try:
                    archive_snapshot(s, archive_url=archive_url, token=token)
                    report["archive"]["stored"] += 1
                except PMUArchiveError as exc:
                    failures.append(str(exc))
            report["archive"].update(status="FAIL" if failures else "STORED", errors=failures)
        path = Path(args.output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({k:v for k,v in report.items() if k != "snapshots"}, ensure_ascii=False))
        return 1 if report["archive"]["status"] == "FAIL" or any(
            c["status"] in {"INVALID_PROGRAMME","FETCH_FAILED"} for c in report["checks"]) else 0
    except (PMUError, ValueError) as exc:
        parser.exit(1, f"CPK5: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
