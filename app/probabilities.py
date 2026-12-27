"""Simulation commune aux moteurs P5."""
import numpy as np


def top5_probabilities(weights, simulations, rng):
    weights = np.asarray(weights, dtype=float)
    weights = np.maximum(weights, 1e-9)
    counts = np.zeros(len(weights), dtype=np.int64)

    # Simulation Plackett-Luce par course complète.
    for start in range(0, simulations, 2000):
        batch = min(2000, simulations - start)
        u = np.clip(rng.random((batch, len(weights))), 1e-12, 1)
        keys = -np.log(u) / weights
        order = np.argsort(keys, axis=1)
        top = order[:, :min(5, len(weights))]
        counts += np.bincount(top.ravel(), minlength=len(weights))

    # Sous Plackett-Luce, des poids identiques sont échangeables.
    probabilities = counts / simulations * 100
    for weight in np.unique(weights):
        mask = weights == weight
        probabilities[mask] = probabilities[mask].mean()
    return probabilities
