"""Test-only experiment. No application imports, data loader, predictor or artifact.

Bradley-Terry uses log odds of a pairwise win conditional on both finishing.
Within-race differences cancel shared offsets. Pairs are dependent, so this
composite training loss cannot establish generalization or confidence bounds.
Incident log odds have a separate intercept and covariate on all starts.
Neither parameterization is a Gaussian latent score.
"""
from dataclasses import dataclass
from itertools import combinations

import numpy as np

VERSION = "synthetic-bt-incident-logit-v1"
RIDGE = 0.05  # Fixed numerical penalty on mean loss, including incident intercept.
TRAIN = tuple(f"1900-01-01/SYNTHETIC/TRAIN/{n}" for n in range(4))
CALIBRATION = ("1900-01-01/SYNTHETIC/CAL/0",)
HOLDOUT = ("1900-01-01/SYNTHETIC/RESERVED/0",)

# Artificial covariates in fixed runner order, independent of finish labels.
SCORE = ((-2, 1), (-1, -1), (0, 1), (1, -1), (2, 1), (0, -1))
RISK = (-1, 2, -2, 0, 1, -1)
# Ordered finishers and explicit incident indices. No tied or censored labels.
LABELS = (((4, 2, 3, 5, 0), (1,)),
          ((2, 3, 5, 0, 1), (4,)),
          ((4, 3, 2, 0), (1, 5)),
          ((4, 2, 5, 1, 0), (3,)))


@dataclass(frozen=True)
class Diagnostic:
    coefficients: tuple[float, ...]
    train_loss: float
    uniform_loss: float
    observations: int


def _estimate(rows, labels, penalty=RIDGE, *, weights=None):
    """Minimize mean binary log loss plus penalty * ||beta||² / 2.

    Gradient descent uses the weighted logistic curvature bound X'WX/4.
    Reject rank defects before regularization can conceal them.
    """
    x = np.asarray(rows, dtype=float)
    y = np.asarray(labels, dtype=float)
    if (x.ndim != 2 or not x.size or y.shape != (len(x),)
            or not np.isfinite(x).all() or set(y.tolist()) != {0., 1.}
            or not np.isfinite(penalty) or penalty <= 0):
        raise ValueError("INVALID_SYNTHETIC_DESIGN")
    w = np.ones(len(y)) if weights is None else np.asarray(weights, dtype=float)
    if w.shape != y.shape or not np.isfinite(w.sum()) or np.any(w <= 0):
        raise ValueError("INVALID_WEIGHTS")
    w = w / w.sum()
    singular = np.linalg.svd(x * np.sqrt(w[:, None]), compute_uv=False)
    if np.count_nonzero(singular > singular[0] * 1e-10) != x.shape[1]:
        raise ValueError("NON_IDENTIFIABLE")
    beta = np.zeros(x.shape[1])
    curvature = singular[0] ** 2 / 4 + penalty
    for _ in range(10000):
        z = x @ beta
        residual = np.exp(-np.logaddexp(0., -z)) - y
        gradient = x.T @ (w * residual) + penalty * beta
        if np.linalg.norm(gradient) < 1e-10:
            break
        beta -= gradient / curvature
    else:
        raise ValueError("NO_CONVERGENCE")
    loss = w @ np.logaddexp(0., (1 - 2*y) * z)
    if not np.isfinite(loss) or not np.isfinite(beta).all():
        raise ValueError("NONFINITE_FIT")
    return Diagnostic(tuple(map(float, beta)), float(loss), float(np.log(2)), len(y))


def experiment(train=TRAIN, calibration=CALIBRATION, holdout=HOLDOUT):
    """Only built-in training labels are accessible. Other partitions are IDs only."""
    if (train, calibration, holdout) != (TRAIN, CALIBRATION, HOLDOUT):
        raise ValueError("RESERVED_SPLIT_REQUIRED")
    pairs, wins, starts, incidents = [], [], [], []
    for order, events in LABELS:
        if sorted(order + events) != list(range(len(SCORE))):
            raise ValueError("INVALID_FIXTURE_ROSTER")
        for i, risk in enumerate(RISK):
            starts.append((1, risk))
            incidents.append(int(i in events))
        for i, j in combinations(sorted(order), 2):
            pairs.append(np.subtract(SCORE[i], SCORE[j]))
            wins.append(int(order.index(i) < order.index(j)))
    return _estimate(pairs, wins), _estimate(starts, incidents)


if __name__ == "__main__":
    print(VERSION)
    for name, result in zip(("pairwise", "incident"), experiment()):
        print(name, result.observations, result.train_loss, result.uniform_loss)
