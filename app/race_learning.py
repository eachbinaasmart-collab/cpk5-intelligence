"""Private SHADOW race-process memory. Observations are not causal labels."""
from collections import defaultdict
from dataclasses import asdict
from app.pmu_sporting_bridge import _course, _roster, LOSS_INCIDENTS
from app.sporting_foundation import course_context, runner_context
from app.arrival_proximity import proximity_profile
from statistics import mean
from app.sporting_effects import gain_band, valid_gain_band
from app.qualitative_chronology import extract_chronology, LEGACY_VERSION as CHRONOLOGY_V1, V2_VERSION as CHRONOLOGY_V2, V3_VERSION as CHRONOLOGY_V3, V4_VERSION as CHRONOLOGY_V4, VERSION as CHRONOLOGY_V5_GRAMMAR
from app.shadow_calibration import vector, MIN_VALIDATION

LEGACY_VERSION = "cpk5-race-process-v1"
FEATURE_VERSION = "cpk5-race-process-v2"
COMMENT_VERSION = "cpk5-race-process-v3"
CHRONOLOGY_VERSION = "cpk5-race-process-v4"
CHRONOLOGY_V5 = "cpk5-race-process-v5"
CHRONOLOGY_V6 = "cpk5-race-process-v6"
CHRONOLOGY_V7 = "cpk5-race-process-v7"
VERSION = "cpk5-race-process-v8"
FEATURE_VERSIONS = (FEATURE_VERSION, COMMENT_VERSION, CHRONOLOGY_VERSION, CHRONOLOGY_V5, CHRONOLOGY_V6, CHRONOLOGY_V7, VERSION)
SUPPORTED_VERSIONS = (LEGACY_VERSION, *FEATURE_VERSIONS)
PHASES = ("departure", "peloton_position", "pace", "incidents", "final_acceleration")
CAUSES = ("aptitude", "class", "pace", "resistance", "incident", "arrival_proximity")
# A deliberate research threshold, not a statistical finding.
MIN_REPEAT_RACES = 3


def freeze_reasoning(prepared, programme, modules, *, version=VERSION):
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
    if version not in SUPPORTED_VERSIONS:
        raise ValueError("Version de mémoire inconnue.")
    features={}
    if version in FEATURE_VERSIONS:
        raw={p["numPmu"]:p for p in prepared.raw_starters}
        attrs={n:runner_context(raw[n],start=context["start"]) for n in nums}
        slots=[a["position"] for a in attrs.values()]
        unique_slots=None not in slots and len(set(slots))==len(slots)
        features={"declared_features":{str(n):{
            "shoeing":attrs[n]["shoeing"],
            "autostart_slot_declared":attrs[n]["position"] if unique_slots else None,
        } for n in nums}, "feature_policy":"PMU_PRE_RACE_DECLARATIONS_NOT_CAUSAL"}
    return {**features,"version": version, "context": context,
            "source_hashes": list(prepared.source_hashes),
            "scenarios": {phase: {"status": "UNMODELLED_NO_VALIDATED_SCENARIO", "probabilities": None}
                          for phase in PHASES},
            "runners": runners, "public_selection": None}


def normalize_pmu_comment(value):
    """Retain verbatim non-empty text and explicit source; never infer source.
    PMU transports both strings and objects with texte/source.
    """
    def nonempty(v):
        return v if isinstance(v,str) and v.strip() else None
    if isinstance(value,dict):
        return nonempty(value.get("texte")),nonempty(value.get("source"))
    return nonempty(value),None


