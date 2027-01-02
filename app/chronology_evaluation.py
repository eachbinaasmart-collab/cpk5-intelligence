"""Private annotation evaluation; coverage is not precision.

Input is an independently labelled corpus when available. Do not infer labels
from the extractor. Do not include raw text in the aggregate report.
"""
from app.qualitative_chronology import extract_chronology, VERSION
from app.annotation_schema import validate_gold_event, validate_taxonomy_binding
from app.quinte_cohort import QUINTE_PLUS, ORDINARY, programme_status
from collections import Counter
import hashlib
import json
from pathlib import Path

FIELDS=("kind","value","polarity","phase","line")


def _signature(event,text,*,predicted=False):
    p=event["evidence"] if predicted else event
    a,b=p["start"],p["end"]
    if type(a) is not int or type(b) is not int or not 0<=a<b<=len(text):
        raise ValueError("Span annoté invalide.")
    if predicted and p["text"]!=text[a:b]:
        raise ValueError("Preuve extraite divergente.")
    return (a,b,*(event[k] for k in FIELDS),event.get("rival_name"))


def evaluate_annotations(rows,*,version=VERSION):
    """Exact span, kind, value, polarity, phase and line match.
    Every row needs an explicit gold list (empty means reviewed with no label).
    Report exact match; incomplete phase or unsupported event counts as a miss.
    """
    rows=list(rows)
    rosters={}
    for row in rows:
        if row.get("race_id") and isinstance(row.get("horse_name"),str):
            rosters.setdefault(row["race_id"],[]).append(row["horse_name"])
    seen=set();tp=fp=fn=coverage=comments=0
    by_kind=Counter();by_value=Counter();semantic_kind=Counter();semantic_value=Counter()
    stp=sfp=sfn=0
    for row in rows:
        key=row["id"]
        if key in seen:raise ValueError("Annotation dupliquée.")
        seen.add(key)
        text=row["text"]
        if not isinstance(text,str) or not isinstance(row["gold"],list):
            raise ValueError("Annotation absente.")
        observed=extract_chronology(text,horse_name=row.get("horse_name"),
                                    source=row.get("source"),version=version,
                                    roster_names=rosters.get(row.get("race_id")))["events"]
        g=[_signature(e,text) for e in row["gold"]]
        p=[_signature(e,text,predicted=True) for e in observed]
        if len(set(g))!=len(g) or len(set(p))!=len(p):
            raise ValueError("Événement dupliqué.")
        gs,ps=set(g),set(p)
        tp+=len(gs&ps);fp+=len(ps-gs);fn+=len(gs-ps)
        for label,events in (("tp",gs&ps),("fp",ps-gs),("fn",gs-ps)):
            for event in events:
                by_kind[event[2],label]+=1
                by_value[event[3],label]+=1
        # Semantic matching is separate, ignoring offsets only. Multisets retain repeated events.
        gc,pc=Counter(e[2:] for e in gs),Counter(e[2:] for e in ps)
        stp+=sum((gc&pc).values());sfp+=sum((pc-gc).values());sfn+=sum((gc-pc).values())
        for label,events in (("tp",gc&pc),("fp",pc-gc),("fn",gc-pc)):
            for e,n in events.items():
                semantic_kind[e[0],label]+=n;semantic_value[e[1],label]+=n
        # A disclaimer or blank can be annotated as non-comment and is still
        # checked for false positives.
        if row.get("is_comment",True):
            comments+=1;coverage+=bool(ps)
    def summarize(counter):
        out={}
        for group in sorted({key for key,_ in counter}):
            t,f,n=(counter[group,k] for k in ("tp","fp","fn"))
            out[group]={"tp":t,"fp":f,"fn":n,"precision":t/(t+f) if t+f else None,
                        "recall":t/(t+n) if t+n else None,
                        "f1":2*t/(2*t+f+n) if 2*t+f+n else None}
        return out
    return {"by_event_kind":summarize(by_kind),"by_event_value":summarize(by_value),
            "version":version,"rows":len(seen),"comments":comments,"comments_with_events":coverage,
            "comment_coverage":coverage/comments if comments else None,
            "strict_tp":tp,"strict_fp":fp,"strict_fn":fn,
            "strict_precision":tp/(tp+fp) if tp+fp else None,
            "strict_recall":tp/(tp+fn) if tp+fn else None,
            "strict_f1":2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None,
            "semantic_tp":stp,"semantic_fp":sfp,"semantic_fn":sfn,
            "semantic_precision":stp/(stp+sfp) if stp+sfp else None,
            "semantic_recall":stp/(stp+sfn) if stp+sfn else None,
            "semantic_f1":2*stp/(2*stp+sfp+sfn) if 2*stp+sfp+sfn else None,
            "semantic_by_event_kind":summarize(semantic_kind),
            "semantic_by_event_value":summarize(semantic_value)}


