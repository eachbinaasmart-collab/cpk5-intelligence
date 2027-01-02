"""Read-only PMU preflight, no predictions, no archives written or raw data logged."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from app.pmu_client import get_programme_snapshot, get_participants_snapshot
from app.pmu_archive_reader import utc_time
from app.pmu_sporting_bridge import _course, _roster, _ms_datetime
from app.quinte_cohort import programme_status, QUINTE_PLUS, PRE_START
from app.sporting_engine import music_diagnostic

def inspect_day(day, *, programme_reader=get_programme_snapshot,
                participants_reader=get_participants_snapshot,
                clock=lambda: datetime.now(timezone.utc)):
    program=programme_reader(day)
    root=program["payload"].get("programme",program["payload"])
    candidates=[(r["numOfficiel"],c["numOrdre"]) for r in root["reunions"]
                for c in r["courses"] if programme_status(c)==QUINTE_PLUS]
    if len(candidates)!=1:
        raise ValueError("Quinté+ absent ou ambigu")
    meeting,race=candidates[0]
    course=_course(program["payload"],meeting,race)
    start=_ms_datetime(course["heureDepart"])
    if course.get("statut") not in PRE_START or clock()>=start-timedelta(seconds=60):
        raise ValueError("Préflight hors fenêtre")
    if course.get("discipline")!="ATTELE":
        return {"status":"NOT_APPLICABLE_DISCIPLINE","race_id":f"{day}/R{meeting}/C{race}"}
    participants=participants_reader(day,meeting,race)
    observed=clock()
    if not max(utc_time(program["provenance"]["fetched_at"]),utc_time(participants["provenance"]["fetched_at"]))<=observed<start-timedelta(seconds=60):
        raise ValueError("Horodatage pré-course invalide")
    roster,raw=_roster(participants["payload"])
    if course.get("nombreDeclaresPartants")!=len(roster):
        raise ValueError("Effectif divergent")
    if any(p.get("ordreArrivee") not in (None,0,[]) or p.get("place") not in (None,0,[])
           or any(p.get(k) not in (None,"",0,[],{}) for k in
                  ("tempsObtenu","reductionKilometrique","commentaireApresCourse"))
           for p in raw.values()):
        raise ValueError("Résultat présent")
    rows=[{"number":n,**music_diagnostic(raw[n].get("musique"))}
          for n,_,status in roster if status=="PARTANT"]
    if not rows: raise ValueError("Aucun partant")
    counts=Counter(r["status"] for r in rows)
    return {"status":"COMPLETE" if counts["SUFFICIENT"]==len(rows) else "INCOMPLETE",
            "race_id":f"{day}/R{meeting}/C{race}","observed_at":observed.isoformat(),
            "scheduled_start":start.isoformat(),"starters":len(rows),
            "counts":dict(counts),"runners":rows,
            "source_sha256":{k:s["provenance"]["payload_sha256"] for k,s in (("programme",program),("participants",participants))},
            "policy":"DIAGNOSTIC_ONLY_NO_FORECAST_NO_IMPUTATION"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--date",required=True)
    a=p.parse_args()
    try: report=inspect_day(a.date)
    except Exception:
        print(json.dumps({"status":"FAIL","policy":"NO_FORECAST"}))
        return 1
    print(json.dumps(report,sort_keys=True))
    return 0
if __name__=="__main__":raise SystemExit(main())
