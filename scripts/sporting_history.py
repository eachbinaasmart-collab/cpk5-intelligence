"""Bounded, read-only PMU historical collection for the sporting foundation.

Explicit dates, exact observed race context, at most seven programme requests
and six historical race pairs per invocation. No CPK5 prediction or odds.
Keep raw captures private; local result availability is the download time.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import json
from pathlib import Path

from app.pmu_client import get_programme_snapshot, get_participants_snapshot, get_course_result_snapshot, PMUError
from app.pmu_sporting_bridge import _course
from app.pmu_archive_reader import sha_json, utc_time
from app.ric_postrace import _reconcile
from app.sporting_foundation import course_context, comparable, read_history
from scripts.live_pilot import local_snapshot, unique, write_once


def clock():
    return datetime.now(timezone.utc)


def capture_comparable(target_capture, meeting, race, dates, *, max_races=6,
                       programme_reader=get_programme_snapshot, participants_reader=get_participants_snapshot,
                       result_reader=get_course_result_snapshot, now=clock):
    rows = target_capture["snapshots"]
    programme = local_snapshot(unique(rows, "programme"), now())
    target = course_context(_course(programme.payload, meeting, race))
    if any(v is None for v in vars(target).values()):
        raise ValueError("Contexte cible incomplet ou départ non autostart.")
    target_date = date.fromisoformat(programme.ref.race_date)
    days = [date.fromisoformat(x) for x in dates]
    if not 1 <= len(days) <= 7 or len(set(days)) != len(days) or any(d >= target_date for d in days):
        raise ValueError("1 à 7 dates historiques distinctes, strictement avant la cible.")
    if type(max_races) is not int or not 1 <= max_races <= 6:
        raise ValueError("Budget historique: 1 à 6 courses.")
    snapshots, checks, attempted = [], [], 0
    for day in sorted(days, reverse=True):
        d = day.isoformat()
        if attempted >= max_races:
            checks.append({"date": d, "status": "DEFERRED_BUDGET"})
            continue
        try:
            program = programme_reader(d)
            snap = local_snapshot(dict(program, snapshot_type="programme", race_date=d,
                                       meeting=None, race=None), now())
        except (PMUError, ValueError) as exc:
            checks.append({"date": d, "status": "FETCH_OR_SCHEMA_ERROR", "reason": str(exc)})
            continue
        for reunion in snap.payload["programme"]["reunions"]:
            for c in reunion.get("courses", []):
                if c.get("discipline") != "ATTELE" or not comparable(target, course_context(c)):
                    continue
                m, n = reunion.get("numOfficiel"), c.get("numOrdre")
                if type(m) is not int or type(n) is not int or not 1 <= m <= 99 or not 1 <= n <= 99:
                    raise ValueError("Identité course historique invalide.")
                marker = {"date": d, "meeting": m, "race": n}
                if attempted >= max_races:
                    checks.append(dict(marker, status="DEFERRED_BUDGET"))
                    continue
                attempted += 1
                try:
                    ps = participants_reader(d, m, n)
                    rs = result_reader(d, m, n)
                    p, r = [dict(s, snapshot_type=k, race_date=d, meeting=m, race=n)
                            for k,s in (("participants", ps), ("result", rs))]
                    for item in (p,r):
                        local_snapshot(item, now())
                    if not comparable(target, course_context(r["payload"])):
                        raise ValueError("Contexte programme/résultat divergent.")
                    h, _ = _reconcile(p, r, sha_json([p,r]))
                    snapshots.extend([p,r])
                    checks.append(dict(marker, status="RECONCILED", classified=sum(map(len,h.finish_groups))))
                except (PMUError, ValueError, TypeError, KeyError) as exc:
                    checks.append(dict(marker, status="FETCH_OR_SCHEMA_ERROR", reason=str(exc)))
    return {"mode": "POST_RACE_HISTORY_ONLY", "target_context": vars(target), "market_policy": "EXCLUDED",
            "attempted_races": attempted, "reconciled_races": len(snapshots)//2, "checks": checks,
            "snapshots": snapshots}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--target-capture", required=True)
    p.add_argument("--meeting", type=int, required=True)
    p.add_argument("--race", type=int, required=True)
    p.add_argument("--date", action="append", required=True)
    p.add_argument("--max-races", type=int, default=6)
    p.add_argument("--output", required=True)
    a = p.parse_args()
    report = capture_comparable(json.loads(Path(a.target_capture).read_bytes()), a.meeting, a.race,
                                a.date, max_races=a.max_races)
    digest = write_once(a.output, report)
    if report["snapshots"]:
        read_history([a.output])
    print(json.dumps({k:v for k,v in report.items() if k != "snapshots"} | {"sha256": digest},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
