"""Separate, prospective RIC 3.1 journal. Never refit or resimulate on settlement.

Risk is scored on ALL fully reconciled starters, even when <5 classify.
Rank/group scoring distinguishes unconditional and conditional cohorts.
"""
from __future__ import annotations

import sqlite3
import json
from dataclasses import asdict
from datetime import datetime, timezone
from math import fsum, log, isfinite
from statistics import mean

from pydantic import Field
from app.pmu_archive_reader import utc_time
from app.pmu_sporting_bridge import prepare_pre_race, reconcile_official
from app.ric_engine import RIC31Request, VERSION, RISK_VERSION, simulate_ric, simulate_ric31
from app.ric_risk import RiskContext
from app.quinte_cohort import COHORTS, freeze_quinte_status, frozen_cohort
from app.ric_individual_validation import individual_validation
from app.ric_ledger import RICReview, validate_ric_review, conditional_prediction, evaluate_ric
from app.sporting_ledger import SCHEMA, SAFETY_MARGIN, SportingLedger

JOURNAL_VERSION = "cpk5-ric31-prospective-v1"


class RIC31Review(RICReview):
    risk_context: RiskContext
    family_evidence: str = Field(min_length=1, max_length=2000)


def _now():
    return datetime.now(timezone.utc)


def _p(v):
    if type(v) not in (int,float) or not isfinite(v) or not 0<=v<=1:
        raise ValueError("Probabilité figée invalide.")
    return v


def _neglog(p):
    return -log(max(1e-12,p))


def _distribution(raw,n):
    if set(raw["distribution"])!={str(k) for k in range(n+1)}:
        raise ValueError("Distribution d'incidents incomplète.")
    values=[_p(raw["distribution"][str(k)]) for k in range(n+1)]
    if abs(fsum(values)-1)>1e-9:
        raise ValueError("Distribution d'incidents non normalisée.")
    m=fsum(k*p for k,p in enumerate(values))
    if abs(m-raw["expected_nonclassified"])>1e-9:
        raise ValueError("Espérance d'incidents divergente.")
    if abs(fsum(values[9:])-raw["p_at_least_9"])>1e-9:
        raise ValueError("Queue d'incidents divergente.")
    return values,m


def _count_score(raw,n,k):
    values,m=_distribution(raw,n)
    # Exact law under the model. Retain raw probability and zero flag;
    # clipped log score is finite and uses the same rule for all variants.
    return {"expected":m,"observed":k,"error":m-k,"p_observed":values[k],
            "count_log_loss_clipped":_neglog(values[k]),
            "zero_observed_probability":values[k]==0,
            "p_at_least_9":fsum(values[9:]),
            "nine_plus_brier":(fsum(values[9:])-int(k>=9))**2 if n>=9 else None,
            "p_at_least_five_classified":fsum(values[:n-4]),
            "five_classified_brier":(fsum(values[:n-4])-int(n-k>=5))**2}


