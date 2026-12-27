"""CPK5 expérimental. Les scores décrivent uniquement la musique PMU."""
import numpy as np

from app.pmu_history import read_history
from app.probabilities import top5_probabilities

VERSION = "sport-music-0.2"
DISCIPLINES = {
    "ATTELE": "a", "TROT_ATTELE": "a", "MONTE": "m", "TROT_MONTE": "m",
    "PLAT": "p", "HAIE": "h", "HAIES": "h", "STEEPLE": "s",
    "STEEPLECHASE": "s", "STEEPLE_CHASE": "s", "CROSS": "c",
    "CROSS_COUNTRY": "c", "OBSTACLE": "hsc",
}
HISTORY_FIELDS = ("musique", "indicateurInedit", "nombreCourses", "nombreVictoires", "nombrePlaces")
SIMULATIONS = 20000
SEED = 42
TEMPERATURE = 18.0


def _profile(runner, allowed, prior_runs):
    history = read_history({k: runner.get(k) for k in HISTORY_FIELDS})
    row = dict(number=runner["numPmu"], name=runner["nom"].strip(), status=history["status"],
               score=None, provisional_score=None, p5_model_pct=None, block=None, selected=False,
               eligible_e=False, eligible_f=False)
    if runner["statut"] == "NON_PARTANT":
        row["status"] = "NON_PARTANT"
        return row
    if history["status"] not in ("PARSED", "MISSING"):
        return row
    observed = [r for r in history["runs"] if r["discipline"] in allowed][:10]
    archived = [r for r in prior_runs if r["discipline"] in allowed][:10]
    row["history_source"] = "MUSIC"
    # Ne jamais additionner une musique sans dates à des résultats potentiellement identiques.
    if len(observed) < 3 and len(archived) > len(observed):
        prefix = [(r["discipline"], r["code"]) for r in archived[:len(observed)]]
        starts = runner.get("nombreCourses")
        if (prefix == [(r["discipline"], r["code"]) for r in observed]
                and runner.get("indicateurInedit") is not True
                and (starts is None or (type(starts) is int and starts >= len(archived)))):
            observed = archived
            row["history_source"] = "ARCHIVE"
            row["archive_races"] = [r["race_key"] for r in archived]
        else:
            row["archive_conflict"] = True
    codes = [r["code"] for r in observed]
    n = len(codes)
    row.update(matching_runs=n, codes=codes)
    if not n:
        if history["status"] == "PARSED":
            row["status"] = "INSUFFICIENT_HISTORY"
        return row

    points = [(10 - int(c)) / 9 if c in "123456789" else 0 for c in codes]
    weights = [0.8 ** i for i in range(n)]
    form = sum(v * w for v, w in zip(points, weights)) / sum(weights)
    hits = sum(c in "12345" for c in codes)
    incidents = sum(c in "DATJ" for c in codes)
    consistency = hits / n
    reliability = 1 - incidents / n
    score = 100 * (0.45 * form + 0.35 * consistency + 0.20 * reliability)
    row.update(form=round(form, 5), top5_count=hits, consistency=round(consistency, 5),
               reliability=round(reliability, 5), incidents=incidents,
               dq_count=codes.count("D"), dq_rate=round(codes.count("D") / n, 5))
    if n < 3:
        row.update(status="INSUFFICIENT_HISTORY", observed_score=round(score, 6))
        return row
    # Un échec récent ne suffit pas. Exiger un précédent Top 5 plus ancien.
    prior = [v for c, v in zip(codes[2:], points[2:]) if c in "12345"]
    recent = max(points[0], sum(points[:2]) / 2)
    rebound = max(0.0, max(prior, default=0.0) - recent)
    stable = consistency >= 0.5 and reliability >= 0.75
    recovery = (any(c not in "12345" for c in codes[:2]) and rebound > 0
                and reliability >= 0.5)
    row.update(status="SCORED", score=round(score, 6),
               rebound=round(rebound, 5), eligible_f=stable, eligible_e=recovery)
    return row


