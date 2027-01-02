"""Conservative, versioned French commentary observations, not timing labels."""
import re

LEGACY_VERSION = "cpk5-comment-chronology-v1"
V2_VERSION = "cpk5-comment-chronology-v2"
V3_VERSION = "cpk5-comment-chronology-v3"
V4_VERSION = "cpk5-comment-chronology-v4"
VERSION = "cpk5-comment-chronology-v5"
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
SPLIT_V2=re.compile(r"[,;.!?]+|\s+(?=(?:puis\s+|(?:et|mais)\s+(?:a\s+|s['’]est\s+|est\s+|n['’]a\s+|bloqué[e]?" + chr(8) + r")))",re.I)
SPLIT_V3=re.compile(r"[,;.!?]+|\s+(?=(?:puis\s+|(?:et|mais)\s+(?:a\s+|s['’]est\s+|est\s+|n['’]a\s+|bloqué[e]?\b)))",re.I)


# V3 development vocabulary, based only on the designated training races.
V3_STAGES={**V2_STAGES,"au début de la montée":"EARLY_ASCENT"}
V3_STAGE=r"(?P<stage>"+"|".join(re.escape(s) for s in V3_STAGES)+r")"
V3_RULES=(
    (r"s['’]est rabattu[e]? en tête","POSITION","TOOK_LEAD","AFFIRMED"),
    (r"vite à proximité du groupe de tête","POSITION","NEAR_LEADERS","AFFIRMED"),
    (r"vite au sein du peloton","POSITION","IN_PACK","AFFIRMED"),
    (r"vite dans la seconde moitié du peloton","POSITION","REAR_HALF","AFFIRMED"),
    (r"vite dans le dernier tiers du peloton","POSITION","REAR_THIRD","AFFIRMED"),
    (r"(?:a figuré|(?:progressivement )?relégué[e]?) en queue de peloton","POSITION","REAR_GROUP","AFFIRMED"),
    (r"(?:s['’]est retrouvé[e]? |a figuré )?sur (?:une|la) "+V2_L+r" ligne","POSITION","ON_LINE","AFFIRMED"),
    (r"a progressé en dehors(?: un peu plus loin)?","POSITION_CHANGE","MOVED_FORWARD_OUTSIDE","AFFIRMED"),
    (r"a (?:rapidement )?gagné un rang","POSITION_CHANGE","MOVED_FORWARD","AFFIRMED"),
    (r"a parfaitement (?:soutenu|prolongé) son effort","EFFORT","SUSTAINED_EFFORT","AFFIRMED"),
    (r"a terminé convenablement","FINISH_BEHAVIOR","FINISHED_RESPECTABLY","AFFIRMED"),
    (r"a fourni un bon effort final","FINISH_BEHAVIOR","FINAL_EFFORT_GOOD","AFFIRMED"),
    (r"n['’]a pu passer la vitesse supérieure","ACCELERATION","ACCELERATED","NEGATED"),
    (r"(?:n['’]a pu|sans pouvoir) suivre le rythme","EFFORT","FOLLOWED_PACE","NEGATED"),
    (r"s['’]est rapidement montré[e]? fautif|s['’]est rapidement montrée fautive","TRIP_OBSERVATION","FAULT_REPORTED","AFFIRMED"),
    (r"a été disqualifié[e]? en différé","TRIP_OBSERVATION","DISQUALIFICATION_REPORTED","AFFIRMED"),
)
V3_COMPILED=[(re.compile(r"(?:"+pat+r")(?: "+V3_STAGE+r")?",re.I),kind,value,polarity)
             for pat,kind,value,polarity in V2_RULES+V3_RULES]
for pat,kind,value in (
    (r"(?:a été )?relayé[e]? "+V3_STAGE+r" par "+OPPONENT,"POSITION_CHANGE","RELAYED"),
    (r"couvert[e]? aux avant-postes "+V3_STAGE+r" par "+OPPONENT,"POSITION","FRONT_GROUP_COVERED"),
    (r"a été contré[e]? "+V3_STAGE+r" par "+OPPONENT,"TRIP_OBSERVATION","COUNTERED"),
    (r"a emboîté le pas à "+OPPONENT+r" "+V3_STAGE,"POSITION_CHANGE","FOLLOWED_RIVAL"),
):
    V3_COMPILED.append((re.compile(pat,re.I),kind,value,"AFFIRMED"))

