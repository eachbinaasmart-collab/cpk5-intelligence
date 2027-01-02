"""Closed synthetic batch v1. Only this module's reserved experiment is supported.
Digest bindings detect inconsistent fixtures. They do not authenticate sources.
"""
from dataclasses import dataclass
from hashlib import sha256
from itertools import combinations
import json
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict

from ric_full_synthetic_lab import (
    CALIBRATION, HOLDOUT, LABELS, RISK, SCORE, TRAIN, Diagnostic, _estimate,
)

VERSION = "synthetic-race-balanced-bt-logit-v1"
MANIFEST = tuple((key, phase, i * 60 + 60) for i, (key, phase) in enumerate(
    [(k, "TRAIN") for k in TRAIN] + [(CALIBRATION[0], "CAL"), (HOLDOUT[0], "RESERVED")]))


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid", allow_inf_nan=False,
                              revalidate_instances="always")


class Proof(Frozen):
    source: Literal["SYNTHETIC_PRE", "SYNTHETIC_RESULT"]
    minute: int  # UTC on the reserved day
    digest: str


class Race(Frozen):
    key: str
    phase: Literal["TRAIN", "CAL", "RESERVED"]
    start: int
    roster: tuple[str, ...]
    # Identity, two comparison features, independent incident feature.
    features: tuple[tuple[str, float, float, float], ...]
    finish: tuple[str, ...]
    incidents: tuple[str, ...]
    pre: Proof
    result: Proof


class Batch(Frozen):
    version: Literal["synthetic-race-balanced-bt-logit-v1"]
    races: tuple[Race, ...]


def proof(key, source, minute, *data):
    payload = json.dumps((key, source, minute, data), allow_nan=False, separators=(",", ":"))
    return Proof(source=source, minute=minute, digest=sha256(payload.encode()).hexdigest())


def fixture():
    races = []
    for i, (key, phase, start) in enumerate(MANIFEST):
        order, incidents = (LABELS + (((3, 0, 5, 2, 1), (4,)), ((5, 3, 1, 4, 2), (0,))))[i]
        # Unequal field sizes exercise both weighting schemes.
        n = 6 + i % 2
        ids = tuple(f"SYN-{phase}-{j}" for j in range(n))
        features = tuple((h, *map(float, SCORE[j % 6]), float(RISK[j % 6])) for j, h in enumerate(ids))
        finish = tuple(ids[j] for j in order) + ids[6:]
        events = tuple(ids[j] for j in incidents)
        races.append(Race(key=key, phase=phase, start=start, roster=ids, features=features,
                          finish=finish, incidents=events,
                          pre=proof(key, "SYNTHETIC_PRE", start-5, ids, features),
                          result=proof(key, "SYNTHETIC_RESULT", start+5, finish, events)))
    return Batch(version=VERSION, races=tuple(races))


def _training(batch):
    races = Batch.model_validate(batch).races
    if tuple((r.key, r.phase, r.start) for r in races) != MANIFEST:
        raise ValueError("SPLIT_MISMATCH")
    owners = {}
    for r in races:
        ids = set(r.roster)
        if (len(ids) != len(r.roster) or len(ids) < 5
                or tuple(row[0] for row in r.features) != r.roster):
            raise ValueError("ROSTER_MISMATCH")
        for h in ids:
            if owners.setdefault(h, r.phase) != r.phase:
                raise ValueError("IDENTITY_LEAK")
            if h not in {f"SYN-{r.phase}-{j}" for j in range(7)}:
                raise ValueError("NOT_RESERVED")
        if sorted(r.finish + r.incidents) != sorted(r.roster):
            raise ValueError("CONTRADICTORY_OR_INCOMPLETE_LABELS")
        if (not 0 <= r.pre.minute < r.start < r.result.minute < r.start + 60
                or r.pre != proof(r.key, "SYNTHETIC_PRE", r.pre.minute, r.roster, r.features)
                or r.result != proof(r.key, "SYNTHETIC_RESULT", r.result.minute, r.finish, r.incidents)):
            raise ValueError("PROVENANCE")
    return tuple(r for r in races if r.phase == "TRAIN")


@dataclass(frozen=True)
class Report:
    pair: Diagnostic
    incident: Diagnostic
    location: tuple[float, ...]
    scale: tuple[float, ...]
    transform_keys: tuple[str, ...]
    short_fields: int
    calibration_loss: None = None
    holdout_loss: None = None


def _balanced(blocks):
    x, y, weights = [], [], []
    for block in blocks:
        for row, label in block:
            x.append(row)
            y.append(label)
            weights.append(1 / len(block))
    return _estimate(x, y, weights=weights)


def fit_batch(batch):
    train = _training(batch)
    # Pre-race standardization uses every TRAIN start, without label selection.
    # Average moments by race so a large roster cannot dominate the transform.
    arrays = [np.array([f[1:] for f in r.features]) for r in train]
    with np.errstate(over="raise", invalid="raise"):
        center = np.mean([a.mean(axis=0) for a in arrays], axis=0)
        scale = np.sqrt(np.mean([((a-center)**2).mean(axis=0) for a in arrays], axis=0))
    if np.any(scale <= 0):
        raise ValueError("NON_IDENTIFIABLE")
    pairs, starts = [], []
    for r, raw in zip(train, arrays):
        z = dict(zip(r.roster, (raw-center)/scale))
        starts.append([((1., z[h][2]), int(h in r.incidents)) for h in r.roster])
        # Short finishes provide only incident supervision in this experiment.
        if len(r.finish) < 5:
            continue
        rank = {h: i for i, h in enumerate(r.finish)}
        pairs.append([(z[a][:2]-z[b][:2], int(rank[a] < rank[b]))
                      for a, b in combinations(sorted(rank), 2)])
    if len(pairs) < 2:
        raise ValueError("INSUFFICIENT_FINISH_GROUPS")
    return Report(_balanced(pairs), _balanced(starts), tuple(center), tuple(scale),
                  tuple(r.key for r in train), len(train)-len(pairs))


if __name__ == "__main__":
    report = fit_batch(fixture())
    print(VERSION, report.pair.train_loss, report.incident.train_loss,
          "calibration and holdout losses unmeasured")
