"""Independent double annotation, no invocation of the chronology extractor."""
from collections import Counter
from app.chronology_evaluation import _canonical_sha256, _signature, validate_race_partitions, validation_populations
from app.annotation_schema import (validate_gold_event, validate_taxonomy_binding,
                                   taxonomy_manifest, TAXONOMY_VERSION, TAXONOMY_SHA256)
import hashlib

IDENTITY=("id","race_id","horse_number","horse_name","source","text_sha256","is_comment")
FROZEN_MODEL="d2ec768196d50aacb7d1e35c9858421a11c39021"

def prepare_reference(plan, identities, texts):
    reserved={r["race_id"]:r["expected_comments"] for r in plan["validation"]}
    validate_race_partitions(plan)
    rows={}; horses=set()
    for row in identities:
        r={k:row[k] for k in IDENTITY}
        key=(r["race_id"],r["horse_number"])
        if (r["race_id"] not in reserved or type(r["horse_number"]) is not int or r["horse_number"]<=0
                or key in horses or r["id"] in rows or r["is_comment"] is not True
                or any(not isinstance(r[k],str) or not r[k].strip() for k in ("id","horse_name","source"))):
            raise ValueError("Identité de référence invalide")
        t=texts[r["id"]]
        if not isinstance(t,str) or not t.strip() or hashlib.sha256(t.encode()).hexdigest()!=r["text_sha256"]:
            raise ValueError("Commentaire divergent")
        horses.add(key);rows[r["id"]]=r
    if set(rows)!=set(texts) or Counter(r["race_id"] for r in rows.values())!=reserved:
        raise ValueError("Corpus incomplet")
    return rows

def worksheet(plan, identities, texts, reviewer_id):
    rows=prepare_reference(plan,identities,texts)
    if not isinstance(reviewer_id,str) or not reviewer_id.strip():raise ValueError("Annotateur absent")
    return {"schema":"cpk5-blind-annotation-v1","model_commit":FROZEN_MODEL,
            "corpus_sha256":_canonical_sha256(list(rows.values())),"reviewer_id":reviewer_id,
            "taxonomy_version":TAXONOMY_VERSION,"taxonomy_sha256":TAXONOMY_SHA256,
            "taxonomy":taxonomy_manifest(),
            "labels":[{**r,"review_status":"PENDING","gold":None} for r in rows.values()]}

def _checked_gold(gold, key, rows, texts):
    row=rows[key]
    roster=[r["horse_name"] for r in rows.values() if r["race_id"]==row["race_id"]]
    signatures=[]
    for event in gold:
        validate_gold_event(event,horse_name=row["horse_name"],roster_names=roster)
        try:
            signatures.append(_signature(event,texts[key]))
        except (KeyError,TypeError) as exc:
            raise ValueError("Preuve annotée incomplète.") from exc
    if len(set(signatures))!=len(signatures):raise ValueError("Événement dupliqué")
    return signatures

def _checked_review(review, rows, texts):
    validate_taxonomy_binding(review,full=True)
    if (review.get("schema")!="cpk5-blind-annotation-v1" or review.get("model_commit")!=FROZEN_MODEL
            or review.get("corpus_sha256")!=_canonical_sha256(list(rows.values()))
            or not isinstance(review.get("reviewer_id"),str) or not review["reviewer_id"].strip()):
        raise ValueError("Revue divergente")
    checked={}
    for r in review["labels"]:
        key=r["id"]
        if (key in checked or key not in rows or any(r.get(k)!=v for k,v in rows[key].items())
                or r.get("review_status")!="REVIEWED" or not isinstance(r.get("gold"),list)):
            raise ValueError("Annotation incomplète ou divergente")
        signatures=_checked_gold(r["gold"],key,rows,texts)
        checked[key]=(set(signatures),r["gold"])
    if set(checked)!=set(rows):raise ValueError("Revue incomplète")
    return checked