def postrace_review(forecast, official, after, result):
    """Use reconciled final facts; no inference of pace or acceleration from finish."""
    plan = forecast["race_reasoning"]
    if plan["version"] not in SUPPORTED_VERSIONS:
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
        comment_value = raw[n].get("commentaireApresCourse")
        extra_comment={}
        if plan["version"] in (COMMENT_VERSION,CHRONOLOGY_VERSION,CHRONOLOGY_V5,CHRONOLOGY_V6,CHRONOLOGY_V7,VERSION):
            comment,source=normalize_pmu_comment(comment_value)
            extra_comment={"official_comment_source":source,
                           "comment_evidence_kind":"QUALITATIVE_UNINTERPRETED" if comment else None}
            if plan["version"] in (CHRONOLOGY_VERSION,CHRONOLOGY_V5,CHRONOLOGY_V6,CHRONOLOGY_V7,VERSION):
                extra_comment["comment_chronology"]=extract_chronology(comment,source=source,horse_name=raw[n]["nom"],
                    version=CHRONOLOGY_V1 if plan["version"]==CHRONOLOGY_VERSION else CHRONOLOGY_V2 if plan["version"]==CHRONOLOGY_V5 else CHRONOLOGY_V3 if plan["version"]==CHRONOLOGY_V6 else CHRONOLOGY_V4 if plan["version"]==CHRONOLOGY_V7 else CHRONOLOGY_V5_GRAMMAR,
                    roster_names=[raw[k]["nom"] for k in sorted(raw) if raw[k]["statut"]=="PARTANT"] if plan["version"]==VERSION else None)
                extra_comment["comment_evidence_kind"]="QUALITATIVE_COMMENT" if comment else None
        else:
            # Reproduce the original V1/V2 settlement byte-for-byte.
            comment=comment_value if isinstance(comment_value,str) and comment_value.strip() else None
        observations[num] = {
            **extra_comment,
            "finish_rank": positions.get(n), "tie_group_size": finish_group.get(n),
            "elapsed_ms": times.get(n), "incident": incidents.get(n),
            "late_nonstarter": n in late,
            "official_comment_raw": comment,
            "intermediate_positions": None, "pace": None, "final_acceleration": None,
            "comment_interpretation": extra_comment["comment_chronology"]["status"]
                if plan["version"] in (CHRONOLOGY_VERSION,CHRONOLOGY_V5,CHRONOLOGY_V6,CHRONOLOGY_V7,VERSION) else "NOT_PARSED" if comment else "MISSING",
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
    extra={}
    if plan["version"] in FEATURE_VERSIONS:
        # Reject ambiguous seven-runner samples even when the tied times agree.
        boundaries=set(); count=0
        for group in groups:
            count+=len(group); boundaries.add(count)
        extra={"proximity_profile":proximity_profile([times[n] for n in flat[:7]])
               if iag is not None and 7 in boundaries else None}
    return {**extra,"version": plan["version"], "race_id": forecast["race_id"], "context": plan["context"],
            "post_source_hashes": [after.ref.payload_sha256, result.ref.payload_sha256],
            "timing_status": "INCONSISTENT" if not consistent else
                 "COMPLETE_CLASSIFIED" if len(times)==len(positions) else "PARTIAL_OR_MISSING",
            "gap_6_5_ms": gap, "iag7_mean_gap_ms": iag, "top5_unique": actual is not None,
            "roster_modified": bool(late), "observations": observations, "errors": errors,
            "status": "OBSERVATIONAL_NOT_CAUSAL"}


def repeated_errors(verified_rows, *, cutoff):
    """Descriptive feature-stratified residuals with within-race controls.

    Only authenticated V2+ records; no retrospective feature backfill. Compare
    each level with other known levels in the same race, model and basis.
    Count all scored runners, not only misses; report equal-race-weighted
    contrasts. Three matched races is exploratory, never a causal finding.
    """
    if cutoff.utcoffset() is None:
        raise ValueError("Cutoff sans fuseau.")
    seen,buckets=set(),defaultdict(list)
    for row in verified_rows:
        f=row["f"]; race=f["race_id"]
        if race in seen:
            raise ValueError("Course dupliquée.")
        seen.add(race)
        if row.get("d1_verified") is not True or row["available"]>=cutoff:
            continue
        review=row["s"].get("race_review"); plan=f.get("race_reasoning")
        if (not review or not plan or review["version"] not in FEATURE_VERSIONS
                or plan["version"]!=review["version"]
                or review["roster_modified"] or not review["top5_unique"]):
            continue
        ctx=review["context"]
        # None as an entire band is unknown. A single None endpoint in an
        # otherwise valid declared band denotes an open bound, not missing data.
        if (not valid_gain_band(ctx.get("gain_band")) or
                any(v is None or v=="INCONNU" or isinstance(v,list) and None in v
                    for k,v in ctx.items() if k!="gain_band")):
            continue
        key=tuple(sorted((k,tuple(v) if isinstance(v,list) else v) for k,v in ctx.items()))
        errors={(str(e["number"]),e["module"]):e["direction"] for e in review["errors"]}
        # Avoid counting arbitrary ties at the fifth forecast rank as successes.
        for module in f["modules"]:
            scores=[a[module]["p5"] for a in plan["runners"].values()]
            if any(p is None for p in scores):
                continue
            p=sorted(scores,reverse=True)
            boundary=p[4] if len(p)>5 and p[4]==p[5] else None
            for feature in ("shoeing","autostart_slot_declared"):
                by_level=defaultdict(list)
                for n,assessments in plan["runners"].items():
                    val=plan["declared_features"][n][feature]
                    a=assessments[module]; o=review["observations"][n]
                    residual=o["model_residuals"][module]["p5_observed_minus_expected"]
                    if val is None or residual is None:
                        continue
                    kind="AMBIGUOUS_SELECTION_TIE" if a["p5"]==boundary else errors.get((n,module))
                    by_level[val].append((residual,kind,a["version"],a["basis"],a["p5"]))
                for value,group in by_level.items():
                    controls=[x for v,items in by_level.items() if v!=value for x in items]
                    if not controls:
                        continue
                    versions={(x[2],x[3]) for x in group+controls}
                    if len(versions)!=1:
                        raise ValueError("Versions ou bases de probabilité divergentes.")
                    version,basis=next(iter(versions))
                    buckets[key,module,version,basis,feature,value].append({
                        "race_id":race,"forecast_sha256":row["forecast_sha256"],
                        "settlement_sha256":row["settlement_sha256"],
                        "group":group,"controls":controls})
    result=[]
    def describe(items):
        residual_errors=[x[0] for x in items if x[1] in ("OVERESTIMATED","UNDERESTIMATED")]
        residual_correct=[x[0] for x in items if x[1] is None]
        return {"starts":len(items),"expected_top5":sum(x[4] for x in items),
                "observed_top5":sum(x[0]+x[4] for x in items),
                "mean_residual":mean(x[0] for x in items),
                "overestimated":sum(x[1]=="OVERESTIMATED" for x in items),
                "underestimated":sum(x[1]=="UNDERESTIMATED" for x in items),
                "without_selection_error":len(residual_correct),
                "ambiguous_selection_tie":sum(x[1]=="AMBIGUOUS_SELECTION_TIE" for x in items),
                "mean_residual_selection_errors":mean(residual_errors) if residual_errors else None,
                "mean_residual_without_selection_error":mean(residual_correct) if residual_correct else None}
    for (key,module,version,basis,feature,value),races in buckets.items():
        group=[x for r in races for x in r["group"]]
        controls=[x for r in races for x in r["controls"]]
        deltas=[mean(x[0] for x in r["group"])-mean(x[0] for x in r["controls"]) for r in races]
        case,control=describe(group),describe(controls)
        positive=sum(d>1e-12 for d in deltas)
        negative=sum(d< -1e-12 for d in deltas)
        signal=(max(positive,negative)>=MIN_REPEAT_RACES and min(positive,negative)==0
                and case["without_selection_error"]>0
                and case["overestimated"]+case["underestimated"]>0)
        result.append({"context":dict(key),"module":module,"version":version,"basis":basis,
            "feature":feature,"level":value,"matched_races":len(races),
            "group":case,"other_known_levels":control,"equal_race_mean_residual_delta":mean(deltas),
            "positive_races":positive,"negative_races":negative,"zero_races":len(races)-positive-negative,
            "cause":"UNKNOWN","proofs":[{k:r[k] for k in ("race_id","forecast_sha256","settlement_sha256")} for r in races],
            "status":"FEATURE_ASSOCIATION_FOR_PARALLEL_TEST_ONLY" if signal else
                "INSUFFICIENT_MATCHED_RACES" if len(races)<MIN_REPEAT_RACES else "DESCRIPTIVE_NO_REPEAT_SIGNAL"})
    return result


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
