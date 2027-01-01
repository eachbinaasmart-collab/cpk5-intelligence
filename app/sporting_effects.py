"""Exploratory pooled shoeing/within-line start effects, no public P5.

Only reconciled archives with actual pre-race declarations may enter.
Associations are not causal effects; no fitted coefficient is promoted.
"""
from dataclasses import dataclass, asdict
from datetime import datetime
from itertools import combinations
from collections import Counter, defaultdict
import math
import re

import numpy as np

from app.ric_history import HistoricalRace, history_from_archives, _validate_history, LOOKBACK
from app.pmu_sporting_bridge import prepare_pre_race, _course, _roster
from app.sporting_foundation import Context, course_context, comparable, runner_context, ReviewedCourse
from app.quinte_cohort import freeze_quinte_status, ORDINARY, UNKNOWN

VERSION="cpk5-pooled-effects-research-v2"
MIN_RACES=30
MIN_LEVEL_STARTS=10
MIN_LEVEL_HORSES=5
INDIVIDUAL_MIN_PER_CONFIGURATION=3


def valid_gain_band(band):
    """Known interval with at least one explicit nonnegative EUR endpoint."""
    if not isinstance(band,(tuple,list)) or len(band)!=2:
        return False
    lo,hi=band
    if lo is None and hi is None:
        return False
    if any(v is not None and (type(v) is not int or v<0) for v in band):
        return False
    return hi is None or (hi>0 and (lo is None or lo<hi))


def gain_band(course):
    """Conservative explicit eligibility bounds in EUR; no guess from purse."""
    text=course.get("conditions")
    if not isinstance(text,str) or re.search(r"recul\s+de|majoration|gains\s+majorés",text,re.I):
        return None
    # Explicit amounts only: a dot/space is a thousands separator, never
    # silently parse the leading fragment of a malformed amount.
    amount = r"(\d{1,3}(?:[. \u00a0\u202f]\d{3})+|\d+)(?!\d|[.,]\d)"
    lower = r"ayant\s+gagné\s+au\s+moins\s+"
    upper = r"n['’]ayant\s+pas\s+gagné\s+"
    ellipse = lower + amount + r"\s*(?:€|euros?)?\s*,?\s*mais\s+pas\s+" + amount
    def parse(value):
        return int(re.sub(r"[.\s\u202f]", "", value))
    def values(pattern):
        return {parse(m.group(1)) for m in re.finditer(pattern+amount,text,re.I)}
    low=values(lower)
    high=values(upper)
    paired=list(re.finditer(ellipse,text,re.I))
    for m in paired:
        low.add(parse(m.group(1)));high.add(parse(m.group(2)))
    # Do not mistake a broken/alternative upper limit for an open band.
    if (re.search(lower,text,re.I) and not low
            or re.search(upper,text,re.I) and not values(upper)
            or re.search(r"\bmais\s+pas\s+\d",text,re.I) and not paired):
        return None
    for m in paired:
        if re.match(r"\s*(?:€|euros?)?\s*(?:ou|et)\s+\d",text[m.end():],re.I):
            return None
    if len(low)>1 or len(high)>1 or not (low or high):
        return None
    lo=next(iter(low),None);hi=next(iter(high),None)
    if lo is not None and hi is not None and lo>=hi:
        return None
    return (lo,hi)


@dataclass(frozen=True)
class Geometry:
    """Reviewed width and evidence available before this race; never infer from N."""
    front_width: int
    reference: str
    available_at: datetime
    rear_width: int | None = None

    @property
    def capacity(self):
        rear=self.front_width if self.rear_width is None else self.rear_width
        if type(rear) is not int or not 0<=rear<=self.front_width:
            raise ValueError("Largeur seconde ligne invalide.")
        return self.front_width+rear


@dataclass(frozen=True)
class DeclaredRace:
    history: HistoricalRace
    context: Context
    gain_band: tuple | None
    declared_at: datetime
    declaration_ref: str
    geometry: Geometry | None
    runners: dict
    final_attributes: dict
    quinte_status: str = UNKNOWN
    timing: dict | None = None
    source_hashes: tuple[str, ...] | None = None


