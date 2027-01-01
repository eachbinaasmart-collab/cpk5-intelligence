"""Sanitized descriptive metrics from an already authenticated D1 forecast/settlement.
Do not call before the production verifier has validated both commitments and
all four snapshots. This module never writes or rewrites a historical journal.
"""
from math import comb, fsum, isfinite
from statistics import mean

FIELDS = ("UNIFORM", "MUSIC", "RIC_REDUCED", "RIC_FULL")

def _ch(n, k):
    return comb(n, k) if 0 <= k <= n else 0

def uniform_reference(n):
    """Uniform draw of five distinct runners, not the lowest five saddle numbers."""
    if type(n) is not int or n < 5:
        raise ValueError("Invalid roster")
    denom = comb(n, 5)
    dist = {str(k): _ch(5, k) * _ch(n-5, 5-k) / denom for k in range(6)}
    return {"expected_hits":25/n, "hits_distribution":dist,
            "brier_p5":(5/n)*(1-5/n)}

def _vector(mapping, nums):
    if not isinstance(mapping, dict) or set(mapping) != {str(n) for n in nums}:
        raise ValueError("Roster probability mismatch")
    p = [mapping[str(n)] for n in nums]
    if (any(type(v) not in (int,float) or not isfinite(v) or not 0 <= v <= 1 for v in p)
            or abs(fsum(p)-5) > 1e-8):
        raise ValueError("Invalid frozen P5")
    return p

def _score(mapping, nums, actual):
    p = _vector(mapping, nums)
    chosen = sorted(zip(nums,p), key=lambda x:(-x[1],x[0]))[:5]
    # Deterministic predeclared rule, applied to the untouched frozen vector.
    # No replacing an excluded horse after the result. No P5 or selection exported.
    return {"hits":sum(n in actual for n,_ in chosen),
            "brier_p5":mean((v-int(n in actual))**2 for n,v in zip(nums,p)),
            "boundary_tie":len(nums)>5 and sorted(p,reverse=True)[4] == sorted(p,reverse=True)[5]}

def aggregate_verified_pair(f, s):
    """Return only a sanitized research report; caller must authenticate first."""
    if (f.get("status")!="FROZEN_SHADOW_RESEARCH" or s.get("status")!="SETTLED_SHADOW_RESEARCH"
            or f.get("race_id")!=s.get("race_id") or s.get("quinte_status")!="QUINTE_PLUS"
            or set(f.get("modules",{}))!=set(FIELDS)):
        raise ValueError("Not an eligible settled Quinté+ pair")
    nums=sorted(n for n,_,status in f["roster"] if status=="PARTANT")
    if len(nums)<5 or len(set(nums))!=len(nums) or any(type(n) is not int or n<=0 for n in nums):
        raise ValueError("Invalid frozen roster")
    o=s["official"];actual_list=o.get("actual_top5")
    base={"race_id":f["race_id"],"scope":"QUINTE_PLUS_ONLY","selection_policy":"FROZEN_P5_DESC_NUM_ASC",
          "sporting_validation":"NOT_ESTABLISHED","starters_at_freeze":len(nums)}
    if o.get("late_nonstarters"):
        return dict(base,status="EXCLUDED_ROSTER_CHANGED",modules=None,uniform_reference=None)
    if actual_list is None:
        return dict(base,status="EXCLUDED_NON_UNIQUE_OR_INCOMPLETE_TOP5",modules=None,uniform_reference=None)
    if len(actual_list)!=5 or len(set(actual_list))!=5 or not set(actual_list)<=set(nums):
        raise ValueError("Invalid verified top-five")
    actual=set(actual_list)
    ref=uniform_reference(len(nums));modules={}
    for name in FIELDS:
        m=f["modules"][name]
        if m.get("p5") is None:
            modules[name]={"decision":"ABSTENTION","raw":None,"experimental_calibrated":None}
            if m.get("p5_calibrated") is not None:raise ValueError("Calibrated vector without raw vector")
            continue
        if name=="UNIFORM":
            p=_vector(m["p5"],nums)
            if any(abs(v-5/len(nums))>1e-8 for v in p):raise ValueError("Invalid uniform reference")
            # No fictitious observed hit count for arbitrary saddle numbers.
            modules[name]={"decision":"UNIFORM_EXPECTATION","raw":None,"experimental_calibrated":None}
            continue
        raw=_score(m["p5"],nums,actual)
        calibrated=_score(m["p5_calibrated"],nums,actual) if m.get("p5_calibrated") is not None else None
        row={"decision":"RAW_RESEARCH","raw":raw,"experimental_calibrated":calibrated}
        joint=m.get("joint_candidate")
        if joint is not None:
            ticket=joint["numbers"]
            if len(ticket)!=5 or len(set(ticket))!=5 or not set(ticket)<=set(nums):
                raise ValueError("Invalid frozen joint candidate")
            row["joint_hits"]=len(set(ticket)&actual)
        modules[name]=row
    return dict(base,status="DESCRIPTIVE_SCORED",modules=modules,uniform_reference=ref)
