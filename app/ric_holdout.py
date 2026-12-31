"""Fixed historical holdout for RIC 3.1 aggregate non-classification risk.

No pre-race horse covariates are present. This evaluates race-count distributions,
not individual Q, P5, or the prospective performance of the sporting engine.
"""
from __future__ import annotations

from hashlib import sha256
import json
from math import ceil, log
from typing import Literal

import numpy as np
from pydantic import Field, model_validator

from app.ric_risk import (MIN_HISTORY_RACES, RaceContext, RiskContext,
                          RiskHistoryRace, Strict, count_distribution, history_profile)

FAMILIES = {"PRIX_AMERIQUE": "ATTELE", "PRIX_CORNULIER": "MONTE"}
# Keep the first fixed cohort backward compatible; choose the archive's
# predeclared design rather than inferring a cohort from observed results.
DESIGNS = {
    "VINCENNES_TROT": {
        f: (d, "VINCENNES", 2700) for f, d in FAMILIES.items()
    },
    "AUTEUIL_OBSTACLE": {
        "GRAND_STEEPLE_PARIS": ("STEEPLE", "AUTEUIL", 6000),
        "GRANDE_COURSE_HAIES_AUTEUIL": ("HAIES", "AUTEUIL", 5100),
    },
    "HANDICAPS_FR": {
        "GRAND_HANDICAP_DEAUVILLE": ("PLAT", "DEAUVILLE", 1600),
        "PRESIDENT_REPUBLIQUE_AUTEUIL": ("STEEPLE", "AUTEUIL", 4700),
    },
}

def allowed_month(design, race_date):
    if design == "VINCENNES_TROT":
        return race_date.month == 1
    if design == "HANDICAPS_FR":
        return True  # fixed protocol permits postponed editions
    return race_date.month in (5, 6) or (race_date.year == 2020 and race_date.month == 10)
TRAIN_YEARS = range(2014, 2021)
TEST_YEARS = range(2021, 2027)
MODELS = ("pooled_binomial", "ric_mean_shift", "ric_historical_mixture")


class Exclusion(Strict):
    race_family: Literal["PRIX_AMERIQUE", "PRIX_CORNULIER", "GRAND_STEEPLE_PARIS", "GRANDE_COURSE_HAIES_AUTEUIL", "GRAND_HANDICAP_DEAUVILLE", "PRESIDENT_REPUBLIQUE_AUTEUIL"]
    year: int = Field(ge=2014, le=2026, strict=True)
    reason: str = Field(min_length=10)
    sources: list[str] = Field(min_length=1)


class HoldoutArchive(Strict):
    design: Literal["VINCENNES_TROT", "AUTEUIL_OBSTACLE", "HANDICAPS_FR"] = "VINCENNES_TROT"
    races: list[RiskHistoryRace] = Field(min_length=1)
    exclusions: list[Exclusion] = Field(default_factory=list)

    @model_validator(mode="after")
    def verify_design(self):
        families = DESIGNS[self.design]
        seen = set()
        race_ids = set()
        kinds = {r.source_kind for r in self.races}
        if kinds not in ({"PUBLIC_RESULT_REVIEW"}, {"SYNTHETIC"}):
            raise ValueError("Use homogeneous reviewed results or synthetic fixtures.")
        for r in self.races:
            key = (r.race_family, r.race_date.year)
            if (families.get(r.race_family) != (r.discipline, r.track, r.distance_m)
                    or r.race_date.year not in (*TRAIN_YEARS, *TEST_YEARS)
                    or not allowed_month(self.design, r.race_date)):
                raise ValueError("Race outside the fixed holdout design.")
            if key in seen or r.race_id in race_ids:
                raise ValueError("Duplicate edition or race ID.")
            seen.add(key)
            race_ids.add(r.race_id)
        for e in self.exclusions:
            key = (e.race_family, e.year)
            if key in seen:
                raise ValueError("Duplicate or contradictory exclusion.")
            if any(not s.strip() for s in e.sources):
                raise ValueError("Missing exclusion provenance.")
            seen.add(key)
        expected = {(f, y) for f in families for y in (*TRAIN_YEARS, *TEST_YEARS)}
        if seen != expected:
            raise ValueError("Every edition must be reviewed or explicitly excluded.")
        return self


def cohort_fingerprint(train):
    payload = [r.model_dump(mode="json") for r in sorted(train, key=lambda r: r.race_date)]
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def forecasts(training, target: RaceContext, starters: int):
    """Forecast stage does not accept the target outcome."""
    if len(training) < MIN_HISTORY_RACES or any(r.race_date.year not in TRAIN_YEARS for r in training):
        raise ValueError("Invalid frozen training period.")
    if target.race_date.year not in TEST_YEARS:
        raise ValueError("Target outside the holdout period.")
    if not isinstance(starters, int) or isinstance(starters, bool) or not 1 <= starters <= 60:
        raise ValueError("Invalid actual starter count.")
    context = RiskContext(target=target, historical_races=training,
                          half_life_years=5, pooling_strength=4)
    profile = history_profile(context)
    pooled = (sum(r.nonclassified for r in training) + .5) / (sum(r.starters for r in training) + 1)
    distributions = {
        "pooled_binomial": count_distribution([pooled]*starters),
        "ric_mean_shift": count_distribution([profile["mixture_rate"]]*starters),
        "ric_historical_mixture": sum(
            s["weight"]*count_distribution([s["target_rate"]]*starters)
            for s in profile["scenarios"]),
    }
    for d in distributions.values():
        if d.shape != (starters+1,) or not np.isfinite(d).all() or np.any(d < 0) or abs(d.sum()-1) > 1e-9:
            raise ArithmeticError("Invalid probability mass function.")
    return distributions


