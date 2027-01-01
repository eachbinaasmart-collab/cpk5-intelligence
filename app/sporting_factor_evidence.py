"""Private descriptive sporting factors, never calibrated probabilities or effects.

The caller must supply DeclaredRace objects reconstructed from authenticated
archives. Only observed outcomes are described, not causal driver/shoe effects.
"""
from collections import Counter
from dataclasses import asdict
import math
import re

from app.ric_history import LOOKBACK, _validate_history
from app.sporting_foundation import comparable, runner_context
from app.sporting_effects import valid_gain_band
from app.quinte_cohort import ORDINARY, QUINTE_PLUS


def _same_fields(a, b, fields):
    return all(getattr(a, k) not in (None, "INCONNU")
               and getattr(a, k) == getattr(b, k) for k in fields)


def _outcome(h, horse):
    if horse in h.incidents:
        return {"rank": None, "top5": False, "incident": True}
    rank = 1
    for group in h.finish_groups:
        if horse in group:
            return {"rank": rank, "top5": True if rank + len(group) - 1 <= 5
                    else False if rank > 5 else None, "incident": False}
        rank += len(group)
    raise ValueError("Identité absente du résultat réconcilié.")


def _summary(observations):
    known = [o for o in observations if o["top5"] is not None]
    n = len(known)
    k = sum(o["top5"] for o in known)
    # Wilson interval is a descriptive reference only (not independent sampling
    # in racing data, and not a predictive confidence interval).
    interval = None
    if n:
        p = k / n
        z = 1.96
        den = 1 + z*z/n
        mid = (p + z*z/(2*n))/den
        span = z*math.sqrt(p*(1-p)/n + z*z/(4*n*n))/den
        interval = [max(0., mid-span), min(1., mid+span)]
    return {"status": "OBSERVED_NOT_CALIBRATED" if observations else "UNKNOWN_NO_EVIDENCE",
            "starts": len(observations), "starts_by_population": dict(Counter(o["population"] for o in observations)), "top5_known": n,
            "top5_count": k if n else None, "top5_observed_fraction": k/n if n else None,
            "top5_ambiguous": len(observations)-n,
            "incident_count": sum(o["incident"] for o in observations) if observations else None,
            "wilson_reference_not_predictive": interval,
            "observations": observations, "learned_effect": None}


