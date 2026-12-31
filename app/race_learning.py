"""Private SHADOW race-process memory. Observations are not causal labels."""
from collections import defaultdict
from dataclasses import asdict
from app.pmu_sporting_bridge import _course, _roster, LOSS_INCIDENTS
from app.sporting_foundation import course_context
from app.sporting_effects import gain_band
from app.shadow_calibration import vector, MIN_VALIDATION

VERSION = "cpk5-race-process-v1"
PHASES = ("departure", "peloton_position", "pace", "incidents", "final_acceleration")
CAUSES = ("aptitude", "class", "pace", "resistance", "incident", "arrival_proximity")
# A deliberate research threshold, not a statistical finding.
MIN_REPEAT_RACES = 3


def freeze_reasoning(prepared, programme, modules):
    """Deterministic record, stored inside the existing immutable forecast."""
    course = _course(programme.payload, prepared.meeting, prepared.race)
    root = programme.payload.get("programme", programme.payload)
    meeting = next(m for m in root["reunions"] if m["numOfficiel"] == prepared.meeting)
    context = asdict(course_context(course, meeting=meeting))
    context["discipline"] = prepared.discipline
    context["field_size"] = len(prepared.starter_numbers)
    band = gain_band(course)
    context["gain_band"] = list(band) if band is not None else None
    nums = sorted(prepared.starter_numbers)
    runners = {str(n): {} for n in nums}
    reasons = {
        "UNIFORM": "REFERENCE_EQUAL_CONDITIONAL_PROBABILITY",
        "MUSIC": "RECENT_MUSIC_FORM_TOP5_RELIABILITY_ONLY",
        "RIC_REDUCED": "MUSIC_CONDITIONAL_FORM_AND_INCIDENT_MODEL_NO_MEASURED_PACE",
        "RIC_FULL": "ABSTENTION_UNVALIDATED_SPORTING_MODEL",
    }
    for name, module in modules.items():
        p = module.get("p5_calibrated")
        basis = "CALIBRATED_CONDITIONAL"
        if p is None:
            p, basis = module.get("p5"), "RAW_CONDITIONAL"
        scores = dict(zip(nums, vector(p, nums))) if p is not None else {}
        order = sorted(nums, key=lambda n: (-scores[n], n)) if scores else []
        for n in nums:
            runners[str(n)][name] = {
                "version": module["version"], "basis": basis if scores else None,
                "p5": scores.get(n), "rank": order.index(n)+1 if scores else None,
                "incident_q": (module.get("q") or {}).get(str(n)),
                "reason": reasons.get(name, "UNSPECIFIED_RESEARCH_MODULE") if scores else
                          module.get("reason", "ABSTENTION"),
            }
    return {"version": VERSION, "context": context,
            "source_hashes": list(prepared.source_hashes),
            "scenarios": {phase: {"status": "UNMODELLED_NO_VALIDATED_SCENARIO", "probabilities": None}
                          for phase in PHASES},
            "runners": runners, "public_selection": None}


