"""Bounded private Quinté+ cycle for a local scheduler (no background daemon)."""
import argparse
import hashlib
from datetime import date, timedelta
import json
import os
from pathlib import Path

from app.pmu_client import get_programme_snapshot, get_participants_snapshot, get_course_result_snapshot
from app.pmu_archive_reader import utc_time, ArchiveReader, canonical_json
from app.shadow_calibration import load_verified, load_pairs, report_shadow
from app.shadow_archive import archive_and_verify, verify_shadow_pair
from app.shadow_journal import ShadowJournal
from scripts.live_pilot import (now, shadow_inventory, freeze_shadow, settle, write_once,
                                GUARD)

WINDOW = timedelta(minutes=30)
SETTLE_DELAY = timedelta(minutes=15)


def _pack(data,kind,day,m=None,n=None):
    return dict(data,snapshot_type=kind,race_date=day,meeting=m,race=n)


def _read(path):
    return json.loads(path.read_bytes())


def _receipts(root, archive_reader=None, *, allow_local=False, verify_pairs=True):
    """Incomplete writes remain visible and are never repaired by backdating."""
    pairs=[];forecasts=[];issues=[]
    for receipt in sorted(root.glob("*/R*/C*/forecast-receipt.json")):
        folder=receipt.parent
        fpath=folder/"forecast.json"
        try:
            fsha=_read(receipt)["sha256"]
            f=load_verified(fpath,fsha)
            forecasts.append((folder,fpath,fsha,f))
            sreceipt=folder/"settlement-receipt.json"
            if sreceipt.exists():
                spath=folder/"settlement.json"
                ssha=_read(sreceipt)["sha256"]
                pair={"forecast":str(fpath),"forecast_sha256":fsha,
                      "settlement":str(spath),"settlement_sha256":ssha}
                if verify_pairs:
                    load_pairs([pair], archive_reader=archive_reader, allow_local=allow_local)
                pairs.append(pair)
        except (ValueError,OSError,RuntimeError,KeyError,TypeError) as exc:
            issues.append({"race_folder":str(folder.relative_to(root)),"status":"RECEIPT_REJECTED","reason":str(exc)})
    return forecasts,pairs,issues


