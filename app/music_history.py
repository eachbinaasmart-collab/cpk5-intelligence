"""Verified historical evidence, never auto-substituted for raw PMU music."""
from app.pmu_sporting_bridge import prepare_pre_race,reconcile_official
from app.sporting_engine import MIN_RUNS
from app.pmu_archive import PMUArchiveError
from app.pmu_archive_reader import SnapshotRef


def _candidate_identity(refs):
    """Safe diagnostic identity, without private snapshot IDs or payloads."""
    identities={(r.race_date,r.meeting,r.race) for r in refs
                if isinstance(r,SnapshotRef) and r.snapshot_type!="programme"}
    if len(identities)==1:
        day,meeting,race=next(iter(identities))
        return f"{day}/R{meeting}/C{race}"
    return None


def reconstruct_history(target, references, *, reader, cutoff, max_races=50):
    """Four D1 references per historical race; exact horse IDs; no name join.
    Incomplete archive coverage is explicit; a candidate is not a complete music string.
    """
    if cutoff.utcoffset() is None or cutoff>=target.scheduled_start or cutoff<target.captured_at:
        raise ValueError("Invalid availability cutoff")
    if type(max_races) is not int or not 1<=max_races<=100:
        raise ValueError("Invalid budget")
    ids={horse:n for n,horse,status in target.roster if status=="PARTANT"}
    rows={n:[] for n in ids.values()}
    seen=set(); rejections=[]; attempts=0; budget_truncated=False
    for refs in references:
        if attempts>=max_races:
            budget_truncated=True
            break
        attempts+=1
        race_id=None;stage="REFERENCES";reason="INVALID_REFERENCES"
        try:
            if len(refs)!=4 or len(set(refs))!=4:raise ValueError("Incomplete evidence")
            race_id=_candidate_identity(refs)
            snapshots=[]
            for stage,ref in zip(("PROGRAMME","PRE_PARTICIPANTS","POST_PARTICIPANTS","RESULT"),refs):
                reason="INVALID_SNAPSHOT"
                snapshots.append(reader.read(ref))
            programme,pre,after,result=snapshots
            stage="PRE_RACE";reason="INVALID_PRE_RACE"
            race=prepare_pre_race(programme,pre)
            race_id=race.race_id
            if race.race_id in seen or race.scheduled_start>=target.scheduled_start:
                reason="DUPLICATE_OR_NON_HISTORICAL_RACE"
                raise ValueError("Duplicate or target/future race")
            stage="AVAILABILITY";reason="EVIDENCE_NOT_AVAILABLE_AT_CUTOFF"
            if max(x.created_at for x in snapshots)>cutoff or max(x.fetched_at for x in snapshots)>cutoff:
                raise ValueError("Evidence unavailable at cutoff")
            stage="RECONCILIATION";reason="INVALID_OFFICIAL_RESULT"
            settled=reconcile_official(race,after,result,require_unique_top5=False,allow_late_nonstarters=True)
            if settled["result_at"]>cutoff:
                reason="EVIDENCE_NOT_AVAILABLE_AT_CUTOFF"
                raise ValueError("Result unavailable")
            finish={};rank=1
            for group in result.payload["ordreArrivee"]:
                for n in group:finish[n]={"rank":rank,"incident":None,"tied":len(group)>1}
                rank+=len(group)
            for incident in result.payload["incidents"]:
                if incident["type"]=="NON_PARTANT":continue
                for n in incident["numeroParticipants"]:finish[n]={"rank":None,"incident":incident["type"],"tied":False}
            pending=[]
            for n,horse,status in race.roster:
                if horse in ids and status=="PARTANT" and n in finish:
                    pending.append((ids[horse],{"race_id":race.race_id,"event_at":race.scheduled_start.isoformat(),
                        "available_at":settled["result_at"].isoformat(),"result_sha256":result.ref.payload_sha256,
                        "participants_sha256":after.ref.payload_sha256,**finish[n]}))
            # No observation from a rejected race can survive a partial read.
            for n,observation in pending:rows[n].append(observation)
            seen.add(race.race_id)
        except PMUArchiveError:
            rejections.append({"attempt":attempts,"race_id":race_id,"stage":stage,"reason":"D1_ARCHIVE_UNAVAILABLE"})
        except (ValueError,KeyError,TypeError):
            rejections.append({"attempt":attempts,"race_id":race_id,"stage":stage,"reason":reason})
    return {"status":"PARTIAL_ARCHIVE_EVIDENCE_ONLY","cutoff":cutoff.isoformat(),"attempted":attempts,
            "rejected":len(rejections),"verified_races":len(seen),
            "rejections":rejections,"budget_truncated":budget_truncated,"complete_history":False,
            "runners":[{"number":n,"verified_starts":len(items),"minimum_observed":len(items)>=MIN_RUNS,
                        "complete_history":False,"observations":sorted(items,key=lambda x:x["event_at"],reverse=True)}
                       for n,items in sorted(rows.items())]}
