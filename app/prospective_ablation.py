"""Research-only paired module evaluation on a fixed, scheduled Quinté universe."""
from collections import Counter
from statistics import mean
import hashlib,json
from app.shadow_calibration import _verified_training,vector,brier,ticket_metrics,MIN_VALIDATION,MIN_TRAIN,paired_ci
from app.pmu_archive_reader import utc_time


def compare_frozen_modules(rows,*,scheduled_ids,discipline,cutoff,versions):
    """Use only D1-verified load_pairs rows and their fixed training manifests.

    scheduled_ids must be independently derived from official programmes and
    include missed/abstained races. Caller must not filter by module success.
    """
    if cutoff.utcoffset() is None or not versions or len(versions)<2:
        raise ValueError("Plan prospectif invalide.")
    scheduled=list(scheduled_ids)
    if len(set(scheduled))!=len(scheduled):
        raise ValueError("Univers programmé dupliqué.")
    allrows={}
    for row in rows:
        key=row["f"]["race_id"]
        if key in allrows:raise ValueError("Course dupliquée.")
        allrows[key]=row
    verified={k:r for k,r in allrows.items() if r.get("d1_verified") is True and not r.get("roster_modified")}
    counts={name:Counter() for name in versions}
    common=[];signatures={};checked={}
    for key in scheduled:
        r=verified.get(key)
        if (r is None or r["f"]["discipline"]!=discipline or r["event"]<cutoff
                or r["y"] is None):
            for c in counts.values():c["UNAVAILABLE_OR_UNSCORABLE"]+=1
            continue
        scores={}
        for name,version in versions.items():
            m=r["f"]["modules"].get(name)
            if m is None or m.get("version")!=version:
                counts[name]["MISSING_VERSION"]+=1;continue
            if m.get("p5_calibrated") is None:
                counts[name]["ABSTENTION_OR_UNCALIBRATED"]+=1;continue
            fit=m.get("calibration",{})
            refs=fit.get("training",[])
            if (fit.get("protocol")!="FIXED_CHRONOLOGICAL_BLOCK" or fit.get("status")!="EXPERIMENTAL"
                    or fit.get("n")!=MIN_TRAIN or len(refs)!=MIN_TRAIN
                    or len({t["race_id"] for t in refs})!=MIN_TRAIN or utc_time(fit["cutoff"])!=cutoff):
                counts[name]["UNVERIFIED_TRAINING"]+=1;continue
            sig=hashlib.sha256(json.dumps(fit,sort_keys=True,separators=(",",":")).encode()).hexdigest()
            if (name,sig) not in checked:
                checked[name,sig]=_verified_training(fit,verified,discipline,name,version)
            if not checked[name,sig] or name in signatures and signatures[name]!=sig:
                counts[name]["UNVERIFIED_TRAINING"]+=1;continue
            signatures[name]=sig
            # load_pairs verifies the archived forecast and immutable settlement;
            # independently check the forecast's stored shrinkage against its fit.
            from app.shadow_calibration import shrink
            p=vector(m["p5_calibrated"],r["nums"])
            expected=shrink(vector(m["p5"],r["nums"]),fit["lambda"])
            if any(abs(a-b)>1e-8 for a,b in zip(p,expected)):
                raise ValueError("Calibration figée divergente.")
            hit,_=ticket_metrics(p,r["nums"],r["y"],r["s"].get("official",{}).get("finish_groups"))
            scores[name]=(brier(p,r["y"]),hit)
            counts[name]["SCORED"]+=1
        if len(scores)==len(versions):common.append(scores)
    result={}
    for name in versions:
        values=[r[name] for r in common]; n=len(values)
        result[name]={"scheduled_status_counts":dict(counts[name]),
                      "coverage":counts[name]["SCORED"]/len(scheduled) if scheduled else None,
                      "common_brier":mean(x[0] for x in values) if n else None,
                      "common_hits_distribution":{str(i):sum(x[1]==i for x in values) for i in range(6)},
                      "common_mean_hits":mean(x[1] for x in values) if n else None,
                      "common_5_of_5":sum(x[1]==5 for x in values)}
    paired={a:{b:{"brier_delta_ci95":paired_ci([r[a][0]-r[b][0] for r in common]),
                   "hits_delta_ci95":paired_ci([r[a][1]-r[b][1] for r in common])}
               for b in versions if b!=a} for a in versions}
    return {"paired_deltas":paired,"status":"RESEARCH_ONLY_NO_PROMOTION","discipline":discipline,
            "scheduled_count":len(scheduled),"common_verified_scored":len(common),
            "minimum_common_scored":MIN_VALIDATION,"sample_milestone":len(common)>=MIN_VALIDATION,
            "modules":result}
