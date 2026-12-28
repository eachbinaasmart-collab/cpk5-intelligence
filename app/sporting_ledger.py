"""Journal prospectif local SQLite : aucun accès HTTP ni écriture Cloudflare ici."""
from __future__ import annotations

import json
import math
import random
import sqlite3
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean

from app.pmu_archive_reader import canonical_json, sha_json, utc_time
from app.pmu_sporting_bridge import (
    prepare_pre_race, build_sporting_race, music_baseline, reconcile_official,
    SportingReview, BASELINE_VERSION,
)
from app.sporting_engine import analyze_sporting, MODEL_VERSION
from app.sporting_calibration import (
    Calibration, initial_state, freeze_for_offline_review, predict_frozen, GRID,
)
from app.sporting_math import brier, bayes_update, optimize_ef, Runner
from app.ric_engine import VERSION as RIC
from app.ric_ledger import RICReview, freeze_ric, evaluate_ric

FIXED = MODEL_VERSION + ":fixed"
ADAPTIVE = MODEL_VERSION + ":bayes"
MODELS = (BASELINE_VERSION, FIXED, ADAPTIVE, RIC)
SAFETY_MARGIN = timedelta(seconds=60)
SCHEMA = """
CREATE TABLE IF NOT EXISTS forecasts (
    race_id TEXT PRIMARY KEY,
    forecast_at TEXT NOT NULL,
    payload TEXT NOT NULL,
    sha256 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settlements (
    race_id TEXT PRIMARY KEY REFERENCES forecasts(race_id),
    result_at TEXT NOT NULL,
    payload TEXT NOT NULL,
    sha256 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settlement_rejections (
    race_id TEXT NOT NULL REFERENCES forecasts(race_id),
    attempt_at TEXT NOT NULL,
    payload TEXT NOT NULL,
    sha256 TEXT PRIMARY KEY
);
CREATE TRIGGER IF NOT EXISTS rejections_no_update BEFORE UPDATE ON settlement_rejections
BEGIN SELECT RAISE(ABORT, 'immutable rejection'); END;
CREATE TRIGGER IF NOT EXISTS rejections_no_delete BEFORE DELETE ON settlement_rejections
BEGIN SELECT RAISE(ABORT, 'immutable rejection'); END;
CREATE TRIGGER IF NOT EXISTS forecasts_no_update BEFORE UPDATE ON forecasts
BEGIN SELECT RAISE(ABORT, 'immutable forecast'); END;
CREATE TRIGGER IF NOT EXISTS forecasts_no_delete BEFORE DELETE ON forecasts
BEGIN SELECT RAISE(ABORT, 'immutable forecast'); END;
CREATE TRIGGER IF NOT EXISTS settlements_no_update BEFORE UPDATE ON settlements
BEGIN SELECT RAISE(ABORT, 'immutable settlement'); END;
CREATE TRIGGER IF NOT EXISTS settlements_no_delete BEFORE DELETE ON settlements
BEGIN SELECT RAISE(ABORT, 'immutable settlement'); END;
"""


def _now():
    return datetime.now(timezone.utc)


def _state_dict(state):
    return {"posterior": list(state.posterior), "processed": list(state.processed),
            "last_result_at": state.last_result_at.isoformat() if state.last_result_at else None,
            "model_version": state.model_version}


def _read_state(data):
    return Calibration(tuple(data["posterior"]), tuple(data["processed"]),
                       utc_time(data["last_result_at"]) if data["last_result_at"] else None,
                       data["model_version"])


def _validate_p5(p5, starters):
    p5 = {int(k): v for k, v in p5.items()}
    if (set(p5) != set(starters) or any(type(v) not in (int, float) or not math.isfinite(v)
            or not 0 <= v <= 1 + 1e-9 for v in p5.values())
            or abs(sum(p5.values()) - 5) > 1e-6):
        raise ValueError("P5 figées invalides.")
    return p5


def _prediction(p5, free, ef, starters):
    if p5 is None:
        return {"status": "ABSTENTION", "p5": None, "free_top5": None, "selection_ef": ef}
    p5 = _validate_p5(p5, starters)
    if len(free) != 5 or len(set(free)) != 5 or not set(free) <= set(p5):
        raise ValueError("Top5 libre invalide.")
    if ef.get("status") == "OK":
        e, f, ticket = ef["E"], ef["F"], ef["priority"]
        if (len(set(e)) != 3 or len(set(f)) != 2 or set(e) & set(f)
                or len(ticket) != 5 or set(ticket) != set(e) | set(f)
                or not set(ticket) <= set(p5)):
            raise ValueError("Ticket E/F invalide.")
    return {"status": "EXPERIMENTAL", "p5": p5, "free_top5": free, "selection_ef": ef}