def _model_scores(sim,pred,version,starters,official,payload,count):
    if sim["model_version"]!=version:
        raise ValueError("Version du moteur figé invalide.")
    rows={r["number"]:r for r in sim["runners"]}
    if len(rows)!=len(sim["runners"]) or set(rows)!=starters:
        raise ValueError("Roster de simulation figé différent du roster PMU.")
    classified={i for g in payload["ordreArrivee"] for i in g}
    n=len(starters);losses=starters-classified
    if len(losses)!=official["incident_count"] or len(classified)!=official["classified_count"]:
        raise ValueError("Comptage officiel divergent.")
    q={i:_p(rows[i]["p_incident_model"]) for i in starters}
    if abs(fsum(q.values())-count["expected"])>1e-8:
        raise ValueError("Risques individuels et loi exacte divergents.")
    pairs=[[q[i],int(i in losses)] for i in sorted(starters)]
    score={"incident_brier":mean((p-y)**2 for p,y in pairs),
           "incident_log_loss_clipped":mean(_neglog(p if y else 1-p) for p,y in pairs),
           "incident_probability_pairs":pairs,
           "count":count,
           "unconditional_p5":None,
           "conditional_top5":None}
    # If fewer than five are classified, all classified occupy a top-five
    # place. Boundary ties with five or more classified have no unique set.
    actual=official["actual_top5"]
    if actual is not None or len(classified)<5:
        label=set(actual) if actual is not None else classified
        p5={i:_p(rows[i]["p5"]) for i in starters}
        # Verify the MC place-conservation identity against finish histogram,
        # not a forced unconditional 500%.
        hist=sim["finish_count_distribution"]
        if set(hist)!={str(j) for j in range(n+1)}:
            raise ValueError("Histogramme des classés incomplet.")
        hs=[_p(hist[str(j)]) for j in range(n+1)]
        if abs(fsum(hs)-1)>1e-9 or abs(fsum(p5.values())-fsum(min(5,j)*p for j,p in enumerate(hs)))>1e-8:
            raise ValueError("Conservation P5 inconditionnelle divergente.")
        score["unconditional_p5"]={"brier":mean((p5[i]-int(i in label))**2 for i in starters),
                                  "log_loss_clipped":mean(_neglog(p5[i] if i in label else 1-p5[i]) for i in starters),
                                  "occupied_places":len(label)}
    if official["unique_top5"] and pred["status"]!="ABSTENTION":
        detail=evaluate_ric({"simulation":sim},pred,starters,actual,payload,expected_version=version)
        p={int(i):_p(v) for i,v in pred["p5"].items()}
        score["conditional_top5"]={"brier":mean((p[i]-int(i in actual))**2 for i in starters),
                                   "metrics":detail}
    return score


