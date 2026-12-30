"""Conditional P5 shrinkage and prospective research reporting, never deployment."""
from math import fsum, isfinite
from statistics import mean
import hashlib
import json
from pathlib import Path

import numpy as np

from app.pmu_archive_reader import utc_time
from app.quinte_cohort import frozen_cohort, QUINTE_PLUS

VERSION = "cpk5-shadow-lambda-v1"
SHADOW_VERSION = "cpk5-shadow-research-v1"
MIN_TRAIN = 30
MIN_VALIDATION = 60


def checked_p5(p):
    p = list(p)
    if (len(p) < 5 or any(type(v) not in (int,float) or not isfinite(v) or not 0<=v<=1 for v in p)
            or abs(fsum(p)-5)>1e-8):
        raise ValueError("P5 conditionnelle invalide (masse attendue: 5).")
    return p


def checked_y(y,n):
    y=list(y)
    if len(y)!=n or any(type(v) is not int or v not in (0,1) for v in y) or sum(y)!=5:
        raise ValueError("Une arrivée unique à cinq chevaux est requise.")
    return y


def brier(p,y):
    return mean((a-b)**2 for a,b in zip(p,y))


def shrink(p,lam):
    p=checked_p5(p)
    if type(lam) not in (float,int) or not isfinite(lam) or not 0<=lam<=1:
        raise ValueError("Lambda invalide.")
    u=5/len(p)
    return checked_p5([(1-lam)*u+lam*v for v in p])


def fit_lambda(examples):
    """Exact constrained least-squares; equal weight per race, not per start."""
    rows=[]
    for p,y in examples:
        p=checked_p5(p); y=checked_y(y,len(p)); u=5/len(p)
        rows.append((p,y,u))
    if not rows:
        raise ValueError("Aucune course de calibration.")
    num=fsum(mean((a-u)*(b-u) for a,b in zip(p,y)) for p,y,u in rows)
    den=fsum(mean((a-u)**2 for a in p) for p,y,u in rows)
    lam=min(1.,max(0.,num/den)) if den>1e-15 else None
    return {"version":VERSION,"n":len(rows),"lambda":lam,
            "brier_raw_train":mean(brier(p,y) for p,y,u in rows),
            "brier_uniform_train":mean(brier([u]*len(p),y) for p,y,u in rows),
            "brier_calibrated_train":mean(brier(shrink(p,lam),y) for p,y,u in rows) if lam is not None else None,
            "scope":"TRAINING_DESCRIPTIVE_NOT_OUT_OF_SAMPLE"}


def vector(mapping,nums):
    if not isinstance(mapping,dict) or set(mapping)!={str(n) for n in nums}:
        raise ValueError("Roster de probabilités divergent.")
    return checked_p5([mapping[str(n)] for n in nums])


def load_verified(path,digest):
    raw=Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=digest:
        raise ValueError("Empreinte de recherche divergente.")
    return json.loads(raw)


def load_pairs(manifest, *, archive_reader=None, allow_local=False):
    """Load immutable local pairs; mark prospective eligibility only after exact D1 restoration.

    Without an authenticated ArchiveReader, records remain local research evidence
    and are never admitted to prospective calibration training. Reports may
    explicitly allow pairs with no archive claim; failed archive verification
    is never downgraded to local evidence.
    """
    rows=[];seen=set()
    for item in manifest:
        f=load_verified(item["forecast"],item["forecast_sha256"])
        s=load_verified(item["settlement"],item["settlement_sha256"])
        if (f.get("version")!=SHADOW_VERSION or f.get("status")!="FROZEN_SHADOW_RESEARCH"
                or s.get("version")!=SHADOW_VERSION or s.get("status")!="SETTLED_SHADOW_RESEARCH"
                or s["forecast_sha256"]!=item["forecast_sha256"] or s["race_id"]!=f["race_id"]
                or frozen_cohort(f)!=QUINTE_PLUS or s["quinte_status"]!=QUINTE_PLUS
                or f["race_id"] in seen):
            raise ValueError("Paire de recherche non admissible ou dupliquée.")
        frozen,start,available=map(utc_time,(f["frozen_at"],f["scheduled_start"],s["available_at"]))
        if not frozen<start<available or utc_time(s["official"]["result_at"])>available:
            raise ValueError("Chronologie de recherche invalide.")
        seen.add(f["race_id"])
        nums=sorted(n for n,_,status in f["roster"] if status=="PARTANT")
        actual=s["official"]["actual_top5"]
        y=checked_y([int(n in actual) for n in nums],len(nums)) if actual is not None else None
        d1_verified = False
        has_archive = bool(f.get("archive_refs") or s.get("archive_refs"))
        if archive_reader is not None and (has_archive or not allow_local):
            from app.shadow_archive import verify_shadow_pair
            verified = verify_shadow_pair(f, s, item["forecast_sha256"], reader=archive_reader)
            actual = verified["official"]["actual_top5"]
            y = checked_y([int(n in actual) for n in nums], len(nums)) if actual is not None else None
            proof = archive_reader.read_settlement_commitment(
                race_date=f["race_date"], meeting=f["meeting"], race=f["race"])
            if (not isinstance(proof,dict) or proof.get("forecast_sha256")!=item["forecast_sha256"]
                    or proof.get("settlement_sha256")!=item["settlement_sha256"]):
                raise ValueError("Empreinte du règlement D1 absente ou divergente.")
            server_available=utc_time(proof["created_at"],db_clock=True)
            if server_available<available:
                raise ValueError("Horodatage serveur du règlement antérieur à sa disponibilité.")
            available=server_available
            d1_verified = True
        rows.append({"f":f,"s":s,"nums":nums,"y":y,"available":available,
                     "event":start,"forecast_sha256":item["forecast_sha256"],
                     "settlement_sha256":item["settlement_sha256"],
                     "d1_verified":d1_verified,
                     "verification_status":"D1_AUTHENTICATED" if d1_verified else
                        "D1_NOT_CHECKED" if has_archive else "LOCAL_ONLY"})
    return sorted(rows,key=lambda r:(r["event"],r["f"]["race_id"]))


