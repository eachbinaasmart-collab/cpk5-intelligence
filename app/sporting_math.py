"""CPK5 — hypotheses mathematiques experimentales, sans dependance externe.
Les probabilites P5 sont des probabilites marginales exactes Plackett-Luce.
Seul le coefficient du rendement de distance est mis a jour par le resultat.
Ne jamais: apprendre avec le resultat d'une course puis la compter comme test hors echantillon.
Le score sportif, la classification E/F et les donnees pre-course sont des entrees.
"""
from __future__ import annotations
import math
from dataclasses import dataclass
from itertools import combinations
from typing import Sequence

@dataclass(frozen=True)
class Runner:
    number: int
    score_without_handicap: float
    handicap_m: int
    eligible_e: bool
    eligible_f: bool

def _validate(runners: Sequence[Runner], k: int) -> None:
    if not isinstance(k, int) or not 1 <= k <= min(5, len(runners)) or len(runners) > 22:
        raise ValueError("Enumeration exacte: 1 <= k <= nombre de partants <= 22.")
    if len({r.number for r in runners}) != len(runners):
        raise ValueError("Numeros en double.")
    if any(type(r.number) is not int or r.number <= 0 or type(r.handicap_m) is not int or r.handicap_m not in (0, 25, 50) or not math.isfinite(r.score_without_handicap) or not 0 <= r.score_without_handicap <= 100 for r in runners):
        raise ValueError("Donnees sportives invalides.")

def weights(runners: Sequence[Runner], gamma: float, temperature: float = 18.0) -> list[float]:
    if not math.isfinite(gamma) or gamma < 0 or not math.isfinite(temperature) or temperature <= 0:
        raise ValueError("gamma >= 0 et temperature > 0 requis.")
    if not runners:
        raise ValueError("Aucun partant.")
    logs = [r.score_without_handicap / temperature - gamma * r.handicap_m / 25 for r in runners]
    high = max(logs)
    return [math.exp(log - high) for log in logs]

def pl_distribution(runners: Sequence[Runner], gamma: float, k: int = 5,
                    temperature: float = 18.0, target: Sequence[int] | None = None) -> dict:
    """DP par sous-ensembles; les P5 sont en [0,1]. Rang sans remise."""
    _validate(runners, k)
    w = weights(runners, gamma, temperature)
    n = len(w)
    total = sum(w)
    front = [r.handicap_m == 0 for r in runners]
    dp = {0: (1.0, 0.0, 0)}
    for _ in range(k):
        nxt = {}
        for mask, (prob, used, count_front) in dp.items():
            rem = total - used
            if rem <= 0:
                raise ValueError("Poids numeriques degenerees.")
            for i, wi in enumerate(w):
                bit = 1 << i
                if mask & bit:
                    continue
                mask2 = mask | bit
                p2 = prob * wi / rem
                if mask2 in nxt:
                    p0, u0, c0 = nxt[mask2]
                    nxt[mask2] = (p0 + p2, u0, c0)
                else:
                    nxt[mask2] = (p2, used + wi, count_front + int(front[i]))
        dp = nxt
    p5 = {r.number: 0.0 for r in runners}
    mass = [0.0] * (k + 1)
    for mask, (p, _, nf) in dp.items():
        mass[nf] += p
        for i, r in enumerate(runners):
            if mask & (1 << i):
                p5[r.number] += p
    out = {"p5": p5, "front_count": mass, "expected_front": sum(i*p for i,p in enumerate(mass))}
    if target is not None:
        if len(set(target)) != k or len(target) != k or not set(target) <= set(p5):
            raise ValueError("Top k officiel invalide.")
        m = sum(1 << i for i,r in enumerate(runners) if r.number in target)
        out["target_set_probability"] = dp.get(m, (0.0, 0.0, 0))[0]
    return out

def normalize(values: Sequence[float]) -> list[float]:
    if any(v < 0 or not math.isfinite(v) for v in values):
        raise ValueError("Masse negative ou non finie.")
    total = math.fsum(values)
    if not total > 0:
        raise ValueError("Masse nulle.")
    return [v / total for v in values]

def gaussian_grid_prior(grid: Sequence[float], centre: float, sigma: float) -> list[float]:
    """A priori gaussien tronque a gamma >= 0 sur une grille choisie avant le depart."""
    if not grid or any(g < 0 or not math.isfinite(g) for g in grid) or not math.isfinite(centre) or not math.isfinite(sigma) or sigma <= 0:
        raise ValueError("Grille ou sigma invalide.")
    return normalize([math.exp(-0.5*((g-centre)/sigma)**2) for g in grid])

