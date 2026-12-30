"""Reviewed individual outcome labels and an exchangeable reference.

This is NOT a sporting backtest. No feature table or pre-race individual
probabilities are supplied; horse numbers have meaning only within a race.
The reference is conditional on the actual field size, uses the frozen
count distribution, and treats the starters as exchangeable.
"""
from __future__ import annotations

from math import fsum, log
from statistics import mean
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator

from app.ric_holdout import (DESIGNS, MODELS, TEST_YEARS, TRAIN_YEARS,
                             HoldoutArchive, forecasts, cohort_fingerprint)
from app.ric_risk import MIN_HISTORY_RACES, RaceContext, Strict

Number = Annotated[int, Field(ge=1, le=60, strict=True)]


class RunnerLabel(Strict):
    number: Number
    # Null means an explicitly documented non-classification, NOT unknown.
    rank: Number | None


class RaceLabels(Strict):
    race_id: str = Field(min_length=1)
    nonstarters: list[Number]
    runners: list[RunnerLabel] = Field(min_length=1, max_length=60)

    @model_validator(mode="after")
    def verify_labels(self):
        nums = [r.number for r in self.runners] + self.nonstarters
        if len(set(nums)) != len(nums):
            raise ValueError("Duplicate runner or nonstarter.")
        # First archive contains strict, untied rankings only. A tie/unknown
        # classification must not be imputed as a rank or incident.
        ranks = sorted(r.rank for r in self.runners if r.rank is not None)
        if ranks != list(range(1, len(ranks)+1)):
            raise ValueError("Incomplete, tied, or contradictory ranking.")
        return self


class LabelArchive(Strict):
    design: Literal["HANDICAPS_FR"]
    races: list[RaceLabels] = Field(min_length=1)

    @model_validator(mode="after")
    def unique(self):
        if len({r.race_id for r in self.races}) != len(self.races):
            raise ValueError("Duplicate result IDs.")
        return self


def exchangeable_probabilities(dist):
    """E[K]/n and E[min(5,n-K)]/n, exact given the count PMF."""
    dist = np.asarray(dist, dtype=float)
    if (dist.ndim != 1 or not 2 <= len(dist) <= 61
            or not np.isfinite(dist).all() or np.any(dist < 0)
            or abs(fsum(dist)-1) > 1e-9):
        raise ValueError("Invalid count distribution.")
    n = len(dist)-1
    k = np.arange(n+1)
    q = float(dist @ k / n)
    p5 = float(dist @ np.minimum(5, n-k) / n)
    if not -1e-12 <= q <= 1+1e-12 or not -1e-12 <= p5 <= 1-q+1e-12:
        raise ArithmeticError("Incoherent individual probabilities.")
    return {"q": min(1., max(0., q)), "p5": min(1., max(0., p5))}


def binary_scores(p, ys):
    return {"brier": mean((p-y)**2 for y in ys),
            "log_loss": mean(-log(max(1e-12, p if y else 1-p)) for y in ys),
            "predicted_rate": p, "observed_rate": mean(ys)}


def label_holdout(archive: HoldoutArchive, labels: LabelArchive):
    if archive.design != labels.design:
        raise ValueError("Archive and label design mismatch.")
    by_id = {r.race_id: r for r in labels.races}
    if set(by_id) != {r.race_id for r in archive.races}:
        raise ValueError("Label coverage must match the reviewed archive.")
    for r in archive.races:
        runners = by_id[r.race_id].runners
        if len(runners) != r.starters or sum(x.rank is None for x in runners) != r.nonclassified:
            raise ValueError("Individual outcomes disagree with reviewed race counts.")

    reports = []
    for family in DESIGNS[archive.design]:
        cohort = [r for r in archive.races if r.race_family == family]
        train = sorted([r for r in cohort if r.race_date.year in TRAIN_YEARS], key=lambda r: r.race_date)
        if len(train) < MIN_HISTORY_RACES:
            continue
        for r in sorted([r for r in cohort if r.race_date.year in TEST_YEARS], key=lambda r: r.race_date):
            target = RaceContext.model_validate(r.model_dump(include=set(RaceContext.model_fields)))
            # Forecast with identifiers, dates, training outcomes and field
            # size only. No individual labels or target count enter this call.
            probabilities = {m: exchangeable_probabilities(d)
                             for m, d in forecasts(train, target, r.starters).items()}
            ys = by_id[r.race_id].runners
            targets = {"q": [int(x.rank is None) for x in ys],
                       "p5": [int(x.rank is not None and x.rank <= 5) for x in ys]}
            reports.append({"race_id": r.race_id, "family": family,
                            "starters": r.starters,
                            "training_sha256": cohort_fingerprint(train),
                            "probabilities": probabilities,
                            "scores": {m: {t: binary_scores(probabilities[m][t], y)
                                           for t, y in targets.items()} for m in MODELS}})
    def summarize(rows):
        return {"races": len(rows), "starts": sum(r["starters"] for r in rows),
                "models": {m: {t: {k: mean(r["scores"][m][t][k] for r in rows)
                                    for k in ("brier", "log_loss", "predicted_rate", "observed_rate")}
                               for t in ("q", "p5")} for m in MODELS} if rows else {}}
    return {"validation": "EXCHANGEABLE_REFERENCE_ONLY",
            "weighting": "EQUAL_RACE_WEIGHT",
            "archive_races": len(archive.races),
            "archive_starts": sum(r.starters for r in archive.races),
            "overall": summarize(reports),
            "families": {f: summarize([r for r in reports if r["family"] == f])
                         for f in DESIGNS[archive.design]},
            "races": reports, "promotion": "NONE",
            "limitations": ["No individual sporting predictors; no discrimination tested.",
                            "No E3+F2 or joint selection assessed.",
                            "Outcome labels are retrospective; actual field size is known.",
                            "No tuning on the test outcomes."]}
