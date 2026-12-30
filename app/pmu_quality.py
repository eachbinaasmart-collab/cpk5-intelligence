"""Contrôles de qualité et provenance pour les réponses PMU brutes."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from app.pmu_history import read_history, starter_coverage
from app.sporting_dataset import valid_market_report

REQUIRED_PARTICIPANT_FIELDS = (
    "idCheval", "nom", "numPmu", "statut",
    "nombreCourses", "nombreVictoires", "nombrePlaces",
)
KNOWN_STATUSES = {"PARTANT", "NON_PARTANT"}


def provenance_record(
    *,
    source_url: str,
    fetched_at: str,
    http_status: int,
    content_type: str,
    raw_body: bytes,
    payload: Any,
) -> dict[str, Any]:
    """Construit une preuve de collecte; raw_sha256 porte sur les octets reçus."""
    return {
        "source": "PMU_TURFINFO",
        "source_url": source_url,
        "fetched_at": fetched_at,
        "http_status": http_status,
        "content_type": content_type,
        "raw_sha256": hashlib.sha256(raw_body).hexdigest(),
        "raw_bytes": len(raw_body),
        "payload_sha256": hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest(),
    }


def audit_participants(
    payload: dict[str, Any],
    *,
    declared_count: int | None = None,
) -> dict[str, Any]:
    """Contrôle structure, identifiants, statuts et champs obligatoires."""
    issues: list[dict[str, str]] = []
    participants = payload.get("participants") if isinstance(payload, dict) else None

    if not isinstance(participants, list):
        return {
            "status": "FAIL",
            "history_starters": starter_coverage([]),
            "participants_count": 0,
            "partants_count": 0,
            "non_partants_count": 0,
            "issues": [{"severity": "ERROR", "code": "PARTICIPANTS_NOT_LIST", "message": "participants[] absent ou invalide"}],
        }

    def add(severity: str, code: str, message: str) -> None:
        issues.append({"severity": severity, "code": code, "message": message})

    nums, ids = [], []
    for index, runner in enumerate(participants):
        if not isinstance(runner, dict):
            continue
        number, horse = runner.get("numPmu"), runner.get("idCheval")
        if type(number) is int and number > 0:
            nums.append(number)
        elif number is not None:
            add("ERROR", "INVALID_NUMBER", f"Participant {index} : numéro PMU invalide")
        if type(horse) in (int, str) and str(horse).strip():
            ids.append(str(horse).strip())
        elif horse is not None:
            add("ERROR", "INVALID_ID", f"Participant {index} : identifiant invalide")
    if len(nums) != len(set(nums)):
        add("ERROR", "DUPLICATE_NUMPMU", "Numéros PMU dupliqués")
    if len(ids) != len(set(ids)):
        add("ERROR", "DUPLICATE_HORSE_ID", "Identifiants cheval dupliqués")

    partants = 0
    non_partants = 0
    for index, runner in enumerate(participants):
        if not isinstance(runner, dict):
            add("ERROR", "RUNNER_NOT_OBJECT", f"Participant index {index} n'est pas un objet")
            continue
        for field in REQUIRED_PARTICIPANT_FIELDS:
            if runner.get(field) is None or runner.get(field) == "":
                add("ERROR", "REQUIRED_FIELD_MISSING", f"Participant {index}: champ {field} absent")
        status = runner.get("statut")
        if status == "PARTANT":
            partants += 1
            state = read_history(runner)["status"]
            problem = {"MISSING": "absente", "INVALID": "non reconnue",
                       "CONFLICT": "incohérente avec la carrière"}.get(state)
            if problem:
                add("WARNING", f"HISTORY_{state}",
                    f"Participant {runner.get('numPmu', index)}: musique {problem}")
        elif status == "NON_PARTANT":
            non_partants += 1
        else:
            add("WARNING", "UNKNOWN_STATUS", f"Participant {index}: statut {status!r} non reconnu")

        if status == "NON_PARTANT":
            continue
        if runner.get("dernierRapportDirect") is None:
            add("WARNING", "ODDS_MISSING", f"Participant {runner.get('numPmu', index)}: rapport direct absent")
        elif not valid_market_report(runner["dernierRapportDirect"]):
            add("WARNING", "ODDS_INVALID", f"Participant {index}: cote inutilisable")
        history = runner.get("musique")
        if status == "PARTANT" and isinstance(history, str) and len(history) > 64:
            add("WARNING", "HISTORY_UNUSUAL_LENGTH", f"Musique longue pour participant {runner.get('numPmu', index)}")

    if declared_count is not None and len(participants) != declared_count:
        add("ERROR", "DECLARED_COUNT_MISMATCH", f"{len(participants)} fiches reçues pour {declared_count} déclarés")
    if participants and not partants:
        add("ERROR", "NO_STARTERS", "Aucun partant confirmé")
    if not participants:
        add("ERROR", "EMPTY_PARTICIPANTS", "Liste des participants vide")

    status = "FAIL" if any(i["severity"] == "ERROR" for i in issues) else (
        "WARN" if issues else "PASS"
    )
    return {
        "status": status,
        "history_starters": starter_coverage(participants),
        "participants_count": len(participants),
        "partants_count": partants,
        "non_partants_count": non_partants,
        "declared_count": declared_count,
        "issues": issues,
    }
