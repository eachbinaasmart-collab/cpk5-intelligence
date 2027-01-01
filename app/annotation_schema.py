"""V5 label vocabulary only; no model predictions or phrase matching.

A valid label is not necessarily factually correct. Independent reviewers must
judge attribution and evidence. The schema must not discard valid observations
just because their polarity is not recognized by the extractor's grammar.
"""
from app.qualitative_chronology import V5_COMPILED, V5_STAGES, V2_LINE, _verified_rival

EVENT_TYPES = frozenset((kind, value) for _, kind, value, _ in V5_COMPILED)
PHASES = frozenset(V5_STAGES.values()) | {"FINISH"}
POLARITIES = frozenset(("AFFIRMED", "NEGATED"))
LINES = frozenset(V2_LINE.values())


def validate_gold_event(event, *, horse_name, roster_names):
    if not isinstance(event, dict):
        raise ValueError("Événement annoté invalide.")
    kind, value = event.get("kind"), event.get("value")
    if not isinstance(kind, str) or not isinstance(value, str) or (kind, value) not in EVENT_TYPES:
        raise ValueError("Catégorie ou valeur hors taxonomie V5.")
    polarity = event.get("polarity")
    if not isinstance(polarity, str) or polarity not in POLARITIES:
        raise ValueError("Polarité invalide.")
    if "phase" not in event or "line" not in event:
        raise ValueError("Phase ou ligne non renseignée.")
    phase, line = event["phase"], event["line"]
    if phase is not None and (not isinstance(phase, str) or phase not in PHASES):
        raise ValueError("Phase hors taxonomie V5.")
    if line is not None and (type(line) is not int or line not in LINES):
        raise ValueError("Ligne hors taxonomie V5.")
    rival = event.get("rival_name")
    if rival is not None:
        # Exact canonical roster spelling for strict scoring; normalized
        # matching also detects ambiguous names and self-reference.
        if not isinstance(rival, str) or _verified_rival(rival, horse_name, roster_names) != rival:
            raise ValueError("Rival absent, ambigu, non canonique ou identique au sujet.")