def _abstain(reason):
    return {"status": "ABSTENTION", "reason": reason, "p5": None,
            "free_top5": None, "selection_ef": {"status": "ABSTENTION", "reason": reason}}


def evaluate_prediction(prediction, starters, actual):
    if prediction["p5"] is None:
        return {"status": "ABSTENTION"}
    p = _validate_p5(prediction["p5"], starters)
    ef = prediction["selection_ef"]
    variants = prediction.get("ef_variants", {})
    return {"status": "EVALUATED", "brier": brier(p, actual),
            "uniform_brier": brier({n: 5/len(p) for n in p}, actual),
            "free_hits": len(set(prediction["free_top5"]) & set(actual)),
            "ef_hits": (len(set(ef["priority"]) & set(actual)) if ef.get("status") == "OK" else None),
            "ef_variant_hits": {k: (len(set(v["priority"]) & set(actual))
                               if v.get("status") == "OK" else None) for k, v in variants.items()},
            "probability_pairs": [[min(1., p[n]), int(n in actual)] for n in sorted(p)]}


class SportingLedger:
    """SQLite local, append-only via triggers, écriture transactionnelle.

    La garantie prospective repose sur l'horloge/runtime et l'intégrité du
    fichier local. Un administrateur SQLite peut modifier la DB hors module;
    prévoir une archive indépendante avant preuve publique/production.
    """
    def __init__(self, path: str | Path, *, clock=_now):
        self.path = str(path)
        self.clock = clock
        with self._connect() as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ric31_journal'").fetchone():
                raise ValueError("Ce fichier est un journal RIC 3.1 distinct du journal sportif V2.")
            db.executescript(SCHEMA)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @staticmethod
    def _decode(row):
        value = json.loads(row["payload"])
        if sha_json(value) != row["sha256"]:
            raise ValueError("Intégrité du journal compromise.")
        return value

    @staticmethod
    def _encode(value):
        # JSON sérialise les numéros en chaînes; normaliser avant le hash.
        value = json.loads(json.dumps(value, allow_nan=False))
        return canonical_json(value), sha_json(value)

    def _current_state(self, db):
        row = db.execute("SELECT payload, sha256 FROM settlements ORDER BY rowid DESC LIMIT 1").fetchone()
        return _read_state(self._decode(row)["calibration_after"]) if row else initial_state()

    def forecast(self, programme, participants, review: SportingReview | None = None, *, ric_review: RICReview | None = None):
        prepared = prepare_pre_race(programme, participants)
        started = self.clock()
        if started.utcoffset() is None or max(prepared.archived_at, prepared.captured_at) > started:
            raise ValueError("Horloge ou archive future.")
        if started >= prepared.scheduled_start - SAFETY_MARGIN:
            raise ValueError("Prévision trop tardive: verrou 60 secondes avant départ annoncé.")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM forecasts WHERE race_id=?", (prepared.race_id,)).fetchone():
                raise ValueError("Une prévision de cette course a déjà été figée.")
            state = self._current_state(db)
            baseline = music_baseline(prepared)
            preds = {BASELINE_VERSION: _prediction(baseline["p5"], baseline["free_top5"],
                                                   baseline["selection_ef"], prepared.starter_numbers),
                     FIXED: _abstain("Revue PMU complète indisponible."),
                     ADAPTIVE: _abstain("Revue PMU complète indisponible."),
                     RIC: _abstain("Paramètres RIC documentés indisponibles.")}
            frozen = None
            full_details = None
            if review is not None:
                sporting = build_sporting_race(programme, participants, review)
                full_details = analyze_sporting(sporting)
                if full_details["status"] == "ABSTENTION":
                    preds[FIXED] = _abstain(full_details["reason"])
                    preds[ADAPTIVE] = _abstain(full_details["reason"])
                else:
                    p = {r["number"]: r["p5_model"] for r in full_details["runners"]}
                    preds[FIXED] = _prediction(p, full_details["free_top5"], full_details["selection_ef"], prepared.starter_numbers)
                    fr = freeze_for_offline_review(sporting, "d1-content-and-clock-checked; notes-declared")
                    frozen = [asdict(r) for r in fr.runners]
                    if any(r.handicap_m > 0 for r in fr.runners):
                        preds[FIXED]["ef_variants"] = {str(c): optimize_ef(fr.runners, p, c) for c in (0,1,2,3)}
                    if state.last_result_at is not None and state.last_result_at >= fr.captured_at:
                        preds[ADAPTIVE] = _abstain("État adaptatif postérieur au snapshot.")
                    else:
                        adapt = predict_frozen(state, fr)
                        preds[ADAPTIVE] = _prediction(adapt["p5"], adapt["free_top5"], adapt["selection_ef"], prepared.starter_numbers)
                        if any(r.handicap_m > 0 for r in fr.runners):
                            preds[ADAPTIVE]["ef_variants"] = {str(c): optimize_ef(fr.runners, adapt["p5"], c) for c in (0,1,2,3)}
            ric_frozen = None
            if ric_review is not None:
                preds[RIC], ric_frozen = freeze_ric(ric_review, prepared, programme, participants, started)
                if preds[RIC]["p5"] is not None:
                    _prediction(preds[RIC]["p5"], preds[RIC]["free_top5"], preds[RIC]["selection_ef"], prepared.starter_numbers)
            committed = self.clock()
            if committed < started or committed >= prepared.scheduled_start - SAFETY_MARGIN:
                raise ValueError("Clôture pré-course dépassée pendant le calcul.")
            record = {"race_id": prepared.race_id, "forecast_at": committed.isoformat(),
                      "scheduled_start": prepared.scheduled_start.isoformat(),
                      "source_refs": [asdict(programme.ref), asdict(participants.ref)],
                      "roster": [list(r) for r in prepared.roster],
                      "predictions": preds, "frozen_sporting_scores": frozen,
                      "baseline_details": baseline, "full_details": full_details,
                      "review": review.model_dump(mode="json") if review else None,
                      "ric_frozen": ric_frozen,
                      "calibration_before": _state_dict(state),
                      "evidence_level": "D1_CONTENT_CLOCK_CHECKED_LOCAL_PROSPECTIVE"}
            payload, digest = self._encode(record)
            db.execute("INSERT INTO forecasts VALUES(?,?,?,?)",
                       (prepared.race_id, committed.isoformat(), payload, digest))
        return json.loads(payload)

    def settle(self, programme, participants, after, result):
        prepared = prepare_pre_race(programme, participants)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM forecasts WHERE race_id=?", (prepared.race_id,)).fetchone()
            if row is None:
                raise ValueError("Aucune prévision figée avant cette course.")
            record = self._decode(row)
            if db.execute("SELECT 1 FROM settlements WHERE race_id=?", (prepared.race_id,)).fetchone():
                raise ValueError("Arrivée déjà traitée.")
            if (record["source_refs"] != [asdict(programme.ref), asdict(participants.ref)]
                    or record["roster"] != [list(r) for r in prepared.roster]):
                raise ValueError("Snapshots différents des observations figées.")
            try:
                official = reconcile_official(prepared, after, result, forecast_at=utc_time(record["forecast_at"]))
            except ValueError as exc:
                rejection = {"race_id": prepared.race_id, "after_ref": asdict(after.ref),
                             "result_ref": asdict(result.ref), "reason": str(exc)}
                rejected_json, digest = self._encode(rejection)
                db.execute("INSERT OR IGNORE INTO settlement_rejections VALUES(?,?,?,?)",
                           (prepared.race_id, self.clock().isoformat(), rejected_json, digest))
                db.commit()  # record the failure even though the caller receives an error
                raise
            result_at = official["result_at"]
            if self.clock() < result_at:
                raise ValueError("Arrivée future.")
            state = self._current_state(db)
            if state.last_result_at is not None and result_at <= state.last_result_at:
                raise ValueError("Résultats à traiter dans l'ordre chronologique des captures.")
            if prepared.race_id in state.processed:
                raise ValueError("Course déjà traitée par le calibrateur.")
            actual = official["actual_top5"]
            metrics = {m: (evaluate_prediction(record["predictions"][m], prepared.starter_numbers, actual)
                       if m in record["predictions"] else {"status":"NOT_OFFERED"}) for m in MODELS}
            if metrics[RIC]["status"]=="EVALUATED":
                metrics[RIC]["ric_metrics"]=evaluate_ric(record["ric_frozen"],record["predictions"][RIC],
                                                          prepared.starter_numbers,actual,result.payload)
            # Les métriques utilisent UNIQUEMENT la prévision sauvegardée; ne
            # jamais recalculer une ancienne prévision avec le posterior courant.
            updated = False
            posterior = state.posterior
            if record["frozen_sporting_scores"] is not None and official["final_reported_start"] is not None:
                runners = tuple(Runner(**r) for r in record["frozen_sporting_scores"])
                update = bayes_update(runners, GRID, state.posterior, actual)
                posterior, updated = tuple(update["posterior"]), update["updated"]
            next_state = Calibration(posterior, state.processed + (prepared.race_id,), result_at, MODEL_VERSION)
            settlement = {"race_id": prepared.race_id, "forecast_sha256": row["sha256"],
                          "result_at": result_at.isoformat(), "actual_top5": actual,
                          "result_ref": asdict(result.ref), "after_ref": asdict(after.ref),
                          "official": {**official, "result_at": result_at.isoformat()},
                          "metrics": metrics, "calibration_before": _state_dict(state),
                          "calibration_after": _state_dict(next_state), "gamma_updated": updated,
                          "gamma_update_skip_reason": ("Final reported start unavailable."
                              if record["frozen_sporting_scores"] is not None and official["final_reported_start"] is None
                              else None)}
            payload, digest = self._encode(settlement)
            db.execute("INSERT INTO settlements VALUES(?,?,?,?)",
                       (prepared.race_id, result_at.isoformat(), payload, digest))
        return json.loads(payload)

    def report(self, *, start=None, end=None):
        with self._connect() as db:
            forecasts = [self._decode(r) for r in db.execute("SELECT * FROM forecasts")]
            results = [self._decode(r) for r in db.execute("SELECT * FROM settlements ORDER BY result_at")]
            rejections = [self._decode(r) for r in db.execute("SELECT * FROM settlement_rejections")]
        # Date/time start/end are UTC instants; half-open interval. No
        # re-training, parameter choice or retrospective rewriting.
        lo = utc_time(start) if start else None
        hi = utc_time(end) if end else None
        if lo and hi and lo >= hi:
            raise ValueError("Fenêtre de validation invalide.")
        forecasts = [f for f in forecasts
                     if (lo is None or utc_time(f["scheduled_start"]) >= lo) and
                        (hi is None or utc_time(f["scheduled_start"]) < hi)]
        cohort = {f["race_id"] for f in forecasts}
        results = [r for r in results if r["race_id"] in cohort]
        settled = {r["race_id"] for r in results}
        rejected = {r["race_id"] for r in rejections if r["race_id"] in cohort} - settled
        return {"forecast_races": len(forecasts), "settled_races": len(results),
                "pending_races": len(cohort - settled - rejected),
                "unresolved_reconciliations": len(rejected),
                "forecast_abstentions": {m: sum(f["predictions"].get(m,{}).get("status")=="ABSTENTION" for f in forecasts) for m in MODELS},
                "forecast_not_offered": {m: sum(m not in f["predictions"] for f in forecasts) for m in MODELS},
                "window": {"start_inclusive":start, "end_exclusive":end},
                "evaluation_mode": "PROSPECTIVE_PREQUENTIAL_NOT_FROZEN_HOLDOUT",
                "metrics": summarize(results),
                "warning": "Expérimental; pas de performance établie sur un petit nombre de courses."}


