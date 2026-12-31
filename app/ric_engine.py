"""CPK5-RIC: correlated, market-free race simulation (experimental).

All coefficients are declared estimates; the API never infers missing
conditions, scenario loadings or variability from odds or rank alone.
"""
from __future__ import annotations

import math
from itertools import combinations
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.ric_risk import RiskContext,RISK_VERSION,calibrate_risk,mixed_distribution,describe_distribution

VERSION = "cpk5-ric-experimental.2"
MAX_SIMULATIONS = 500_000
MIN_COMPLETE_DRAWS = 1_000


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RICScenario(Strict):
    name: str = Field(min_length=1, max_length=80)
    prior_weight: float = Field(gt=0, le=100, allow_inf_nan=False)
    z: list[float] = Field(min_length=1,max_length=12)
    # Optional field pacing pressure tilts the prior scenario distribution.
    field_pace_sensitivity: float = Field(default=0,ge=-10,le=10,allow_inf_nan=False)


class RICHorse(Strict):
    number: int = Field(gt=0,strict=True)
    name: str = Field(min_length=1,max_length=200)
    class_form: float = Field(ge=-100,le=100,allow_inf_nan=False)
    adaptation: float = Field(ge=-100,le=100,allow_inf_nan=False)
    performance_loadings: list[float] = Field(min_length=1,max_length=12)
    sigma_performance: float = Field(gt=0,le=100,allow_inf_nan=False)
    sigma_epistemic: float = Field(ge=0,le=100,allow_inf_nan=False)
    incident_q0: float = Field(ge=0,le=1,allow_inf_nan=False)
    incident_loadings: list[float] = Field(min_length=1,max_length=12)
    pace_pressure: float | None = Field(default=None,ge=-1,le=1,allow_inf_nan=False)
    handicap_m: Literal[0,25,50] | None = None
    eligible_e: bool | None = None
    eligible_f: bool | None = None
    evidence: str = Field(min_length=1,max_length=1000)


class RICRace(Strict):
    race_id: str = Field(min_length=1,max_length=100)
    input_kind: Literal["SYNTHETIC","DECLARED_EXPERIMENTAL_ESTIMATES"]
    scenarios: list[RICScenario] = Field(min_length=1,max_length=16)
    runners: list[RICHorse] = Field(min_length=5,max_length=24)
    simulations: int = Field(default=50_000,ge=1000,le=MAX_SIMULATIONS,strict=True)
    seed: int = Field(default=42,ge=0,le=4294967295,strict=True)
    min_front: int = Field(default=0,ge=0,le=5,strict=True)

    @model_validator(mode="after")
    def coherent(self):
        if len({r.number for r in self.runners})!=len(self.runners):
            raise ValueError("Numéros en double.")
        if len({s.name for s in self.scenarios})!=len(self.scenarios):
            raise ValueError("Noms de scénarios en double.")
        d=len(self.scenarios[0].z)
        for values in [s.z for s in self.scenarios]+[r.performance_loadings for r in self.runners]+[r.incident_loadings for r in self.runners]:
            if len(values)!=d or any(not math.isfinite(x) or abs(x)>100 for x in values):
                raise ValueError("Vecteurs Z/B incompatibles ou hors domaine fini.")
        if any(s.field_pace_sensitivity!=0 for s in self.scenarios) and any(r.pace_pressure is None for r in self.runners):
            raise ValueError("Pression de rythme manquante: ne pas imputer les styles.")
        if self.min_front and (any(r.handicap_m is None for r in self.runners) or not any(r.handicap_m==0 for r in self.runners)):
            raise ValueError("Recul de chaque partant et premier échelon requis.")
        return self


