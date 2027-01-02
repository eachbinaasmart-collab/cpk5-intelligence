"""Prospective RIC review and scoring from frozen simulation frequencies.

All scores here are conditional on the official cohort (five classified
finishers, no boundary tie, unchanged roster). RIC coefficients are declared
and not authenticated or learned by this journal.
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from math import comb, fsum, isfinite, log
from statistics import mean

from pydantic import BaseModel, ConfigDict, Field
from app.pmu_archive_reader import SnapshotRef
from app.ric_engine import RICRace,simulate_ric,MIN_COMPLETE_DRAWS,VERSION


class RICReview(BaseModel):
    model_config=ConfigDict(extra="forbid")
    race:RICRace
    source_refs:list[SnapshotRef]=Field(min_length=2,max_length=2)
    reviewed_at:datetime
    parameter_version:str=Field(min_length=1,max_length=120)
    parameter_provenance:str=Field(min_length=1,max_length=2000)


def validate_ric_review(review,prepared,programme,participants,started):
    if review.race.input_kind!="DECLARED_EXPERIMENTAL_ESTIMATES":
        raise ValueError("Les simulations synthétiques ne sont pas des prévisions prospectives.")
    if ([asdict(ref) for ref in review.source_refs]!=[asdict(programme.ref),asdict(participants.ref)]
            or review.race.race_id!=prepared.race_id):
        raise ValueError("Revue RIC non liée aux snapshots PMU de cette course.")
    names={p["numPmu"]:p["nom"] for p in prepared.raw_starters}
    if {r.number:r.name for r in review.race.runners}!=names:
        raise ValueError("Identités et noms RIC différents du roster PMU.")
    if (review.reviewed_at.utcoffset() is None
            or not max(prepared.captured_at,prepared.archived_at)<=review.reviewed_at<=started):
        raise ValueError("Revue RIC hors chronologie pré-course.")


def freeze_ric(review,prepared,programme,participants,started):
    validate_ric_review(review,prepared,programme,participants,started)
    sim=simulate_ric(review.race,include_group_counts=True)
    frozen={"review":review.model_dump(mode="json"),"simulation":sim,
            "coefficient_evidence":"DECLARED_NOT_AUTHENTICATED","calibration_status":"NOT_CALIBRATED"}
    return conditional_prediction(sim),frozen


def conditional_prediction(sim):
    if sim["complete_draws"]<MIN_COMPLETE_DRAWS:
        reason="Trop peu de simulations avec cinq chevaux classés."
        return {"status":"ABSTENTION","reason":reason,"p5":None,"free_top5":None,
                "selection_ef":{"status":"ABSTENTION","reason":reason}}
    p5={r["number"]:r["p5_given_complete"] for r in sim["runners"]}
    ef=sim["selection_ef"]
    t=ef.get("marginal_ticket")
    normalized={"status":"OK","E":t["E"],"F":t["F"],"priority":t["numbers"]} if t else {
        "status":"ABSTENTION","reason":ef.get("reason","E3+F2 indisponible.")}
    return {"status":"EXPERIMENTAL","p5":p5,"free_top5":sim["conditional_marginal_ticket"]["numbers"],
            "selection_ef":normalized,"probability_basis":"CONDITIONAL_ON_FIVE_FINISHERS"}


def _group(numbers,starters):
    if (not isinstance(numbers,list) or len(numbers)!=5 or len(set(numbers))!=5
            or any(type(n) is not int for n in numbers) or not set(numbers)<=starters):
        raise ValueError("Groupe RIC figé invalide.")
    return tuple(sorted(numbers))


def _p(value):
    if type(value) not in (int,float) or not isfinite(value) or not 0<=value<=1:
        raise ValueError("Probabilité RIC figée invalide.")
    return value


def _top_k(groups,k):
    """None if a tie crosses the boundary; don't arbitrarily split ties."""
    values=[]
    for group in groups:
        values+=group
        if len(values)==k:
            return set(values)
        if len(values)>k:
            return None
    return None


