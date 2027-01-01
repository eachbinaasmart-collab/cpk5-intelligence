"""Conservative, versioned French commentary observations, not timing labels."""
import re

LEGACY_VERSION = "cpk5-comment-chronology-v1"
VERSION = "cpk5-comment-chronology-v2"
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


def _extract_v1(text, *, source=None, horse_name=None):
    """Only explicitly attributed, unambiguous clauses; exact Unicode offsets.
    Text order is the order of reporting, not measured race time.
    Missing or unrecognized text never implies a negative observation.
    """
    out={"version":LEGACY_VERSION,"source":source,"order_basis":"COMMENT_TEXT_ORDER_ONLY",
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


# V2: conventional participial clauses from actual French racing commentary.
# Keep the V1 grammar and implementation above intact for immutable replay.
V2_STAGES={**STAGES,"en plaine":"PLAIN","en haut de la montée":"TOP_OF_ASCENT",
           "à l'entrée de la ligne droite":"HOME_STRAIGHT_ENTRY",
           "à mi-ligne droite":"MID_HOME_STRAIGHT","dans le premier tournant":"FIRST_TURN"}
V2_LINE={**LINE,"sixième":6,"septième":7,"huitième":8}
V2_L=r"(?P<line>"+"|".join(V2_LINE)+r")"
V2_STAGE=r"(?P<stage>"+"|".join(re.escape(s) for s in V2_STAGES)+r")"
# Only explicit uppercase opponent names in pre-defined grammatical roles.
OPPONENT=r"(?-i:[A-ZÉÈÊÀÂÎÔÛÇ][A-ZÉÈÊÀÂÎÔÛÇ'’ -]{1,78})"
V2_RULES=RULES+(
    (r"rabattu[e]? en tête","POSITION","TOOK_LEAD","AFFIRMED"),
    (r"venu[e]? aux avant-postes","POSITION","FRONT_GROUP","AFFIRMED"),
    (r"couvert[e]? aux avant-postes","POSITION","FRONT_GROUP_COVERED","AFFIRMED"),
    (r"(?:progressivement )?relégué[e]? sur (?:une|la) "+V2_L+r" ligne","POSITION_CHANGE","MOVED_BACK","AFFIRMED"),
    (r"(?:longtemps|vite) sur (?:une|la) "+V2_L+r" ligne","POSITION","ON_LINE","AFFIRMED"),
    (r"(?:longtemps|vite) en queue de peloton","POSITION","REAR_GROUP","AFFIRMED"),
    (r"(?:à|a) trois nez au vent","POSITION","WIDE_UNCOVERED","AFFIRMED"),
    (r"rapproché[e]? en dehors","POSITION_CHANGE","MOVED_FORWARD_OUTSIDE","AFFIRMED"),
    (r"s['’]est décalé[e]?(?: un peu plus loin)?","POSITION_CHANGE","SHIFTED_LATERALLY","AFFIRMED"),
    (r"a perdu deux rangs","POSITION_CHANGE","LOST_RANKS","AFFIRMED"),
    (r"(?:a été )?lâché[e]?","POSITION_CHANGE","DROPPED_BY_GROUP","AFFIRMED"),
    (r"(?:a été )?bloqué[e]?","TRIP_OBSERVATION","BLOCKED","AFFIRMED"),
    (r"a terminé (?:honorablement|très convenablement)","FINISH_BEHAVIOR","FINISHED_RESPECTABLY","AFFIRMED"),
    (r"a bien sprinté","EFFORT","SPRINTED_WELL","AFFIRMED"),
    (r"a bien soutenu son effort","EFFORT","SUSTAINED_EFFORT","AFFIRMED"),
    (r"n['’]a pu s['’]exprimer","TRIP_OBSERVATION","ABLE_TO_EXPRESS","NEGATED"),
    (r"n['’]a pas été (?:très )?(?:chanceux|heureux)","TRIP_OBSERVATION","FAVORABLE_RUN","NEGATED"),
    (r"n['’]a pas été menaçant[e]?","EFFORT","THREATENING","NEGATED"),
    (r"n['’]a pu suivre les premiers","EFFORT","FOLLOWED_LEADERS","NEGATED"),
    (r"est venu[e]? en dehors","POSITION_CHANGE","MOVED_OUTSIDE","AFFIRMED"),
    (r"s['’]imposant en force","FINISH_BEHAVIOR","WON_STRONGLY_REPORTED","AFFIRMED"),
)
V2_COMPILED=[(re.compile(r"(?:"+pat+r")(?: "+V2_STAGE+r")?",re.I),kind,value,polarity)
             for pat,kind,value,polarity in V2_RULES]
# Opponent attribution requires an explicit role and name. Do not recognise
# names in arbitrary subordinate clauses.
for pat,kind,value in (
    (r"relayé[e]? "+V2_STAGE+r" par "+OPPONENT,"POSITION_CHANGE","RELAYED"),
    (r"couvert[e]? aux avant-postes "+V2_STAGE+r" par "+OPPONENT,"POSITION","FRONT_GROUP_COVERED"),
    (r"a été contré[e]? "+V2_STAGE+r" par "+OPPONENT,"TRIP_OBSERVATION","COUNTERED"),
    (r"a emboîté le pas à "+OPPONENT+r" "+V2_STAGE,"POSITION_CHANGE","FOLLOWED_RIVAL"),
):
    V2_COMPILED.append((re.compile(pat,re.I),kind,value,"AFFIRMED"))
# The following modifiers are not events and do not change the subject.
# Their evidence is not labelled as pace, incident or causation.
NEUTRAL=re.compile(r"(?:à deux|à la corde|en dedans|au centre|par le jeu des relais|non sans jouer des coudes|à l['’]abri d['’]"+OPPONENT+r")",re.I)
SPLIT_V2=re.compile(r"[,;.!?]+|\s+(?=(?:puis\s+|(?:et|mais)\s+(?:a\s+|s['’]est\s+|est\s+|n['’]a\s+|bloqué[e]?)))",re.I)


def _extract_v2(text,*,source=None,horse_name=None):
    out={"version":VERSION,"source":source,"order_basis":"COMMENT_TEXT_ORDER_ONLY",
         "evidence_kind":"QUALITATIVE_COMMENT_NOT_MEASURED","events":[],
         "unmatched_clause_count":0,"status":"MISSING"}
    if not isinstance(text,str) or not text.strip():
        return out
    spans=[];start=0
    for sep in SPLIT_V2.finditer(text):
        spans.append((start,sep.start()));start=sep.end()
    spans.append((start,len(text)))
    implicit_allowed=True
    for a,b in spans:
        while a<b and text[a].isspace():a+=1
        while b>a and text[b-1].isspace():b-=1
        if a==b:continue
        fragment=text[a:b]
        body=re.sub(r"^(?:puis|et|mais)\s+","",fragment,flags=re.I)
        named=False
        if isinstance(horse_name,str) and horse_name.strip():
            m=re.match(re.escape(horse_name.strip())+r"\s+",body,re.I)
            if m:
                named=True;body=body[m.end():]
        if implicit_allowed and (NEUTRAL.fullmatch(body) or body.lower() in V2_STAGES):
            # A standalone phase is retained only in the source, not attached
            # to an arbitrary preceding event.
            out["unmatched_clause_count"]+=1
            continue
        event=None
        if named or implicit_allowed:
            for rule,kind,value,polarity in V2_COMPILED:
                m=rule.fullmatch(body)
                if m:
                    stage=m.groupdict().get("stage");line=m.groupdict().get("line")
                    event={"kind":kind,"value":value,"polarity":polarity,
                           "phase":V2_STAGES[stage.lower()] if stage else "FINISH" if kind=="FINISH_BEHAVIOR" else None,
                           "line":V2_LINE[line.lower()] if line else None,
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


def extract_chronology(text,*,source=None,horse_name=None,version=VERSION):
    if version==LEGACY_VERSION:return _extract_v1(text,source=source,horse_name=horse_name)
    if version==VERSION:return _extract_v2(text,source=source,horse_name=horse_name)
    raise ValueError("Version de chronologie inconnue.")
