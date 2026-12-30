"""CPK5-RIC 3.1: historical race-level calibration, without market inputs.

The profile is a regularized empirical mixture, not a fitted weather model.
Per-edition rates are noisy observations; the mixture is a pilot. Counts
refer to actual starters and non-classified starters (not non-starters).
"""
from __future__ import annotations

from datetime import date
from math import log
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

RISK_VERSION="cpk5-ric-3.1-experimental"
Discipline=Literal["ATTELE","MONTE","HAIES","STEEPLE","PLAT","CROSS"]
MIN_HISTORY_RACES=5


class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid")


class RaceContext(Strict):
    race_id:str=Field(min_length=1,max_length=100)
    race_date:date
    discipline:Discipline
    track:str=Field(min_length=1,max_length=80)
    race_family:str=Field(min_length=1,max_length=120)
    distance_m:int=Field(gt=0,le=15_000,strict=True)


class RiskHistoryRace(RaceContext):
    starters:int=Field(ge=1,le=60,strict=True)
    nonclassified:int=Field(ge=0,le=60,strict=True)
    source_kind:Literal["PUBLIC_RESULT_REVIEW","DECLARED_HISTORICAL_RESULT","SYNTHETIC"]
    sources:list[str]=Field(min_length=1,max_length=5)
    note:str=Field(min_length=1,max_length=1500)

    @model_validator(mode="after")
    def coverage(self):
        if self.nonclassified>self.starters or any(not s.strip() for s in self.sources):
            raise ValueError("Effectif ou références historiques invalides.")
        return self


class RiskContext(Strict):
    target:RaceContext
    historical_races:list[RiskHistoryRace]=Field(min_length=MIN_HISTORY_RACES,max_length=100)
    half_life_years:float=Field(default=5,ge=.25,le=100,allow_inf_nan=False)
    pooling_strength:float=Field(default=4,ge=.1,le=100,allow_inf_nan=False)
    distance_tolerance_m:int=Field(default=0,ge=0,le=500,strict=True)
    risk_mode:Literal["MEAN_SHIFT","HISTORICAL_MIXTURE"]="MEAN_SHIFT"

    @model_validator(mode="after")
    def validate_history(self):
        t=self.target
        if len({r.race_id for r in self.historical_races})!=len(self.historical_races):
            raise ValueError("Course historique dupliquée.")
        kinds={r.source_kind for r in self.historical_races}
        if "SYNTHETIC" in kinds and len(kinds)>1:
            raise ValueError("Ne pas mélanger l'historique fictif et réel.")
        for r in self.historical_races:
            if r.race_id==t.race_id or r.race_date>=t.race_date:
                raise ValueError("Course cible, même jour ou résultat futur interdit.")
            if (r.discipline!=t.discipline or r.track!=t.track or r.race_family!=t.race_family
                    or abs(r.distance_m-t.distance_m)>self.distance_tolerance_m):
                raise ValueError("Historique non comparable: discipline, hippodrome, famille ou distance.")
        return self