def declared_from_archives(programme,pre,after,result,*,geometry=None,geometry_registry=None):
    p=prepare_pre_race(programme,pre)
    hist=history_from_archives(programme,pre,after,result)
    c=_course(programme.payload,p.meeting,p.race)
    meetings=programme.payload.get("programme",programme.payload)["reunions"]
    meeting=next(r for r in meetings if r["numOfficiel"]==p.meeting)
    context=course_context(c,meeting=meeting)
    if geometry_registry is not None:
        if geometry is not None:
            raise ValueError("Deux géométries concurrentes.")
        geometry=geometry_registry.resolve(context,p.race_id,max(p.captured_at,p.archived_at))
    # Read declarations only; final cards are stored separately, never covariates.
    declaration_ref=f"d1:{pre.ref.snapshot_id}:{pre.ref.payload_sha256}"
    raw={r["numPmu"]:r for r in p.raw_starters}
    _,final=_roster(after.payload)
    attrs={}; final_attrs={}
    for n,h,status in p.roster:
        if status!="PARTANT":
            continue
        row=raw[n]; f=runner_context(row, start=context.start)
        gains=row.get("gainsParticipant")
        g=gains.get("gainsCarriere") if isinstance(gains,dict) else None
        age=row.get("age")
        attrs[h]={**f,"gains_carriere_raw":g if type(g) is int and g>=0 else None,
                  "age":age if type(age) is int and 1<=age<=20 else None,
                  "driver":row.get("driver") if isinstance(row.get("driver"),str) and row["driver"].strip() else None,
                  "trainer":row.get("entraineur") if isinstance(row.get("entraineur"),str) and row["entraineur"].strip() else None}
        final_attrs[h]=runner_context(final[n], start=context.start)
    from app.arrival_proximity import arrival_timing
    timing=arrival_timing(programme,pre,after,result)
    return DeclaredRace(hist,context,gain_band(c),max(p.captured_at,p.archived_at),
                        declaration_ref,geometry,attrs,final_attrs,
                        freeze_quinte_status(programme,p,max(p.archived_at,p.captured_at))["status"],timing,
                        tuple(s.ref.payload_sha256 for s in (programme,pre,after,result)))


def as_reviewed(race):
    """Adapter for the existing, deliberately conservative public evidence gate."""
    return ReviewedCourse(race.history,race.context,race.runners,"PRE_RACE_DECLARED",race.declaration_ref)


def _line(slot,g):
    return (1,slot) if slot<=g.front_width else (2,slot-g.front_width)


def _sigmoid(x):
    return 1/(1+np.exp(-np.clip(x,-700,700)))


def _fit(X,y,w,*,ridge,intercept=False):
    """Ridge-penalized weighted logistic/B-T pseudo-likelihood; deterministic."""
    X=np.asarray(X,dtype=float);y=np.asarray(y,dtype=float);w=np.asarray(w,dtype=float)
    penalties=np.full(X.shape[1],ridge)
    theta=np.zeros(X.shape[1])
    if intercept:
        penalties[0]=0.
        p=float(np.dot(w,y)/w.sum())
        theta[0]=math.log(p/(1-p))
    step=1/(ridge+.25*float(np.dot(w,np.sum(X*X,axis=1))))
    for it in range(1,10001):
        prob=_sigmoid(X@theta)
        grad=X.T@(w*(prob-y))+penalties*theta
        if np.max(np.abs(grad))<1e-7:
            return theta,it
        theta-=step*grad
    raise ValueError("Ajustement régularisé non convergé; abstention.")