def bayes_update(runners: Sequence[Runner], grid: Sequence[float], prior: Sequence[float],
                 actual_top: Sequence[int], temperature: float = 18.0) -> dict:
    """Mise a jour POST-COURSE par P(K observe | gamma).
    Utiliser exclusivement le score sans recul fige avant course.
    Les epreuves sans 2 eche lons utiles n'informent pas gamma.
    """
    k = len(actual_top)
    _validate(runners,k)
    if len(grid) != len(prior) or not grid or any(g < 0 or not math.isfinite(g) for g in grid):
        raise ValueError("Grille/prior incompatibles.")
    prior = normalize(prior)
    by_number = {r.number:r for r in runners}
    if len(set(actual_top)) != k or not set(actual_top) <= set(by_number):
        raise ValueError("Arrivee officielle invalide.")
    if not any(r.handicap_m==0 for r in runners) or not any(r.handicap_m>0 for r in runners):
        return {"posterior":prior,"updated":False,"reason":"Un seul echelon informatif absent."}
    observed_front = sum(by_number[n].handicap_m==0 for n in actual_top)
    likelihood = [pl_distribution(runners,g,k,temperature)["front_count"][observed_front] for g in grid]
    posterior = normalize([p*l for p,l in zip(prior, likelihood)])
    return {"posterior":posterior,"updated":True,"observed_front":observed_front,
            "likelihood":likelihood,"prior_mean":sum(g*p for g,p in zip(grid,prior)),
            "posterior_mean":sum(g*p for g,p in zip(grid,posterior))}

def predict_mixture(runners: Sequence[Runner], grid: Sequence[float], distribution: Sequence[float],
                    k: int = 5, temperature: float = 18.0) -> dict:
    """Prevision: appeler avec le posterior issu uniquement de courses anterieures."""
    if len(grid)!=len(distribution) or not grid:
        raise ValueError("Grille/distribution incompatibles.")
    distribution = normalize(distribution)
    if any(g < 0 or not math.isfinite(g) for g in grid):
        raise ValueError("Grille invalide.")
    if len({r.handicap_m for r in runners}) == 1:
        return pl_distribution(runners, 0, k, temperature)
    p5 = {r.number:0.0 for r in runners}
    mass = [0.0]*(k+1)
    for g, mass_g in zip(grid,distribution):
        if mass_g == 0:
            continue
        d = pl_distribution(runners,g,k,temperature)
        for n,p in d["p5"].items():
            p5[n] += mass_g*p
        for j,p in enumerate(d["front_count"]):
            mass[j] += mass_g*p
    return {"p5":p5,"front_count":mass,"expected_front":sum(i*p for i,p in enumerate(mass))}

def optimize_ef(runners: Sequence[Runner], p5: dict[int,float], min_front: int = 2) -> dict:
    """Exactement 3 E et 2 F distincts. Maximiser le nombre espere de chevaux trouves."""
    _validate(runners,5)
    if not 0<=min_front<=5 or set(p5)!={r.number for r in runners} or any(
            not math.isfinite(p) or not 0<=p<=1+1e-9 for p in p5.values()):
        raise ValueError("P5 ou contrainte invalide.")
    if abs(sum(p5.values())-5)>1e-6:
        raise ValueError("La somme des P5 doit etre 5.")
    runners = sorted(runners,key=lambda r:r.number)
    es=[r for r in runners if r.eligible_e]
    fs=[r for r in runners if r.eligible_f]
    best=None
    for e in combinations(es,3):
        enum={r.number for r in e}
        for f in combinations(fs,2):
            if any(r.number in enum for r in f):
                continue
            joint=e+f
            if sum(r.handicap_m==0 for r in joint)<min_front:
                continue
            value=math.fsum(p5[r.number] for r in joint)
            tie=(tuple(r.number for r in e),tuple(r.number for r in f))
            if best is None or value>best[0]+1e-12 or (abs(value-best[0])<=1e-12 and tie<best[1]):
                best=(value,tie,joint)
    if best is None:
        return {"status":"ABSTENTION","reason":"Aucun ticket 3E+2F admissible avec les contraintes."}
    value,(e,f),joint=best
    return {"status":"OK","E":list(e),"F":list(f),
            "priority":[r.number for r in sorted(joint,key=lambda r:(-p5[r.number],r.number))],
            "expected_hits":value}

def brier(p5: dict[int,float], actual_top: Sequence[int]) -> float:
    actual=set(actual_top)
    if not p5 or not actual <= set(p5) or len(actual)!=len(actual_top) or len(actual) != 5:
        raise ValueError("Resultat incompatible avec les previsions.")
    if any(not math.isfinite(p) or not 0<=p<=1+1e-9 for p in p5.values()):
        raise ValueError("Probabilites invalides.")
    return math.fsum((p-float(n in actual))**2 for n,p in p5.items())/len(p5)

