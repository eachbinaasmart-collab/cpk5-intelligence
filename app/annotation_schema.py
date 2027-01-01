"""Frozen business vocabulary for qualitative race-event annotation.

Independent of any extraction grammar or model version. Unsupported model
events must remain eligible gold observations and count as false negatives.
Changes require an explicit new taxonomy version and independent review.
"""
import hashlib
import json
import unicodedata

TAXONOMY_VERSION = "cpk5-chronology-business-taxonomy-v1"

# Explicit domain inventory. Includes historical human/provisional annotation
# categories even if the model has no matching extraction rule.
_EVENT_VALUES = {
    "ACCELERATION": ("ACCELERATED",),
    "EFFORT": ("ATTACKED","EFFORT_WITHOUT_COVER","EFFORT_WITH_COVER","EXPENDED_EFFORT",
               "FOLLOWED_LEADERS","FOLLOWED_PACE","LOST_SPEED_REPORTED","RELAUNCHED_EFFORT",
               "SPRINTED_WELL","SUSTAINED_EFFORT","THREATENING","WEAKENED"),
    "FINISH_BEHAVIOR": ("FINAL_DIFFERENCE_REPORTED","FINAL_EFFORT_GOOD","FINISHED_POORLY",
                        "FINISHED_RESPECTABLY","FINISHED_WELL","NARROWLY_BEATEN_REPORTED",
                        "NARROW_RESISTANCE_REPORTED","RELATIVE_SLOWER_REPORTED","WON_STRONGLY_REPORTED"),
    "POSITION": ("COVERED_POSITION","FRONT_GROUP","FRONT_GROUP_COVERED","IN_PACK","NEAR_LEADERS",
                 "ON_LINE","REAR_GROUP","REAR_HALF","REAR_THIRD","RETAINED_LEAD","STARTED_BEHIND",
                 "TOOK_LEAD","WIDE_GROUP","WIDE_UNCOVERED"),
    "POSITION_CHANGE": ("DROPPED_BY_GROUP","FOLLOWED_RIVAL","JOINED_WIDE_GROUP","LOST_RANKS",
                        "MOVED_BACK","MOVED_FORWARD","MOVED_FORWARD_OUTSIDE","MOVED_OUTSIDE",
                        "MOVED_TO_FRONT_GROUP","MOVED_TO_FRONT_GROUP_OUTSIDE","OVERTAKEN",
                        "RELAYED","SHIFTED_LATERALLY"),
    "TRIP_OBSERVATION": ("ABLE_TO_EXPRESS","ATTACKS_SUBJECTED","BLOCKED","COUNTERED",
                         "DELAYED_CLEAR_RUN","DELAYED_LAUNCH","DISQUALIFICATION_REPORTED",
                         "FAULT_REPORTED","FAVORABLE_RUN","FOUND_CLEAR_RUN","LOST_TIME_REPORTED",
                         "RESTRAINED_EARLY"),
}
EVENT_TYPES = frozenset((kind, value) for kind, values in _EVENT_VALUES.items() for value in values)
PHASES = frozenset(("ASCENT","BOTTOM_OF_DESCENT","DEPARTURE","DESCENT","EARLY_ASCENT",
                    "FINISH","FIRST_TURN","HOME_STRAIGHT","HOME_STRAIGHT_ENTRY","LAST_100_METERS",
                    "LAST_TURN","MID_HOME_STRAIGHT","PLAIN","PLAIN_EXIT","TOP_OF_ASCENT","TURN_UNSPECIFIED"))
POLARITIES = frozenset(("AFFIRMED", "NEGATED"))
LINES = frozenset(range(1,9))


def taxonomy_manifest():
    """Return a fresh, serializable copy for independent reviewers."""
    return {"version":TAXONOMY_VERSION,
            "event_types":{k:sorted(v) for k,v in sorted(_EVENT_VALUES.items())},
            "phases":sorted(PHASES),"polarities":sorted(POLARITIES),"lines":sorted(LINES),
            "definitions":{
                "OVERTAKEN":"Le cheval commenté est explicitement dépassé par un autre partant ; ne pas le déduire d'un mauvais classement.",
                "STARTED_BEHIND":"Le cheval commenté est explicitement décrit comme parti en retrait ; une position en retrait plus tard dans la course ne suffit pas.",
            },
            "policy":"Observations qualitatives explicites uniquement ; phase, ligne et rival inconnus restent null. Aucun chrono déduit."}


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,
                                     allow_nan=False).encode("utf-8")).hexdigest()


TAXONOMY_SHA256 = _digest(taxonomy_manifest())


def validate_taxonomy_binding(document, *, full=False):
    if (document.get("taxonomy_version")!=TAXONOMY_VERSION
            or document.get("taxonomy_sha256")!=TAXONOMY_SHA256
            or (full and document.get("taxonomy")!=taxonomy_manifest())):
        raise ValueError("Taxonomie métier absente ou divergente; rééditer la fiche avant annotation.")


def _name_key(name):
    return " ".join(unicodedata.normalize("NFC",name).replace("’","'").casefold().split()) if isinstance(name,str) else None


def _verified_rival(name,horse_name,roster_names):
    own,key=_name_key(horse_name),_name_key(name)
    if not own or not key or key==own or not isinstance(roster_names,(list,tuple)):
        return None
    matching=[n for n in roster_names if _name_key(n)==key]
    if len(matching)!=1 or sum(_name_key(n)==own for n in roster_names)!=1:
        return None
    return matching[0]


def validate_gold_event(event, *, horse_name, roster_names):
    if not isinstance(event, dict):
        raise ValueError("Événement annoté invalide.")
    kind, value = event.get("kind"), event.get("value")
    if not isinstance(kind, str) or not isinstance(value, str) or (kind, value) not in EVENT_TYPES:
        raise ValueError("Catégorie ou valeur hors taxonomie métier.")
    polarity = event.get("polarity")
    if not isinstance(polarity, str) or polarity not in POLARITIES:
        raise ValueError("Polarité invalide.")
    if "phase" not in event or "line" not in event:
        raise ValueError("Phase ou ligne non renseignée.")
    phase, line = event["phase"], event["line"]
    if phase is not None and (not isinstance(phase, str) or phase not in PHASES):
        raise ValueError("Phase hors taxonomie métier.")
    if line is not None and (type(line) is not int or line not in LINES):
        raise ValueError("Ligne hors taxonomie métier.")
    rival = event.get("rival_name")
    if rival is not None:
        if not isinstance(rival, str) or _verified_rival(rival, horse_name, roster_names) != rival:
            raise ValueError("Rival absent, ambigu, non canonique ou identique au sujet.")