def fit_effects(races,*,target_context,target_gain_band,as_of,target_race_id=None,ridge=.2):
    """Learn population associations from comparable attelé races, pooling horses.

    Gain bands and course contexts are exact conservative strata; repeated
    *identical* runner/slot observations are NOT required. No after-card
    features or market fields. Geometry must be explicitly reviewed.
    """
    if as_of.utcoffset() is None or not math.isfinite(ridge) or ridge<=0:
        raise ValueError("Coupure ou pénalisation invalide.")
    if not valid_gain_band(target_gain_band) or not comparable(target_context,target_context):
        return {"version":VERSION,"status":"ABSTENTION_UNKNOWN_TARGET_CONTEXT"}
    autostart = target_context.start == "AUTOSTART"
    eligible=[];excluded=Counter();seen=set()
    for race in sorted(races,key=lambda r:(r.history.event_at,r.history.race_id)):
        h=race.history;_validate_history(h)
        if h.race_id in seen:
            raise ValueError("Course d’apprentissage dupliquée.")
        seen.add(h.race_id)
        if h.race_id==target_race_id or h.available_at>=as_of:
            excluded["late_or_target"]+=1;continue
        if as_of-h.event_at>LOOKBACK:
            excluded["old"]+=1;continue
        if race.quinte_status!=ORDINARY:
            excluded["not_verified_ordinary"]+=1;continue
        if (not comparable(target_context,race.context) or not valid_gain_band(race.gain_band)
                or tuple(race.gain_band)!=tuple(target_gain_band)):
            excluded["context"]+=1;continue
        if (not race.declaration_ref or race.declared_at.utcoffset() is None
                or race.declared_at>=h.event_at):
            excluded["declaration"]+=1;continue
        g=race.geometry
        if autostart and (g is None or type(g.front_width) is not int or not 1<=g.front_width<=30
                or not g.reference.strip() or g.available_at.utcoffset() is None
                or g.available_at>race.declared_at):
            excluded["geometry"]+=1;continue
        horses={v for group in h.finish_groups for v in group}|set(h.incidents)
        if set(race.runners)!=horses:
            raise ValueError("Roster des déclarations divergent.")
        feat=race.runners
        if any(v.get("shoeing") is None or (autostart and (type(v.get("position")) is not int or not 1<=v["position"]<=g.capacity))
               or type(v.get("gains_carriere_raw")) is not int or v["gains_carriere_raw"]<0
               or type(v.get("age")) is not int or not 1<=v["age"]<=20 for v in feat.values()):
            excluded["missing_declarations"]+=1;continue
        if autostart and len({v["position"] for v in feat.values()})!=len(feat):
            excluded["ambiguous_slots"]+=1;continue
        eligible.append(race)
    out={"version":VERSION,"status":"ABSTENTION_INSUFFICIENT_DATA","market_policy":"EXCLUDED",
         "as_of":as_of.isoformat(),"eligible_races":len(eligible),"excluded":dict(excluded),
         "min_races":MIN_RACES,"risk_model":None,"ranking_model":None,"public_p5":None,
         "context":asdict(target_context),"gain_band":target_gain_band}
    if len(eligible)<MIN_RACES:
        return out
    # Build population and optional shrinkage terms from declarations only.
    entries=[]; shoe_counts=defaultdict(Counter)
    for race in eligible:
        for horse,v in sorted(race.runners.items()):
            line,slot=_line(v["position"],race.geometry) if autostart else (None,None)
            entries.append((race,horse,v,line,slot))
            shoe_counts[horse][v["shoeing"]]+=1
    individual={h for h,c in shoe_counts.items() if sum(n>=INDIVIDUAL_MIN_PER_CONFIGURATION for n in c.values())>=2}
    gains=np.array([math.log1p(v["gains_carriere_raw"]) for _,_,v,_,_ in entries])
    ages=np.array([v["age"] for _,_,v,_,_ in entries],dtype=float)
    center=(float(gains.mean()),float(ages.mean()))
    scale=(max(float(gains.std()),1e-6),max(float(ages.std()),1e-6))
    def features(h,v,line,slot):
        terms={f"shoe:{v['shoeing']}":1.,
               f"horse:{h}":1.,"gain_z":(math.log1p(v["gains_carriere_raw"])-center[0])/scale[0],
               "age_z":(v["age"]-center[1])/scale[1]}
        if autostart:
            terms.update({f"slot:L{line}:{slot}":1.,f"line:{line}":1.})
        for field in ("driver","trainer"):
            if v.get(field):
                terms[f"{field}:{v[field]}"]=1.
        if h in individual:
            terms[f"horse_shoe:{h}:{v['shoeing']}"]=1.
        return terms
    all_terms=[features(h,v,l,s) for _,h,v,l,s in entries]
    names=sorted({k for d in all_terms for k in d})
    # Omit reference categories within each line; no cross-line slot effect.
    reference={}
    frequencies=Counter(k for terms in all_terms for k in terms)
    for prefix in ("shoe:","slot:L1:","slot:L2:","line:"):
        matching=[k for k in names if k.startswith(prefix)]
        if matching:
            ref=min(matching,key=lambda k:(-frequencies[k],k))
            reference[prefix]=ref;names.remove(ref)
    index={k:i for i,k in enumerate(names)}
    def vec(terms):
        x=np.zeros(len(names))
        for k,val in terms.items():
            if k in index: x[index[k]]=val
        return x
    riskX=[];riskY=[];riskW=[];rankX=[];rankY=[];rankW=[]
    levelstarts=Counter();levelhorses=defaultdict(set);rankstart=Counter();rankhorses=defaultdict(set)
    for race in eligible:
        xs={};ls={}
        for h,v in race.runners.items():
            l,s=_line(v["position"],race.geometry) if autostart else (None,None);ls[h]=l
            terms=features(h,v,l,s);xs[h]=vec(terms)
            for k in terms:
                if k.startswith(("shoe:","slot:")):
                    levelstarts[k]+=1;levelhorses[k].add(h)
            riskX.append(np.r_[1.,xs[h]]);riskY.append(int(h in race.history.incidents));riskW.append(1/len(race.runners))
        ranks={h:j for j,g in enumerate(race.history.finish_groups) for h in g}
        pairs=[(a,b) for a,b in combinations(sorted(ranks),2) if ls[a]==ls[b]]
        # Rank model conditions on finishers and compares within actual start line.
        for h in {h for a,b in pairs for h in (a,b)}:
            v=race.runners[h];l,s=_line(v["position"],race.geometry) if autostart else (None,None)
            for k in features(h,v,l,s):
                if k.startswith(("shoe:","slot:")):rankstart[k]+=1;rankhorses[k].add(h)
        for a,b in pairs:
            rankX.append(xs[a]-xs[b]);rankY.append(1. if ranks[a]<ranks[b] else 0. if ranks[a]>ranks[b] else .5)
            rankW.append(1/len(pairs))
    def summarize(theta,its,*,risk):
        counts,sets=(levelstarts,levelhorses) if risk else (rankstart,rankhorses)
        # Only supported associations are exposed, no ranking/P5 or fixed bonus.
        coefficients=dict(zip(names,map(float,theta[1:] if risk else theta)))
        def ref_for(k):
            return reference["shoe:" if k.startswith("shoe:") else k.rsplit(":",1)[0]+":"]
        def supported(k):
            return counts[k]>=MIN_LEVEL_STARTS and len(sets[k])>=MIN_LEVEL_HORSES
        effects={k:{"coefficient":coefficients.get(k,0.),"reference_level":ref_for(k),
                    "is_reference":k not in coefficients,"starts":n,"distinct_horses":len(sets[k])}
                 for k,n in sorted(counts.items()) if supported(k) and supported(ref_for(k))}
        return {"status":"EXPERIMENTAL_ASSOCIATIONS_ONLY","iterations":its,"effects":effects,
                "intercept":float(theta[0]) if risk else None,
                "individual_contrast_horses":len(individual)}
    if len(set(riskY))==2:
        try:
            theta,its=_fit(riskX,riskY,riskW,ridge=ridge,intercept=True)
            out["risk_model"]=summarize(theta,its,risk=True)
        except ValueError:
            out["risk_model"]={"status":"ABSTENTION_NONCONVERGENCE"}
    if rankY and any(y!=.5 for y in rankY):
        try:
            theta,its=_fit(rankX,rankY,rankW,ridge=ridge)
            out["ranking_model"]=summarize(theta,its,risk=False)
        except ValueError:
            out["ranking_model"]={"status":"ABSTENTION_NONCONVERGENCE"}
    out.update(status="EXPERIMENTAL_ASSOCIATIONS_ONLY" if any(m and m["status"]=="EXPERIMENTAL_ASSOCIATIONS_ONLY" for m in (out["risk_model"],out["ranking_model"])) else "ABSTENTION",
               starts=len(entries),incidents=sum(riskY),within_line_pairs=len(rankY) if autostart else 0,classified_pairs=len(rankY),ridge=ridge,
               position_policy="WITHIN_LINE_AUTOSTART" if autostart else "NOT_APPLICABLE_VOLTE",
               training=[{"race_id":r.history.race_id,"event_at":r.history.event_at.isoformat(),
                          "available_at":r.history.available_at.isoformat(),"declaration_ref":r.declaration_ref,
                          "geometry_ref":r.geometry.reference if autostart else None,"snapshot_refs":list(r.history.snapshot_refs)} for r in eligible],
               warning="Associations régularisées, confusions résiduelles possibles; pas de causalité ni P5.")
    return out
