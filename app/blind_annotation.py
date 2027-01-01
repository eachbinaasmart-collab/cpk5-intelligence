"""Independent double annotation, no invocation of the chronology extractor."""
from collections import Counter
from app.chronology_evaluation import _canonical_sha256, _signature, validate_race_partitions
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

def agree(plan,identities,texts,first,second):
    rows=prepare_reference(plan,identities,texts)
    a,b=(_checked_review(x,rows,texts) for x in (first,second))
    if first["reviewer_id"]==second["reviewer_id"]:raise ValueError("Deux annotateurs distincts requis")
    counts=Counter(); disputes=[]
    for key in rows:
        left,right=a[key][0],b[key][0]
        if left!=right:disputes.append(key)
        for side,events in (("both",left&right),("first_only",left-right),("second_only",right-left)):
            for e in events:counts[e[2],side]+=1
    by_kind={}
    for kind in sorted({k for k,_ in counts}):
        t,x,y=(counts[kind,k] for k in ("both","first_only","second_only"))
        by_kind[kind]={"both":t,"first_only":x,"second_only":y,"positive_agreement_f1":2*t/(2*t+x+y)}
    return {"reviewed":len(rows),"exact_row_agreement":len(rows)-len(disputes),
            "disagreement_ids":disputes,"by_kind":by_kind,"status":"ARBITRATION_REQUIRED" if disputes else "AGREED_NOT_APPROVED"}

def arbitrate(plan,identities,texts,first,second,resolution):
    report=agree(plan,identities,texts,first,second)
    rows=prepare_reference(plan,identities,texts)
    a=_checked_review(first,rows,texts)
    if (not isinstance(resolution.get("reviewer_id"),str) or not resolution["reviewer_id"].strip()
            or resolution["reviewer_id"] in (first["reviewer_id"],second["reviewer_id"])):
        raise ValueError("Arbitre distinct requis")
    disputed=set(report["disagreement_ids"]); decisions={}
    for r in resolution["labels"]:
        key=r["id"]
        if (key not in disputed or key in decisions or r.get("review_status")!="REVIEWED"
                or not isinstance(r.get("gold"),list) or not isinstance(r.get("reason"),str) or not r["reason"].strip()):
            raise ValueError("Arbitrage incomplet")
        _checked_gold(r["gold"],key,rows,texts)
        decisions[key]=r["gold"]
    if set(decisions)!=disputed:raise ValueError("Tous les désaccords doivent être arbitrés")
    return {"schema":"cpk5-chronology-validation-reference-v1","plan_sha256":_canonical_sha256(plan),
            "model_commit":FROZEN_MODEL,"taxonomy_version":TAXONOMY_VERSION,"taxonomy_sha256":TAXONOMY_SHA256,
            "review_sha256":[_canonical_sha256(x) for x in (first,second,resolution)],
            "labels":[{**row,"annotation_status":"INDEPENDENT_REVIEWED","gold":decisions.get(key,a[key][1])}
                      for key,row in rows.items()]}
