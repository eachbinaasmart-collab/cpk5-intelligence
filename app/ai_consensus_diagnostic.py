"""Private AI-only agreement diagnostics. Never produce approved validation gold."""
from collections import Counter, defaultdict
from itertools import combinations
from statistics import median
from app.blind_annotation import prepare_reference, _checked_review, _agreement
from app.chronology_evaluation import _canonical_sha256, validation_populations

def compare_three_ai(plan, identities, texts, reviews):
    if not isinstance(reviews,(list,tuple)) or len(reviews)!=3 or any(not isinstance(r,dict) for r in reviews):
        raise ValueError("Exactly three completed AI worksheets required")
    ids=[r.get("reviewer_id") for r in reviews]
    if set(ids)!={"A","B","C"} or any(
        r.get("review_provenance") not in {"AI_BLIND_SEPARATE_CONTEXT_NOT_HUMAN_APPROVED","AI_BLIND_INDEPENDENT_CONTEXT_NOT_HUMAN_APPROVED"}
        or r.get("reviewer_type")=="QUALIFIED_HUMAN" for r in reviews):
        raise ValueError("Separate A/B/C worksheets marked AI-only required")
    rows=prepare_reference(plan,identities,texts)
    by_id={r["reviewer_id"]:_checked_review(r,rows,texts) for r in reviews}
    populations=validation_populations(plan)
    report={"schema":"cpk5-ai-consensus-diagnostic-v1",
            "status":"AI_CONSENSUS_EXPERIMENTAL_NOT_APPROVED",
            "approved_reference_sha256":None,
            "not_model_performance":True,
            "provenance":"Declared blind AI reviews; independence and correctness not certified.",
            "review_sha256":{r["reviewer_id"]:_canonical_sha256(r) for r in reviews},
            "corpus_sha256":reviews[0]["corpus_sha256"],
            "taxonomy_sha256":reviews[0]["taxonomy_sha256"],
            "human_review_required_all_rows":True,
            "population_agreement":{}, "rows":[]}
    for pop in sorted(set(populations.values())):
        keys=[k for k,r in rows.items() if populations[r["race_id"]]==pop]
        report["population_agreement"][pop]={
            f"{a}-{b}":_agreement(keys,by_id[a],by_id[b]) for a,b in combinations(sorted(by_id),2)}
    for key,r in rows.items():
        events={reviewer:by_id[reviewer][key][0] for reviewer in sorted(by_id)}
        sem={reviewer:Counter(e[2:] for e in es) for reviewer,es in events.items()}
        counts=[]
        for sig in sorted(set().union(*(s.keys() for s in sem.values())),key=repr):
            votes={name:s[sig] for name,s in sem.items()}
            # Median preserves repeated detections; never combine contradictory attributes.
            majority=int(median(votes.values()))
            spans=defaultdict(list)
            for name,evs in events.items():
                for e in evs:
                    if e[2:]==sig:spans[e[:2]].append(name)
            candidates=[{"start":start,"end":end,"reviewers":sorted(names)}
                        for (start,end),names in sorted(spans.items())]
            exact_support={name:{e[:2] for e in es if e[2:]==sig} for name,es in events.items()}
            semantic_dissent=len(set(votes.values()))!=1
            span_dissent=len({frozenset(v) for v in exact_support.values()})!=1
            reasons=[]
            if semantic_dissent:reasons.append("SEMANTIC_OR_MULTIPLICITY_DISSENT")
            if span_dissent:reasons.append("EVIDENCE_SPAN_DISSENT")
            counts.append({"semantic_signature":list(sig),"counts_by_reviewer":votes,
                           "majority_count":majority,"unanimous_count":min(votes.values()),
                           "max_count":max(votes.values()),"observed_evidence_spans":candidates,
                           "requires_review":True,"requires_targeted_arbitration":bool(reasons),
                           "disagreement_reasons":reasons})
        report["rows"].append({"id":key,"population":populations[r["race_id"]],
                               "all_three_semantic_agreement":sem["A"]==sem["B"]==sem["C"],
                               "all_three_exact_agreement":events["A"]==events["B"]==events["C"],
                               "candidate_event_support":counts,"human_review_status":"PENDING"})
    report["population_summary"]={}
    for pop in sorted(set(populations.values())):
        cohort=[r for r in report["rows"] if r["population"]==pop]
        support=[e for r in cohort for e in r["candidate_event_support"]]
        report["population_summary"][pop]={
            "comments":len(cohort),"all_three_exact_rows":sum(r["all_three_exact_agreement"] for r in cohort),
            "all_three_semantic_rows":sum(r["all_three_semantic_agreement"] for r in cohort),
            "events_by_reviewer":{name:sum(e["counts_by_reviewer"][name] for e in support) for name in sorted(by_id)},
            "majority_event_occurrences":sum(e["majority_count"] for e in support),
            "unanimous_semantic_occurrences":sum(e["unanimous_count"] for e in support),
            "semantic_or_multiplicity_disputed_signatures":sum("SEMANTIC_OR_MULTIPLICITY_DISSENT" in e["disagreement_reasons"] for e in support),
            "span_disputed_signatures":sum("EVIDENCE_SPAN_DISSENT" in e["disagreement_reasons"] for e in support),
            "human_review_pending":len(cohort)}
    return report