class RIC31Request(Strict):
    race:RICRace
    risk_context:RiskContext

    @model_validator(mode="after")
    def coherent_context(self):
        if self.race.race_id!=self.risk_context.target.race_id:
            raise ValueError("Le contexte de risque ne correspond pas à la course.")
        # Exact 0/1 would be structural certainties and cannot be corrected
        # by a finite common log-odds shift. Keep the legacy behavior separate.
        if any(not 0<r.incident_q0<1 for r in self.race.runners):
            raise ValueError("RIC 3.1 exige des risques individuels strictement entre 0 et 1.")
        if (self.race.input_kind!="SYNTHETIC"
                and any(r.source_kind=="SYNTHETIC" for r in self.risk_context.historical_races)):
            raise ValueError("Historique fictif interdit pour une analyse déclarée réelle.")
        return self


def simulate_ric31(request: RIC31Request, *, include_group_counts=False):
    return simulate_ric(request.race,include_group_counts=include_group_counts,risk_context=request.risk_context)


def _scenario_probs(race, runners):
    pace=math.fsum(r.pace_pressure for r in runners)/len(runners) if all(r.pace_pressure is not None for r in runners) else 0.
    logw=np.array([math.log(s.prior_weight)+s.field_pace_sensitivity*pace for s in race.scenarios])
    weights=np.exp(logw-logw.max())
    return weights/weights.sum()


def _q_conditional(runners,z):
    base=np.array([r.incident_q0 for r in runners],dtype=float)
    B=np.array([r.incident_loadings for r in runners])
    fixed=(base==0)|(base==1)
    b=np.clip(base,1e-12,1-1e-12)
    logits=np.log(b)-np.log1p(-b)+z@B.T
    q=1/(1+np.exp(-np.clip(logits,-700,700)))
    q[:,fixed]=base[fixed]
    return q


def _wilson(count,n):
    if n==0:
        return None
    z=1.959963984540054
    p=count/n
    w=1+z*z/n
    centre=(p+z*z/(2*n))/w
    radius=z*math.sqrt((p*(1-p)+z*z/(4*n))/n)/w
    return [max(0.,centre-radius),min(1.,centre+radius)]


def _mask(numbers, indexes):
    return sum(1<<indexes[n] for n in numbers)


def _partition(group,by_number,min_front):
    if min_front and sum(by_number[n].handicap_m==0 for n in group)<min_front:
        return None
    for e in combinations(sorted(group),3):
        f=tuple(n for n in sorted(group) if n not in e)
        if all(by_number[n].eligible_e is True for n in e) and all(by_number[n].eligible_f is True for n in f):
            return list(e),list(f)
    return None


def _select_ef(runners,counts,p5,valid,total,min_front):
    if valid<MIN_COMPLETE_DRAWS:
        return {"status":"ABSTENTION","reason":"Trop peu de simulations avec cinq finisseurs."}
    by_number={r.number:r for r in runners}
    idx={r.number:i for i,r in enumerate(runners)}
    # Cheap early exit; unknown eligibility never counts as true.
    if sum(r.eligible_e is True for r in runners)<3 or sum(r.eligible_f is True for r in runners)<2:
        return {"status":"ABSTENTION","reason":"Profils E/F attestés insuffisants."}
    best_sum=None
    best_joint=None
    for group in combinations(sorted(by_number),5):
        partition=_partition(group,by_number,min_front)
        if not partition:
            continue
        e,f=partition
        hits=math.fsum(p5[idx[n]] for n in group)
        freq=counts.get(_mask(group,idx),0)
        # Explicit lexicographic tie rules independent of input order.
        if best_sum is None or (-hits,group)<(-best_sum[0],best_sum[1]):
            best_sum=(hits,group,e,f,freq)
        if best_joint is None or (-freq,group)<(-best_joint[4],best_joint[1]):
            best_joint=(hits,group,e,f,freq)
    def result(item):
        if item is None:
            return None
        hits,group,e,f,freq=item
        return {"E":e,"F":f,"numbers":list(group),"expected_hits_given_complete":hits,
                "joint_given_complete":freq/valid,"joint_unconditional":freq/total,"observed_draws":freq}
    if best_sum is None:
        return {"status":"ABSTENTION","reason":"Aucun E3+F2 disjoint admissible."}
    return {"status":"EXPERIMENTAL","marginal_ticket":result(best_sum),
            "joint_ticket":result(best_joint) if best_joint[4]>0 else None,
            "min_front":min_front,
            "warning":"Un groupe jamais simulé n'est pas déclaré impossible.",
            "joint_status":"OBSERVED" if best_joint[4]>0 else "NO_ADMISSIBLE_DRAW"}