class RIC31Ledger:
    """Same backup-compatible append-only schema, distinct marked database."""
    def __init__(self,path,*,clock=_now,create=True):
        self.path=str(path);self.clock=clock
        if not create:
            from pathlib import Path
            if not Path(path).is_file():
                raise ValueError("Journal RIC 3.1 inexistant.")
        with self._connect() as db:
            tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables and "ric31_journal" not in tables:
                raise ValueError("Utiliser un nouveau fichier SQLite dédié à RIC 3.1 (ne pas modifier V2).")
            if "ric31_journal" in tables:
                versions=[r[0] for r in db.execute("SELECT version FROM ric31_journal")]
                if versions!=[JOURNAL_VERSION] or not {"forecasts","settlements","settlement_rejections"}<=tables:
                    raise ValueError("Version ou structure du journal RIC 3.1 incompatible.")
            else:
                if not create:
                    raise ValueError("Journal RIC 3.1 non initialisé.")
                db.executescript("BEGIN IMMEDIATE; CREATE TABLE ric31_journal (version TEXT PRIMARY KEY);"
                                 "INSERT INTO ric31_journal VALUES ('cpk5-ric31-prospective-v1');"
                                 + SCHEMA + "COMMIT;")
            # Never expose the mutable state/calibration path of SportingLedger.
    def _connect(self):
        db=sqlite3.connect(self.path,timeout=30)
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def forecast(self,programme,pre,review:RIC31Review):
        prepared=prepare_pre_race(programme,pre,ric31=True)
        started=self.clock()
        if started.utcoffset() is None or max(prepared.archived_at,prepared.captured_at)>started:
            raise ValueError("Horloge ou archive future.")
        if started>=prepared.scheduled_start-SAFETY_MARGIN:
            raise ValueError("Prévision trop tardive.")
        validate_ric_review(review,prepared,programme,pre,started)
        req=RIC31Request(race=review.race,risk_context=review.risk_context)
        t=req.risk_context.target
        if not review.family_evidence.strip():
            raise ValueError("Justification de comparabilité de la famille manquante.")
        if (t.race_date.isoformat()!=prepared.race_date or t.discipline!=prepared.discipline
                or t.track!=prepared.track or t.distance_m!=prepared.distance_m):
            raise ValueError("Date, discipline, piste ou distance du contexte différente du programme PMU.")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM forecasts WHERE race_id=?",(prepared.race_id,)).fetchone():
                raise ValueError("Prévision de cette course déjà figée.")
            # Both ranking models use the same declared review. Only 3.1
            # uses the context. Count-law alternatives are stored by 3.1.
            simulations={VERSION:simulate_ric(review.race,include_group_counts=True),
                         RISK_VERSION:simulate_ric31(req,include_group_counts=True)}
            predictions={m:conditional_prediction(s) for m,s in simulations.items()}
            committed=self.clock()
            if committed.utcoffset() is None or committed<started or committed>=prepared.scheduled_start-SAFETY_MARGIN:
                raise ValueError("Clôture pré-course dépassée pendant le calcul.")
            record={"journal_version":JOURNAL_VERSION,"race_id":prepared.race_id,
                    "forecast_at":committed.isoformat(),"scheduled_start":prepared.scheduled_start.isoformat(),
                    "source_refs":[asdict(programme.ref),asdict(pre.ref)],"roster":[list(r) for r in prepared.roster],
                    "discipline":prepared.discipline,"course_label":prepared.course_label,
                    "quinte_evidence":freeze_quinte_status(programme,prepared,committed),
                    "risk_mode":review.risk_context.risk_mode,"review":review.model_dump(mode="json"),
                    "predictions":predictions,"simulations":simulations,
                    "evidence_level":"D1_CONTENT_CLOCK_CHECKED_LOCAL_PROSPECTIVE",
                    "historical_evidence":"DECLARED_NOT_INDEPENDENTLY_AUTHENTICATED",
                    "family_evidence_status":"DECLARED_REVIEW_NOT_AUTOMATIC"}
            payload,digest=SportingLedger._encode(record)
            db.execute("INSERT INTO forecasts VALUES(?,?,?,?)",(prepared.race_id,committed.isoformat(),payload,digest))
        return json.loads(payload)

    def settle(self,programme,pre,after,result):
        prepared=prepare_pre_race(programme,pre,ric31=True)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT * FROM forecasts WHERE race_id=?",(prepared.race_id,)).fetchone()
            if row is None:
                raise ValueError("Aucune prévision figée.")
            record=SportingLedger._decode(row)
            if db.execute("SELECT 1 FROM settlements WHERE race_id=?",(prepared.race_id,)).fetchone():
                raise ValueError("Arrivée déjà traitée.")
            if (record["source_refs"]!=[asdict(programme.ref),asdict(pre.ref)]
                    or record["roster"]!=[list(r) for r in prepared.roster]):
                raise ValueError("Snapshots différents des observations figées.")
            try:
                official=reconcile_official(prepared,after,result,forecast_at=utc_time(record["forecast_at"]),
                                            require_unique_top5=False)
            except ValueError as exc:
                rejection={"race_id":prepared.race_id,"after_ref":asdict(after.ref),
                           "result_ref":asdict(result.ref),"reason":str(exc)}
                payload,digest=SportingLedger._encode(rejection)
                db.execute("INSERT OR IGNORE INTO settlement_rejections VALUES(?,?,?,?)",
                           (prepared.race_id,self.clock().isoformat(),payload,digest))
                db.commit()
                raise
            result_at=official["result_at"]
            now=self.clock()
            if now.utcoffset() is None or now<result_at:
                raise ValueError("Arrivée future.")
            s=record["simulations"];pred=record["predictions"]
            cal=s[RISK_VERSION]["risk_calibration"]
            n=len(prepared.starter_numbers);k=official["incident_count"]
            counts={key:_count_score(cal[field],n,k) for key,field in (
                ("LEGACY","legacy_risk_exact"),("MEAN_SHIFT","mean_shift_risk_exact"),
                ("HISTORICAL_MIXTURE","historical_mixture_risk_exact"),
                ("ACTIVE_31","calibrated_risk_exact"))}
            if counts["ACTIVE_31"]!=counts[record["risk_mode"]]:
                raise ValueError("Loi de risque active incohérente.")
            scores={m:_model_scores(s[m],pred[m],m,prepared.starter_numbers,official,result.payload,
                                     counts["LEGACY" if m==VERSION else "ACTIVE_31"]) for m in (VERSION,RISK_VERSION)}
            settlement={"journal_version":JOURNAL_VERSION,"race_id":prepared.race_id,
                        "discipline":prepared.discipline,"risk_mode":record["risk_mode"],
                        "forecast_sha256":row["sha256"],"result_at":result_at.isoformat(),
                        "quinte_status":frozen_cohort(record),
                        "actual_top5":official["actual_top5"],"official":{**official,"result_at":result_at.isoformat()},
                        "result_ref":asdict(result.ref),"after_ref":asdict(after.ref),
                        "risk_count_comparisons":counts,"metrics":scores,
                        "automatic_coefficient_update":False}
            payload,digest=SportingLedger._encode(settlement)
            db.execute("INSERT INTO settlements VALUES(?,?,?,?)",(prepared.race_id,result_at.isoformat(),payload,digest))
        return json.loads(payload)

    def report(self):
        with self._connect() as db:
            db.execute("BEGIN")
            f={r["race_id"]:(SportingLedger._decode(r),r["sha256"]) for r in db.execute("SELECT * FROM forecasts")}
            s=[SportingLedger._decode(r) for r in db.execute("SELECT * FROM settlements")]
            rejected={SportingLedger._decode(r)["race_id"] for r in db.execute("SELECT * FROM settlement_rejections")}
        for r in s:
            if r["race_id"] not in f or f[r["race_id"]][1]!=r["forecast_sha256"]:
                raise ValueError("Rapprochement prévision/arrivée divergent.")
        settled={r["race_id"] for r in s}
        def cohort_report(ids):
            races=[r for r in s if r["race_id"] in ids]
            forecasts={i:f[i][0] for i in ids}
            out={"forecast_races":len(ids),"settled_races":len(races),
                 "pending_races":len(ids-settled-rejected),
                 "unresolved_reconciliations":len((ids&rejected)-settled),
                 **summarize_31(races),
                 "individual_validation":individual_validation(forecasts,races)}
            for m in (VERSION,RISK_VERSION):
                predictions=[r["predictions"][m] for r in forecasts.values()]
                abstentions=sum(p["status"]=="ABSTENTION" for p in predictions)
                ef_abstentions=sum(p["selection_ef"]["status"]=="ABSTENTION" for p in predictions)
                out["models"][m].update(
                    selection_races=len(ids)-abstentions,
                    abstention_races=abstentions,
                    selection_coverage=(len(ids)-abstentions)/len(ids) if ids else None,
                    ef_abstention_races=ef_abstentions,
                    ef_selection_coverage=(len(ids)-ef_abstentions)/len(ids) if ids else None)
            return out
        cohorts={}
        for discipline,mode in sorted({(r["discipline"],r["risk_mode"]) for r,_ in f.values()}):
            ids={i for i,(r,_) in f.items() if (r["discipline"],r["risk_mode"])==(discipline,mode)}
            cohorts[f"{discipline}/{mode}"]=cohort_report(ids)
        by_quinte={status:cohort_report({i for i,(r,_) in f.items() if frozen_cohort(r)==status})
                   for status in COHORTS}
        return {"forecast_races":len(f),"settled_races":len(s),"pending_races":len(set(f)-settled-rejected),
                "unresolved_reconciliations":len(rejected-settled),
                "evaluation_mode":"RIC31_PROSPECTIVE_PREQUENTIAL_LOCAL",
                "metrics":{"cohorts":cohorts,"by_quinte_status":by_quinte,
                           "coverage_denominator":"FROZEN_LEDGER_RACES_ONLY"},
                "warning":"No automatic learning or P5 superiority claim. Declared historical evidence; no external timestamp."}


