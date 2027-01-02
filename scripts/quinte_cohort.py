"""Research-only evaluator of preregistered Quinté+ cohorts (issue #40).

Consumes aggregate receipts produced by the authenticated read-only verifier
(PR #30). Does not authenticate imported JSON, fit a calibrator, write D1,
select individual runners, publish predictions, or grant certification.
"""
import argparse
import hashlib
from collections import Counter
from datetime import date, datetime, timezone
import json
from math import comb, isclose, isfinite
import random
import re
from statistics import mean

SCHEMA = "CPK5_QUINTE_COHORT_V1"
PHASES = (("PILOT", 2), ("CALIBRATION", 30), ("VALIDATION", 60))
MODULES = ("RIC_REDUCED", "RIC_FULL")
VARIANTS = ("raw", "experimental_calibrated")
EXCLUSIONS = {"EXCLUDED_ROSTER_CHANGED", "EXCLUDED_NON_UNIQUE_OR_INCOMPLETE_TOP5"}
MISSED = {"MISSED_CAPTURE", "CANCELLED", "OFFICIAL_STATUS_UNCONFIRMED"}
HEX = re.compile(r"[0-9a-f]{64}")
SHA = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"[A-Za-z0-9._-]{1,100}")
RACE = re.compile(r"(\d{4}-\d{2}-\d{2})/R([1-9]\d?)/C([1-9]\d?)")


def require(condition):
    if not condition:
        raise ValueError("Invalid cohort protocol or incompatible receipt")


def utc(value):
    require(isinstance(value, str))
    parsed = datetime.fromisoformat(value)
    require(parsed.tzinfo is not None)
    return parsed.astimezone(timezone.utc)


def race_id(value):
    require(isinstance(value, str))
    match = RACE.fullmatch(value)
    require(match is not None)
    date.fromisoformat(match[1])
    return value


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def unique_ids(values):
    require(isinstance(values, list))
    ids = [race_id(value) for value in values]
    require(len(ids) == len(set(ids)))
    return set(ids)


def probability(value):
    return type(value) in (int, float) and isfinite(value) and 0 <= value <= 1


def ch(n, k):
    return comb(n, k) if 0 <= k <= n else 0


def uniform(n, supplied):
    require(type(n) is int and n >= 5)
    q = 5 / n
    dist = [ch(5, k) * ch(n-5, 5-k) / comb(n, 5) for k in range(6)]
    require(isinstance(supplied, dict))
    values = supplied.get("hits_distribution")
    require(isinstance(values, dict) and set(values) == {str(k) for k in range(6)})
    for k, p in enumerate(dist):
        require(probability(values[str(k)]) and isclose(values[str(k)], p, abs_tol=1e-10))
    hits, brier = supplied.get("expected_hits"), supplied.get("brier_p5")
    require(type(hits) in (int, float) and isclose(hits, 25/n, abs_tol=1e-10))
    require(probability(brier) and isclose(brier, q*(1-q), abs_tol=1e-10))
    # Exact central predictive interval of the random uniform reference, per race.
    low = next(k for k in range(6) if sum(dist[:k+1]) >= .025)
    high = next(k for k in range(6) if sum(dist[:k+1]) >= .975)
    return {"hits": 25/n, "brier_p5": q*(1-q), "dist": dist, "interval": [low, high]}


def score(module, variant, health):
    require(isinstance(module, dict) and isinstance(health, dict))
    raw = module.get("raw")
    calibrated = module.get("experimental_calibrated")
    decision = health.get("decision")
    if raw is None:
        require(module.get("decision") == "ABSTENTION" and decision == "ABSTENTION"
                and calibrated is None)
        return "ABSTENTION", None
    require(module.get("decision") == "RAW_RESEARCH")
    require(decision == ("CALIBRATED_RESEARCH" if calibrated is not None else "RAW_RESEARCH"))
    for item in (raw, calibrated):
        if item is None:
            continue
        require(isinstance(item, dict) and type(item.get("hits")) is int
                and 0 <= item["hits"] <= 5 and probability(item.get("brier_p5")))
    item = module.get(variant)
    if item is None:
        return "VARIANT_UNAVAILABLE", None
    # Explicit projection: never pass unknown fields or individual data downstream.
    return "SCORED", {"hits": item["hits"], "brier_p5": item["brier_p5"]}