# V4: explicit effort context and trip observations. A line is only a
# location, not evidence of cover, speed, disadvantage or a causal effect.
V4_STAGES={**V3_STAGES,"en montant":"ASCENT","au tournant":"TURN_UNSPECIFIED",
           "dans les 100 derniers mètres":"LAST_100_METERS",
           "dans les cent derniers mètres":"LAST_100_METERS"}
V4_STAGE=r"(?P<stage>"+"|".join(re.escape(s) for s in V4_STAGES)+r")"
V4_RULES=(
    (r"(?:a progressé|s['’]est rapproché[e]?|a fait son effort) à l['’]abri(?: d['’]autres chevaux)?",
     "EFFORT","EFFORT_WITH_COVER","AFFIRMED"),
    (r"(?:a progressé|s['’]est rapproché[e]?|a fait son effort) (?:sans abri|nez au vent)",
     "EFFORT","EFFORT_WITHOUT_COVER","AFFIRMED"),
    (r"a (?:dépensé|fourni) son effort","EFFORT","EXPENDED_EFFORT","AFFIRMED"),
    (r"(?:a )?décroché","POSITION_CHANGE","DROPPED_BY_GROUP","AFFIRMED"),
    (r"a faibli|a faibli progressivement","EFFORT","WEAKENED","AFFIRMED"),
    (r"a perdu de la vitesse|a ralenti","EFFORT","LOST_SPEED_REPORTED","AFFIRMED"),
    (r"a perdu du temps","TRIP_OBSERVATION","LOST_TIME_REPORTED","AFFIRMED"),
    (r"a tardé à trouver (?:le passage|l['’]ouverture)","TRIP_OBSERVATION","DELAYED_CLEAR_RUN","AFFIRMED"),
    (r"n['’]a (?:pas )?pu trouver (?:le passage|l['’]ouverture)",
     "TRIP_OBSERVATION","FOUND_CLEAR_RUN","NEGATED"),
    (r"a (?:lancé|placé) son attaque|a attaqué","EFFORT","ATTACKED","AFFIRMED"),
    (r"bien finir","FINISH_BEHAVIOR","FINISHED_WELL","AFFIRMED"),
)
V4_COMPILED=[(re.compile(r"(?:"+pat+r")(?: "+V4_STAGE+r")?",re.I),kind,value,polarity)
             for pat,kind,value,polarity in V4_RULES+V2_RULES+V3_RULES]+V3_COMPILED
# Whitelist the infinitive continuation; don't split arbitrary future or
# hypothetical clauses. Evidence retains the exact conjunction and text.
SPLIT_V4=re.compile(SPLIT_V3.pattern+r"|\s+(?=avant de bien finir(?:[,;.!?]|$))",re.I)