def _agreement(rows, a, b):
    """Multiset semantic matching drops ONLY offsets; repeated events count."""
    exact_counts=Counter(); semantic_counts=Counter()
    disputes=[]; offsets_only=[]; semantic_disputes=[]
    for key in rows:
        left,right=a[key][0],b[key][0]
        ls,rs=Counter(e[2:] for e in left),Counter(e[2:] for e in right)
        if left!=right:
            disputes.append(key)
            (offsets_only if ls==rs else semantic_disputes).append(key)
        for side,events in (("both",left&right),("first_only",left-right),("second_only",right-left)):
            for e in events:exact_counts[e[2],side]+=1
        for side,events in (("both",ls&rs),("first_only",ls-rs),("second_only",rs-ls)):
            for e,n in events.items():semantic_counts[e[0],side]+=n
    def summary(counts):
        def metric(t,x,y):
            return {"both":t,"first_only":x,"second_only":y,
                    "positive_agreement_f1":2*t/(2*t+x+y) if 2*t+x+y else None}
        kinds={k for k,_ in counts}
        return (metric(*(sum(counts[k,side] for k in kinds) for side in ("both","first_only","second_only"))),
                {k:metric(*(counts[k,side] for side in ("both","first_only","second_only"))) for k in sorted(kinds)})
    exact,by_kind=summary(exact_counts); semantic,by_semantic_kind=summary(semantic_counts)
    return {"reviewed":len(rows),"exact_row_agreement":len(rows)-len(disputes),
            "semantic_row_agreement":len(rows)-len(semantic_disputes),
            "disagreement_ids":disputes,"offsets_only_ids":offsets_only,
            "semantic_disagreement_ids":semantic_disputes,"exact":exact,"semantic":semantic,
            "by_kind":by_kind,"semantic_by_kind":by_semantic_kind,
            "status":"ALL_ROWS_HUMAN_REVIEW_REQUIRED"}

def agree(plan,identities,texts,first,second):
    rows=prepare_reference(plan,identities,texts)
    a,b=(_checked_review(x,rows,texts) for x in (first,second))
    if first["reviewer_id"]==second["reviewer_id"]:raise ValueError("Deux annotateurs distincts requis")
    report=_agreement(rows,a,b)
    # Old synthetic/development plans without populations retain diagnostics only.
    if any("programme_evidence" in r or "quinte_status" in r for r in plan["validation"]):
        populations=validation_populations(plan)
        report["by_population"]={p:_agreement([k for k,r in rows.items() if populations[r["race_id"]]==p],a,b)
                                 for p in sorted(set(populations.values()))}
    return report

def arbitrate(plan,identities,texts,first,second,resolution):
    agree(plan,identities,texts,first,second)
    rows=prepare_reference(plan,identities,texts)
    if (not isinstance(resolution.get("reviewer_id"),str) or not resolution["reviewer_id"].strip()
            or resolution["reviewer_id"] in (first["reviewer_id"],second["reviewer_id"])):
        raise ValueError("Arbitre distinct requis")
    if (resolution.get("reviewer_type")!="QUALIFIED_HUMAN"
            or not isinstance(resolution.get("qualification"),str) or not resolution["qualification"].strip()
            or resolution.get("reviewed_without_model_output") is not True):
        raise ValueError("Attestation de revue humaine qualifiée à l'aveugle requise")
    decisions={}; reasons={}
    for r in resolution["labels"]:
        key=r["id"]
        if (key not in rows or key in decisions or r.get("review_status")!="REVIEWED"
                or not isinstance(r.get("gold"),list) or not isinstance(r.get("reason"),str) or not r["reason"].strip()):
            raise ValueError("Arbitrage incomplet")
        _checked_gold(r["gold"],key,rows,texts)
        decisions[key]=r["gold"]; reasons[key]=r["reason"]
    if set(decisions)!=set(rows):raise ValueError("Tous les commentaires doivent être revus, même les accords")
    return {"schema":"cpk5-chronology-validation-reference-v1","plan_sha256":_canonical_sha256(plan),
            "model_commit":FROZEN_MODEL,"taxonomy_version":TAXONOMY_VERSION,"taxonomy_sha256":TAXONOMY_SHA256,
            "review_sha256":[_canonical_sha256(x) for x in (first,second,resolution)],
            "human_review":{"reviewer_id":resolution["reviewer_id"],"reviewer_type":"QUALIFIED_HUMAN",
                            "qualification":resolution["qualification"],"reviewed_without_model_output":True,
                            "reviewed_rows":len(decisions),"reasons_sha256":_canonical_sha256(reasons)},
            "labels":[{**row,"annotation_status":"INDEPENDENT_REVIEWED","gold":decisions[key]}
                      for key,row in rows.items()]}
