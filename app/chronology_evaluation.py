"""Private annotation evaluation; coverage is not precision.

Input is an independently labelled corpus when available. Do not infer labels
from the extractor. Do not include raw text in the aggregate report.
"""
from app.qualitative_chronology import extract_chronology, VERSION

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
        # A disclaimer or blank can be annotated as non-comment and is still
        # checked for false positives.
        if row.get("is_comment",True):
            comments+=1;coverage+=bool(ps)
    return {"version":version,"rows":len(seen),"comments":comments,"comments_with_events":coverage,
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