def postrace_review(forecast, official, after, result):
    """Use reconciled final facts; no inference of pace or acceleration from finish."""
    plan = forecast["race_reasoning"]
    if plan["version"] != VERSION:
        raise ValueError("Version de mémoire inconnue.")
    _, raw = _roster(after.payload)
    groups = result.payload["ordreArrivee"]
    positions, finish_group = {}, {}
    offset = 1
    for group in groups:
        for n in group:
            positions[n] = offset
            finish_group[n] = len(group)
        offset += len(group)
    incidents = {n: item["type"] for item in result.payload["incidents"]
                 if item["type"] in LOSS_INCIDENTS for n in item["numeroParticipants"]}
    late = set(official.get("late_nonstarters", []))
    times = {n: raw[n].get("tempsObtenu") for n in positions}
    times = {n: v for n, v in times.items() if type(v) is int and v > 0}
    # A verified final order is necessary but doesn't validate arbitrary timings.
    consistent = all(len({times[n] for n in group if n in times}) <= 1 for group in groups)
    ordered_times = [times[n] for group in groups for n in group if n in times]
    consistent = consistent and ordered_times == sorted(ordered_times)
    if not consistent:
        times = {}
    actual = official["actual_top5"]
    gap, iag = None, None
    flat = [n for g in groups for n in g]
    if len(flat) >= 6 and all(n in times for n in flat[:6]):
        gap = times[flat[5]] - times[flat[4]]
    if len(flat) >= 7 and all(n in times for n in flat[:7]):
        iag = (times[flat[6]] - times[flat[0]]) / 6
    observations, errors = {}, []
    for num, assessments in plan["runners"].items():
        n = int(num)
        comment = raw[n].get("commentaireApresCourse")
        comment = comment if isinstance(comment, str) and comment.strip() else None
        observations[num] = {
            "finish_rank": positions.get(n), "tie_group_size": finish_group.get(n),
            "elapsed_ms": times.get(n), "incident": incidents.get(n),
            "late_nonstarter": n in late,
            "official_comment_raw": comment,
            "intermediate_positions": None, "pace": None, "final_acceleration": None,
            "comment_interpretation": "NOT_PARSED" if comment else "MISSING",
            "model_residuals": {},
        }
        for module, assessment in assessments.items():
            rank = assessment["rank"]
            observations[num]["model_residuals"][module] = {
                "p5_observed_minus_expected": int(n in actual)-assessment["p5"]
                    if actual is not None and n not in late and assessment["p5"] is not None else None,
                "q_observed_minus_expected": int(n in incidents)-assessment["incident_q"]
                    if n not in late and assessment["incident_q"] is not None else None,
            }
            # Don't count arbitrary tie-breaks of identical P5 as selection errors.
            peers = [a[module]["p5"] for a in plan["runners"].values()]
            if rank is None or actual is None or n in late:
                continue
            boundary = sorted(peers, reverse=True)
            if len(boundary)>5 and boundary[4]==boundary[5] and assessment["p5"]==boundary[4]:
                continue
            predicted, observed = rank <= 5, n in actual
            if predicted == observed:
                continue
            errors.append({"number": n, "module": module, "version": assessment["version"],
                "direction": "OVERESTIMATED" if predicted else "UNDERESTIMATED",
                "p5": assessment["p5"], "incident_q": assessment["incident_q"],
                "forecast_rank": rank, "actual_rank": positions.get(n),
                "cause": None, "cause_status": "UNRESOLVED_NO_CAUSAL_EVIDENCE",
                "hypotheses": {c: "UNTESTED" for c in CAUSES},
                "observed_incident": incidents.get(n), "elapsed_ms": times.get(n),
                "gap_6_5_ms": gap})
    return {"version": VERSION, "race_id": forecast["race_id"], "context": plan["context"],
            "post_source_hashes": [after.ref.payload_sha256, result.ref.payload_sha256],
            "timing_status": "INCONSISTENT" if not consistent else
                 "COMPLETE_CLASSIFIED" if len(times)==len(positions) else "PARTIAL_OR_MISSING",
            "gap_6_5_ms": gap, "iag7_mean_gap_ms": iag, "top5_unique": actual is not None,
            "roster_modified": bool(late), "observations": observations, "errors": errors,
            "status": "OBSERVATIONAL_NOT_CAUSAL"}


def repeated_errors(verified_rows, *, cutoff):
    """Consume only rows returned by load_pairs with authenticated D1 evidence.
    Exact complete context; count independent races, not errors or horses.
    No fitting, and never default missing sporting constraints.
    """
    if cutoff.utcoffset() is None:
        raise ValueError("Cutoff sans fuseau.")
    seen, buckets, comparable_races = set(), defaultdict(dict), defaultdict(set)
    for row in verified_rows:
        race = row["f"]["race_id"]
        if race in seen:
            raise ValueError("Course dupliquée.")
        seen.add(race)
        if row.get("d1_verified") is not True or row["available"] >= cutoff:
            continue
        review = row["s"].get("race_review")
        if not review or review["version"] != VERSION or review["roster_modified"] or not review["top5_unique"]:
            continue
        ctx = review["context"]
        if any(v is None or v == "INCONNU" or isinstance(v,list) and None in v for v in ctx.values()):
            continue
        key = tuple(sorted((k, tuple(v) if isinstance(v,list) else v) for k,v in ctx.items()))
        comparable_races[key].add(race)
        for e in review["errors"]:
            # Contextual association only. Incident observation never implies fault.
            signature = (key, e["module"], e["version"], e["direction"],
                         "INCIDENT_OBSERVED" if e["observed_incident"] else "CAUSE_UNKNOWN")
            buckets[signature].setdefault(race, {"race_id": race,
                "forecast_sha256": row["forecast_sha256"], "settlement_sha256": row["settlement_sha256"]})
    return [{"context": dict(key), "module": module, "version": version, "direction": direction,
             "pattern": pattern, "independent_races": len(refs), "comparable_reviewed_races": len(comparable_races[key]),
             "proofs": list(refs.values()),
             "status": "HYPOTHESIS_FOR_PARALLEL_TEST_ONLY"}
            for (key,module,version,direction,pattern),refs in buckets.items() if len(refs)>=MIN_REPEAT_RACES]


def candidate_review(report, *, baseline, candidate):
    """A conservative triage of compare_frozen_modules output, never auto-promote."""
    old, new = report["modules"][baseline], report["modules"][candidate]
    if baseline == candidate or report["common_verified_scored"] < MIN_VALIDATION:
        return "WAITING_INDEPENDENT_SAMPLE"
    delta=report.get("paired_deltas",{}).get(candidate,{}).get(baseline,{})
    bci,hci=delta.get("brier_delta_ci95"),delta.get("hits_delta_ci95")
    if (bci and hci and bci[1]<0 and hci[0]>0 and
            new["common_brier"] < old["common_brier"] and
            new["common_mean_hits"] > old["common_mean_hits"] and
            new["common_5_of_5"] >= old["common_5_of_5"] and
            new["coverage"] >= old["coverage"]):
        return "CANDIDATE_FOR_STATISTICAL_REVIEW_NOT_PROMOTION"
    return "KEEP_BASELINE"