def prior_fit(rows, *, discipline, model, model_version, cutoff, target_race_id):
    """Use only earlier available outcomes of the same discipline/version."""
    included=[];examples=[]
    for r in rows:
        f=r["f"]; m=f["modules"].get(model,{})
        if (r.get("d1_verified") is not True or r["available"]>=cutoff or r["event"]>=cutoff or f["race_id"]==target_race_id
                or f["discipline"]!=discipline or r["y"] is None
                or m.get("version")!=model_version or m.get("p5") is None):
            continue
        examples.append((vector(m["p5"],r["nums"]),r["y"]))
        included.append({"race_id":f["race_id"],"available_at":r["available"].isoformat(),
                         "forecast_sha256":r["forecast_sha256"],"settlement_sha256":r["settlement_sha256"]})
    out={"version":VERSION,"cutoff":cutoff.isoformat(),"model_version":model_version,
         "discipline":discipline,"n":len(examples),"training":included,"lambda":None,"status":"ABSTENTION"}
    if len(examples)<MIN_TRAIN:
        return dict(out,reason="INSUFFICIENT_PRIOR_RACES")
    stats=fit_lambda(examples)
    return {**out,**stats,"status":"EXPERIMENTAL" if stats["lambda"] is not None else "ABSTENTION"}


def paired_ci(deltas):
    """Descriptive paired race bootstrap; not a claim of independent meetings."""
    if len(deltas)<2:
        return None
    rng=np.random.default_rng(42); x=np.asarray(deltas,dtype=float)
    means=np.array([rng.choice(x,size=len(x),replace=True).mean() for _ in range(2000)])
    return [float(v) for v in np.quantile(means,[.025,.975])]


def _verified_training(fit, verified_rows, discipline, key, version):
    """A fixed block must link back to actual restored training pairs."""
    cutoff=utc_time(fit["cutoff"])
    examples=[]
    for ref in fit["training"]:
        r=verified_rows.get(ref["race_id"])
        if r is None:
            return False
        f=r["f"]; m=f["modules"].get(key,{})
        if (f["discipline"]!=discipline or m.get("version")!=version or m.get("p5") is None
                or r["y"] is None or r["event"]>=cutoff or r["available"]>=cutoff
                or r["available"]!=utc_time(ref["available_at"])
                or r["forecast_sha256"]!=ref["forecast_sha256"]
                or r["settlement_sha256"]!=ref["settlement_sha256"]):
            return False
        examples.append((vector(m["p5"],r["nums"]),r["y"]))
    expected=fit_lambda(examples)["lambda"]
    return expected is not None and abs(expected-fit["lambda"])<=1e-8


