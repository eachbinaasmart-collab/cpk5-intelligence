"""Normalisation prudente des données sportives PMU pour CPK5 Intelligence.

Ce module conserve les valeurs source et rend explicites les champs absents.
Il ne calcule ni score sportif, ni P5, ni blocs E/F.
"""
from __future__ import annotations

from typing import Any
from math import isfinite

from app.pmu_history import read_history

SCHEMA_VERSION = "cpk5-sporting-v2"

DRIVER_DISCIPLINES = {"ATTELE", "TROT_ATTELE"}
GALOP_DISCIPLINES = {"PLAT", "GALOP", "OBSTACLE", "STEEPLECHASE", "HAIE", "CROSS"}


def _number(value: Any) -> int | float | None:
    """Convertit un scalaire numérique sans convertir bool, texte ou valeur absente."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int) or (isinstance(value, float) and isfinite(value)):
        return value
    return None


def valid_market_report(report: Any) -> bool:
    price = _number(report.get("rapport")) if isinstance(report, dict) else None
    return price is not None and price > 1


def _text(value: Any) -> str | None:
    if value is None:
        return None
    result = str(value).strip()
    return result or None


def _person_role(discipline: str) -> str:
    token = discipline.strip().upper()
    if token in DRIVER_DISCIPLINES:
        return "driver"
    if token in GALOP_DISCIPLINES or token in {"MONTE", "TROT_MONTE", "MONTÉ", "TROT_MONTÉ"}:
        return "jockey"
    return "unknown"


def normalize_race_context(course: dict[str, Any], *, race_date: str,
                            meeting: int, race: int) -> dict[str, Any]:
    """Normalise le contexte observé sans interpréter les champs non documentés."""
    discipline = _text(course.get("specialite") or course.get("discipline"))
    return {
        "schema_version": SCHEMA_VERSION,
        "race_date": race_date,
        "meeting": meeting,
        "race": race,
        "race_name": _text(course.get("libelle")),
        "discipline": discipline,
        "distance_m": _number(course.get("distance")),
        "track_direction_raw": course.get("corde"),
        "course_layout_raw": course.get("parcours"),
        "declared_runners": _number(course.get("nombreDeclaresPartants")),
        "race_status_raw": course.get("statut"),
        "conditions_raw": course.get("conditions"),
        "source_raw": course,
    }


def normalize_pmu_participant(participant: dict[str, Any], *,
                              discipline: str) -> dict[str, Any]:
    """Produit une ligne normalisée tout en conservant les champs PMU bruts.

    nombrePlaces reste une statistique source non interprétée : sa définition
    ne permet pas de l'assimiler à un nombre de top-5.
    """
    role = _person_role(discipline)
    music = _text(participant.get("musique"))
    direct_report = participant.get("dernierRapportDirect")
    reference_report = participant.get("dernierRapportReference")

    missing = []
    history = read_history(participant)
    flag = {"MISSING": "MUSIQUE_MANQUANTE", "INVALID": "MUSIQUE_INVALIDE",
            "CONFLICT": "MUSIQUE_INCOHERENTE"}.get(history["status"])
    if flag:
        missing.append(flag)
    if _number(participant.get("nombreCourses")) is None:
        missing.append("NOMBRE_COURSES_MANQUANT")
    if _number(participant.get("nombreVictoires")) is None:
        missing.append("NOMBRE_VICTOIRES_MANQUANT")
    withdrawn = participant.get("statut") == "NON_PARTANT"
    if withdrawn:
        market_status = "NOT_APPLICABLE"
    elif direct_report is None:
        market_status = "MISSING"
        missing.append("COTE_DIRECTE_MANQUANTE")
    elif not valid_market_report(direct_report):
        market_status = "INVALID"
        missing.append("COTE_DIRECTE_INVALIDE")
    else:
        market_status = "AVAILABLE"

    return {
        "schema_version": SCHEMA_VERSION,
        "horse_id": _text(participant.get("idCheval")),
        "number": _number(participant.get("numPmu")),
        "name": _text(participant.get("nom")),
        "status": _text(participant.get("statut")),
        "age": _number(participant.get("age")),
        "sex": _text(participant.get("sexe")),
        "discipline": discipline,
        "person_role": role,
        "person_name": _text(participant.get("driver")),
        "trainer_name": _text(participant.get("entraineur")),
        "music_raw": music,
        "career_starts_raw": _number(participant.get("nombreCourses")),
        "career_wins_raw": _number(participant.get("nombreVictoires")),
        "career_places_raw_uninterpreted": _number(participant.get("nombrePlaces")),
        "career_second_places_raw": _number(participant.get("nombrePlacesSecond")),
        "career_third_places_raw": _number(participant.get("nombrePlacesTroisieme")),
        "earnings_raw": participant.get("gainsParticipant"),
        "direct_report_raw": direct_report,
        "reference_report_raw": reference_report,
        "handicap_value_raw": _number(participant.get("handicapValeur")),
        "handicap_weight_raw": _number(participant.get("handicapPoids")),
        "trot_shoeing_raw": participant.get("deferre"),
        "trot_start_position_raw": participant.get("placeCorde"),
        "trot_handicap_distance_raw": participant.get("handicapDistance"),
        "chrono": None,
        "chrono_status": "CHRONO_MANQUANT",
        "music_parse_status": history["status"],
        "music_history": history,
        "market_data_status": market_status,
        "quality_flags": missing,
        "source_raw": participant,
    }