def factor_evidence(prepared, target_context, target_gain_band, rows, *, as_of):
    if (as_of.utcoffset() is None or not prepared.archived_at <= as_of < prepared.scheduled_start
            or prepared.captured_at > as_of):
        raise ValueError("Coupure pré-course invalide.")
    if prepared.discipline != "ATTELE":
        return {"status": "ABSTENTION_UNSUPPORTED_DISCIPLINE", "public_p5": None}
    seen = set()
    eligible = []
    rejected = Counter()
    for r in rows:
        h = r.history
        _validate_history(h)
        if h.race_id in seen:
            raise ValueError("Course dupliquée.")
        seen.add(h.race_id)
        if r.quinte_status not in (ORDINARY, QUINTE_PLUS):
            rejected["unverified_population"] += 1
        elif h.race_id == prepared.race_id or h.available_at >= as_of:
            rejected["late_or_target"] += 1
        elif as_of-h.event_at > LOOKBACK:
            rejected["old"] += 1
        elif (r.declared_at.utcoffset() is None or r.declared_at >= h.event_at
              or len(h.snapshot_refs) != 4 or len(set(h.snapshot_refs)) != 4
              or not r.source_hashes or len(r.source_hashes) != 4
              or any(not isinstance(v, str) or not re.fullmatch(r"[a-f0-9]{64}", v) for v in r.source_hashes)
              or r.declaration_ref != "d1:" + h.snapshot_refs[1] + ":" + r.source_hashes[1]):
            rejected["unverified_declaration"] += 1
        elif set(r.runners) != {v for group in h.finish_groups for v in group} | set(h.incidents):
            raise ValueError("Roster historique divergent.")
        else:
            eligible.append(r)
    raw = {r["numPmu"]: r for r in prepared.raw_starters}
    starters = {n: horse for n, horse, status in prepared.roster if status == "PARTANT"}
    output = []
    for n, horse in sorted(starters.items()):
        f = runner_context(raw[n], start=target_context.start)
        driver = raw[n].get("driver")
        driver = driver.strip() if isinstance(driver, str) and driver.strip() else None
        factors = {k: [] for k in ("history", "course", "class", "shoeing", "driver", "position", "incidents")}
        pairs = []
        for r in eligible:
            if horse not in r.runners:
                continue
            h = r.history
            obs = {"race_id": h.race_id, "event_at": h.event_at.isoformat(),
                   "available_at": h.available_at.isoformat(), "population": r.quinte_status,
                   "snapshot_refs": list(h.snapshot_refs), "source_hashes": list(r.source_hashes),
                   "declaration_ref": r.declaration_ref,
                   "context": asdict(r.context), "gain_band": r.gain_band,
                   **_outcome(h, horse)}
            factors["history"].append(obs)
            exact_course = _same_fields(target_context, r.context, ("track", "layout", "start", "distance"))
            exact_class = (_same_fields(target_context, r.context, ("grade", "condition_age", "sex"))
                           and valid_gain_band(target_gain_band) and valid_gain_band(r.gain_band)
                           and target_gain_band == r.gain_band)
            if exact_course:
                factors["course"].append(obs)
            if exact_class:
                factors["class"].append(obs)
            if exact_course and exact_class and comparable(target_context, r.context):
                factors["incidents"].append(obs)
                attrs = r.runners[horse]
                if f["shoeing"] is not None and attrs.get("shoeing") == f["shoeing"]:
                    factors["shoeing"].append(obs)
                if driver is not None and attrs.get("driver") == driver:
                    factors["driver"].append(obs)
                if f["position"] is not None and attrs.get("position") == f["position"]:
                    factors["position"].append(obs)
            # No ranking comparison against a disqualified/abandoned horse.
            if obs["rank"] is not None:
                for rival_n, rival in sorted(starters.items()):
                    if rival == horse or rival not in r.runners:
                        continue
                    rival_rank = _outcome(h, rival)["rank"]
                    if rival_rank is not None:
                        pairs.append({**obs, "rival_number": rival_n, "rival_rank": rival_rank,
                                      "comparison": "AHEAD" if obs["rank"] < rival_rank else
                                      "BEHIND" if obs["rank"] > rival_rank else "TIED",
                                      "exact_course": exact_course, "exact_class": exact_class})
        output.append({"number": n, "horse_id": horse, "declared": {**f, "driver": driver},
                       "factors": {k: _summary(v) for k, v in factors.items()},
                       "confrontations": {"status": "OBSERVED_NOT_CALIBRATED" if pairs else "UNKNOWN_NO_EVIDENCE",
                                          "observations": pairs, "learned_effect": None},
                       "rhythm": {"status": "UNKNOWN_NO_MEASURED_PACE", "learned_effect": None},
                       "arrival_proximity": {"status": "UNKNOWN_NO_VALIDATED_PROSPECTIVE_EFFECT", "learned_effect": None}})
    coverage = {k: sum(bool(r["factors"][k]["starts"]) for r in output)
                for k in ("history", "course", "class", "shoeing", "driver", "position", "incidents")}
    coverage["confrontations"] = sum(bool(r["confrontations"]["observations"]) for r in output)
    coverage["rhythm"] = coverage["arrival_proximity"] = 0
    return {"status": "RESEARCH_DESCRIPTIVE_NOT_CALIBRATED", "as_of": as_of.isoformat(),
            "target_source_hashes": list(prepared.source_hashes),
            "target_context": asdict(target_context), "target_gain_band": target_gain_band,
            "starter_count": len(output), "covered_starters_by_factor": coverage,
            "eligible_races": len(eligible), "excluded": dict(rejected), "runners": output,
            "public_p5": None, "selection": None,
            "warning": "Associations descriptives uniquement; pas d'effet causal ni de P5. "
                       "Intervalles Wilson indicatifs, non ajustés à la dépendance des courses."}