def history_profile(context:RiskContext):
    rows=sorted(context.historical_races,key=lambda r:(r.race_date,r.race_id))
    age=np.array([(context.target.race_date-r.race_date).days/365.25 for r in rows])
    # Stable log-weights. Each edition, not each horse, defines a context.
    logs=-log(2)*age/context.half_life_years
    w=np.exp(logs-logs.max())
    w/=w.sum()
    starts=np.array([r.starters for r in rows],dtype=float)
    losses=np.array([r.nonclassified for r in rows],dtype=float)
    # Descriptive weighted rate; a half event/non-event keeps prior interior.
    # Rescale weights to max=1, so effective starts are not just one field.
    effective=w/w.max()
    pooled=(float(effective@losses)+.5)/(float(effective@starts)+1)
    shrunk=(losses+context.pooling_strength*pooled)/(starts+context.pooling_strength)
    ess=float(1/(w@w))
    # Descriptive moment check: observed edition rates contain binomial
    # sampling noise. Estimate the excess variance under a homogeneous
    # exchangeable-binomial null, not a calibrated random-effect parameter.
    raw_rates=losses/starts
    average=float(w@raw_rates)
    denom=1-float(w@w)
    if denom>1e-12:
        variance=float(w@((raw_rates-average)**2)/denom)
        inv_n=float((w*(1-w)/starts).sum()/denom)
        sampling=average*(1-average)*inv_n
        rho=(variance-sampling)/(average*(1-average)*(1-inv_n)) if 0<average<1 and inv_n<1 else None
    else:
        variance=sampling=rho=None
    if context.risk_mode=="HISTORICAL_MIXTURE" and ess<3:
        raise ValueError("Trop peu d'éditions effectivement pondérées pour un mélange historique.")
    return {"risk_version":RISK_VERSION,"status":"HISTORICAL_PILOT_NOT_VALIDATED",
            "target":context.target.model_dump(mode="json"),"races":len(rows),
            "actual_starts":int(starts.sum()),"actual_nonclassified":int(losses.sum()),
            "historical_raw_rate":float(losses.sum()/starts.sum()),
            "recent_five":{"starts":int(starts[-5:].sum()),"nonclassified":int(losses[-5:].sum()),
                           "raw_rate":float(losses[-5:].sum()/starts[-5:].sum())},
            "weighted_pooled_rate":float(pooled),"mixture_rate":float(w@shrunk),
            "effective_races":ess,"risk_mode":context.risk_mode,
            "dispersion_diagnostic":{"weighted_observed_rate_variance":variance,
                "homogeneous_sampling_variance":sampling,"excess_rho_raw":rho,
                "excess_rho_nonnegative":max(0.,rho) if rho is not None else None,
                "note":"Moment diagnostic only; composition, trend and small sample prevent causal interpretation."},
            "half_life_years":context.half_life_years,"pooling_strength":context.pooling_strength,
            "distance_tolerance_m":context.distance_tolerance_m,
            "scenarios":[{"race_id":r.race_id,"race_date":r.race_date.isoformat(),"starters":r.starters,
                          "nonclassified":r.nonclassified,"raw_rate":r.nonclassified/r.starters,
                          "target_rate":float(shrunk[i]),"weight":float(w[i]),
                          "source_kind":r.source_kind,"sources":r.sources} for i,r in enumerate(rows)],
            "warnings":["Heuristic shrinkage and recency weights; not learned or cross-validated.",
                        "Edition-level rates also contain sampling noise and composition effects; not measured weather scenarios.",
                        "Within a context, s-scenario and race-level effects are assumed independent.",
                        "Source review is declarative; no independent timestamp or automatic PMU authentication."]}


def sigmoid(x):
    return 1/(1+np.exp(-np.clip(x,-700,700)))


def shift_to_rate(logits,scenario_weights,target_rate):
    """Find the common log-odds shift using monotone bisection.

    Target is the mean over horses AND the original sporting scenarios.
    A common shift preserves relative odds in each scenario, not raw Q gaps.
    """
    a=np.asarray(logits,dtype=float)
    w=np.asarray(scenario_weights,dtype=float)
    if (a.ndim!=2 or min(a.shape)<1 or not np.isfinite(a).all()
            or w.shape!=(a.shape[0],) or not np.isfinite(w).all()
            or np.any(w<0) or abs(float(w.sum())-1)>1e-9
            or not 0<target_rate<1):
        raise ValueError("Logits, poids ou taux cible invalides.")
    lo=-float(a.max())-40
    hi=-float(a.min())+40
    for _ in range(120):
        mid=(lo+hi)/2
        value=float(w@sigmoid(a+mid).mean(axis=1))
        if value<target_rate:
            lo=mid
        else:
            hi=mid
    delta=(lo+hi)/2
    q=sigmoid(a+delta)
    if abs(float(w@q.mean(axis=1))-target_rate)>1e-9:
        raise ArithmeticError("Calibration du risque non convergée.")
    return delta,q


def count_distribution(q):
    """Exact Poisson-binomial count conditional on one shared context."""
    q=np.asarray(q,dtype=float)
    if q.ndim!=1 or not np.isfinite(q).all() or np.any(q<0) or np.any(q>1):
        raise ValueError("Probabilités d'incident invalides.")
    result=np.array([1.])
    for p in q:
        result=np.r_[result*(1-p),0.]+np.r_[0.,result*p]
    return result


