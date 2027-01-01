"""Private annotation evaluation; coverage is not precision.

Input is an independently labelled corpus when available. Do not infer labels
from the extractor. Do not include raw text in the aggregate report.
"""
from app.qualitative_chronology import extract_chronology, VERSION
from collections import Counter

FIELDS=("kind","value","polarity","phase","line")


def _signature(event,text,*,predicted=False):
    p=event["evidence"] if predicted else event
    a,b=p["start"],p["end"]
    if type(a) is not int or type(b) is not int or not 0<=a<b<=len(text):
        raise ValueError("Span annoté invalide.")
    if predicted and p["text"]!=text[a:b]:
        raise ValueError("Preuve extraite divergente.")
    return (a,b,*(event[k] for k in FIELDS))


def evaluate_annotations(rows,*,version=VERSION):
    """Exact span, kind, value, polarity, phase and line match.
    Every row needs an explicit gold list (empty means reviewed with no label).
    Report exact match; incomplete phase or unsupported event counts as a miss.
    """
    seen=set();tp=fp=fn=coverage=comments=0
    by_kind=Counter();by_value=Counter()
    for row in rows:
        key=row["id"]
        if key in seen:raise ValueError("Annotation dupliquée.")
        seen.add(key)
        text=row["text"]
        if not isinstance(text,str) or not isinstance(row["gold"],list):
            raise ValueError("Annotation absente.")
        observed=extract_chronology(text,horse_name=row.get("horse_name"),
                                    source=row.get("source"),version=version)["events"]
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
            "strict_f1":2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None}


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


def evaluate_partition(plan, annotated_rows, *, split, version=VERSION):
    """All rows must belong to one predeclared partition, not a mixture.
    Validation requires independent explicit annotation and complete
    reserved race coverage, with no unannotated rows represented as negatives.
    """
    allowed=validate_race_partitions(plan)
    if split not in ("training","validation"):
        raise ValueError("Population inconnue.")
    rows=list(annotated_rows)
    if not rows or any(allowed.get(r.get("race_id"))!=split for r in rows):
        raise ValueError("Mélange de corpus ou course non réservée.")
    if split=="validation":
        reserved={r["race_id"]:r for r in plan["validation"]}
        if any(r.get("annotation_status")!="INDEPENDENT_REVIEWED" for r in rows):
            raise ValueError("Validation indépendante non attestée.")
        for race,spec in reserved.items():
            cohort=[r for r in rows if r["race_id"]==race]
            if type(spec.get("expected_comments")) is not int or len(cohort)!=spec["expected_comments"]:
                raise ValueError("Validation de course incomplète.")
    # Unique event IDs across courses, even if each uses horse number 1.
    bound=[{**r,"id":r["race_id"]+"|"+str(r["id"])} for r in rows]
    return {"partition":split,"race_count":len({r["race_id"] for r in rows}),
            **evaluate_annotations(bound,version=version)}