def simulate_ric(race: RICRace, *, include_group_counts=False, risk_context=None):
    """Monte Carlo conditionally independent given shared Z; interactions via Z.

    Larger X is better. Incident draws are separate; disqualified runners
    take no finishing place. All probabilities in [0,1], never renormalize
    individual marginals to force 500% unconditionally.
    """
    runners=sorted(race.runners,key=lambda r:r.number)
    nums=np.array([r.number for r in runners])
    n=len(runners); M=race.simulations
    rng=np.random.default_rng(race.seed)
    weights=_scenario_probs(race,runners)
    z_all=np.asarray([s.z for s in race.scenarios],dtype=float)
    scenario_q=_q_conditional(runners,z_all)
    # Preserve the original simulation and its seed exactly when no historical
    # calibration is requested. 3.1 adds an independently drawn race context.
    risk_profile=None
    q_model=weights@scenario_q
    if risk_context is not None:
        # Also validate direct function calls, not just the HTTP/CLI wrapper.
        RIC31Request(race=race,risk_context=risk_context)
        q0=np.array([r.incident_q0 for r in runners],dtype=float)
        logits=np.log(q0)-np.log1p(-q0)+z_all@np.array([r.incident_loadings for r in runners]).T
        risk_profile,risk_weights,risk_matrix,risk_alternatives=calibrate_risk(logits,weights,risk_context)
        q_model=np.einsum("r,s,rsi->i",risk_weights,weights,risk_matrix)
        baseline_distribution=mixed_distribution(scenario_q[None,:,:],[1.],weights)
        calibrated_distribution=mixed_distribution(risk_matrix,risk_weights,weights)
        comparison_distributions={k:describe_distribution(mixed_distribution(matrix,w,weights))
                                  for k,(w,matrix) in risk_alternatives.items()}
        risk_counts=np.zeros(len(risk_weights),dtype=np.int64)
        risk_p5=np.zeros((len(risk_weights),n),dtype=np.int64)
    base=np.array([r.class_form+r.adaptation for r in runners])
    B=np.array([r.performance_loadings for r in runners])
    sigma=np.array([r.sigma_performance for r in runners])
    epistemic=np.array([r.sigma_epistemic for r in runners])
    ranks=np.zeros((3,n),dtype=np.int64)
    ranks_complete=np.zeros((3,n),dtype=np.int64)
    fail_complete=np.zeros(n,dtype=np.int64)
    fail=np.zeros(n,dtype=np.int64)
    finish_hist=np.zeros(n+1,dtype=np.int64)
    scenario_counts=np.zeros(len(race.scenarios),dtype=np.int64)
    scenario_p5=np.zeros((len(race.scenarios),n),dtype=np.int64)
    group_counts={}
    complete=0
    for offset in range(0,M,4096):
        m=min(4096,M-offset)
        scenario=rng.choice(len(weights),size=m,p=weights)
        z=z_all[scenario]
        x=base+z@B.T+rng.standard_normal((m,n))*sigma+rng.standard_normal((m,n))*epistemic
        if risk_profile is None:
            inc=rng.random((m,n))<scenario_q[scenario]
        else:
            context_index=rng.choice(len(risk_weights),size=m,p=risk_weights)
            inc=rng.random((m,n))<risk_matrix[context_index,scenario]
        finish=~inc
        fail+=inc.sum(axis=0)
        k=finish.sum(axis=1)
        finish_hist+=np.bincount(k,minlength=n+1)
        # Continuous noise (positive sigma) makes exact ties probability zero.
        order=np.argsort(-np.where(finish,x,-np.inf),axis=1,kind="stable")[:,:5]
        finite=np.take_along_axis(finish,order,axis=1)
        for j,t in enumerate((1,3,5)):
            ranks[j]+=np.bincount(order[:,:t][finite[:,:t]],minlength=n)
        valid=k>=5
        complete+=int(valid.sum())
        if valid.any():
            top=order[valid]
            for j,t in enumerate((1,3,5)):
                ranks_complete[j]+=np.bincount(top[:,:t].ravel(),minlength=n)
            fail_complete+=inc[valid].sum(axis=0)
            masks=np.left_shift(np.int64(1),top).sum(axis=1)
            keys,counts=np.unique(masks,return_counts=True)
            for key,count in zip(keys,counts):
                group_counts[int(key)]=group_counts.get(int(key),0)+int(count)
        scenario_counts+=np.bincount(scenario,minlength=len(weights))
        if risk_profile is not None:
            risk_counts+=np.bincount(context_index,minlength=len(risk_weights))
            for j in np.unique(context_index):
                ii=context_index==j
                risk_p5[j]+=np.bincount(order[ii][finite[ii]],minlength=n)
        # Conditional scenario-level marginals aid checking actual dependence.
        for s in np.unique(scenario):
            ii=scenario==s
            scenario_p5[s]+=np.bincount(order[ii][finite[ii]],minlength=n)
    for j,k in enumerate((1,3,5)):
        if int(ranks[j].sum())!=int(np.dot(finish_hist,np.minimum(np.arange(n+1),k))):
            raise ArithmeticError("Conservation du nombre de places violée.")
    if any(int(ranks_complete[j].sum())!=t*complete for j,t in enumerate((1,3,5))) or sum(group_counts.values())!=complete:
        raise ArithmeticError("Conservation des groupes complets violée.")
    idx={int(num):i for i,num in enumerate(nums)}
    p5=ranks[2]/M
    p5_complete=ranks_complete[2]
    p5c=p5_complete/complete if complete else None
    marginal=sorted(idx,key=lambda v:(-p5[idx[v]],v))[:5]
    marginal_cond=sorted(idx,key=lambda v:(-p5c[idx[v]],v))[:5] if complete else None
    groups=[(tuple(int(nums[i]) for i in range(n) if mask&(1<<i)),count) for mask,count in group_counts.items()]
    groups.sort(key=lambda x:(-x[1],x[0]))
    def grp(group,count):
        return {"numbers":list(group),"observed_draws":int(count),"p_joint":count/M,
                "p_joint_given_complete":count/complete if complete else None,
                "mc_interval_given_complete":_wilson(count,complete),
                "expected_hits_unconditional":math.fsum(p5[idx[number]] for number in group),
                "expected_hits_given_complete":math.fsum(p5c[idx[number]] for number in group) if complete else None}
    group_top=[grp(g,c) for g,c in groups[:10]]
    mp=(group_counts.get(_mask(marginal,idx),0))
    cp=group_counts.get(_mask(marginal_cond,idx),0) if complete else 0
    gap=None
    if len(groups)>=2:
        p1,p2=groups[0][1]/complete,groups[1][1]/complete
        gap={"difference":p1-p2,"mc_standard_error":math.sqrt(max(0,p1+p2-(p1-p2)**2)/complete),
             "interpretation":"Exploratoire: choix du maximum et comparaisons multiples non corrigés."}
    rows=[]
    for i,r in enumerate(runners):
        rows.append({"number":r.number,"name":r.name,"p1":float(ranks[0,i]/M),
                     "p3":float(ranks[1,i]/M),"p5":float(p5[i]),"p5_given_complete":float(p5c[i]) if complete else None,
                     "p1_given_complete":float(ranks_complete[0,i]/complete) if complete else None,
                     "p3_given_complete":float(ranks_complete[1,i]/complete) if complete else None,
                     "p_incident":float(fail[i]/M),"p_incident_model":float(q_model[i]),
                     "p_incident_given_complete":float(fail_complete[i]/complete) if complete else None,
                     "p5_mc_interval":_wilson(int(ranks[2,i]),M),
                     "p5_complete_mc_interval":_wilson(int(p5_complete[i]),complete),
                     "p5_market":None,"CPK5":None})
    margins = {"p1_sum":float(ranks[0].sum()/M),"p3_sum":float(ranks[1].sum()/M),
               "p5_sum":float(ranks[2].sum()/M),
               "p5_given_complete_sum":float(p5_complete.sum()/complete) if complete else None}
    output={"model_version":RISK_VERSION if risk_profile is not None else VERSION,"race_id":race.race_id,"input_kind":race.input_kind,"status":"EXPERIMENTAL_NOT_CALIBRATED",
            "market_policy":"EXCLUDED","simulations":M,"seed":race.seed,
            "complete_draws":complete,"p_at_least_five_finishers":complete/M,
            "finish_count_distribution":{str(i):float(c/M) for i,c in enumerate(finish_hist)},
            "conservation":margins,"runners":rows,
            "scenarios":[{"name":s.name,"model_weight":float(weights[i]),"observed_weight":float(scenario_counts[i]/M),
                          "p5_by_number":{str(num):float(scenario_p5[i,j]/scenario_counts[i]) if scenario_counts[i] else None
                                          for j,num in enumerate(nums)}} for i,s in enumerate(race.scenarios)],
            "marginal_ticket":grp(marginal,mp) if ranks[2].sum()>0 else None,
            "conditional_marginal_ticket":grp(marginal_cond,cp) if complete else None,
            "joint_mode":group_top[0] if complete>=MIN_COMPLETE_DRAWS else None,
            "joint_mode_status":"OBSERVED_EXPLORATORY" if complete>=MIN_COMPLETE_DRAWS else "ABSTENTION_INSUFFICIENT_COMPLETE_DRAWS",
            "top_joint_groups":group_top,"joint_mode_gap":gap,
            "selection_ef":_select_ef(runners,group_counts,p5c,complete,M,race.min_front),
            "warnings":["Paramètres déclarés et non calibrés.","Intervalles Monte Carlo uniquement, hors erreur de modèle.",
                        "Le groupe modal estimé peut varier avec la graine et les scénarios.",
                        "P5 inconditionnelles: places réellement occupées. P5 conditionnelles: cinq places." ]}

    if risk_profile is not None:
        output["risk_calibration"]={
            "profile":risk_profile,
            "legacy_risk_exact":describe_distribution(baseline_distribution),
            "calibrated_risk_exact":describe_distribution(calibrated_distribution),
            "mean_shift_risk_exact":comparison_distributions["mean_shift"],
            "historical_mixture_risk_exact":comparison_distributions["historical_mixture"],
            "risk_mc_expected":float(fail.sum()/M),
            "risk_mc_tail_at_least_9":float(finish_hist[:max(0,n-8)].sum()/M),
            "context_diagnostics":[{"context":s["name"],"draws":int(risk_counts[j]),
                "p5_by_number":{str(num):float(risk_p5[j,i]/risk_counts[j]) if risk_counts[j] else None
                                for i,num in enumerate(nums)}} for j,s in enumerate(risk_profile["simulation_contexts"])]}
        # The range is a sensitivity diagnostic across adequately sampled
        # contexts; it is not a confidence interval or an extra fitted score.
        for i,row in enumerate(rows):
            vals=[float(risk_p5[j,i]/risk_counts[j]) for j in range(len(risk_counts)) if risk_counts[j]>=100]
            sport=[float(scenario_p5[j,i]/scenario_counts[j]) for j in range(len(weights)) if scenario_counts[j]>=100]
            def span(values):
                return {"contexts":len(values),"min":min(values) if values else None,
                        "max":max(values) if values else None,"range":max(values)-min(values) if values else None}
            row["p5_sensitivity"]={"historical_risk_contexts":span(vals),"sporting_scenarios":span(sport),
                                   "min_draws_per_context":100}
        output["warnings"].append("RIC 3.1: risque historique expérimental; aucun gain de classement démontré.")
        output["warnings"].append("Indépendance des contextes historiques et scénarios sportifs supposée; dispersion empirique non identifiée.")

    if include_group_counts:
        # Exact integer frequencies are saved BEFORE the arrival, not recomputed later.
        output["group_counts"]=[[list(g),int(c)] for g,c in groups]
    return output