def describe_distribution(dist):
    dist=np.asarray(dist,dtype=float)
    return {"expected_nonclassified":float(dist@np.arange(len(dist))),
            "p_at_least_9":float(dist[9:].sum()),"variance_nonclassified":float(dist@(np.arange(len(dist))-dist@np.arange(len(dist)))**2),
            "distribution":{str(i):float(p) for i,p in enumerate(dist)}}


def calibrate_risk(logits,sport_weights,context):
    profile=history_profile(context)
    weights=np.array([s["weight"] for s in profile["scenarios"]])
    matrices=[]
    for row in profile["scenarios"]:
        delta,q=shift_to_rate(logits,sport_weights,row["target_rate"])
        row["log_odds_shift"]=float(delta)
        matrices.append(q)
    mixture=np.asarray(matrices)
    delta,mean_q=shift_to_rate(logits,sport_weights,profile["mixture_rate"])
    mean_matrix=mean_q[None,:,:]
    profile["mean_shift_delta"]=float(delta)
    if context.risk_mode=="HISTORICAL_MIXTURE":
        active_weights,matrix=weights,mixture
        profile["simulation_contexts"]=[{"name":s["race_id"],"weight":s["weight"],"target_rate":s["target_rate"]} for s in profile["scenarios"]]
    else:
        active_weights,matrix=np.array([1.]),mean_matrix
        profile["simulation_contexts"]=[{"name":"MEAN_SHIFT","weight":1.,"target_rate":profile["mixture_rate"]}]
    return profile,active_weights,matrix,{"mean_shift":(np.array([1.]),mean_matrix),"historical_mixture":(weights,mixture)}


def mixed_distribution(matrix,risk_weights,sport_weights):
    """Integrate conditional count laws; no Monte Carlo noise for rare tails."""
    matrix=np.asarray(matrix,dtype=float)
    result=np.zeros(matrix.shape[-1]+1)
    for j,p in enumerate(risk_weights):
        for s,w in enumerate(sport_weights):
            result+=p*w*count_distribution(matrix[j,s])
    if abs(result.sum()-1)>1e-9:
        raise ArithmeticError("Conservation de la distribution du nombre d'incidents.")
    return result


def walk_forward(rows,*,half_life_years=5.,pooling_strength=4.):
    """Exploratory time-ordered aggregate-risk diagnostic, not P5 validation.

    A mean-matched binomial is the simple reference. With no individual q
    for historical editions, only count distributions can be assessed.
    """
    rows=sorted(rows,key=lambda r:(r.race_date,r.race_id))
    if len(rows)<=MIN_HISTORY_RACES:
        raise ValueError("Au moins six courses requises pour le diagnostic chronologique.")
    reports=[]
    for i in range(MIN_HISTORY_RACES,len(rows)):
        r=rows[i]
        context=RiskContext(target=RaceContext(**r.model_dump(exclude={"starters","nonclassified","source_kind","sources","note"})),
                            historical_races=rows[:i],half_life_years=half_life_years,pooling_strength=pooling_strength)
        profile=history_profile(context)
        weights=np.array([s["weight"] for s in profile["scenarios"]])
        dist=sum(w*count_distribution([s["target_rate"]]*r.starters) for w,s in zip(weights,profile["scenarios"]))
        simple=count_distribution([profile["mixture_rate"]]*r.starters)
        k=r.nonclassified
        reports.append({"race_id":r.race_id,"training_races":i,"actual_nonclassified":k,
                        "expected_nonclassified":r.starters*profile["mixture_rate"],
                        "mixture_log_loss":-log(max(1e-300,float(dist[k]))),
                        "simple_log_loss":-log(max(1e-300,float(simple[k]))),
                        "mixture_variance":describe_distribution(dist)["variance_nonclassified"],
                        "simple_variance":describe_distribution(simple)["variance_nonclassified"]})
    return {"validation_mode":"EXPLORATORY_WALK_FORWARD_COUNT_ONLY_NOT_PROSPECTIVE",
            "n":len(reports),"mean_mixture_log_loss":float(np.mean([x["mixture_log_loss"] for x in reports])),
            "mean_simple_log_loss":float(np.mean([x["simple_log_loss"] for x in reports])),
            "races":reports,"warning":"Same-series retrospective pilot; no hyperparameter tuning or P5 performance claim."}
