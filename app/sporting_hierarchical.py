"""Research-only partially pooled shoeing associations.

Global contrasts borrow only across explicit eligibility strata at the same
track/layout/distance/start mode; target deviations receive stronger shrinkage.
Never equate the resulting coefficients with calibrated RIC performance/P5.
"""
from collections import Counter,defaultdict
from dataclasses import asdict
from itertools import combinations
import math
import numpy as np
from app.ric_history import LOOKBACK,_validate_history
from app.quinte_cohort import ORDINARY
from app.sporting_foundation import comparable
from app.sporting_effects import _fit,_line,MIN_RACES,MIN_LEVEL_STARTS,MIN_LEVEL_HORSES,valid_gain_band

VERSION='cpk5-hierarchical-shoeing-research-v1'
MIN_TARGET_RACES=5
DEVIATION_SCALE=.25  # 16x ridge penalty, provisional and not learned.
MIN_TARGET_LEVEL_STARTS=5
MIN_TARGET_LEVEL_HORSES=3

def fit_hierarchical_shoeing(races,*,target_context,target_gain_band,as_of,target_race_id=None,ridge=.2):
    base={'version':VERSION,'status':'ABSTENTION_INSUFFICIENT_DATA','public_p5':None,
          'market_policy':'EXCLUDED','eligible_races':0,'target_races':0,'ranking_model':None,'risk_model':None}
    if as_of.utcoffset() is None or not math.isfinite(ridge) or ridge<=0:
        raise ValueError('Coupure ou pénalité inconnue.')
    if not valid_gain_band(target_gain_band) or not comparable(target_context,target_context):
        return dict(base,status='ABSTENTION_UNKNOWN_TARGET_CONTEXT')
    auto=target_context.start=='AUTOSTART'
    def compatible(c):
        return comparable(c,c) and all(getattr(c,k)==getattr(target_context,k)
                                        for k in ('track','layout','start','distance'))
    def stratum(r):
        return (r.context.grade,r.context.sex,r.context.condition_age,tuple(r.gain_band))
    target=(target_context.grade,target_context.sex,target_context.condition_age,tuple(target_gain_band))
    included=[];rejected=Counter();seen=set()
    for r in sorted(races,key=lambda x:(x.history.event_at,x.history.race_id)):
        h=r.history;_validate_history(h)
        if h.race_id in seen:raise ValueError('Course dupliquée.')
        seen.add(h.race_id)
        if h.race_id==target_race_id or h.available_at>=as_of or as_of-h.event_at>LOOKBACK:
            rejected['temporal']+=1;continue
        if r.quinte_status!=ORDINARY or not compatible(r.context) or not valid_gain_band(r.gain_band):
            rejected['population_or_context']+=1;continue
        if not r.declaration_ref or r.declared_at.utcoffset() is None or r.declared_at>=h.event_at:
            rejected['declaration']+=1;continue
        if auto and (r.geometry is None or not r.geometry.reference.strip() or
                     type(r.geometry.front_width) is not int or not 1<=r.geometry.front_width<=30 or
                     r.geometry.available_at.utcoffset() is None or r.geometry.available_at>r.declared_at):
            rejected['geometry']+=1;continue
        if set(r.runners)!={x for g in h.finish_groups for x in g}|set(h.incidents):
            raise ValueError('Roster incohérent.')
        valid=all(v.get('shoeing') and type(v.get('age')) is int and 1<=v['age']<=20
            and type(v.get('gains_carriere_raw')) is int and v['gains_carriere_raw']>=0
            and (not auto or type(v.get('position')) is int and 1<=v['position']<=r.geometry.capacity)
            for v in r.runners.values())
        if not valid or auto and len({v['position'] for v in r.runners.values()})!=len(r.runners):
            rejected['missing_features']+=1;continue
        included.append(r)
    target_n=sum(stratum(r)==target for r in included)
    out=dict(base,eligible_races=len(included),target_races=target_n,excluded=dict(rejected),
             min_races=MIN_RACES,min_target_races=MIN_TARGET_RACES,deviation_penalty_multiplier=1/DEVIATION_SCALE**2,
             context=asdict(target_context),gain_band=target_gain_band)
    if len(included)<MIN_RACES or target_n<MIN_TARGET_RACES:return out
    entries=[(r,h,v) for r in included for h,v in r.runners.items()]
    ages=np.array([v['age'] for _,_,v in entries],float)
    gains=np.array([math.log1p(v['gains_carriere_raw']) for _,_,v in entries])
    center=(ages.mean(),gains.mean());scale=(max(ages.std(),1e-6),max(gains.std(),1e-6))
    count=Counter(v['shoeing'] for _,_,v in entries)
    ref=min(count,key=lambda k:(-count[k],k))
    def terms(r,h,v):
        st=stratum(r);shoe=v['shoeing']
        t={('horse',h):1.,('stratum',st):1.,
           ('age',):(v['age']-center[0])/scale[0],('gains',):(math.log1p(v['gains_carriere_raw'])-center[1])/scale[1]}
        if shoe!=ref:
            t[('shoe',shoe)]=1.
            t[('deviation',st,shoe)]=DEVIATION_SCALE
        for k in ('driver','trainer'):
            if v.get(k):t[(k,v[k])]=1.
        if auto:
            line,slot=_line(v['position'],r.geometry)
            t[('line',line)]=1.;t[('slot',line,slot)]=1.
        return t
    terms_all=[terms(r,h,v) for r,h,v in entries]
    names=sorted({k for t in terms_all for k in t},key=repr);idx={k:i for i,k in enumerate(names)}
    def vector(t):
        x=np.zeros(len(names))
        for k,v in t.items():x[idx[k]]=v
        return x
    def support():
        return defaultdict(set),Counter(),defaultdict(set),Counter()
    risk_h,risk_n,risk_th,risk_tn=support();rank_h,rank_n,rank_th,rank_tn=support()
    def add(h,v,r,horses,counts,th,tn):
        k=v['shoeing'];counts[k]+=1;horses[k].add(h)
        if stratum(r)==target:tn[k]+=1;th[k].add(h)
    Xr=[];yr=[];wr=[];Xp=[];yp=[];wp=[]
    for r in included:
        xs={h:vector(terms(r,h,v)) for h,v in r.runners.items()}
        for h,v in r.runners.items():
            Xr.append(np.r_[1.,xs[h]]);yr.append(int(h in r.history.incidents));wr.append(1/len(xs))
            add(h,v,r,risk_h,risk_n,risk_th,risk_tn)
        ranks={h:i for i,g in enumerate(r.history.finish_groups) for h in g}
        pairs=[(a,b) for a,b in combinations(sorted(ranks),2)
            if not auto or _line(r.runners[a]['position'],r.geometry)[0]==_line(r.runners[b]['position'],r.geometry)[0]]
        for h in {x for pair in pairs for x in pair}:add(h,r.runners[h],r,rank_h,rank_n,rank_th,rank_tn)
        for a,b in pairs:
            Xp.append(xs[a]-xs[b]);yp.append(1. if ranks[a]<ranks[b] else 0. if ranks[a]>ranks[b] else .5);wp.append(1/len(pairs))
    def fit(X,y,w,support_data,risk):
        if not X or len(set(y))<2 and risk or not risk and all(v==.5 for v in y):return None
        try:theta,it=_fit(X,y,w,ridge=ridge,intercept=risk)
        except ValueError:return {'status':'ABSTENTION_NONCONVERGENCE'}
        coeff=dict(zip(names,theta[1:] if risk else theta));horses,counts,th,tn=support_data
        def supported(k):
            return counts[k]>=MIN_LEVEL_STARTS and len(horses[k])>=MIN_LEVEL_HORSES and tn[k]>=MIN_TARGET_LEVEL_STARTS and len(th[k])>=MIN_TARGET_LEVEL_HORSES
        out={}
        for k in sorted(counts):
            if not (supported(k) and supported(ref)):continue
            common=float(coeff.get(('shoe',k),0.))
            delta=float(coeff.get(('deviation',target,k),0.))*DEVIATION_SCALE
            out[k]={'reference':ref,'pooled_log_odds':common,'target_deviation':delta,
                    'target_log_odds':common+delta,'target_starts':tn[k],'total_starts':counts[k]}
        return {'status':'EXPERIMENTAL_ASSOCIATIONS_ONLY','iterations':it,'effects':out}
    risk=fit(Xr,yr,wr,(risk_h,risk_n,risk_th,risk_tn),True)
    rank=fit(Xp,yp,wp,(rank_h,rank_n,rank_th,rank_tn),False)
    return dict(out,status='EXPERIMENTAL_ASSOCIATIONS_ONLY' if any(x and x.get('effects') for x in (risk,rank)) else 'ABSTENTION_NO_SUPPORTED_CONTRAST',
                ranking_model=rank,risk_model=risk)
