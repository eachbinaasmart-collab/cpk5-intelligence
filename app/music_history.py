"""Verified historical evidence, never auto-substituted for raw PMU music."""
from app.pmu_sporting_bridge import prepare_pre_race,reconcile_official
from app.sporting_engine import MIN_RUNS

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
    seen=set(); rejected=0; attempts=0
    for refs in references:
        if attempts>=max_races:break
        attempts+=1
        try:
            if len(refs)!=4 or len(set(refs))!=4:raise ValueError("Incomplete evidence")
            programme,pre,after,result=[reader.read(ref) for ref in refs]
            race=prepare_pre_race(programme,pre)
            if race.race_id in seen or race.scheduled_start>=target.scheduled_start:
                raise ValueError("Duplicate or target/future race")
            if max(x.created_at for x in (programme,pre,after,result))>cutoff or max(x.fetched_at for x in (programme,pre,after,result))>cutoff:
                raise ValueError("Evidence unavailable at cutoff")
            settled=reconcile_official(race,after,result,require_unique_top5=False,allow_late_nonstarters=True)
            if settled["result_at"]>cutoff:raise ValueError("Result unavailable")
            finish={};rank=1
            for group in result.payload["ordreArrivee"]:
                for n in group:finish[n]={"rank":rank,"incident":None,"tied":len(group)>1}
                rank+=len(group)
            for incident in result.payload["incidents"]:
                if incident["type"]=="NON_PARTANT":continue
                for n in incident["numeroParticipants"]:finish[n]={"rank":None,"incident":incident["type"],"tied":False}
            for n,horse,status in race.roster:
                if horse in ids and status=="PARTANT" and n in finish:
                    rows[ids[horse]].append({"race_id":race.race_id,"event_at":race.scheduled_start.isoformat(),
                        "available_at":settled["result_at"].isoformat(),"result_sha256":result.ref.payload_sha256,
                        "participants_sha256":after.ref.payload_sha256,**finish[n]})
            seen.add(race.race_id)
        except (ValueError,KeyError,TypeError):rejected+=1
    return {"status":"PARTIAL_ARCHIVE_EVIDENCE_ONLY","cutoff":cutoff.isoformat(),"attempted":attempts,
            "rejected":rejected,"verified_races":len(seen),
            "runners":[{"number":n,"verified_starts":len(items),"minimum_observed":len(items)>=MIN_RUNS,
                        "complete_history":False,"observations":sorted(items,key=lambda x:x["event_at"],reverse=True)}
                       for n,items in sorted(rows.items())]}