# V5: development on 2027-01-01 R1C6 only. Named rivals are explicit
# grammatical objects, must match a unique other participant and never
# reset attribution to the commented runner. No fuzzy name matching.
V5_STAGES={**V4_STAGES,"à la sortie de la plaine":"PLAIN_EXIT"}
V5_STAGE=r"(?P<stage>"+"|".join(re.escape(s) for s in V5_STAGES)+r")"
RIVAL=r"(?P<rival>"+OPPONENT+r")"
V5_RULES=(
    (r"longtemps à l['’]arrière-garde","POSITION","REAR_GROUP","AFFIRMED"),
    (r"dans le wagon de trois","POSITION","WIDE_GROUP","AFFIRMED"),
    (r"repris au début","TRIP_OBSERVATION","RESTRAINED_EARLY","AFFIRMED"),
    (r"vite dans le dernier tiers du peloton","POSITION","REAR_THIRD","AFFIRMED"),
    (r"a pris le wagon de trois","POSITION_CHANGE","JOINED_WIDE_GROUP","AFFIRMED"),
    (r"rabattu[e]? sur (?:une|la) "+V2_L+r" ligne","POSITION","ON_LINE","AFFIRMED"),
    (r"rapproché[e]? sur (?:une|la) "+V2_L+r" ligne","POSITION_CHANGE","MOVED_FORWARD","AFFIRMED"),
    (r"rapproché[e]? aux avant-postes","POSITION_CHANGE","MOVED_TO_FRONT_GROUP","AFFIRMED"),
    (r"rapproché[e]? en dehors pour venir aux avant-postes","POSITION_CHANGE","MOVED_TO_FRONT_GROUP_OUTSIDE","AFFIRMED"),
    (r"s['’]est décalé[e]? à deux","POSITION_CHANGE","SHIFTED_LATERALLY","AFFIRMED"),
    (r"a subi les attaques","TRIP_OBSERVATION","ATTACKS_SUBJECTED","AFFIRMED"),
    (r"a très bien sprinté","EFFORT","SPRINTED_WELL","AFFIRMED"),
    (r"a fait nettement la différence","FINISH_BEHAVIOR","FINAL_DIFFERENCE_REPORTED","AFFIRMED"),
    (r"a bien prolongé son effort jusqu['’]au bout(?: pour prendre la (?:première|deuxième|troisième|quatrième|cinquième) place)?",
     "EFFORT","SUSTAINED_EFFORT","AFFIRMED"),
    (r"s['’]est montré[e]? courageux jusqu['’]au bout","FINISH_BEHAVIOR","FINAL_EFFORT_GOOD","AFFIRMED"),
    (r"a tardé à pouvoir être lancé[e]?","TRIP_OBSERVATION","DELAYED_LAUNCH","AFFIRMED"),
    (r"n['’]a pu changer de vitesse","ACCELERATION","ACCELERATED","NEGATED"),
    (r"n['’]a pu se relancer","EFFORT","RELAUNCHED_EFFORT","NEGATED"),
    (r"sans pouvoir se rapprocher","POSITION_CHANGE","MOVED_FORWARD","NEGATED"),
    (r"s['’]est vite enlevé[e]?","TRIP_OBSERVATION","FAULT_REPORTED","AFFIRMED"),
    (r"a rapidement été décramponné[e]?","POSITION_CHANGE","DROPPED_BY_GROUP","AFFIRMED"),
    (r"bien terminer","FINISH_BEHAVIOR","FINISHED_WELL","AFFIRMED"),
    (r"revenir terminer très convenablement","FINISH_BEHAVIOR","FINISHED_RESPECTABLY","AFFIRMED"),
)
V5_COMPILED=[(re.compile(r"(?:"+pat+r")(?: "+V5_STAGE+r")?",re.I),kind,value,polarity)
             for pat,kind,value,polarity in V5_RULES+V4_RULES+V2_RULES+V3_RULES]
# No legacy named-opponent regex is included without the roster guard.
for pat,kind,value,polarity in (
    (r"(?:a progressé|s['’]est rapproché[e]?|a fait son effort) à l['’]abri (?:de |d['’])"+RIVAL+r"(?: "+V5_STAGE+r")?",
     "EFFORT","EFFORT_WITH_COVER","AFFIRMED"),
    (r"à l['’]abri (?:de |d['’])"+RIVAL+r"(?: "+V5_STAGE+r")?",
     "POSITION","COVERED_POSITION","AFFIRMED"),
    (r"(?:a été )?relayé[e]? "+V5_STAGE+r" par "+RIVAL,"POSITION_CHANGE","RELAYED","AFFIRMED"),
    (r"(?:couvert[e]? aux avant-postes|couvert[e]?) "+V5_STAGE+r" par "+RIVAL,"POSITION","FRONT_GROUP_COVERED","AFFIRMED"),
    (r"a été contré[e]? "+V5_STAGE+r" par "+RIVAL,"TRIP_OBSERVATION","COUNTERED","AFFIRMED"),
    (r"a emboîté le pas à "+RIVAL+r" "+V5_STAGE,"POSITION_CHANGE","FOLLOWED_RIVAL","AFFIRMED"),
    (r"échouant d['’]un rien face à "+RIVAL,"FINISH_BEHAVIOR","NARROWLY_BEATEN_REPORTED","AFFIRMED"),
    (r"résistant d['’]un rien à "+RIVAL,"FINISH_BEHAVIOR","NARROW_RESISTANCE_REPORTED","AFFIRMED"),
    (r"moins vite que "+RIVAL,"FINISH_BEHAVIOR","RELATIVE_SLOWER_REPORTED","AFFIRMED"),
):
    V5_COMPILED.append((re.compile(pat,re.I),kind,value,polarity))
V5_NEUTRAL=re.compile(r"(?:à deux|à trois|à la corde|en dedans|au centre|par le jeu des relais|non sans jouer des coudes)",re.I)
SPLIT_V5=re.compile(SPLIT_V4.pattern+r"|\s+(?=(?:et|mais)\s+(?:vite\s+|couvert[e]?\s+|moins vite que\s+)|avant de (?:bien terminer|revenir terminer très convenablement)(?:[,;.!?]|$))",re.I)

def _name_key(name):
    import unicodedata
    return " ".join(unicodedata.normalize("NFC",name).replace("’","'").casefold().split()) if isinstance(name,str) else None

