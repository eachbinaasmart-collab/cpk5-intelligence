"""PMU programme metadata for evaluation cohorts, never a model feature."""
from dataclasses import asdict

from app.pmu_sporting_bridge import _course

QUINTE_PLUS = "QUINTE_PLUS"
ORDINARY = "ORDINARY"
UNKNOWN = "UNKNOWN"
COHORTS = (QUINTE_PLUS, ORDINARY, UNKNOWN)
PRE_START = {"PROGRAMMEE", "COURSE_NON_PARTIE", "ROUGE_AUX_PARTANTS", "DEPART_DANS_TROIS_MINUTES"}
# Explicitly observed PMU types. New or incomplete enumerations are not
# negative evidence. Super Pick 5 is NOT Quinté+.
QUINTE_TYPES = {"E_QUINTE_PLUS", "QUINTE_PLUS"}
OTHER_TYPES = {
    "E_SIMPLE_GAGNANT", "E_SIMPLE_PLACE", "E_COUPLE_GAGNANT", "E_COUPLE_PLACE",
    "E_COUPLE_ORDRE", "E_DEUX_SUR_QUATRE", "E_MINI_MULTI", "E_MULTI",
    "E_TIERCE", "E_QUARTE_PLUS", "E_REPORT_PLUS", "E_TRIO", "E_TRIO_ORDRE",
    "E_SUPER_PICK5", "E_SUPER_QUATRE", "COUPLE_ORDRE_INTERNATIONAL",
    "SIMPLE_GAGNANT_INTERNATIONAL", "SIMPLE_PLACE_INTERNATIONAL",
}
# PMU returns electronic AND physical variants in the same programme.
# Recognize only explicit counterparts of already supported types.
OTHER_TYPES |= {kind[2:] for kind in OTHER_TYPES if kind.startswith("E_")}


def programme_status(course):
    """Observed designation (not necessarily valid for prospective use)."""
    bets = course.get("paris")
    if not isinstance(bets, list) or not bets:
        return UNKNOWN
    types = set()
    for bet in bets:
        if not isinstance(bet, dict):
            return UNKNOWN
        kind = bet.get("typePari")
        if not isinstance(kind, str) or not kind or bet.get("codePari", kind) != kind:
            return UNKNOWN
        types.add(kind)
    if types & QUINTE_TYPES:
        return QUINTE_PLUS
    if course.get("hasEParis") is True and types <= OTHER_TYPES:
        return ORDINARY
    return UNKNOWN


def freeze_quinte_status(programme, prepared, frozen_at):
    """Call only after validated pre-race preparation; no post-race query."""
    course = _course(programme.payload, prepared.meeting, prepared.race)
    status = UNKNOWN
    if (programme.ref.snapshot_type == "programme"
            and programme.ref.race_date == prepared.race_date
            and programme.ref.snapshot_id == prepared.programme_id
            and programme.ref.payload_sha256 == prepared.source_hashes[0]
            and programme.fetched_at <= frozen_at < prepared.scheduled_start
            and programme.created_at <= frozen_at
            and course.get("statut") in PRE_START):
        status = programme_status(course)
    return {"status": status, "source": "PMU_PROGRAMME_PARIS",
            "programme_ref": asdict(programme.ref),
            "field": "paris.typePari", "verified_pre_start": status != UNKNOWN}


def frozen_cohort(record):
    """Legacy or missing evidence is never retrospectively promoted."""
    evidence = record.get("quinte_evidence")
    if not isinstance(evidence, dict):
        return UNKNOWN
    status = evidence.get("status")
    refs = record.get("source_refs", [])
    if (status not in (QUINTE_PLUS, ORDINARY)
            or evidence.get("verified_pre_start") is not True
            or evidence.get("source") != "PMU_PROGRAMME_PARIS"
            or evidence.get("field") != "paris.typePari"
            or not refs or evidence.get("programme_ref") != refs[0]):
        return UNKNOWN
    return status
