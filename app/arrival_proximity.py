"""Research-only post-race timing; no model score or pre-race inference."""
from datetime import datetime
from math import ceil
from itertools import combinations
from app.pmu_sporting_bridge import prepare_pre_race,reconcile_official,_roster

VERSION="cpk5-arrival-proximity-v2"
# Descriptive grid only, not fitted decision thresholds.
WINDOWS_MS=(10,50,100,200,500)
MIN_CALIBRATION=30


def proximity_profile(times):
    """Seven classified times in official order. Ties at the sample boundary
    must be checked by the caller. No missing-time imputation.
    """
    if len(times)!=7 or any(type(t) is not int or t<0 for t in times) or sorted(times)!=list(times):
        raise ValueError("Sept chronos ordonnés requis.")
    pairs=sorted(b-a for a,b in combinations(times,2))
    near5=sorted(abs(t-times[4]) for i,t in enumerate(times) if i!=4)
    return {"sample":"FIRST_SEVEN_CLASSIFIED","pair_count":21,
            "pair_gaps_ms":pairs,"fifth_neighbor_gaps_ms":near5,
            "pairwise_proximity":{str(w):sum(d<=w for d in pairs)/21 for w in WINDOWS_MS},
            "fifth_density":{str(w):sum(d<=w for d in near5) for w in WINDOWS_MS},
            "fifth_density_denominator":6,
            "window_policy":"DESCRIPTIVE_FIXED_GRID_NOT_CALIBRATED"}


def arrival_timing(programme,pre,after,result):
    prepared=prepare_pre_race(programme,pre)
    official=reconcile_official(prepared,after,result,require_unique_top5=False,
                                allow_late_nonstarters=True)
    _,rows=_roster(after.payload)
    groups=result.payload["ordreArrivee"]
    order=[n for group in groups for n in group]
    boundaries=set();count=0
    for group in groups:
        count+=len(group);boundaries.add(count)
    base={"version":VERSION,"race_id":prepared.race_id,
          "discipline":prepared.pmu_discipline,"available_at":official["result_at"].isoformat(),
          "snapshot_refs":[v.ref.snapshot_id for v in (programme,pre,after,result)],
          "classified_count":len(order),"incident_count":official["incident_count"],
          "late_nonstarters":official.get("late_nonstarters",[]),
          "tie_groups":sum(len(g)>1 for g in groups),
          "top5_boundary_tie":len(order)>=5 and 5 not in boundaries,
          "top7_boundary_tie":len(order)>=7 and 7 not in boundaries,
          "gap_6_5_ms":None,"iag7_mean_gap_ms":None,"proximity_profile":None}
    if len(order)<6:
        return dict(base,status="INSUFFICIENT_CLASSIFIED")
    times={}
    # Read absolute elapsed milliseconds only, never km reductions or incidents.
    # Require the entire tie group at the seventh position when present.
    limit=next((n for n in sorted(boundaries) if n>=min(7,len(order))),len(order))
    for n in order[:limit]:
        t=rows[n].get("tempsObtenu")
        if type(t) is not int or t<=0:
            return dict(base,status="MISSING_OFFICIAL_TIMES")
        times[n]=t
    preceding=None
    for group in groups:
        if group[0] not in times: break
        values={times[n] for n in group}
        if len(values)!=1 or preceding is not None and min(values)<preceding:
            return dict(base,status="INCONSISTENT_OFFICIAL_TIMES")
        preceding=next(iter(values))
    gap=times[order[5]]-times[order[4]]
    iag=(times[order[6]]-times[order[0]])/6 if len(order)>=7 else None
    return dict(base,status="TIMING_DIAGNOSTIC_ONLY" if iag is not None else "PARTIAL_SIX_CLASSIFIED",
                gap_6_5_ms=gap,iag7_mean_gap_ms=iag,
                proximity_profile=proximity_profile([times[n] for n in order[:7]])
                if iag is not None and not base["top7_boundary_tie"] else None)


def calibrate_proximity(rows,*,cutoff,discipline,quantile=.25):
    """Freeze a descriptive threshold on the first 30 verified timed races only.

    Rows must come from arrival_timing with authenticated four-snapshot inputs.
    Not a prediction; only a later independent block can validate usefulness.
    """
    if not isinstance(cutoff,datetime) or cutoff.utcoffset() is None or not 0<quantile<1:
        raise ValueError("Cutoff/quantile invalide.")
    eligible=[];seen=set()
    for row in rows:
        key=row["race_id"]
        if key in seen: raise ValueError("Course dupliquée.")
        seen.add(key)
        at=datetime.fromisoformat(row["available_at"])
        if at.utcoffset() is None: raise ValueError("Horodatage sans fuseau.")
        if (row.get("version")==VERSION and row["discipline"]==discipline and at<cutoff
                and row["status"]=="TIMING_DIAGNOSTIC_ONLY" and not row["top5_boundary_tie"]
                and not row["top7_boundary_tie"] and not row["late_nonstarters"]):
            eligible.append((at,key,row))
    eligible.sort(key=lambda x:(x[0],x[1]))
    # Do not split equal availability timestamps arbitrarily.
    if len(eligible)<MIN_CALIBRATION:
        return {"status":"ABSTENTION_INSUFFICIENT_TIMED_HISTORY","eligible":len(eligible)}
    block=eligible[:MIN_CALIBRATION]
    if len(eligible)>MIN_CALIBRATION and eligible[MIN_CALIBRATION][0]==block[-1][0]:
        return {"status":"ABSTENTION_AMBIGUOUS_CALIBRATION_BOUNDARY"}
    def threshold(field):
        values=sorted(r[field] for _,_,r in block)
        if any(type(v) not in (int,float) or not 0<=v<float("inf") for v in values):
            raise ValueError("Chronos invalides.")
        return values[ceil(quantile*len(values))-1]
    return {"status":"DESCRIPTIVE_THRESHOLD_NOT_SPORTING_VALIDATION","version":VERSION,
            "discipline":discipline,"cutoff":cutoff.isoformat(),"quantile":quantile,
            "training_ids":[key for _,key,_ in block],"gap_6_5_threshold_ms":threshold("gap_6_5_ms"),
            "iag7_threshold_ms":threshold("iag7_mean_gap_ms"),"minimum_prospective_races":60}