def checked_receipt(receipt, rid, start, registered, phase, as_of, closed):
    require(isinstance(receipt, dict) and receipt.get("race_id") == rid)
    require(receipt.get("mode") == "SHADOW_D1_RACE_HEALTH_RECEIPT_V1"
            and receipt.get("status") == "PASS" and receipt.get("read_only") is True
            and receipt.get("sporting_validation") == "NOT_ESTABLISHED"
            and receipt.get("market_policy") == "EXCLUDED"
            and receipt.get("public_decision") == "ABSTENTION"
            and "public_selection" in receipt and receipt["public_selection"] is None
            and receipt.get("roster_reconciled") is True
            and receipt.get("official_arrival_reconciled") is True
            and receipt.get("restored") == receipt.get("required") == 4
            and receipt.get("snapshot_types") == {"programme": 1, "participants": 2, "result": 1}
            and receipt.get("engine_revision") == phase["engine_revision"]
            and matches(HEX, receipt.get("forecast_sha256"))
            and matches(HEX, receipt.get("settlement_sha256"))
            and receipt["forecast_sha256"] != receipt["settlement_sha256"])
    # Future trusted verifier must bind each validation forecast to the frozen
    # calibration artifact. PR #30 does not yet emit this evidence.
    if phase["name"] == "VALIDATION":
        require(receipt.get("calibration_artifact_sha256") ==
                phase["calibration_lock"]["artifact_sha256"])
    frozen = utc(receipt["frozen_at_utc"])
    server = utc(receipt["server_forecast_created_at_utc"])
    settled = utc(receipt["server_settlement_created_at_utc"])
    require(registered <= frozen <= server < start == utc(receipt["scheduled_start_utc"])
            < settled <= as_of and (closed is None or settled <= closed))
    health = receipt["modules"]
    candidate = phase["candidate_module"]
    require(health[candidate]["version"] == phase["candidate_version"]
            and health["MUSIC"]["version"] == phase["music_version"])
    agg = receipt.get("sporting_aggregate")
    require(isinstance(agg, dict) and agg.get("race_id") == rid
            and agg.get("scope") == "QUINTE_PLUS_ONLY"
            and agg.get("sporting_validation") == "NOT_ESTABLISHED"
            and agg.get("selection_policy") == "FROZEN_P5_DESC_NUM_ASC")
    status = agg.get("status")
    late = receipt.get("late_nonstarter_count")
    require(type(late) is int and late >= 0)
    if status in EXCLUSIONS:
        require(agg.get("modules") is None and agg.get("uniform_reference") is None
                and (late > 0) == (status == "EXCLUDED_ROSTER_CHANGED"))
        return status, None, None, None, None, None
    require(status == "DESCRIPTIVE_SCORED" and late == 0)
    ref = uniform(agg["starters_at_freeze"], agg["uniform_reference"])
    c_status, c = score(agg["modules"][candidate], phase["candidate_variant"], health[candidate])
    m_status, m = score(agg["modules"]["MUSIC"], "raw", health["MUSIC"])
    return status, c_status, c, m_status, m, ref


def interval(values):
    # Resample entire races, never individual horses. Descriptive iid bootstrap;
    # serial dependence can widen uncertainty and is not corrected by this tool.
    if len(values) < 30:
        return None
    rng = random.Random(40)
    n = len(values)
    replicates = sorted(sum(rng.choices(values, k=n))/n for _ in range(2000))
    return [replicates[49], replicates[1949]]


def summary(values):
    return {"n": len(values), "mean": mean(values) if values else None,
            "bootstrap_95pct_race_iid": interval(values)}


def model_summary(scores):
    hits = [s["hits"] for s in scores]
    return {"hits": summary(hits), "brier_p5": summary([s["brier_p5"] for s in scores]),
            "hits_distribution_counts": {str(k): hits.count(k) for k in range(6)}}


def versus_uniform(rows, index):
    pairs = [(row[index], row[2]) for row in rows if row[index] is not None]
    return {"races": len(pairs),
            "hits_minus_uniform": summary([m["hits"]-u["hits"] for m,u in pairs]),
            "brier_minus_uniform": summary([m["brier_p5"]-u["brier_p5"] for m,u in pairs])}