def cycle(day,root,*,clock=now,programme_reader=get_programme_snapshot,
          participants_reader=get_participants_snapshot,result_reader=get_course_result_snapshot,
          calibration_cutoff=None,max_attempts=4,archive_required=True,archive_url=None,archive_token=None,
          archive_read_token=None,durable_journal=None):
    """Run once, idempotent per race and bounded requests; no post-start freeze.

    Returns inventory, frozen/missed/deferred attempts, and reconciliation
    states. Run externally every 5 minutes to cover races before the guard.
    """
    day=date.fromisoformat(day).isoformat()
    if type(max_attempts) is not int or not 1<=max_attempts<=10:
        raise ValueError("Budget de 1 à 10 tentatives par passage.")
    root=Path(root).resolve()
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    if archive_required and (not archive_url or not archive_token):
        raise ValueError("Archivage SHADOW obligatoire mais identifiants D1 absents.")
    if durable_journal is not None:
        if not archive_required or not archive_read_token or archive_read_token==archive_token:
            raise ValueError("Journal durable requis avec deux jetons distincts.")
        durable_journal.restore(root,active_day=day)
    archive_reader = ArchiveReader(archive_url, archive_read_token or archive_token) if archive_required else None
    archive_refs=[]
    def archive(kind, day_value, meeting, race, raw):
        if not archive_required:
            return None
        packed=_pack(raw,kind,day_value,meeting,race)
        receipt=archive_and_verify(packed,archive_url=archive_url,token=archive_token)
        archive_refs.append(receipt)
        return receipt
    attempts=0
    forecasts,pairs,entries=_receipts(root, archive_reader=archive_reader,verify_pairs=durable_journal is None)
    inventory=None;programme_error=None
    observed_inventory=None;inventory_signature=None;inventory_archive_ref=None
    history_restored=durable_journal is None
    training_index=None
    training_unavailable=False
    try:
        programme_raw=programme_reader(day)
        programme=_pack(programme_raw,"programme",day)
        observed_inventory=shadow_inventory({"snapshots":[programme]},clock=clock)
        inventory_signature=hashlib.sha256(canonical_json(observed_inventory["courses"]).encode()).hexdigest()
        if durable_journal is not None:
            previous=durable_journal.latest_cycle(day)
            previous_ref=previous.get("inventory_archive_ref") if previous else None
            reusable=(previous and previous.get("inventory_signature")==inventory_signature
                      and isinstance(previous_ref,dict) and previous_ref.get("verified") is True)
            candidate=any(
                c["status"]=="ELIGIBLE_TO_ATTEMPT" and
                utc_time(c["scheduled_start"])-WINDOW <= clock() < utc_time(c["scheduled_start"])-GUARD
                and not (root/day/f"R{c['meeting']}"/f"C{c['race']}"/"forecast-receipt.json").exists()
                for c in observed_inventory["courses"])
            # Archive exact fresh programme for any freeze; otherwise only changes
            # to the official Quinté inventory (or the initial inventory) need raw
            # evidence, avoiding hundreds of duplicate programme blobs per day.
            if candidate or not reusable:
                inventory_archive_ref=archive("programme",day,None,None,programme_raw)
            else:
                inventory_archive_ref=previous_ref
        else:
            inventory_archive_ref=archive("programme",day,None,None,programme_raw)
        inventory=observed_inventory
    except (ValueError,OSError,RuntimeError) as exc:
        programme_error=str(exc)
    # Protect the irreversible pre-start deadline before retrying old settlements.
    for c in inventory["courses"] if inventory is not None else []:
        m,n=c["meeting"],c["race"]
        start=utc_time(c["scheduled_start"])
        folder=root/day/f"R{m}"/f"C{n}"
        state={"race_id":c["race_id"]}
        if (folder/"forecast-receipt.json").exists():
            entries.append(dict(state,status="ALREADY_FROZEN"));continue
        if (folder/"forecast.json").exists():
            entries.append(dict(state,status="INCOMPLETE_RECEIPT_REVIEW"));continue
        if c["status"]!="ELIGIBLE_TO_ATTEMPT" or clock()>=start-GUARD:
            entries.append(dict(state,status="MISSED_PRE_START"));continue
        if clock()<start-WINDOW:
            entries.append(dict(state,status="WAITING_WINDOW"));continue
        if attempts>=max_attempts:
            entries.append(dict(state,status="DEFERRED_BUDGET"));continue
        attempts+=1
        folder.mkdir(parents=True,exist_ok=True,mode=0o700)
        try:
            if not history_restored:
                try:
                    durable_journal.restore(root,deadline=start-GUARD-timedelta(seconds=90),clock=clock)
                    training_index=durable_journal.listing()
                    _,pairs,history_issues=_receipts(root,archive_reader=archive_reader,verify_pairs=False)
                    entries.extend(history_issues)
                except (ValueError,OSError,RuntimeError,KeyError,TypeError):
                    pairs=[]
                    training_unavailable=True
                    entries.append(dict(state,status="HISTORY_DEFERRED_OR_REJECTED"))
                history_restored=True
            participants_raw=participants_reader(day,m,n)
            pre_ref=archive("participants",day,m,n,participants_raw)
            snapshot=_pack(participants_raw,"participants",day,m,n)
            pre_refs=[x for x in archive_refs if x["snapshot_type"]=="programme"]
            if pre_ref is not None: pre_refs.append(pre_ref)
            f=freeze_shadow({"snapshots":[programme,snapshot]},m,n,training_manifest=pairs,archive_refs=pre_refs,archive_reader=archive_reader,
                            calibration_cutoff=calibration_cutoff,clock=clock,defer_training=durable_journal is not None,training_index=training_index,training_unavailable=training_unavailable)
            sha=write_once(folder/"forecast.json",f,deadline=start,clock=clock)
            commitment = (durable_journal.save_forecast(f, sha, guard=GUARD) if durable_journal is not None else
                          archive_reader.commit_forecast(f, sha, guard=GUARD) if archive_required else None)
            write_once(folder/"forecast-receipt.json",{"sha256":sha,"d1_commitment":commitment})
            entries.append(dict(state,status="FROZEN_SHADOW",sha256=sha))
        except (ValueError,OSError,RuntimeError) as exc:
            entries.append(dict(state,status="FREEZE_REJECTED",reason=str(exc)))
    # Settle pending prior forecasts after protecting the pre-start deadline.
    for folder,fpath,fsha,f in reversed(forecasts):
        if (folder/"settlement-receipt.json").exists():
            continue
        state={"race_id":f["race_id"]}
        if (folder/"settlement.json").exists():
            entries.append(dict(state,status="INCOMPLETE_RECEIPT_REVIEW"));continue
        if clock()<utc_time(f["scheduled_start"])+SETTLE_DELAY:
            entries.append(dict(state,status="PENDING_RESULT"));continue
        if attempts>=max_attempts:
            entries.append(dict(state,status="DEFERRED_BUDGET"));continue
        attempts+=1
        try:
            settlement_refs=[]
            def observe(kind, d, meeting, race, raw):
                receipt=archive(kind,d,meeting,race,raw)
                if receipt is not None: settlement_refs.append(receipt)
            s=settle(fpath,fsha,participants_reader=participants_reader,result_reader=result_reader,
                     snapshot_observer=observe if archive_required else None,clock=clock)
            s["archive_refs"]=settlement_refs
            if archive_reader is not None:
                verify_shadow_pair(f, s, fsha, reader=archive_reader)
            sha=write_once(folder/"settlement.json",s)
            if durable_journal is not None:
                durable_journal.save_settlement(f,s,sha)
            write_once(folder/"settlement-receipt.json",{"sha256":sha})
            pairs.append({"forecast":str(fpath),"forecast_sha256":fsha,
                          "settlement":str(folder/"settlement.json"),"settlement_sha256":sha})
            entries.append(dict(state,status="SETTLED_SHADOW",sha256=sha))
        except (ValueError,OSError,RuntimeError) as exc:
            entries.append(dict(state,status="RESULT_PENDING_OR_REJECTED",reason=str(exc)))
    report = {"mode":"SHADOW_RESEARCH_CYCLE","race_date":day,"programme_status":"VERIFIED" if inventory is not None else "FETCH_OR_ARCHIVE_ERROR",
            "programme_error":programme_error,"inventory":observed_inventory,
            "inventory_signature":inventory_signature,"inventory_archive_ref":inventory_archive_ref,
            "attempts":attempts,"entries":entries,"market_policy":"EXCLUDED"}
    if durable_journal is not None:
        durable_journal.save_cycle(day,report)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--date")
    p.add_argument("--report-only",action="store_true")
    p.add_argument("--coverage-from")
    p.add_argument("--coverage-to")
    p.add_argument("--root",default="artifacts/shadow-private")
    p.add_argument("--calibration-cutoff")
    p.add_argument("--max-attempts",type=int,default=4)
    p.add_argument("--local-only",action="store_true",help="Mode de test local explicite, sans archivage D1.")
    a=p.parse_args()
    if bool(a.coverage_from)!=bool(a.coverage_to) or (a.coverage_from and (not a.report_only or a.local_only)):
        p.error("Couverture: --report-only authentifié avec deux dates requises.")
    if a.report_only:
        if a.local_only:
            reader=None
        else:
            url=os.environ.get("CPK5_ARCHIVE_URL")
            token=os.environ.get("CPK5_ARCHIVE_READ_TOKEN")
            if not url or not token:
                p.error("Rapport authentifié : CPK5_ARCHIVE_URL et CPK5_ARCHIVE_READ_TOKEN requis (ou --local-only explicite).")
            reader=ArchiveReader(url,token)
            journal=ShadowJournal(url,token)
            journal.restore(Path(a.root).resolve())
        _,pairs,issues=_receipts(Path(a.root).resolve(), archive_reader=reader, allow_local=True,verify_pairs=False)
        rows=load_pairs(pairs, archive_reader=reader, allow_local=True)
        report=report_shadow(rows)
        from app.race_learning import repeated_errors
        report["race_learning"]={
            "status":"RESEARCH_ONLY_NO_PROMOTION",
            "verified_reviews":sum(r.get("d1_verified") is True and "race_review" in r["s"] for r in rows),
            "patterns":repeated_errors(rows,cutoff=now()),
        }
        if a.coverage_from:
            from app.shadow_coverage import coverage_report
            report["coverage"]=coverage_report(reader,journal,a.coverage_from,a.coverage_to,verified_rows=rows)
        report["receipt_issues"]=issues
        report["rejected_receipt_count"]=len(issues)
        report["verification_mode"]="AUTHENTICATED_READ_ONLY" if reader else "LOCAL_ONLY_EXPLICIT"
        report["attempts"]=0
    else:
        if not a.date: p.error("--date est requis pour un passage de collecte.")
        url=os.environ.get("CPK5_ARCHIVE_URL")
        writer=os.environ.get("CPK5_ARCHIVE_TOKEN")
        reader_token=os.environ.get("CPK5_ARCHIVE_READ_TOKEN")
        journal=None
        if not a.local_only:
            if not url or not writer or not reader_token or writer==reader_token:
                p.error("Collecte durable : URL, jetons écriture/lecture distincts requis.")
            journal=ShadowJournal(url,reader_token,write_token=writer)
        report=cycle(a.date,a.root,calibration_cutoff=utc_time(a.calibration_cutoff) if a.calibration_cutoff else None,
                     max_attempts=a.max_attempts,archive_required=not a.local_only,
                     archive_url=url,archive_token=writer,archive_read_token=reader_token,
                     durable_journal=journal)
    root=Path(a.root)
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    # Persist inventory and missed attempts, not just successful forecasts.
    digest=write_once(root/("cycle-"+now().strftime("%Y%m%dT%H%M%S%f")+".json"),report)
    print(json.dumps({"mode":report["mode"],"attempts":report["attempts"],"sha256":digest}))


if __name__=="__main__":
    main()