def _verified_rival(name,horse_name,roster_names):
    own,key=_name_key(horse_name),_name_key(name)
    if not own or not key or key==own or not isinstance(roster_names,(list,tuple)):
        return None
    matching=[n for n in roster_names if _name_key(n)==key]
    if len(matching)!=1 or sum(_name_key(n)==own for n in roster_names)!=1:
        return None
    return matching[0]

def _extract_v2(text,*,source=None,horse_name=None,version=V2_VERSION,roster_names=None):
    compiled,split,stages={V2_VERSION:(V2_COMPILED,SPLIT_V2,V2_STAGES),
                            V3_VERSION:(V3_COMPILED,SPLIT_V3,V3_STAGES),
                            V4_VERSION:(V4_COMPILED,SPLIT_V4,V4_STAGES),
                            VERSION:(V5_COMPILED,SPLIT_V5,V5_STAGES)}[version]
    out={"version":version,"source":source,"order_basis":"COMMENT_TEXT_ORDER_ONLY",
         "evidence_kind":"QUALITATIVE_COMMENT_NOT_MEASURED","events":[],
         "unmatched_clause_count":0,"status":"MISSING"}
    if not isinstance(text,str) or not text.strip():
        return out
    spans=[];start=0
    for sep in split.finditer(text):
        spans.append((start,sep.start()));start=sep.end()
    spans.append((start,len(text)))
    implicit_allowed=True
    for a,b in spans:
        while a<b and text[a].isspace():a+=1
        while b>a and text[b-1].isspace():b-=1
        if a==b:continue
        fragment=text[a:b]
        prefix=r"^(?:puis|et|mais|avant de)\s+" if version in (V4_VERSION,VERSION) else r"^(?:puis|et|mais)\s+"
        body=re.sub(prefix,"",fragment,flags=re.I)
        named=False
        if isinstance(horse_name,str) and horse_name.strip():
            m=re.match(re.escape(horse_name.strip())+r"\s+",body,re.I)
            if m:
                named=True;body=body[m.end():]
        if implicit_allowed and ((V5_NEUTRAL if version==VERSION else NEUTRAL).fullmatch(body) or body.lower() in stages):
            # A standalone phase is retained only in the source, not attached
            # to an arbitrary preceding event.
            out["unmatched_clause_count"]+=1
            continue
        event=None
        # An infinitive alone is not a completed observation. Only the
        # explicit continuation of an attributed V4 clause can support it.
        continuation_ok=not (version in (V4_VERSION,VERSION) and body.lower() in (("bien finir","bien terminer","revenir terminer très convenablement") if version==VERSION else ("bien finir",)) and not re.match(r"^avant de\s+",fragment,re.I))
        if (named or implicit_allowed) and continuation_ok:
            for rule,kind,value,polarity in compiled:
                m=rule.fullmatch(body)
                if m:
                    rival=m.groupdict().get("rival")
                    verified_rival=_verified_rival(rival,horse_name,roster_names) if rival else None
                    if rival and verified_rival is None:
                        continue
                    stage=m.groupdict().get("stage");line=m.groupdict().get("line")
                    event={"kind":kind,"value":value,"polarity":polarity,
                           "phase":stages[stage.lower()] if stage else "FINISH" if kind=="FINISH_BEHAVIOR" else None,
                           "line":V2_LINE[line.lower()] if line else None,
                           "evidence":{"text":fragment,"start":a,"end":b},
                           "attribution":"NAMED_HORSE" if named else "HORSE_COMMENT_IMPLICIT_SUBJECT"}
                    if verified_rival is not None:
                        event["rival_name"]=verified_rival
                    break
        if event is None:
            out["unmatched_clause_count"]+=1;implicit_allowed=False
        else:
            out["events"].append(event);implicit_allowed=True
    out["status"]=("NO_SUPPORTED_OBSERVATION" if not out["events"] else
                   "PARTIAL" if out["unmatched_clause_count"] else "EXTRACTED_QUALITATIVE")
    return out


def extract_chronology(text,*,source=None,horse_name=None,version=VERSION,roster_names=None):
    if version==LEGACY_VERSION:return _extract_v1(text,source=source,horse_name=horse_name)
    if version in (V2_VERSION,V3_VERSION,V4_VERSION,VERSION):return _extract_v2(text,source=source,horse_name=horse_name,version=version,roster_names=roster_names)
    raise ValueError("Version de chronologie inconnue.")
