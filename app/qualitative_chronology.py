"""Conservative, versioned French commentary observations, not timing labels."""
import re

VERSION = "cpk5-comment-chronology-v1"
# Whitelisted verb + complement, full clause match, never keyword lookup.
STAGES = {
    "au départ": "DEPARTURE",
    "en bas de la descente": "BOTTOM_OF_DESCENT",
    "dans la descente": "DESCENT",
    "en montée": "ASCENT",
    "dans la montée": "ASCENT",
    "dans le dernier tournant": "LAST_TURN",
    "dans la ligne droite": "HOME_STRAIGHT",
    "pour finir": "FINISH",
    "en fin de course": "FINISH",
}
STAGE_PATTERN = "|".join(re.escape(s) for s in STAGES)
LINE = {"première":1,"deuxième":2,"seconde":2,"troisième":3,"quatrième":4,"cinquième":5}
LINE_PATTERN = "|".join(LINE)
RULES = (
    (r"a pris la tête", "POSITION", "TOOK_LEAD", "AFFIRMED"),
    (r"a conservé la tête", "POSITION", "RETAINED_LEAD", "AFFIRMED"),
    (r"a reculé(?: sur (?:une|la) (?P<line>"+LINE_PATTERN+r") ligne)?", "POSITION_CHANGE", "MOVED_BACK", "AFFIRMED"),
    (r"a progressé", "POSITION_CHANGE", "MOVED_FORWARD", "AFFIRMED"),
    (r"a bien terminé", "FINISH_BEHAVIOR", "FINISHED_WELL", "AFFIRMED"),
    (r"a mal terminé", "FINISH_BEHAVIOR", "FINISHED_POORLY", "AFFIRMED"),
    (r"a accéléré", "ACCELERATION", "ACCELERATED", "AFFIRMED"),
    (r"n['’]a (?:pas |jamais )?pu accélérer", "ACCELERATION", "ACCELERATED", "NEGATED"),
    (r"n['’]a (?:pas |jamais )?accéléré", "ACCELERATION", "ACCELERATED", "NEGATED"),
)
COMPILED = [(re.compile(r"(?:"+pat+r")(?: (?P<stage>"+STAGE_PATTERN+r"))?",re.I),kind,value,polarity)
            for pat,kind,value,polarity in RULES]


def extract_chronology(text, *, source=None, horse_name=None):
    """Only explicitly attributed, unambiguous clauses; exact Unicode offsets.
    Text order is the order of reporting, not measured race time.
    Missing or unrecognized text never implies a negative observation.
    """
    out={"version":VERSION,"source":source,"order_basis":"COMMENT_TEXT_ORDER_ONLY",
         "evidence_kind":"QUALITATIVE_COMMENT_NOT_MEASURED","events":[],
         "unmatched_clause_count":0,"status":"MISSING"}
    if not isinstance(text,str) or not text.strip():
        return out
    # Consecutive implicit subjects are permitted only while every previous
    # clause was recognized. A named subject can explicitly reset attribution.
    implicit_allowed=True
    # Split punctuation only; 'puis' is recognized inside a clause if needed.
    # Other conjunctions are intentionally left unmatched.
    spans=[]
    start=0
    for sep in re.finditer(r"[,;.!?]+|\s+(?=puis\s+)",text,re.I):
        spans.append((start,sep.start()));start=sep.end()
    spans.append((start,len(text)))
    for a,b in spans:
        while a<b and text[a].isspace():a+=1
        while b>a and text[b-1].isspace():b-=1
        if a==b:
            continue
        fragment=text[a:b]
        body=re.sub(r"^puis\s+","",fragment,flags=re.I)
        named=False
        if isinstance(horse_name,str) and horse_name.strip():
            m=re.match(re.escape(horse_name.strip())+r"\s+",body,re.I)
            if m:
                named=True;body=body[m.end():]
        event=None
        if named or implicit_allowed:
            for rule,kind,value,polarity in COMPILED:
                m=rule.fullmatch(body)
                if m:
                    stage=m.groupdict().get("stage")
                    phase=STAGES[stage.lower()] if stage else "FINISH" if kind=="FINISH_BEHAVIOR" else None
                    line=m.groupdict().get("line")
                    event={"kind":kind,"value":value,"polarity":polarity,"phase":phase,
                           "line":LINE[line.lower()] if line else None,
                           "evidence":{"text":fragment,"start":a,"end":b},
                           "attribution":"NAMED_HORSE" if named else "HORSE_COMMENT_IMPLICIT_SUBJECT"}
                    break
        if event is None:
            out["unmatched_clause_count"]+=1;implicit_allowed=False
        else:
            out["events"].append(event);implicit_allowed=True
    out["status"]=("NO_SUPPORTED_OBSERVATION" if not out["events"] else
                   "PARTIAL" if out["unmatched_clause_count"] else "EXTRACTED_QUALITATIVE")
    return out