def _coverage(starters):
    """Réduire les scores courts vers les autres partants, sans auto-inclusion."""
    peers = [r for r in starters if r.get("matching_runs", 0)]
    short = [r for r in peers if r["score"] is None]
    provisional = 0
    for row in short:
        others = [r for r in peers if r is not row]
        if len(others) < 2:
            continue
        baseline = sum(r["score"] if r["score"] is not None else r["observed_score"]
                       for r in others) / len(others)
        n = row["matching_runs"]
        weight = n / (n + 2)
        row.update(provisional_score=round(weight * row["observed_score"] + (1 - weight) * baseline, 6),
                   peer_count=len(others), peer_mean=round(baseline, 6), own_weight=round(weight, 6))
        provisional += 1
    strict = len(peers) - len(short)
    return {"strict": strict, "provisional": provisional, "assessed": strict + provisional,
            "unassessed": len(starters) - strict - provisional,
            "archive_used": sum(r.get("history_source") == "ARCHIVE" for r in starters)}


def analyze_sport(participants: list[dict], discipline: str, *, verified_history=None) -> dict:
    token = discipline.strip().upper().replace("É", "E").replace("-", "_").replace(" ", "_")
    if token not in DISCIPLINES:
        raise ValueError("Spécialité PMU absente ou non reconnue.")
    if not isinstance(participants, list) or not 1 <= len(participants) <= 100:
        raise ValueError("Liste de participants PMU invalide.")
    numbers, identities = set(), set()
    rows = []
    for runner in participants:
        if not isinstance(runner, dict) or runner.get("statut") not in ("PARTANT", "NON_PARTANT"):
            raise ValueError("Statut PMU inconnu, vérifier la liste des partants.")
        number, name, horse = runner.get("numPmu"), runner.get("nom"), runner.get("idCheval")
        if type(number) is not int or number < 1 or number in numbers:
            raise ValueError("Numéro PMU absent, invalide ou dupliqué.")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Nom PMU manquant.")
        if horse is not None:
            if type(horse) not in (str, int) or not str(horse).strip() or str(horse).strip() in identities:
                raise ValueError("Identifiant cheval invalide ou dupliqué.")
            identities.add(str(horse).strip())
        numbers.add(number)
        previous = (verified_history or {}).get(str(horse).strip(), []) if horse is not None else []
        rows.append(_profile(runner, DISCIPLINES[token], previous))
    rows.sort(key=lambda r: r["number"])
    starters = [r for r in rows if r["status"] != "NON_PARTANT"]
    coverage = _coverage(starters)
    scored = [r for r in starters if r["score"] is not None]
    reasons = []
    if len(starters) < 5:
        reasons.append("FEWER_THAN_FIVE_STARTERS")
    if len(scored) != len(starters):
        reasons.append("INCOMPLETE_FIELD")
    if not reasons:
        scores = np.array([r["score"] for r in scored])
        weights = np.exp((scores - scores.max()) / TEMPERATURE)
        probs = top5_probabilities(weights, SIMULATIONS, np.random.default_rng(SEED))
        for row, prob in zip(scored, probs):
            row["p5_model_pct"] = round(float(prob), 3)

    ranked = sorted(scored, key=lambda r: (-r["score"], -r["matching_runs"], r["number"]))
    robust = [r for r in ranked if r["eligible_f"]][:2]
    candidates = [r for r in ranked if r["eligible_e"] and r not in robust]
    recovery = sorted(candidates, key=lambda r: -(0.8 * r["score"] + 20 * r["rebound"]))[:3]
    if len(robust) < 2:
        reasons.append("INSUFFICIENT_F")
    if len(recovery) < 3:
        reasons.append("INSUFFICIENT_E")
    if not reasons:
        for row in robust + recovery:
            row.update(selected=True, block="F" if row in robust else "E")
    return {
        "version": VERSION, "experimental": True, "calibrated": False,
        "discipline": token, "matching_codes": DISCIPLINES[token],
        "coverage": coverage,
        "starters": len(starters), "scored": len(scored), "rows": rows,
        "simulation": {"seed": SEED, "draws": SIMULATIONS, "temperature": TEMPERATURE}
                      if any(r["p5_model_pct"] is not None for r in scored) else None,
        "status": "ABSTAIN" if reasons else "EXPERIMENTAL_SELECTION",
        "reasons": reasons,
        "ticket": [r["number"] for r in ranked if r["selected"]],
        "reserves": [r["number"] for r in ranked if not r["selected"]][:3] if not reasons else [],
    }
