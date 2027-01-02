"""Time-aware confrontation graph and separate incident model for CPK5-RIC.

Uses only archived, reconciled official results. A DQ/abandon is not a
performance comparison against finishers. The graph/risk fit is a pilot;
adaptation, scenario loadings and both sigmas are not learned here.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import combinations

import numpy as np

from app.pmu_sporting_bridge import prepare_pre_race,reconcile_official,_ms_datetime

LOOKBACK = timedelta(days=180)


@dataclass(frozen=True)
class HistoricalRace:
    race_id: str
    event_at: datetime  # reported start, not collection time
    available_at: datetime  # latest result and roster availability
    distance_m: int
    finish_groups: tuple[tuple[str,...],...]
    incidents: tuple[str,...]
    snapshot_refs: tuple[str,...]


def history_from_archives(programme,pre,after,result):
    prepared=prepare_pre_race(programme,pre)
    official=reconcile_official(prepared,after,result,require_unique_top5=False)
    if prepared.distance_m is None:
        raise ValueError("Distance PMU inconnue.")
    ids={n:horse for n,horse,status in prepared.roster if status=="PARTANT"}
    groups=tuple(tuple(ids[n] for n in group) for group in result.payload["ordreArrivee"])
    finish={horse for g in groups for horse in g}
    incidents=tuple(sorted(set(ids.values())-finish))
    event=_ms_datetime(result.payload.get("heureDepart"))
    if event>=min(after.fetched_at,result.fetched_at):
        raise ValueError("Heure de course officielle incompatible avec les captures finales.")
    history=HistoricalRace(prepared.race_id,event,official["result_at"],prepared.distance_m,groups,incidents,
                          tuple(s.ref.snapshot_id for s in (programme,pre,after,result)))
    _validate_history(history)
    return history


def _validate_history(race):
    if (not isinstance(race.race_id,str) or not race.race_id or not isinstance(race.event_at,datetime) or race.event_at.utcoffset() is None
            or not isinstance(race.available_at,datetime) or race.available_at.utcoffset() is None or race.event_at >= race.available_at
            or type(race.distance_m) is not int or race.distance_m<=0 or not race.snapshot_refs
            or any(not group for group in race.finish_groups)):
        raise ValueError("Course historique invalide.")
    horses=[h for g in race.finish_groups for h in g]+list(race.incidents)
    if any(not isinstance(h,str) or not h.strip() for h in horses) or len(set(horses))!=len(horses):
        raise ValueError("Identités historiques dupliquées ou invalides.")
    if len(horses)<5:
        raise ValueError("Moins de cinq partants réconciliés.")


def fit_confrontations(races, *, as_of:datetime,target_distance_m:int,
                       target_race_id=None,half_life_days=180.,distance_bandwidth_m=500.,
                       ridge=0.2,alpha_incident=1.,beta_incident=4.,
                       max_iterations=4000):
    """Weighted Bradley-Terry graph + separate beta-shrinkage incident risk.

    Each race contributes total pair weight <=1. The observed comparison
    likelihood is logistic with tied finishes giving target y=0.5. This is a
    penalized pseudo-likelihood, not exact independent pairwise observations.
    Ratings are log-odds units, not calibrated Gaussian performance units.
    """
    if as_of.utcoffset() is None or type(target_distance_m) is not int or target_distance_m<=0:
        raise ValueError("Date de coupure et distance valides requises.")
    if any(not math.isfinite(v) or v<=0 for v in (half_life_days,distance_bandwidth_m,ridge,alpha_incident,beta_incident)):
        raise ValueError("Hyperparamètres positifs finis requis.")
    if type(max_iterations) is not int or not 1<=max_iterations<=100_000:
        raise ValueError("Budget d'optimisation invalide.")
    races=list(races)
    for r in races:
        _validate_history(r)
    races.sort(key=lambda r:(r.event_at,r.race_id))
    if len({r.race_id for r in races})!=len(races):
        raise ValueError("Course historique dupliquée.")
    # Explicit cutoff: reject, not silently incorporate outcomes.
    for r in races:
        if r.available_at>=as_of or r.race_id==target_race_id:
            raise ValueError("Fuite temporelle: arrivée connue au cutoff ou course cible.")
    excluded_old=[r.race_id for r in races if as_of-r.event_at>LOOKBACK]
    races=[r for r in races if as_of-r.event_at<=LOOKBACK]
    horses=sorted({h for r in races for h in ([x for g in r.finish_groups for x in g]+list(r.incidents))})
    if not horses:
        raise ValueError("Aucune course historique admissible.")
    idx={h:i for i,h in enumerate(horses)}
    n=len(horses)
    irow,jrow,targets,weights=[],[],[],[]
    starts=np.zeros(n);inc=np.zeros(n)
    raw_starts=np.zeros(n,dtype=int);raw_inc=np.zeros(n,dtype=int);raw_finishes=np.zeros(n,dtype=int)
    parent=list(range(n))
    def root(a):
        while parent[a]!=a:
            parent[a]=parent[parent[a]];a=parent[a]
        return a
    def union(a,b):
        a,b=root(a),root(b)
        if a!=b:
            parent[max(a,b)]=min(a,b)
    race_weights=[]
    for r in races:
        age=(as_of-r.event_at).total_seconds()/86400.
        w=math.exp(-math.log(2)*age/half_life_days-.5*((r.distance_m-target_distance_m)/distance_bandwidth_m)**2)
        if w<=1e-14:
            # effectively no information; avoid disconnected zero-weight edges
            continue
        rank={h:i for i,g in enumerate(r.finish_groups) for h in g}
        finish=sorted(rank)
        # Incident risk independent of ranking; own starts only.
        for h in finish+list(r.incidents):
            k=idx[h];starts[k]+=w;raw_starts[k]+=1
        for h in r.incidents:
            k=idx[h];inc[k]+=w;raw_inc[k]+=1
        for h in finish:
            raw_finishes[idx[h]]+=1
        pair_count=len(finish)*(len(finish)-1)//2
        for a,b in combinations(finish,2):
            i,j=idx[a],idx[b]
            y=1. if rank[a]<rank[b] else 0. if rank[a]>rank[b] else .5
            irow.append(i);jrow.append(j);targets.append(y);weights.append(w/pair_count);union(i,j)
        race_weights.append({"race_id":r.race_id,"weight":w,"event_at":r.event_at.isoformat(),
                             "available_at":r.available_at.isoformat(),
                             "distance_m":r.distance_m,"classified_count":len(finish),
                             "incident_count":len(r.incidents),"snapshot_refs":list(r.snapshot_refs)})
    if not race_weights:
        raise ValueError("Aucune course historique pondérée exploitable.")
    i=np.asarray(irow,dtype=int);j=np.asarray(jrow,dtype=int);y=np.asarray(targets);w=np.asarray(weights)
    degrees=np.bincount(i,weights=w,minlength=n)+np.bincount(j,weights=w,minlength=n)
    ratings=np.zeros(n)
    step=1/(ridge+.5*float(degrees.max()))
    def grad(theta):
        d=theta[i]-theta[j]
        p=1/(1+np.exp(-np.clip(d,-700,700)))
        e=w*(p-y)
        g=np.bincount(i,weights=e,minlength=n)-np.bincount(j,weights=e,minlength=n)+ridge*theta
        return g,p
    for iteration in range(1,max_iterations+1):
        gradient,prob=grad(ratings)
        if float(np.max(np.abs(gradient)))<1e-8:
            break
        ratings-=step*gradient
    gradient,prob=grad(ratings)
    converged=float(np.max(np.abs(gradient)))<1e-8
    if not converged:
        raise ValueError("Optimisation du réseau non convergée.")
    curvature=w*prob*(1-prob)
    diagnostic_diag=ridge+np.bincount(i,weights=curvature,minlength=n)+np.bincount(j,weights=curvature,minlength=n)
    components={}
    for k,h in enumerate(horses):
        if degrees[k]>0:
            components.setdefault(root(k),[]).append(h)
    result=[]
    for k,h in enumerate(horses):
        component=components.get(root(k),[]) if degrees[k]>0 else []
        result.append({"horse_id":h,"class_log_odds":float(ratings[k]) if degrees[k]>0 else None,
                       "component_id":component[0] if component else None,
                       "component_size":len(component),
                       "pair_weight":float(degrees[k]),"weighted_starts":float(starts[k]),
                       "starts":int(raw_starts[k]),"classified_finishes":int(raw_finishes[k]),
                       "incidents":int(raw_inc[k]),
                       "incident_q_smoothed":float((alpha_incident+inc[k])/(alpha_incident+beta_incident+starts[k])) if starts[k]>0 else None,
                       # Diagonal curvature isn't posterior covariance and is
                       # NOT used to infer sigma_performance or sigma_epistemic.
                       "local_curvature_inverse":float(1/diagnostic_diag[k]) if degrees[k]>0 else None})
    return {"fit_version":"cpk5-ric-graph-pilot.2","as_of":as_of.isoformat(),"target_distance_m":target_distance_m,
            "target_race_id":target_race_id,"race_count":len(race_weights),"excluded_old":excluded_old,"lookback_days":LOOKBACK.days,"pair_count":len(weights),
            "components":len(components),"iterations":iteration,"converged":converged,
            "hyperparameters":{"half_life_days":half_life_days,"distance_bandwidth_m":distance_bandwidth_m,
                               "ridge":ridge,"alpha_incident":alpha_incident,"beta_incident":beta_incident},
            "race_weights":race_weights,"horses":result,"market_policy":"EXCLUDED",
            "class_fit_status":"ESTIMATED_PILOT" if weights else "ABSTENTION_NO_PAIRWISE_COMPARISONS",
            "warnings":["Les paires d'une même course sont dépendantes; ce fit n'est pas une preuve de calibration.",
                        "Les composantes déconnectées ne sont pas comparables sans ancrage externe validé.",
                        "Q lissé sur des courses comparables, pas une régression contextuelle ajustée.",
                        "Ne pas assimiler les log-odds Bradley-Terry ou la courbure locale à une échelle Gaussian calibrée."]}


def graph_coverage(fit,horse_ids):
    """Gate only; no automatic imputation or uncalibrated conversion to RIC."""
    if not horse_ids or len(set(horse_ids))!=len(horse_ids):
        raise ValueError("Roster cible invalide.")
    rows={r["horse_id"]:r for r in fit["horses"]}
    missing=[h for h in horse_ids if h not in rows or rows[h]["class_log_odds"] is None or rows[h]["incident_q_smoothed"] is None]
    comps={rows[h]["component_id"] for h in horse_ids if h not in missing}
    return {"eligible_graph":not missing and len(comps)==1,"missing":missing,"component_count":len(comps),
            "note":"Couverture du graphe uniquement; adaptation, scénarios et incertitudes doivent encore être validés."}
