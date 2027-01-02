"""Sanitized one-race receipt from the exact production engine; GET only."""
import argparse
from datetime import date
import json
import os
import re

ENGINE_REVISION="a309b99153aec76bd9dd88c131232d0857ee527f"
EXPECTED_ORIGIN="https://cpk5-pmu-archive.auxclimrabat.workers.dev"
SAFE_REASONS={"SPORTING_MODEL_UNVALIDATED","DISCIPLINE_NOT_VALIDATED","MISSING_MUSIC","INSUFFICIENT_COMPLETE_DRAWS"}
MODULES=("UNIFORM","MUSIC","RIC_REDUCED","RIC_FULL")

class TrackingReader:
    """Expose only the methods needed by the production verifier."""
    def __init__(self, reader):
        self.reader=reader
        self.restored=[]
    def read(self,ref):
        row=self.reader.read(ref)
        self.restored.append((ref.snapshot_id,ref.snapshot_type))
        return row
    def read_forecast_commitment(self,**identity):
        return self.reader.read_forecast_commitment(**identity)

def receipt(identity, *, journal, reader, checked_document, verify_pair, utc_time):
    race_date,meeting,race=(identity[k] for k in ("race_date","meeting","race"))
    if date.fromisoformat(race_date).isoformat()!=race_date or any(
            type(n) is not int or not 1<=n<=99 for n in (meeting,race)):
        raise ValueError("Identité invalide.")
    race_id=f"{race_date}/R{meeting}/C{race}"
    row=journal.read_race(identity)
    if any(row.get(k)!=v for k,v in identity.items()):
        raise ValueError("Identité divergente.")
    f=checked_document(row["forecast_json"],row["forecast_sha256"])
    s=checked_document(row["settlement_json"],row["settlement_sha256"])
    if (f.get("race_id")!=race_id or s.get("race_id")!=race_id
            or f.get("status")!="FROZEN_SHADOW_RESEARCH" or s.get("status")!="SETTLED_SHADOW_RESEARCH"
            or s.get("forecast_sha256")!=row["forecast_sha256"]):
        raise ValueError("Paire SHADOW divergente.")
    tracking=TrackingReader(reader)
    verified=verify_pair(f,s,row["forecast_sha256"],reader=tracking)
    ids=[n for n,_ in tracking.restored]
    kinds=sorted(k for _,k in tracking.restored)
    if len(ids)!=4 or len(set(ids))!=4 or kinds!=["participants","participants","programme","result"]:
        raise ValueError("Quatre lectures exactes requises.")
    fp=reader.read_forecast_commitment(**identity)
    sp=reader.read_settlement_commitment(**identity)
    if (any(fp.get(k)!=v or sp.get(k)!=v for k,v in identity.items())
            or fp.get("forecast_sha256")!=row["forecast_sha256"]
            or fp.get("scheduled_start")!=f["scheduled_start"]
            or utc_time(fp["created_at"],db_clock=True)!=utc_time(row["created_at"],db_clock=True)
            or sp.get("forecast_sha256")!=row["forecast_sha256"]
            or sp.get("settlement_sha256")!=row["settlement_sha256"]
            or utc_time(sp["created_at"],db_clock=True)!=utc_time(row["settlement_created_at"],db_clock=True)
            or utc_time(sp["created_at"],db_clock=True)<utc_time(s["available_at"])):
        raise ValueError("Engagement serveur divergent.")
    if (f.get("private_research_only") is not True or f.get("market_policy")!="EXCLUDED"
            or "selection" not in f or f["selection"] is not None
            or f.get("public_status")!="ABSTENTION" or s.get("public_status")!="ABSTENTION"):
        raise ValueError("Décision inattendue pour le mode SHADOW privé.")
    if set(f["modules"])!=set(MODULES):
        raise ValueError("Modules inattendus.")
    modules={}
    for name in MODULES:
        m=f["modules"][name]
        version=m["version"]
        if not isinstance(version,str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,100}",version):
            raise ValueError("Version non publiable.")
        reason=m.get("reason")
        modules[name]={"version":version,"decision":"CALIBRATED_RESEARCH" if m.get("p5_calibrated") is not None
            else "RAW_RESEARCH" if m.get("p5") is not None else "ABSTENTION",
            "reason":reason if reason in SAFE_REASONS else ("PRIVATE_REASON_NOT_PUBLISHED" if reason else None)}
    # Preserve the authenticated health receipt even when a separate descriptive
    # metric cannot be computed. Never output the exception or horse-level P5.
    try:
        if __package__:
            from .quinte_aggregate import aggregate_verified_pair
        else:
            from quinte_aggregate import aggregate_verified_pair
        sporting_aggregate = aggregate_verified_pair(f, verified)
    except (ValueError, KeyError, TypeError, ArithmeticError):
        sporting_aggregate = {"status": "ERROR_INVALID_AGGREGATE", "sporting_validation": "NOT_ESTABLISHED"}
    return {"sporting_aggregate": sporting_aggregate,
            "mode":"SHADOW_D1_RACE_HEALTH_RECEIPT_V1","status":"PASS","engine_revision":ENGINE_REVISION,
        "race_id":race_id,"read_only":True,"forecast_sha256":row["forecast_sha256"],
        "settlement_sha256":row["settlement_sha256"],
        "frozen_at_utc":utc_time(f["frozen_at"]).isoformat(),
        "server_forecast_created_at_utc":utc_time(fp["created_at"],db_clock=True).isoformat(),
        "scheduled_start_utc":utc_time(f["scheduled_start"]).isoformat(),
        "server_settlement_created_at_utc":utc_time(sp["created_at"],db_clock=True).isoformat(),
        "restored":4,"required":4,"snapshot_types":{"programme":1,"participants":2,"result":1},
        "roster_reconciled":True,"official_arrival_reconciled":True,
        "late_nonstarter_count":len(verified["official"].get("late_nonstarters",[])),
        "public_decision":"ABSTENTION","public_selection":None,"market_policy":"EXCLUDED",
        "modules":modules,"sporting_validation":"NOT_ESTABLISHED"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--date",required=True)
    p.add_argument("--meeting",required=True,type=int)
    p.add_argument("--race",required=True,type=int)
    a=p.parse_args()
    try:
        from app.shadow_journal import ShadowJournal,checked_document
        from app.pmu_archive_reader import ArchiveReader,utc_time
        from app.shadow_archive import verify_shadow_pair
        url=os.environ.get("CPK5_ARCHIVE_URL","").strip()
        token=os.environ.get("CPK5_ARCHIVE_READ_TOKEN","").strip()
        if url.rstrip("/")!=EXPECTED_ORIGIN or not re.fullmatch(r"[A-Za-z0-9._~+/=-]{1,512}",token):
            raise ValueError("Configuration refusée.")
        output=receipt(dict(race_date=a.date,meeting=a.meeting,race=a.race),
                       journal=ShadowJournal(url,token),reader=ArchiveReader(url,token),
                       checked_document=checked_document,verify_pair=verify_shadow_pair,utc_time=utc_time)
    except Exception:
        # Never publish exception messages, payloads, snapshot IDs or credentials.
        print(json.dumps({"mode":"SHADOW_D1_RACE_HEALTH_RECEIPT_V1","status":"FAIL"}))
        raise SystemExit(1) from None
    print(json.dumps(output,sort_keys=True))

if __name__=="__main__":main()