def evaluate_ric(frozen,prediction,starters,actual,official_payload,*,expected_version=VERSION):
    """Never resimulate after the result. Check histogram against frozen P5."""
    starters=set(starters)
    sim=frozen["simulation"]
    if prediction["status"]=="ABSTENTION":
        return {}
    if sim["model_version"]!=expected_version or sim["complete_draws"]<MIN_COMPLETE_DRAWS:
        raise ValueError("Version ou couverture RIC figée incompatible.")
    n=sim["complete_draws"]
    if type(n) is not int or n>sim["simulations"]:
        raise ValueError("Nombre de tirages RIC invalide.")
    group_freq={}
    sums={i:0 for i in starters}
    for numbers,c in sim["group_counts"]:
        group=_group(numbers,starters)
        if group in group_freq or type(c) is not int or c<=0:
            raise ValueError("Histogramme RIC figé invalide.")
        group_freq[group]=c
        for i in group:
            sums[i]+=c
    if sum(group_freq.values())!=n:
        raise ValueError("Histogramme RIC incomplet.")
    p={int(k):_p(v) for k,v in prediction["p5"].items()}
    rows={r["number"]:r for r in sim["runners"]}
    if set(rows)!=starters or len(rows)!=len(sim["runners"]) or set(p)!=starters:
        raise ValueError("Roster RIC figé incomplet.")
    for i in starters:
        if abs(sums[i]/n-p[i])>1e-12 or abs(_p(rows[i]["p5_given_complete"])-p[i])>1e-12:
            raise ValueError("Histogramme et P5 RIC divergents.")
    a=set(actual)
    count=group_freq.get(_group(list(actual),starters),0)
    # One total pseudocount spread uniformly over all subsets, not 1 per subset.
    # Raw frequency remains zero when unseen; log score is explicitly smoothed.
    smooth=(count+1/comb(len(starters),5))/(n+1)
    def ticket(t):
        if t is None:
            return None
        g=_group(t["numbers"],starters)
        raw=group_freq.get(g,0)
        if (raw!=t["observed_draws"]
                or abs(raw/n-t["p_joint_given_complete" if "p_joint_given_complete" in t else "joint_given_complete"])>1e-12):
            raise ValueError("Ticket et histogramme RIC divergents.")
        hits=len(set(g)&a)
        return {"numbers":list(g),"hits":hits,"exact":hits==5,"p_group":raw/n}
    marginal=ticket(sim["conditional_marginal_ticket"])
    joint=ticket(sim["joint_mode"])
    if set(marginal["numbers"])!=set(prediction["free_top5"]):
        raise ValueError("Ticket marginal RIC différent de la prévision.")
    # First/third place metrics are conditional on the SAME eligible cohort.
    # Ties at these cutoffs have no unique binary target.
    groups=official_payload["ordreArrivee"]
    def rank_metric(k):
        label=_top_k(groups,k)
        probs={i:_p(rows[i][f"p{k}_given_complete"]) for i in starters}
        if abs(fsum(probs.values())-k)>1e-9:
            raise ValueError("Conservation RIC conditionnelle invalide.")
        return mean((probs[i]-int(i in label))**2 for i in starters) if label is not None else None
    # All starters unclassified by the already reconciled result are
    # documented losses, not post-hoc non-starters.
    classified={num for g in groups for num in g}
    incident_labels=starters-classified
    q={i:_p(rows[i]["p_incident_given_complete"]) for i in starters}
    ef=sim["selection_ef"]
    # Marginal P5 log loss is also explicitly clipped for finite reporting.
    def logloss(v,y):
        v=max(1e-12,min(1-1e-12,v))
        return -(y*log(v)+(1-y)*log(1-v))
    return {"probability_basis":"CONDITIONAL_ELIGIBLE_OFFICIAL_TOP5",
            "p5_log_loss_clipped":mean(logloss(p[i],i in a) for i in starters),
            "p1_brier_conditional":rank_metric(1),"p3_brier_conditional":rank_metric(3),
            "incident_brier_conditional":mean((q[i]-int(i in incident_labels))**2 for i in starters),
            "incident_probability_pairs_conditional":[[q[i],int(i in incident_labels)] for i in sorted(starters)],
            "actual_group_count":count,"actual_group_probability":count/n,
            "actual_group_probability_smoothed":smooth,"group_log_loss_smoothed":-log(smooth),
            "group_observed":count>0,"complete_draws":n,
            "marginal_ticket":marginal,"joint_ticket":joint,
            "ef_marginal_ticket":ticket(ef.get("marginal_ticket")),
            "ef_joint_ticket":ticket(ef.get("joint_ticket"))}
