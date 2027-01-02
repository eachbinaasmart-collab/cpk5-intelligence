"""Private descriptive sporting factors, never calibrated probabilities or effects.

The caller must supply DeclaredRace objects reconstructed from authenticated
archives. Only observed outcomes are described, not causal driver/shoe effects.
"""
from collections import Counter
from dataclasses import asdict
from datetime import date
import math
import re

from app.ric_history import LOOKBACK, _validate_history
from app.sporting_foundation import comparable, runner_context
from app.sporting_effects import valid_gain_band
from app.quinte_cohort import ORDINARY, QUINTE_PLUS


def _same_fields(a, b, fields):
    return all(getattr(a, k) not in (None, "INCONNU")
               and getattr(a, k) == getattr(b, k) for k in fields)


# Provisional, descriptive screening thresholds. Never used as model weights.
NEAR_CLASS_POLICY = {
    "version": "near-class-descriptive-v1",
    "max_relative_gain_endpoint_gap": 0.05,
    "min_age_cohort_jaccard": 2/3,
    "learned_weights": None,
    "requires_known_equal_start_for_confirmation": True,
}


def _age_set(label):
    """Parse only canonical closed age domains produced by course_context."""
    if not isinstance(label, str):
        return None
    if re.fullmatch(r"[0-9]+ à [0-9]+", label):
        lo, hi = map(int, label.split(" à "))
        if not 1 <= lo <= hi <= 30:
            return None
        return set(range(lo, hi+1))
    if re.fullmatch(r"[0-9]+(?:,[0-9]+)*", label):
        values = set(map(int, label.split(",")))
        return values if all(1 <= v <= 30 for v in values) else None
    return None


def near_class_evidence(target, previous, target_band, previous_band, *,
                        target_date, historical_date):
    """Compare closed age cohorts and explicit gain endpoints, not prize money.

    Dates are official programme dates (not the date data was collected).
    Missing start evidence is a candidate only, never confirmed support.
    Other eligibility clauses are not modelled by this descriptive screen.
    """
    if not _same_fields(target, previous, ("track", "layout", "distance", "grade", "sex")):
        return None
    known_start = {"VOLTE", "AUTOSTART"}
    if target.start in known_start and previous.start in known_start and target.start != previous.start:
        return None
    if not valid_gain_band(target_band) or not valid_gain_band(previous_band):
        return None
    target_ages, previous_ages = _age_set(target.condition_age), _age_set(previous.condition_age)
    if target_ages is None or previous_ages is None:
        return None
    try:
        target_day = date.fromisoformat(target_date)
        historical_day = date.fromisoformat(historical_date)
    except (ValueError, TypeError):
        return None
    if historical_day >= target_day:
        return None
    year_delta = target_day.year-historical_day.year
    # A horse's racing age increases on 1 January; never fill gaps in age lists.
    normalized = {a+year_delta for a in previous_ages}
    overlap = len(normalized & target_ages)/len(normalized | target_ages)
    if overlap < NEAR_CLASS_POLICY["min_age_cohort_jaccard"]:
        return None
    gaps = {}
    for key, t, h in zip(("lower", "upper"), target_band, previous_band):
        # An open endpoint is distinct from an explicit numerical endpoint.
        if (t is None) != (h is None):
            return None
        gaps[key] = None if t is None else (abs(h-t)/max(t, h) if max(t, h) else 0.)
        if gaps[key] is not None and gaps[key] > NEAR_CLASS_POLICY["max_relative_gain_endpoint_gap"]:
            return None
    start_confirmed = target.start in known_start and target.start == previous.start
    return {
        "status": "NEAR_CONFIRMED" if start_confirmed else "NEAR_CANDIDATE_START_UNKNOWN",
        "target_date": target_date, "historical_date": historical_date,
        "target_ages": sorted(target_ages), "historical_ages": sorted(previous_ages),
        "historical_ages_at_target_year": sorted(normalized), "year_delta": year_delta,
        "age_cohort_jaccard": overlap,
        "relative_gain_endpoint_gaps": gaps, "target_gain_band": target_band,
        "historical_gain_band": previous_band, "start_confirmed": start_confirmed,
        "target_start": target.start, "historical_start": previous.start,
        "learned_weight": None,
    }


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
        near_confirmed, near_candidates = [], []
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
            # Separate tier: preserve strict tests unchanged. A candidate with
            # unknown start is visible, but never counted as confirmed evidence.
            near = None
            if not (exact_course and exact_class):
                near = near_class_evidence(target_context, r.context, target_gain_band, r.gain_band,
                                           target_date=prepared.race_date,
                                           historical_date=h.race_id.split("/",1)[0])
            if near is not None:
                attrs = r.runners[horse]
                def same_known(a, b):
                    return a == b if a is not None and b is not None else None
                near_obs = {**obs, "proximity": near,
                            "declared_shoeing": attrs.get("shoeing"),
                            "declared_driver": attrs.get("driver"),
                            "same_shoeing": same_known(f["shoeing"],attrs.get("shoeing")),
                            "same_driver": same_known(driver,attrs.get("driver"))}
                (near_confirmed if near["start_confirmed"] else near_candidates).append(near_obs)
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
                                      "exact_course": exact_course, "exact_class": exact_class,
                                      "near_class_proximity": near})
        output.append({"number": n, "horse_id": horse, "declared": {**f, "driver": driver},
                       "factors": {k: _summary(v) for k, v in factors.items()},
                       "near_class_evidence": {**_summary(near_confirmed),
                           **({"status": "CANDIDATE_ONLY_START_UNKNOWN"} if near_candidates and not near_confirmed else {}),
                           "unconfirmed_candidates": near_candidates,
                           "candidate_starts": len(near_candidates),
                           "same_shoeing": _summary([x for x in near_confirmed if x["same_shoeing"] is True]),
                           "same_driver": _summary([x for x in near_confirmed if x["same_driver"] is True])},
                       "confrontations": {"status": "OBSERVED_NOT_CALIBRATED" if pairs else "UNKNOWN_NO_EVIDENCE",
                                          "observations": pairs, "learned_effect": None},
                       "rhythm": {"status": "UNKNOWN_NO_MEASURED_PACE", "learned_effect": None},
                       "arrival_proximity": {"status": "UNKNOWN_NO_VALIDATED_PROSPECTIVE_EFFECT", "learned_effect": None}})
    coverage = {k: sum(bool(r["factors"][k]["starts"]) for r in output)
                for k in ("history", "course", "class", "shoeing", "driver", "position", "incidents")}
    coverage["near_class_evidence"] = sum(bool(r["near_class_evidence"]["starts"]) for r in output)
    coverage["near_class_candidate_only"] = sum(bool(r["near_class_evidence"]["candidate_starts"]) for r in output)
    coverage["confrontations"] = sum(bool(r["confrontations"]["observations"]) for r in output)
    coverage["rhythm"] = coverage["arrival_proximity"] = 0
    return {"status": "RESEARCH_DESCRIPTIVE_NOT_CALIBRATED", "as_of": as_of.isoformat(),
            "target_source_hashes": list(prepared.source_hashes),
            "target_context": asdict(target_context), "target_gain_band": target_gain_band,
            "near_class_policy": dict(NEAR_CLASS_POLICY),
            "starter_count": len(output), "covered_starters_by_factor": coverage,
            "eligible_races": len(eligible), "excluded": dict(rejected), "runners": output,
            "public_p5": None, "selection": None,
            "warning": "Associations descriptives uniquement; pas d'effet causal ni de P5. "
                       "Intervalles Wilson indicatifs, non ajustés à la dépendance des courses."}