def bind_manifest(manifest, texts_by_id):
    """Bind private original text to hash-pinned independent annotations."""
    import hashlib
    if manifest.get("schema")!="cpk5-chronology-annotation-manifest-v1":
        raise ValueError("Schéma d'annotation inconnu.")
    labels=manifest["labels"]
    ids=[row["id"] for row in labels]
    if len(set(ids))!=len(ids) or set(ids)!=set(texts_by_id):
        raise ValueError("Corpus annoté incomplet ou divergent.")
    rows=[]
    for row in labels:
        text=texts_by_id[row["id"]]
        if not isinstance(text,str) or hashlib.sha256(text.encode()).hexdigest()!=row["text_sha256"]:
            raise ValueError("Empreinte de commentaire divergente.")
        rows.append({**row,"text":text})
    return rows


def validate_race_partitions(plan):
    """Reserve whole canonical PMU race IDs. Never split runners of one race."""
    import re
    from datetime import date
    if plan.get("schema")!="cpk5-chronology-split-v1":
        raise ValueError("Schéma de séparation inconnu.")
    seen={}
    for split in ("training","validation"):
        entries=plan[split]
        if not isinstance(entries,list) or not entries:
            raise ValueError("Population vide.")
        for row in entries:
            race=row["race_id"]
            m=re.fullmatch(r"(\d{4}-\d{2}-\d{2})/R([1-9]\d?)/C([1-9]\d?)",race)
            if not m or date.fromisoformat(m[1]).isoformat()!=m[1] or race in seen:
                raise ValueError("Course invalide ou partagée entre corpus.")
            seen[race]=split
    return seen


# Trust roots are part of the reviewed code checkout, not CLI inputs. Only
# approve a reference after independent PMU capture and annotation review.
_TRUST_FILE = Path(__file__).resolve().parents[1] / "data/research/chronology_validation_trust_v1.json"
_REFERENCE_FIELDS = ("id","race_id","horse_number","horse_name","source",
                     "text_sha256","is_comment","annotation_status","gold")


def _canonical_sha256(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),
                                     ensure_ascii=False,allow_nan=False).encode("utf-8")).hexdigest()


def _trusted_reference_digest(plan):
    trust=json.loads(_TRUST_FILE.read_text(encoding="utf-8"))
    if trust.get("schema")!="cpk5-chronology-validation-trust-v1":
        raise ValueError("Registre de confiance inconnu.")
    if trust.get("plan_sha256")!=_canonical_sha256(plan):
        raise ValueError("Plan de validation non approuvé.")
    digest=trust.get("approved_reference_sha256")
    if not isinstance(digest,str) or len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("Référence indépendante non approuvée : validation bloquée.")
    return digest


def _reference_identity(row):
    import re
    try:
        pinned={k:row[k] for k in _REFERENCE_FIELDS}
    except KeyError as exc:
        raise ValueError("Identité ou annotation de référence incomplète.") from exc
    if (not isinstance(pinned["id"],str) or not pinned["id"].strip()
            or type(pinned["horse_number"]) is not int or pinned["horse_number"]<=0
            or not isinstance(pinned["horse_name"],str) or not pinned["horse_name"].strip()
            or not isinstance(pinned["source"],str) or not pinned["source"].strip()
            or not isinstance(pinned["text_sha256"],str)
            or not re.fullmatch(r"[0-9a-f]{64}",pinned["text_sha256"])
            or type(pinned["is_comment"]) is not bool
            or pinned["annotation_status"]!="INDEPENDENT_REVIEWED"
            or not isinstance(pinned["gold"],list)):
        raise ValueError("Identité ou annotation de référence invalide.")
    return (pinned["race_id"],pinned["horse_number"]),pinned