def matched(rows):
    # One and the same set of races for all three methods.
    pairs = [(c, m, u) for c, m, u in rows if c is not None and m is not None]
    return {
        "races": len(pairs),
        "candidate": model_summary([c for c, _, _ in pairs]),
        "music": model_summary([m for _, m, _ in pairs]),
        "uniform": {"expected_hits": summary([u["hits"] for _, _, u in pairs]),
                    "brier_p5": summary([u["brier_p5"] for _, _, u in pairs]),
                    "expected_hits_distribution_counts": {
                        str(k): sum(u["dist"][k] for _, _, u in pairs) for k in range(6)}},
        "candidate_minus_music_hits": summary([c["hits"]-m["hits"] for c,m,_ in pairs]),
        "candidate_minus_uniform_hits": summary([c["hits"]-u["hits"] for c,_,u in pairs]),
        "candidate_minus_music_brier": summary([c["brier_p5"]-m["brier_p5"] for c,m,_ in pairs]),
        "candidate_minus_uniform_brier": summary([c["brier_p5"]-u["brier_p5"] for c,_,u in pairs]),
    }


MODEL_KEYS = ("engine_revision","candidate_module","candidate_version","candidate_variant")


def fit_corpus_sha256(source, records):
    """Bind already authenticated input commitments; not a D1 authenticator."""
    body={"source":source,"inputs":sorted(records,key=lambda r:r["race_id"])}
    return hashlib.sha256(json.dumps(body,sort_keys=True,separators=(",",":"),
                                     ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def evaluate(plan, receipts, missed, *, as_of):
    """Evaluate only registered races. Inputs must come from private trusted logs.

    No receipt is authoritative solely because its JSON passes these checks.
    External proof of prior enrollment, all official dates, training membership,
    D1 authenticity and the eventual fitted artifact is mandatory for audit.
    """
    now = utc(as_of)
    require(isinstance(plan, dict) and plan.get("schema") == SCHEMA)
    require(isinstance(receipts, dict) and isinstance(missed, dict))
    require(not (set(receipts) & set(missed)) and set(missed.values()) <= MISSED)
    used = unique_ids(plan["training_race_ids"])
    phases = plan["phases"]
    require(isinstance(phases, list) and 1 <= len(phases) <= 3)
    reports, registered_ids, previous = [], set(), None
    calibration_scored = {}
    calibration_source = None
    used_digests = set()
    for phase, (name, target) in zip(phases, PHASES):
        require(phase["name"] == name and matches(SHA, phase["engine_revision"])
                and phase["candidate_module"] in MODULES and phase["candidate_variant"] in VARIANTS
                and matches(VERSION, phase["candidate_version"]) and matches(VERSION, phase["music_version"]))
        opened = utc(phase["opened_at_utc"])
        closed = utc(phase["closed_at_utc"]) if phase["closed_at_utc"] is not None else None
        require(opened <= now and (closed is None or opened <= closed <= now))
        if previous is not None:
            require(previous < opened)
        paired_min = phase.get("min_paired_races")
        if name == "VALIDATION":
            require(type(paired_min) is int and paired_min >= target)
            lock = phase["calibration_lock"]
            locked = utc(lock["frozen_at_utc"])
            fitted = unique_ids(lock["fit_race_ids"])
            require(previous <= locked < opened and matches(HEX, lock["artifact_sha256"])
                    and len(fitted) >= 30 and fitted <= set(calibration_scored)
                    and lock["engine_revision"] == phase["engine_revision"]
                    and lock["candidate_version"] == phase["candidate_version"]
                    and lock["candidate_module"] == phase["candidate_module"]
                    and lock["candidate_variant"] == phase["candidate_variant"]
                    and lock.get("fit_source") == calibration_source
                    and calibration_source == {k:phase[k] for k in MODEL_KEYS}
                    and matches(VERSION,lock.get("transformation_version"))
                    and lock.get("fit_corpus_sha256") == fit_corpus_sha256(
                        calibration_source,[calibration_scored[rid] for rid in fitted]))
            # No cross-model/variant migration is implemented or trusted yet.
        elif name == "CALIBRATION":
            calibration_source = {k:phase[k] for k in MODEL_KEYS}
        if paired_min is not None:
            require(type(paired_min) is int and paired_min >= target)
        records = phase["races"]
        require(isinstance(records, list))
        counts, states_c, states_m = Counter(), Counter(), Counter()
        rows, race_details = [], []
        prior_start = None
        verified = 0
        for record in records:
            rid = race_id(record["race_id"])
            start = utc(record["scheduled_start_utc"])
            registered = utc(record["registered_at_utc"])
            require(rid not in used and rid not in registered_ids
                    and opened <= registered < start and registered <= now
                    and (prior_start is None or prior_start < start)
                    and (closed is None or start < closed)
                    and record["declared_population"] == "QUINTE_PLUS")
            registered_ids.add(rid)
            prior_start = start
            if rid in missed:
                require(start < now)
                counts[missed[rid]] += 1
                race_details.append({"race_id": rid, "status": missed[rid]})
                continue
            if rid not in receipts:
                status = "AWAITING_RECEIPT" if start <= now else "FUTURE"
                counts[status] += 1
                race_details.append({"race_id": rid, "status": status})
                continue
            status, cs, c, ms, m, u = checked_receipt(receipts[rid], rid, start, registered,
                                                       phase, now, closed)
            digests = {receipts[rid]["forecast_sha256"], receipts[rid]["settlement_sha256"]}
            require(not (digests & used_digests))
            used_digests.update(digests)
            verified += 1
            counts[status] += 1
            detail = {"race_id": rid, "status": status}
            if status == "DESCRIPTIVE_SCORED":
                states_c[cs] += 1
                states_m[ms] += 1
                rows.append((c, m, u))
                detail.update(candidate_status=cs, music_status=ms,
                              uniform_hits_predictive_interval_95pct=u["interval"])
                if name == "CALIBRATION" and c is not None:
                    calibration_scored[rid]={"race_id":rid,
                        "forecast_sha256":receipts[rid]["forecast_sha256"],
                        "settlement_sha256":receipts[rid]["settlement_sha256"]}
            race_details.append(detail)
        n = len(records)
        c_scores = [c for c,_,_ in rows if c is not None]
        m_scores = [m for _,m,_ in rows if m is not None]
        pending = counts["AWAITING_RECEIPT"] + counts["FUTURE"]
        # Pilot checks completeness, not model performance; later stages also
        # require the candidate to have produced the minimum number of scores.
        minimum_met = verified >= target and (name == "PILOT" or len(c_scores) >= target)
        if closed is not None:
            require(minimum_met and pending == 0)
        comparison = matched(rows)
        benchmark_ready = (paired_min is not None and comparison["races"] >= paired_min)
        # Stage completeness is not benchmark coverage; abstentions remain in
        # the enrolled denominator and never become paired scores.
        reports.append({
            "phase": name, "target": target, "registered": n, "verified_receipts": verified,
            "capture_coverage": verified/n if n else None,
            "candidate_score_coverage": len(c_scores)/n if n else None,
            "music_score_coverage": len(m_scores)/n if n else None,
            "counts": dict(counts), "candidate_states_on_eligible": dict(states_c),
            "music_states_on_eligible": dict(states_m),
            "candidate_scored": len(c_scores), "music_scored": len(m_scores),
            "minimum_met": minimum_met, "closed": closed is not None,
            "candidate": model_summary(c_scores), "music": model_summary(m_scores),
            "candidate_vs_uniform": versus_uniform(rows, 0),
            "music_vs_uniform": versus_uniform(rows, 1),
            "matched": comparison, "races": race_details,
            "min_paired_races": paired_min,
            "paired_coverage": comparison["races"]/n if n else None,
            "benchmark_comparison_ready": benchmark_ready,
            "validation_comparable": name=="VALIDATION" and minimum_met and benchmark_ready and closed is not None,
        })
        previous = closed
        # An open stage cannot be skipped, even if the numeric target is met.
        if closed is None:
            require(len(phases) == len(reports))
    require(set(receipts) | set(missed) <= registered_ids)
    return {"schema": SCHEMA, "state": "RESEARCH_DIAGNOSTIC_ONLY",
            "input_authentication": "EXTERNAL_VERIFICATION_REQUIRED",
            "certification": "NOT_ESTABLISHED", "phases": reports}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--receipts", required=True)
    parser.add_argument("--missed", required=True)
    args = parser.parse_args()
    try:
        def load(path):
            with open(path, encoding="utf-8") as stream:
                return json.load(stream, object_pairs_hook=no_duplicate_keys)
        result = evaluate(load(args.plan), load(args.receipts), load(args.missed),
                          as_of=datetime.now(timezone.utc).isoformat())
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ArithmeticError):
        print(json.dumps({"schema": SCHEMA, "state": "FAIL"}))
        return 1
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return 0


def no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result)
        result[key] = value
    return result


if __name__ == "__main__":
    raise SystemExit(main())
