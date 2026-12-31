"""Diagnostics of within-race individual probabilities, not a refit.

The exchangeable comparator has the same forecast probability mass as
the tested model. It diagnoses whether differentiating runners helps,
separately from predicting the overall number of incidents/places.
"""
from math import fsum, isfinite, log
from statistics import mean

from app.ric_engine import VERSION, RISK_VERSION

MODELS = (VERSION, RISK_VERSION)
TARGETS = ("q", "p5_unconditional", "p5_conditional")


def _prob(p):
    if type(p) not in (int, float) or not isfinite(p) or not 0 <= p <= 1:
        raise ValueError("Invalid frozen individual probability.")
    return p


def _loss(p, y):
    return -log(max(1e-12, p if y else 1-p))


def _metrics(pairs):
    if not pairs:
        raise ValueError("Empty individual race.")
    if any(type(y) is not int or y not in (0, 1) for _, y in pairs):
        raise ValueError("Invalid individual outcome.")
    probs = [_prob(p) for p, _ in pairs]
    # A forecast-only comparator: not the realized proportion of positives.
    base = fsum(probs)/len(probs)
    return {
        "brier": mean((p-y)**2 for p, y in pairs),
        "baseline_brier": mean((base-y)**2 for _, y in pairs),
        "log_loss": mean(_loss(p, y) for p, y in pairs),
        "baseline_log_loss": mean(_loss(base, y) for _, y in pairs),
        "predicted_rate": base,
        "observed_rate": mean(y for _, y in pairs),
    }


def _summarize(races):
    if not races:
        return {"races": 0, "starts": 0, "brier": None, "baseline_brier": None,
                "brier_skill": None, "log_loss": None, "baseline_log_loss": None,
                "bins": [], "better_races": 0, "worse_races": 0, "ties": 0}
    rows = [_metrics(pairs) for pairs in races]
    result = {k: mean(r[k] for r in rows) for k in rows[0]}
    result["brier_skill"] = (1-result["brier"]/result["baseline_brier"]
                             if result["baseline_brier"] > 0 else None)
    delta = [r["brier"]-r["baseline_brier"] for r in rows]
    all_pairs = [pair for pairs in races for pair in pairs]
    bins = []
    for i in range(10):
        b = [(p,y) for p,y in all_pairs if min(9,int(p*10)) == i]
        bins.append({"low":i/10, "high":(i+1)/10, "starts":len(b),
                     "mean_probability":mean(p for p,_ in b) if b else None,
                     "observed_rate":mean(y for _,y in b) if b else None})
    return {**result, "races":len(rows), "starts":len(all_pairs), "bins":bins,
            "better_races":sum(d < -1e-12 for d in delta),
            "worse_races":sum(d > 1e-12 for d in delta),
            "ties":sum(abs(d) <= 1e-12 for d in delta)}


def individual_validation(forecasts, settlements):
    """Use only hash-checked journal records and paired comparable cohorts."""
    data = {m:{t:[] for t in TARGETS} for m in MODELS}
    for s in settlements:
        f = forecasts[s["race_id"]]
        rows = {m:{r["number"]:r for r in f["simulations"][m]["runners"]} for m in MODELS}
        nums = sorted(rows[MODELS[0]])
        if not nums or any(set(rows[m]) != set(nums) or
                           len(rows[m]) != len(f["simulations"][m]["runners"]) for m in MODELS):
            raise ValueError("Inconsistent individual cohort.")
        q = {}
        labels = {}
        for m in MODELS:
            pairs = s["metrics"][m]["incident_probability_pairs"]
            if len(pairs) != len(nums):
                raise ValueError("Incomplete incident labels.")
            q[m] = []
            labels[m] = {}
            for i, (p, y) in zip(nums, pairs):
                if _prob(p) != _prob(rows[m][i]["p_incident_model"]) or type(y) is not int or y not in (0,1):
                    raise ValueError("Incident pairs differ from frozen forecast or labels invalid.")
                q[m].append((p,y))
                labels[m][i] = y
        if labels[VERSION] != labels[RISK_VERSION]:
            raise ValueError("Incident labels disagree across models.")
        y = labels[VERSION]
        classified = {i for i in nums if y[i] == 0}
        if len(classified) != s["official"]["classified_count"] or sum(y.values()) != s["official"]["incident_count"]:
            raise ValueError("Incident counts disagree.")
        for m in MODELS:
            data[m]["q"].append(q[m])
        actual = s["actual_top5"]
        actual_set = set(actual) if actual is not None else None
        if actual_set is not None and (len(actual) != 5 or len(actual_set) != 5 or not actual_set <= classified):
            raise ValueError("Invalid official top five.")
        # Short arrival: every classified horse occupies one of the five
        # positions. A boundary tie has no single set, so do not score P5.
        label = actual_set if actual_set is not None else classified if len(classified)<5 else None
        if label is not None:
            for m in MODELS:
                if s["metrics"][m]["unconditional_p5"] is None:
                    raise ValueError("Missing unconditional P5 score.")
                data[m]["p5_unconditional"].append([(_prob(rows[m][i]["p5"]),int(i in label)) for i in nums])
        if actual_set is not None and all(s["metrics"][m]["conditional_top5"] is not None for m in MODELS):
            for m in MODELS:
                p = f["predictions"][m]["p5"]
                if set(p) != {str(i) for i in nums} or abs(fsum(_prob(v) for v in p.values())-5)>1e-8:
                    raise ValueError("Invalid conditional P5 probabilities.")
                data[m]["p5_conditional"].append([(p[str(i)],int(i in actual_set)) for i in nums])
    return {
        "reference":"EXCHANGEABLE_SAME_FORECAST_MASS",
        "weighting":"EQUAL_RACE_WEIGHT_FOR_SCORES; START_WEIGHT_FOR_BINS",
        "models":{m:{t:_summarize(data[m][t]) for t in TARGETS} for m in MODELS},
        "statement":"Descriptive paired diagnostics; no fitted coefficients, independence assumption or promotion.",
    }