def summarize_31(races):
    def avg(xs):
        return mean(xs) if xs else None
    out={"short_arrivals":sum(r["official"]["classified_count"]<5 for r in races),
         "boundary_ties":sum(r["official"]["classified_count"]>=5 and not r["official"]["unique_top5"] for r in races),
         "count_models":{m:{"n":len(races),"mean_count_log_loss":avg([r["risk_count_comparisons"][m]["count_log_loss_clipped"] for r in races]),
                           "mean_count_error":avg([r["risk_count_comparisons"][m]["error"] for r in races])}
                         for m in ("LEGACY","MEAN_SHIFT","HISTORICAL_MIXTURE","ACTIVE_31")},
         "models":{}}
    for m in (VERSION,RISK_VERSION):
        rows=[r["metrics"][m] for r in races]
        unconditional=[r["unconditional_p5"] for r in rows if r["unconditional_p5"] is not None]
        complete=[r["conditional_top5"] for r in rows if r["conditional_top5"] is not None]
        pairs=[pair for r in rows for pair in r["incident_probability_pairs"]]
        bins=[]
        for j in range(10):
            b=[(p,y) for p,y in pairs if min(9,int(p*10))==j]
            bins.append({"low":j/10,"high":(j+1)/10,"n":len(b),"mean_q":avg([p for p,y in b]),"observed":avg([y for p,y in b])})
        out["models"][m]={"incident_n":len(rows),"mean_incident_brier":avg([r["incident_brier"] for r in rows]),
            "mean_incident_log_loss":avg([r["incident_log_loss_clipped"] for r in rows]),"incident_bins":bins,
            "unconditional_p5_n":len(unconditional),"mean_unconditional_p5_brier":avg([r["brier"] for r in unconditional]),
            "conditional_top5_n":len(complete),"mean_conditional_p5_brier":avg([r["brier"] for r in complete]),
            "mean_marginal_hits":avg([r["metrics"]["marginal_ticket"]["hits"] for r in complete]),
            "mean_joint_hits":avg([r["metrics"]["joint_ticket"]["hits"] for r in complete]),
            "marginal_hits_distribution":{str(k):sum(r["metrics"]["marginal_ticket"]["hits"]==k for r in complete) for k in range(6)},
            "joint_hits_distribution":{str(k):sum(r["metrics"]["joint_ticket"]["hits"]==k for r in complete) for k in range(6)},
            "ef_marginal_n":sum(r["metrics"]["ef_marginal_ticket"] is not None for r in complete),
            "mean_ef_marginal_hits":avg([r["metrics"]["ef_marginal_ticket"]["hits"] for r in complete if r["metrics"]["ef_marginal_ticket"] is not None]),
            "ef_joint_n":sum(r["metrics"]["ef_joint_ticket"] is not None for r in complete),
            "mean_ef_joint_hits":avg([r["metrics"]["ef_joint_ticket"]["hits"] for r in complete if r["metrics"]["ef_joint_ticket"] is not None]),
            "mean_group_log_loss":avg([r["metrics"]["group_log_loss_smoothed"] for r in complete])}
    paired={}
    for key in ("unconditional_p5","conditional_top5"):
        rows=[(r["metrics"][RISK_VERSION][key],r["metrics"][VERSION][key]) for r in races
              if r["metrics"][RISK_VERSION][key] is not None and r["metrics"][VERSION][key] is not None]
        paired[key]={"n":len(rows),"mean_brier_delta_31_minus_legacy":avg([a["brier"]-b["brier"] for a,b in rows])}
    out["paired_rank_comparison"]=paired
    return out