def summarize(settlements):
    """Moyennes par course; bins P5 et couverture, sans comparer des cohortes différentes."""
    summary = {}
    def metric(record,model):
        return record["metrics"].get(model,{"status":"NOT_OFFERED"})
    for model in MODELS:
        evaluated = [metric(r,model) for r in settlements if metric(r,model)["status"] == "EVALUATED"]
        bins = []
        pairs = [pair for r in evaluated for pair in r["probability_pairs"]]
        for i in range(10):
            items = [(p, y) for p, y in pairs if min(9, int(p*10)) == i]
            bins.append({"low": i/10, "high": (i+1)/10, "n": len(items),
                         "mean_p5": mean(p for p, _ in items) if items else None,
                         "observed": mean(y for _, y in items) if items else None})
        ef = [r["ef_hits"] for r in evaluated if r["ef_hits"] is not None]
        variants = {}
        for c in ("0","1","2","3"):
            offered = [r["ef_variant_hits"][c] for r in evaluated if c in r.get("ef_variant_hits",{})]
            ok = [h for h in offered if h is not None]
            variants[c] = {"offered_races":len(offered),"successful_tickets":len(ok),
                           "mean_hits":mean(ok) if ok else None}
        summary[model] = {"evaluated": len(evaluated), "abstentions": sum(metric(r,model)["status"]=="ABSTENTION" for r in settlements),
                          "not_offered": sum(metric(r,model)["status"]=="NOT_OFFERED" for r in settlements),
                          "mean_brier": mean(r["brier"] for r in evaluated) if evaluated else None,
                          "mean_uniform_brier": mean(r["uniform_brier"] for r in evaluated) if evaluated else None,
                          "mean_hits": mean(r["free_hits"] for r in evaluated) if evaluated else None,
                          "ef_evaluated": len(ef), "mean_ef_hits": mean(ef) if ef else None,
                          "p5_bins": bins, "ef_min_front_variants": variants}
        if model==RIC:
            rows=[r["ric_metrics"] for r in evaluated]
            def avg(key):
                vals=[r[key] for r in rows if r[key] is not None]
                return mean(vals) if vals else None
            def ticket_stats(key):
                tickets=[r[key] for r in rows if r[key] is not None]
                return {"n":len(tickets),"mean_hits":mean(t["hits"] for t in tickets) if tickets else None,
                        "exact_groups":sum(t["exact"] for t in tickets),
                        "exact_rate":mean(t["exact"] for t in tickets) if tickets else None}
            shared=[(r["joint_ticket"],r["marginal_ticket"]) for r in rows
                    if r["joint_ticket"] is not None and r["marginal_ticket"] is not None]
            summary[model]["ric"]={
                "probability_basis":"CONDITIONAL_ELIGIBLE_OFFICIAL_TOP5",
                "mean_p5_log_loss_clipped":avg("p5_log_loss_clipped"),
                "mean_p1_brier_conditional":avg("p1_brier_conditional"),
                "mean_p3_brier_conditional":avg("p3_brier_conditional"),
                "mean_incident_brier_conditional":avg("incident_brier_conditional"),
                "mean_group_log_loss_smoothed":avg("group_log_loss_smoothed"),
                "unseen_actual_groups":sum(not r["group_observed"] for r in rows),
                "tickets":{k:ticket_stats(k) for k in ("marginal_ticket","joint_ticket","ef_marginal_ticket","ef_joint_ticket")},
                "joint_vs_marginal_paired":{"n":len(shared),
                    "mean_hits_delta":mean(x["hits"]-y["hits"] for x,y in shared) if shared else None,
                    "exact_rate_delta":mean(int(x["exact"])-int(y["exact"]) for x,y in shared) if shared else None},
                "warning":"Complete eligible races only; no unconditional incident or short-finish calibration."}
    # Pairwise differences only on shared evaluated races; negative Brier better.
    comparisons = {}
    for i, a in enumerate(MODELS):
        for b in MODELS[i+1:]:
            shared = [(metric(r,a), metric(r,b)) for r in settlements
                      if metric(r,a)["status"] == metric(r,b)["status"] == "EVALUATED"]
            comparisons[f"{a} vs {b}"] = {"n": len(shared),
                      "mean_brier_delta": mean(x["brier"]-y["brier"] for x,y in shared) if shared else None,
                      "mean_hits_delta": mean(x["free_hits"]-y["free_hits"] for x,y in shared) if shared else None,
                      "exploratory_brier_delta_ci95": _bootstrap_ci([x["brier"]-y["brier"] for x,y in shared])}
    return {"models": summary, "paired_comparisons": comparisons}


def _bootstrap_ci(deltas):
    """Exploratory paired bootstrap at race level, not individual horses.
    No interval for fewer than 30 races; correlations across days may persist.
    """
    if len(deltas) < 30:
        return None
    rng = random.Random(581923)
    samples = sorted(mean(rng.choices(deltas,k=len(deltas))) for _ in range(1000))
    return [samples[25], samples[974]]


def replay_baseline(programme, participants, after, result):
    """Rejeu historique ESSAI, indépendant du journal prospectif et de l'apprentissage."""
    prepared = prepare_pre_race(programme, participants)
    baseline = music_baseline(prepared)
    official = reconcile_official(prepared, after, result)
    pred = _prediction(baseline["p5"], baseline["free_top5"], baseline["selection_ef"], prepared.starter_numbers)
    return {"race_id": prepared.race_id, "status": "HISTORICAL_REPLAY_NOT_PROSPECTIVE",
            "actual_top5": official["actual_top5"], "metrics": {
                BASELINE_VERSION: evaluate_prediction(pred, prepared.starter_numbers, official["actual_top5"]),
                FIXED: {"status": "ABSTENTION"}, ADAPTIVE: {"status": "ABSTENTION"}}}
