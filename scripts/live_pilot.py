"""Pilote prospectif PMU local hors D1 : prédiction figée, puis arrivée officielle.

Aucune cote, aucun secret, aucun pari. Le candidat RIC réduit est non calibré.
Les horodatages locaux ne constituent pas une preuve indépendante D1.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.pmu_archive import PMUArchiveError
from app.integrity_scope import IntegrityScope
from app.pmu_archive_reader import SnapshotRef, verify_archive_row, canonical_json, utc_time
from app.pmu_client import get_participants_snapshot, get_course_result_snapshot
from app.pmu_sporting_bridge import (PreparedRace, prepare_pre_race, music_baseline,
                                      reconcile_official, LOSS_INCIDENTS, _course, _ms_datetime, BASELINE_VERSION)
from app.ric_engine import RICRace, RICHorse, RICScenario, simulate_ric, MIN_COMPLETE_DRAWS, VERSION as RIC_VERSION
from app.sporting_engine import TOKEN, INCIDENTS, RANK_POINTS, FORM_WEIGHTS, TEMPERATURE
from app.quinte_cohort import freeze_quinte_status, frozen_cohort, programme_status, QUINTE_PLUS, PRE_START
from app.shadow_calibration import (SHADOW_VERSION, checked_p5, vector, brier, shrink,
                                    load_pairs, prior_fit, fixed_cutoff, initial_training_manifest, report_shadow)
from app.sporting_foundation import evidence_report, read_history, finish_order_diagnostic

VERSION = "cpk5-live-local-v1" # immutable legacy research / settlement schema
GUARDED_VERSION = "cpk5-live-local-v2"
GUARD = timedelta(seconds=60)


def now():
    return datetime.now(timezone.utc)


def local_snapshot(s, observed_at):
    v = s["provenance"]
    if v.get("source") != "PMU_TURFINFO" or utc_time(v["fetched_at"]) > observed_at:
        raise ValueError("Source ou horodatage local invalide.")
    ref = SnapshotRef("local-" + v["payload_sha256"], s["race_date"], s["snapshot_type"],
                      s["meeting"], s["race"], v["fetched_at"], v["payload_sha256"])
    # Reuse the integrity/URL checks, without claiming any D1 write.
    return verify_archive_row(dict(vars(ref), created_at=observed_at.isoformat(),
                                   source_url=v["source_url"], raw_sha256=v["raw_sha256"],
                                   http_status=v["http_status"], payload_json=canonical_json(s["payload"])), ref)


def ric_candidate(prepared, baseline):
    if baseline["status"] != "EXPERIMENTAL":
        raise ValueError("Musique indisponible : abstention.")
    # Match variance of Gumbel noise from PL reference, but do not claim fit.
    sigma = TEMPERATURE * math.pi / math.sqrt(6)
    runners = []
    for p in prepared.raw_starters:
        runs = [t[:-1].upper() for t in TOKEN.findall(p["musique"]) if t[-1].lower() == "a"]
        finished = [t for t in runs if t not in INCIDENTS]
        if len(finished) < 3:
            raise ValueError("Moins de trois performances sans incident : abstention RIC.")
        ranks = [RANK_POINTS.get(int(t), 0) if t.isdigit() else 0 for t in finished[:5]]
        weights = FORM_WEIGHTS[:len(ranks)]
        form = sum(w * x for w, x in zip(weights, ranks)) / sum(weights)
        top5 = sum(t.isdigit() and 1 <= int(t) <= 5 for t in finished) / len(finished)
        # Separate performance conditional on finishing and incident risk.
        # Beta(1,1) prior and uncertainty scaling are candidate heuristics.
        score = (60 * form / 100 + 25 * top5) / .85
        q = (len(runs) - len(finished) + 1) / (len(runs) + 2)
        runners.append(RICHorse(number=p["numPmu"], name=p["nom"], class_form=score,
                                adaptation=0, performance_loadings=[0], incident_loadings=[0],
                                sigma_performance=sigma, sigma_epistemic=sigma/math.sqrt(len(finished)),
                                incident_q0=q, evidence="Musique PMU attelé; classe/aptitude/rythme/E-F non évalués."))
    return RICRace(race_id=prepared.race_id, input_kind="DECLARED_EXPERIMENTAL_ESTIMATES",
                   scenarios=[RICScenario(name="NEUTRAL_NO_PACE_DATA", prior_weight=1, z=[0])],
                   runners=runners, simulations=100_000, seed=42)


def unique(rows, kind, meeting=None, race=None):
    matches = [s for s in rows if (s["snapshot_type"], s["meeting"], s["race"]) == (kind, meeting, race)]
    if len(matches) != 1:
        raise ValueError("Snapshot absent ou ambigu.")
    return matches[0]


def prepare_capture(capture, meeting, race, observed, *, shadow=False):
    rows = capture["snapshots"]
    programme = local_snapshot(unique(rows, "programme"), observed)
    participants = local_snapshot(unique(rows, "participants", meeting, race), observed)
    p = prepare_pre_race(programme, participants, ric31=True, shadow_uniform=shadow)
    if _course(programme.payload, meeting, race).get("statut") not in {
            "PROGRAMMEE", "COURSE_NON_PARTIE", "ROUGE_AUX_PARTANTS", "DEPART_DANS_TROIS_MINUTES"}:
        raise ValueError("Statut pré-course non attesté.")
    if not shadow and p.discipline != "ATTELE":
        raise ValueError("Pilote musical réservé à l'attelé.")
    if observed >= p.scheduled_start - GUARD:
        raise ValueError("Trop tard : prévision non figée.")
    return p, programme, participants


def freeze(capture, meeting, race, *, clock=now, simulate=simulate_ric):
    """Legacy research benchmark, not exposed by the live CLI."""
    observed = clock()
    p, programme, participants = prepare_capture(capture, meeting, race, observed)
    baseline = music_baseline(p)
    request = ric_candidate(p, baseline)
    prediction = simulate(request)
    frozen = clock()
    if frozen < observed or frozen >= p.scheduled_start - GUARD:
        raise ValueError("Simulation terminée trop tard : prévision non figée.")
    return {
        "version": VERSION, "status": "FROZEN_PRE_RACE_LOCAL", "source": "LOCAL_PMU_DIRECT",
        "market_policy": "EXCLUDED", "race_id": p.race_id, "race_date": p.race_date,
        "meeting": meeting, "race": race, "scheduled_start": p.scheduled_start.isoformat(),
        "captured_at": p.captured_at.isoformat(), "locally_verified_at": observed.isoformat(),
        "frozen_at": frozen.isoformat(), "course_label": p.course_label, "track": p.track,
        "distance_m": p.distance_m, "pmu_discipline": p.pmu_discipline, "discipline": p.discipline,
        "source_refs": [vars(programme.ref), vars(participants.ref)],
        "quinte_evidence": freeze_quinte_status(programme, p, frozen),
        "roster": p.roster, "baseline": baseline, "ric_request": request.model_dump(mode="json"),
        "ric_reduced": prediction,
        "ric31": {"status": "ABSTENTION", "reason": "Pas de contexte historique comparable validé."},
        "limitations": ["Musique seule; aucune aptitude ou classe vérifiée.",
                        "Hypothèses de variance et risque non calibrées; scénario neutre sans interactions mesurées.",
                        "Absence de journal D1; heure locale et empreinte, sans preuve indépendante du départ réel."],
    }


def freeze_guarded(capture, meeting, race, *, history_paths=(), clock=now):
    """Live entry point: no selection until coverage AND model validation."""
    observed = clock()
    p, programme, participants = prepare_capture(capture, meeting, race, observed)
    history, rejected = read_history(history_paths)
    meetings=programme.payload.get("programme",programme.payload)["reunions"]
    meeting_row=next(r for r in meetings if r["numOfficiel"]==meeting)
    gate = evidence_report(p, _course(programme.payload, meeting, race), history,
                           as_of=observed, rejected=rejected,meeting=meeting_row)
    frozen = clock()
    if frozen < observed or frozen >= p.scheduled_start - GUARD:
        raise ValueError("Audit terminé trop tard : gel refusé.")
    return {"version": GUARDED_VERSION, "status": "FROZEN_ABSTENTION_LOCAL",
            "source": "LOCAL_PMU_DIRECT", "market_policy": "EXCLUDED",
            "race_id": p.race_id, "race_date": p.race_date, "meeting": meeting, "race": race,
            "scheduled_start": p.scheduled_start.isoformat(), "captured_at": p.captured_at.isoformat(),
            "locally_verified_at": observed.isoformat(), "frozen_at": frozen.isoformat(),
            "course_label": p.course_label, "track": p.track, "distance_m": p.distance_m,
            "pmu_discipline": p.pmu_discipline, "discipline": p.discipline,
            "source_refs": [vars(programme.ref), vars(participants.ref)], "roster": p.roster,
            "quinte_evidence": freeze_quinte_status(programme, p, frozen),
            "sporting_coverage": gate, "selection": None, "p5": None,
            "ric31": {"status": "ABSTENTION"}, "selection_ef": {"status": "ABSTENTION"}}


def shadow_inventory(capture, *, clock=now):
    """Inventory all explicitly designated Quinté+ before attempting a model."""
    observed=clock()
    programme=local_snapshot(unique(capture["snapshots"],"programme"),observed)
    root=programme.payload.get("programme",programme.payload)
    entries=[]; seen=set()
    for meeting in root["reunions"]:
        for c in meeting["courses"]:
            if programme_status(c)!=QUINTE_PLUS:
                continue
            m,n=meeting["numOfficiel"],c["numOrdre"]
            if type(m) is not int or type(n) is not int or (m,n) in seen:
                raise ValueError("Course Quinté+ ambiguë.")
            seen.add((m,n))
            start=_ms_datetime(c.get("heureDepart"))
            valid=c.get("statut") in PRE_START and observed<start-GUARD
            entries.append({"race_id":f"{programme.ref.race_date}/R{m}/C{n}","meeting":m,"race":n,
                            "scheduled_start":start.isoformat(),"discipline":c.get("discipline"),
                            "status":"ELIGIBLE_TO_ATTEMPT" if valid else "NOT_PRE_START"})
    return {"mode":"SHADOW_RESEARCH_INVENTORY","observed_at":observed.isoformat(),
            "source_ref":vars(programme.ref),"courses":entries,
            "note":"Inventory is not a forecast; absent participant snapshot requires a separate attempt."}


def freeze_shadow(capture, meeting, race, *, training_manifest=(), calibration_cutoff=None, archive_refs=(), archive_reader=None, clock=now, simulate=simulate_ric, defer_training=False, training_index=None, training_unavailable=False):
    """Private reference forecasts. Does not change the public coverage gate."""
    observed=clock()
    p,programme,participants=prepare_capture(capture,meeting,race,observed,shadow=True)
    if programme_status(_course(programme.payload,meeting,race))!=QUINTE_PLUS:
        raise ValueError("Le mode shadow est réservé aux Quinté+ officiels vérifiés.")
    nums=sorted(p.starter_numbers)
    modules={"UNIFORM":{"version":"uniform-conditional-v1","p5":{str(n):5/len(nums) for n in nums}},
             "MUSIC":{"version":BASELINE_VERSION,"p5":None,"reason":"DISCIPLINE_NOT_VALIDATED"},
             "RIC_REDUCED":{"version":RIC_VERSION,"p5":None,"reason":"DISCIPLINE_NOT_VALIDATED"},
             "RIC_FULL":{"version":"RIC31_FULL_UNVALIDATED","p5":None,"reason":"SPORTING_MODEL_UNVALIDATED"}}
    if p.discipline=="ATTELE":
        baseline=music_baseline(p)
        m=modules["MUSIC"]
        if baseline["status"]=="EXPERIMENTAL":
            m["p5"]={str(n):v for n,v in baseline["p5"].items()}
            m.pop("reason",None)
            try:
                request=ric_candidate(p,baseline)
            except ValueError as exc:
                modules["RIC_REDUCED"]["reason"]=str(exc)
            else:
                simulation=simulate(request)
                r=modules["RIC_REDUCED"]
                r["q"]={str(x["number"]):x["p_incident_model"] for x in simulation["runners"]}
                if simulation["complete_draws"]>=MIN_COMPLETE_DRAWS:
                    r["p5"]={str(x["number"]):x["p5_given_complete"] for x in simulation["runners"]}
                    r.pop("reason",None)
                    # Existing joint Monte Carlo draws: a separate research candidate,
                    # never a made-up dependence penalty or a public selection.
                    if simulation.get("joint_mode") is not None:
                        r["joint_candidate"]=simulation["joint_mode"]
                else:
                    r["reason"]="INSUFFICIENT_COMPLETE_DRAWS"
        else:
            m["reason"]="MISSING_MUSIC"
            modules["RIC_REDUCED"]["reason"]="MISSING_MUSIC"
    integrity_state="VERIFIED_OR_NO_HISTORY"
    if training_unavailable:
        history=[]
        integrity_state="DEFERRED_OR_REJECTED_NO_CALIBRATION"
    elif defer_training and archive_reader is not None:
        # Reserve the irreversible commitment window. A rejected or incomplete
        # history must not rewrite the fixed calibration cohort or block raw
        # benchmark capture. No partial history enters calibration.
        scope=IntegrityScope(archive_reader,max_reads=240,
                             deadline=p.scheduled_start-GUARD-timedelta(seconds=90),clock=clock)
        try:
            manifest=training_manifest
            if training_index is not None and calibration_cutoff is None:
                manifest=initial_training_manifest(manifest,training_index,discipline=p.discipline,
                                                   modules=modules,observed=observed)
            history=load_pairs(manifest,archive_reader=scope)
            if training_index is not None:
                availability={f"{r['race_date']}/R{r['meeting']}/C{r['race']}":utc_time(r["settlement_created_at"],db_clock=True)
                              for r in training_index if r.get("settlement_sha256") is not None}
                if any(availability.get(r["f"]["race_id"])!=r["available"] for r in history):
                    raise ValueError("Index de disponibilité divergent.")
        except (ValueError,KeyError,TypeError,OSError,RuntimeError):
            history=[]
            integrity_state="DEFERRED_OR_REJECTED_NO_CALIBRATION"
    else:
        history=load_pairs(training_manifest, archive_reader=archive_reader)
    cutoff=calibration_cutoff or observed
    if cutoff.utcoffset() is None or cutoff>observed:
        raise ValueError("Coupure d’apprentissage future ou sans fuseau.")
    for key,m in modules.items():
        m["p5_calibrated"]=None
        if m["p5"] is not None:
            probs=vector(m["p5"],nums)
            if key!="UNIFORM":
                block_cutoff = calibration_cutoff or fixed_cutoff(history,discipline=p.discipline,model=key,
                                    model_version=m["version"],observed=observed)
                fit=prior_fit(history,discipline=p.discipline,model=key,model_version=m["version"],
                              cutoff=block_cutoff or cutoff,target_race_id=p.race_id)
                m["calibration"]={**fit,"protocol":"FIXED_CHRONOLOGICAL_BLOCK" if block_cutoff is not None else "WAITING_FIXED_BLOCK"}
                if fit["status"]=="EXPERIMENTAL":
                    m["p5_calibrated"]=dict(zip(map(str,nums),shrink(probs,fit["lambda"])))
    from app.race_learning import freeze_reasoning
    reasoning=freeze_reasoning(p,programme,modules)
    frozen=clock()
    if frozen<observed or frozen>=p.scheduled_start-GUARD:
        raise ValueError("Calcul shadow terminé trop tard.")
    return {"version":SHADOW_VERSION,"status":"FROZEN_SHADOW_RESEARCH","source":"LOCAL_PMU_DIRECT",
            "private_research_only":True,"market_policy":"EXCLUDED","race_id":p.race_id,"race_date":p.race_date,
            "meeting":meeting,"race":race,"scheduled_start":p.scheduled_start.isoformat(),
            "captured_at":p.captured_at.isoformat(),"locally_verified_at":observed.isoformat(),
            "frozen_at":frozen.isoformat(),"course_label":p.course_label,"track":p.track,
            "distance_m":p.distance_m,"pmu_discipline":p.pmu_discipline,"discipline":p.discipline,
            "source_refs":[vars(programme.ref),vars(participants.ref)],"archive_refs":list(archive_refs),"roster":p.roster,
            "quinte_evidence":freeze_quinte_status(programme,p,frozen),
            "probability_basis":"CONDITIONAL_ON_FIVE_FINISHERS","modules":modules,
            "race_reasoning":reasoning,
            "history_integrity_state":integrity_state,
            "selection":None,"public_status":"ABSTENTION"}


def score_shadow(f,official,result,expected_hash,available,*,after=None):
    # Preserve the full official arrival and incident labels for reconciliation.
    official = dict(official, finish_groups=result.payload["ordreArrivee"],
                    incidents=result.payload["incidents"])
    nums=sorted(n for n,_,s in f["roster"] if s=="PARTANT")
    actual=official["actual_top5"]
    y=[int(n in actual) for n in nums] if actual is not None else None
    incidents={n for item in result.payload["incidents"] if item["type"] in LOSS_INCIDENTS
               for n in item["numeroParticipants"]}
    metrics={}
    for key,m in f["modules"].items():
        out={"brier_p5":None,"brier_p5_calibrated":None,"brier_q":None}
        for field,score in (("p5","brier_p5"),("p5_calibrated","brier_p5_calibrated")):
            if m.get(field) is not None:
                p=vector(m[field],nums)
                if y is not None:
                    out[score]=brier(p,y)
        if m.get("q") is not None:
            q=m["q"]
            if set(q)!=set(map(str,nums)) or any(type(v) not in (float,int) or not math.isfinite(v) or not 0<=v<=1 for v in q.values()):
                raise ValueError("Q figé invalide.")
            active=[n for n in nums if n not in official.get("late_nonstarters", [])]
            out["brier_q"]=brier([q[str(n)] for n in active],[int(n in incidents) for n in active]) if active else None
        metrics[key]=out
    review={}
    if "race_reasoning" in f:
        from app.race_learning import postrace_review
        if after is None:
            raise ValueError("Participants finaux nécessaires à la mémoire de course.")
        review={"race_review":postrace_review(f,official,after,result)}
    return {**review,"version":SHADOW_VERSION,"status":"SETTLED_SHADOW_RESEARCH","race_id":f["race_id"],
            "forecast_sha256":expected_hash,"quinte_status":frozen_cohort(f),"official":official,
            "available_at":available.isoformat(),"metrics":metrics,"public_status":"ABSTENTION"}


def write_once(path, body, *, deadline=None, clock=now):
    if deadline is not None and clock() >= deadline - GUARD:
        raise ValueError("Trop tard : écriture refusée.")
    # Exclusive create: never overwrite a forecast or settlement.
    data = (canonical_json(body) + "\n").encode()
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    return hashlib.sha256(data).hexdigest()


def settle(forecast_path, expected_hash, *, participants_reader=get_participants_snapshot,
           result_reader=get_course_result_snapshot, snapshot_observer=None, clock=now):
    raw = Path(forecast_path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_hash:
        raise ValueError("Empreinte pré-course différente.")
    f = json.loads(raw)
    guarded = (f["version"], f["status"]) == (GUARDED_VERSION, "FROZEN_ABSTENTION_LOCAL")
    shadow=(f["version"],f["status"])==(SHADOW_VERSION,"FROZEN_SHADOW_RESEARCH")
    if shadow and frozen_cohort(f)!=QUINTE_PLUS:
        raise ValueError("Preuve Quinté+ absente du gel shadow.")
    if f["source"] != "LOCAL_PMU_DIRECT" or (not guarded and not shadow and (f["version"], f["status"]) != (VERSION, "FROZEN_PRE_RACE_LOCAL")):
        raise ValueError("Journal pilote incompatible.")
    start, frozen = utc_time(f["scheduled_start"]), utc_time(f["frozen_at"])
    observed, capture = utc_time(f["locally_verified_at"]), utc_time(f["captured_at"])
    if not capture <= observed <= frozen < start - GUARD or clock() <= start:
        raise ValueError("Chronologie du pilote invalide ou course pas encore partie.")
    date, m, n = f["race_date"], f["meeting"], f["race"]
    if f["race_id"] != f"{date}/R{m}/C{n}":
        raise ValueError("Identité du pilote incohérente.")
    refs = [SnapshotRef(**r) for r in f["source_refs"]]
    p = PreparedRace(f["race_id"], date, m, n, start, capture, observed,
                     refs[0].snapshot_id, refs[1].snapshot_id, tuple(r.payload_sha256 for r in refs),
                     tuple(tuple(r) for r in f["roster"]), (), f["distance_m"],
                     f["pmu_discipline"], f["discipline"], f["track"], f["course_label"])
    def post(kind, row):
        return local_snapshot(dict(row, snapshot_type=kind, race_date=date, meeting=m, race=n), clock())
    after_raw = participants_reader(date, m, n)
    result_raw = result_reader(date, m, n)
    if snapshot_observer is not None:
        snapshot_observer("participants", date, m, n, after_raw)
        snapshot_observer("result", date, m, n, result_raw)
    after = post("participants", after_raw)
    result = post("result", result_raw)
    official = reconcile_official(p, after, result, forecast_at=frozen,require_unique_top5=not shadow,allow_late_nonstarters=shadow)
    # reconcile_official is also used by the D1 ledger. Replace the label here.
    official["result_reference"] = result.ref.snapshot_id
    official["result_at"] = official["result_at"].isoformat()
    if shadow:
        available=clock()
        if available<utc_time(official["result_at"]):
            raise ValueError("Horloge de règlement invalide.")
        return score_shadow(f,official,result,expected_hash,available,after=after)
    if guarded:
        return {"version": GUARDED_VERSION, "status": "SETTLED_ABSTENTION_LOCAL", "race_id": p.race_id,
                "forecast_sha256": expected_hash, "official": official, "quinte_status": frozen_cohort(f), "scoring": "NOT_APPLICABLE_ABSTENTION",
                "coverage_status": f["sporting_coverage"]["coverage_status"]}
    actual = set(official["actual_top5"])
    def metrics(probs, ticket):
        if (set(probs) != p.starter_numbers or len(set(ticket)) != 5 or len(ticket) != 5
                or not set(ticket) <= set(probs) or any(not isinstance(v, (int, float))
                   or not math.isfinite(v) or not 0 <= v <= 1 for v in probs.values())):
            raise ValueError("Prévision incohérente.")
        return {"hits": len(actual.intersection(ticket)), "ticket": ticket,
                "brier_p5": sum((prob - (num in actual))**2 for num, prob in probs.items()) / len(probs),
                "expected_hits": sum(probs[n] for n in ticket)}
    b = f["baseline"]
    r = f["ric_reduced"]
    probs = {x["number"]: x["p5"] for x in r["runners"]}
    cond = {x["number"]: x["p5_given_complete"] for x in r["runners"]}
    incidents = {n for item in result.payload["incidents"] if item["type"] in LOSS_INCIDENTS
                 for n in item["numeroParticipants"]}
    incident_probs = {x["number"]: x["p_incident_model"] for x in r["runners"]}
    return {"version": VERSION, "status": "SETTLED_OFFICIAL_LOCAL", "race_id": p.race_id,
            "forecast_sha256": expected_hash, "official": official, "quinte_status": frozen_cohort(f),
            "baseline": metrics({int(k): v for k, v in b["p5"].items()}, b["free_top5"]),
            "ric_marginal": metrics(probs, r["marginal_ticket"]["numbers"]),
            "ric_conditional": metrics(cond, r["conditional_marginal_ticket"]["numbers"]),
            "ric_joint": metrics(probs, r["joint_mode"]["numbers"]) if r["joint_mode"] else None,
            "incident_risk": {"expected": sum(incident_probs.values()), "observed": len(incidents),
                              "brier": sum((q - (n in incidents))**2 for n,q in incident_probs.items()) / len(incident_probs)},
            "sporting_order_diagnostic": finish_order_diagnostic(
                {x["number"]: x["class_form"] + x["adaptation"] for x in f["ric_request"]["runners"]},
                result.payload["ordreArrivee"]),
            "uniform_reference_brier_p5": (5 / len(probs)) * (1 - 5 / len(probs)),
            "warning": "Une seule course ne valide ni ne calibre le modèle."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    pre = sub.add_parser("freeze")
    pre.add_argument("--capture", required=True)
    pre.add_argument("--meeting", required=True, type=int)
    pre.add_argument("--race", required=True, type=int)
    pre.add_argument("--history", action="append", default=[], help="Capture historique vérifiée (répétable)")
    shadow = sub.add_parser("freeze-shadow")
    shadow.add_argument("--capture",required=True)
    shadow.add_argument("--meeting",required=True,type=int)
    shadow.add_argument("--race",required=True,type=int)
    shadow.add_argument("--training-manifest")
    shadow.add_argument("--calibration-cutoff",help="Date ISO de fin de bloc d’apprentissage, fixée avant la validation")
    inventory = sub.add_parser("inventory-shadow")
    inventory.add_argument("--capture",required=True)
    report = sub.add_parser("report-shadow")
    report.add_argument("--manifest",required=True)
    post = sub.add_parser("settle")
    post.add_argument("--forecast", required=True)
    post.add_argument("--expected-sha256", required=True)
    for p in (pre, post, shadow, inventory, report):
        p.add_argument("--output", required=True)
    a = parser.parse_args()
    try:
        if a.mode == "freeze":
            f = freeze_guarded(json.loads(Path(a.capture).read_bytes()), a.meeting, a.race, history_paths=a.history)
            digest = write_once(a.output, f, deadline=utc_time(f["scheduled_start"]))
        elif a.mode=="freeze-shadow":
            training=json.loads(Path(a.training_manifest).read_bytes()) if a.training_manifest else []
            f=freeze_shadow(json.loads(Path(a.capture).read_bytes()),a.meeting,a.race,training_manifest=training,
                            calibration_cutoff=utc_time(a.calibration_cutoff) if a.calibration_cutoff else None)
            digest=write_once(a.output,f,deadline=utc_time(f["scheduled_start"]))
        elif a.mode=="inventory-shadow":
            f=shadow_inventory(json.loads(Path(a.capture).read_bytes()))
            digest=write_once(a.output,f)
            print(json.dumps({"mode":f["mode"],"courses":len(f["courses"]),"sha256":digest}))
            return
        elif a.mode=="report-shadow":
            f=report_shadow(load_pairs(json.loads(Path(a.manifest).read_bytes())))
            f["verification_mode"]="LOCAL_PILOT_ONLY"
            digest=write_once(a.output,f)
            print(json.dumps({"mode":f["mode"],"sha256":digest}))
            return
        else:
            f = settle(a.forecast, a.expected_sha256)
            digest = write_once(a.output, f)
        print(json.dumps({"status": f["status"], "race_id": f["race_id"], "sha256": digest}))
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, f"CPK5 pilote: {exc}\n")


if __name__ == "__main__":
    main()