def _report_population(rows, *, verified_rows, authenticated):
    """Never pool even descriptive Brier or Q across trust populations."""
    result={}
    training_cache={}

    for discipline in sorted({r["f"]["discipline"] for r in rows}):
        group=[r for r in rows if r["f"]["discipline"]==discipline]
        mods=sorted({k for r in group for k in r["f"]["modules"]})
        summary={}
        for key in mods:
            # A module version change is a new cohort, never a pooled estimate.
            versions=sorted({r["f"]["modules"][key]["version"] for r in group if key in r["f"]["modules"]})
            for version in versions:
                entries=[];cal=[];abst=0;qs=[];blocks={};unverified_training=0
                for r in group:
                    m=r["f"]["modules"].get(key)
                    if not m or m["version"]!=version:
                        continue
                    if m.get("q") is not None:
                        qs.append(r["s"]["metrics"][key]["brier_q"])
                    if m.get("p5") is None:
                        abst+=1;continue
                    if r["y"] is None:
                        continue
                    p=vector(m["p5"],r["nums"]); y=r["y"]; u=[5/len(p)]*len(p)
                    entries.append((brier(p,y),brier(u,y)))
                    if m.get("p5_calibrated") is not None:
                        c=vector(m["p5_calibrated"],r["nums"])
                        fit=m["calibration"]
                        if fit["n"]<MIN_TRAIN or fit["status"]!="EXPERIMENTAL" or utc_time(fit["cutoff"])>utc_time(r["f"]["locally_verified_at"]):
                            raise ValueError("Calibration figée non admissible.")
                        if (len(fit["training"])!=fit["n"] or len({t["race_id"] for t in fit["training"]})!=fit["n"]
                                or any(utc_time(t["available_at"])>=utc_time(fit["cutoff"]) or t["race_id"]==r["f"]["race_id"] for t in fit["training"])):
                            raise ValueError("Provenance ou fuite temporelle de calibration.")
                        if any(abs(a-b)>1e-8 for a,b in zip(c,shrink(p,fit["lambda"]))):
                            raise ValueError("P5 calibrée divergente de la version figée.")
                        values=(brier(c,y),brier(p,y),brier(u,y))
                        cal.append(values)
                        if fit.get("protocol")=="FIXED_CHRONOLOGICAL_BLOCK" and authenticated:
                            sig=hashlib.sha256(json.dumps(fit,sort_keys=True,separators=(",",":")).encode()).hexdigest()
                            cache_key=(discipline,key,version,sig)
                            if cache_key not in training_cache:
                                training_cache[cache_key]=_verified_training(fit,verified_rows,discipline,key,version)
                            if training_cache[cache_key] and utc_time(fit["cutoff"])<=r["event"]:
                                blocks.setdefault(sig,[]).append(values)
                            else:
                                unverified_training+=1
                n=len(entries);nc=len(cal)
                delta=[a-b for a,b in entries];cd=[a-c for a,b,c in cal]
                ci=paired_ci(cd)
                holdouts=[]
                for signature,values in blocks.items():
                    bci=paired_ci([a-c for a,b,c in values])
                    holdouts.append({"calibration_sha256":signature,"n":len(values),"brier_calibrated":mean(a for a,b,c in values),
                        "paired_uniform_brier":mean(c for a,b,c in values),"delta_ci95":bci,
                        "milestone_met":len(values)>=MIN_VALIDATION,
                        "descriptive_gain":bool(len(values)>=MIN_VALIDATION and bci and bci[1]<0)})
                summary[key+"/"+version]={"p5_abstentions":abst,"raw_scored":n,
                    "raw_brier":mean(a for a,b in entries) if n else None,
                    "paired_uniform_brier":mean(b for a,b in entries) if n else None,
                    "raw_delta_ci95":paired_ci(delta),"calibrated_scored":nc,
                    "calibrated_brier":mean(a for a,b,c in cal) if nc else None,
                    "calibrated_paired_raw_brier":mean(b for a,b,c in cal) if nc else None,
                    "calibrated_paired_uniform_brier":mean(c for a,b,c in cal) if nc else None,
                    "calibrated_delta_ci95":ci,"q_scored":len(qs),"mean_brier_q":mean(qs) if qs else None,
                    "chronological_holdouts":holdouts,
                    "calibration_provenance_unverified":unverified_training,
                    "validation_milestone_met":any(b["milestone_met"] for b in holdouts),
                    "descriptive_gain_vs_uniform":any(b["descriptive_gain"] for b in holdouts),
                    "promotion":"NOT_AUTHORIZED"}
        result[discipline]={"settled_quinte_races":len(group),"unique_top5":sum(r["y"] is not None for r in group),
                            "d1_verified_races":sum(r.get("d1_verified") is True for r in group),
                            "modules":summary}
    return result


def report_shadow(rows):
    """Explicit disjoint trust populations; local research can never validate."""
    rows=list(rows)
    ids=[r["f"]["race_id"] for r in rows]
    if len(set(ids))!=len(ids):
        raise ValueError("Course dupliquée dans le rapport SHADOW.")
    authenticated=[r for r in rows if r.get("d1_verified") is True]
    local=[r for r in rows if r.get("d1_verified") is not True]
    verified_rows={r["f"]["race_id"]:r for r in authenticated}
    def population(group, *, trusted):
        return {"settled_quinte_races":len(group),
                "prospective_validation_eligible":trusted,
                "verification_status_counts":{status:sum(r.get("verification_status", "D1_AUTHENTICATED" if trusted else "LOCAL_ONLY")==status for r in group)
                                             for status in ("D1_AUTHENTICATED","LOCAL_ONLY","D1_NOT_CHECKED")},
                "coverage_denominator":"AUTHENTICATED_SETTLED_PAIRS_ONLY" if trusted else "UNAUTHENTICATED_SETTLED_PAIRS_ONLY",
                "by_discipline":_report_population(group,verified_rows=verified_rows,authenticated=trusted)}
    return {"mode":"SHADOW_RESEARCH_ONLY","report_schema":"cpk5-shadow-report-v2",
            "populations":{"D1_AUTHENTICATED":population(authenticated,trusted=True),
                           "LOCAL_UNAUTHENTICATED":population(local,trusted=False)},
            "min_calibration_races":MIN_TRAIN,"min_validation_races":MIN_VALIDATION,
            "warning":"Local or unchecked records are descriptive only. Verified fixed blocks require authenticated training references and 60 distinct validation races. Settled pairs are not all scheduled Quinté+; paired race bootstrap is descriptive; no automatic promotion."}