def _verify_validation_reference(plan, rows, reference):
    digest=_trusted_reference_digest(plan)
    if (not isinstance(reference,dict)
            or reference.get("schema")!="cpk5-chronology-validation-reference-v1"
            or reference.get("plan_sha256")!=_canonical_sha256(plan)
            or _canonical_sha256(reference)!=digest):
        raise ValueError("Manifeste indépendant absent ou empreinte non approuvée.")
    validate_taxonomy_binding(reference)
    reserved={r["race_id"]:r for r in plan["validation"]}
    labels=reference.get("labels")
    if not isinstance(labels,list):
        raise ValueError("Manifeste indépendant incomplet.")
    human=reference.get("human_review")
    if (not isinstance(human,dict) or human.get("reviewer_type")!="QUALIFIED_HUMAN"
            or not isinstance(human.get("reviewer_id"),str) or not human["reviewer_id"].strip()
            or not isinstance(human.get("qualification"),str) or not human["qualification"].strip()
            or human.get("reviewed_without_model_output") is not True
            or type(human.get("reviewed_rows")) is not int or human["reviewed_rows"]!=len(labels)
            or not isinstance(human.get("reasons_sha256"),str)
            or len(human["reasons_sha256"])!=64 or any(c not in "0123456789abcdef" for c in human["reasons_sha256"])):
        raise ValueError("Revue humaine qualifiée complète de la référence requise.")
    expected={};ids=set()
    for line in labels:
        key,pinned=_reference_identity(line)
        if key in expected or pinned["id"] in ids or key[0] not in reserved:
            raise ValueError("Doublon ou cheval hors corpus dans la référence.")
        expected[key]=pinned;ids.add(pinned["id"])
    for race,spec in reserved.items():
        if type(spec.get("expected_comments")) is not int or sum(k[0]==race for k in expected)!=spec["expected_comments"]:
            raise ValueError("Référence de course incomplète.")
    received=set();verified=[]
    for row in rows:
        key,pinned=_reference_identity(row)
        if key in received or key not in expected or _canonical_sha256(pinned)!=_canonical_sha256(expected[key]):
            raise ValueError("Cheval, source ou annotation divergente de la référence.")
        text=row.get("text")
        if not isinstance(text,str) or hashlib.sha256(text.encode("utf-8")).hexdigest()!=expected[key]["text_sha256"]:
            raise ValueError("Commentaire PMU divergent de la référence.")
        received.add(key)
        # Only the trusted metadata/labels and verified text reach the scorer.
        verified.append({**expected[key],"text":text})
    if received!=set(expected):
        raise ValueError("Ensemble de chevaux incomplet.")
    for row in verified:
        roster=[r["horse_name"] for r in verified if r["race_id"]==row["race_id"]]
        for event in row["gold"]:
            validate_gold_event(event,horse_name=row["horse_name"],roster_names=roster)
            _signature(event,row["text"])
    return verified,digest


def validation_populations(plan):
    """Use only the population evidence in the reviewed, digest-pinned plan."""
    groups={}
    for row in plan["validation"]:
        evidence=row.get("programme_evidence")
        if not isinstance(evidence,dict):
            raise ValueError("Population PMU non documentée.")
        status=programme_status(evidence)
        if status not in (QUINTE_PLUS,ORDINARY) or row.get("quinte_status")!=status:
            raise ValueError("Population PMU inconnue ou divergente.")
        if type(row.get("expected_comments")) is not int or row["expected_comments"]<=0:
            raise ValueError("Effectif de validation invalide.")
        groups[row["race_id"]]=status
    if QUINTE_PLUS not in groups.values():
        raise ValueError("Aucun Quinté+ officiel dans la validation cible.")
    return groups

def evaluate_partition(plan, annotated_rows, *, split, version=VERSION, reference_manifest=None):
    """Score development or a complete, independently frozen PMU reference.

    A declared review status alone never authorizes validation. The trust
    root is checked before any metrics; caller-supplied plans or manifests
    cannot create their own approval.
    """
    allowed=validate_race_partitions(plan)
    if split not in ("training","validation"):
        raise ValueError("Population inconnue.")
    rows=list(annotated_rows)
    if not rows or any(allowed.get(r.get("race_id"))!=split for r in rows):
        raise ValueError("Mélange de corpus ou course non réservée.")
    status={"validation_status":"DEVELOPMENT_ONLY"}
    if split=="validation":
        rows,digest=_verify_validation_reference(plan,rows,reference_manifest)
        groups=validation_populations(plan)
        status={"validation_status":"APPROVED_REFERENCE_MATCHED",
                "validation_reference_sha256":digest}
    elif reference_manifest is not None:
        raise ValueError("Référence indépendante réservée à la validation.")
    bound=[{**r,"id":r["race_id"]+"|"+str(r["id"])} for r in rows]
    if split=="validation":
        def report(population):
            subset=[r for r in bound if groups[r["race_id"]]==population]
            return {"population":population,"race_count":len({r["race_id"] for r in subset}),
                    **evaluate_annotations(subset,version=version)} if subset else None
        # No pooled precision, recall or F1: top-level metrics are ONLY Quinté+.
        return {"partition":split,**status,**report(QUINTE_PLUS),
                "auxiliary_ordinary":report(ORDINARY),
                "scope":"QUINTE_PLUS_ONLY",
                "note":"Qualitative reader metrics only; not prospective sporting performance."}
    return {"partition":split,"race_count":len({r["race_id"] for r in rows}),**status,
            **evaluate_annotations(bound,version=version)}