def score(dist, actual):
    ranks = np.arange(len(dist))
    expected = float(dist @ ranks)
    cdf = np.cumsum(dist)
    lower, upper = (int(np.searchsorted(cdf, p)) for p in (.1, .9))
    threshold = ceil((len(dist)-1)/3)
    tail = float(dist[threshold:].sum())
    return {
        "expected": expected, "log_loss": -log(max(1e-300, float(dist[actual]))),
        "absolute_error": abs(expected-actual), "bias": expected-actual,
        "tail_probability": tail, "tail_threshold": threshold,
        "tail_brier": (tail-(actual >= threshold))**2,
        "interval_80": [lower, upper], "covered_80": lower <= actual <= upper,
        "distribution": dist.tolist(),
    }


def summarize(rows):
    if not rows:
        return {"races": 0}
    metrics = {}
    for model in MODELS:
        values = [r["models"][model] for r in rows]
        mean = lambda k: float(np.mean([v[k] for v in values]))
        metrics[model] = {
            "log_loss": mean("log_loss"), "mae": mean("absolute_error"),
            "bias": mean("bias"), "tail_brier": mean("tail_brier"),
            "coverage_80": mean("covered_80"),
            "expected_nonclassified": float(sum(v["expected"] for v in values)),
        }
    comparisons = {}
    for model in MODELS[1:]:
        paired = [r["models"][model]["log_loss"]-r["models"][MODELS[0]]["log_loss"] for r in rows]
        comparisons[model] = {
            "mean_paired_log_loss_difference_vs_baseline": float(np.mean(paired)),
            "better_races": sum(x < -1e-12 for x in paired),
            "worse_races": sum(x > 1e-12 for x in paired),
            "ties": sum(abs(x) <= 1e-12 for x in paired),
        }
    return {"races": len(rows), "starters": sum(r["starters"] for r in rows),
            "actual_nonclassified": sum(r["actual_nonclassified"] for r in rows),
            "models": metrics, "paired": comparisons}


def run_holdout(archive: HoldoutArchive):
    report = []
    families = {}
    for family in DESIGNS[archive.design]:
        subset = [r for r in archive.races if r.race_family == family]
        train = sorted([r for r in subset if r.race_date.year in TRAIN_YEARS], key=lambda r: r.race_date)
        test = sorted([r for r in subset if r.race_date.year in TEST_YEARS], key=lambda r: r.race_date)
        summary = {"training_races": len(train), "training_starters": sum(r.starters for r in train),
                   "training_nonclassified": sum(r.nonclassified for r in train),
                   "training_ids": [r.race_id for r in train], "training_sha256": cohort_fingerprint(train)}
        if len(train) < MIN_HISTORY_RACES:
            families[family] = dict(summary, status="INSUFFICIENT_TRAINING", withheld_test_races=len(test))
            continue
        family_report = []
        for r in test:
            target = RaceContext.model_validate(r.model_dump(include=set(RaceContext.model_fields)))
            dist = forecasts(train, target, r.starters)
            family_report.append({
                "race_id": r.race_id, "date": r.race_date.isoformat(), "family": family,
                "starters": r.starters, "actual_nonclassified": r.nonclassified,
                "training_sha256": summary["training_sha256"],
                "models": {m: score(d, r.nonclassified) for m, d in dist.items()},
            })
        report.extend(family_report)
        families[family] = dict(summary, status="SCORED" if test else "NO_TEST_DATA", **summarize(family_report))
    return {
        "validation": "FIXED_RETROSPECTIVE_HOLDOUT_COUNT_ONLY",
        "design": archive.design,
        "train_years": [2014, 2020], "test_years": [2021, 2026],
        "parameters": {"half_life_years": 5, "pooling_strength": 4},
        "source_kind": archive.races[0].source_kind,
        "archive_races": len(archive.races),
        "archive_starters": sum(r.starters for r in archive.races),
        "archive_nonclassified": sum(r.nonclassified for r in archive.races),
        "families": families, "overall": summarize(report), "races": report,
        "exclusions": [e.model_dump(mode="json") for e in archive.exclusions],
        "promotion": "NONE",
        "limitations": [
            "Public results known retrospectively; no blind or prospective experiment.",
            "Conditioned on actual starters; no individual pre-race Q or P5 tested.",
            "Race-day non-classification target excludes identified later administrative sanctions.",
            "Small sample of two fixed race families; no significance or generalization claimed.",
            "No odds, no external opinion, no tuning on the held-out outcomes.",
        ],
    }
