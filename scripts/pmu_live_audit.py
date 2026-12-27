"""Audit PMU en lecture seule des disciplines présentes dans le programme du jour.

Usage:
  python scripts/pmu_live_audit.py --date 2026-12-26 --output artifacts/pmu_live_audit.json

Le script ne modifie aucune donnée PMU. Il conserve dans le rapport les empreintes
cryptographiques des réponses reçues; l'archivage durable est assuré séparément.
"""
from __future__ import annotations

import argparse
import json
import os
from collections import Counter
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

# Ensure the repository root is importable when this file is run as a script.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.capture import capture_status, priority
from app.sporting_engine import analyze_sport
from app.pmu_quality import audit_participants, provenance_record
from app.pmu_archive import PMUArchiveError, archive_snapshot, verify_snapshot_reads

BASE_URL = "https://online.turfinfo.api.pmu.fr/rest/client/61"
USER_AGENT = "CPK5-Intelligence/1.0 (PMU read-only audit)"
TIMEOUT_SECONDS = 20
MAX_RESPONSE_BYTES = 8_000_000


def date_token(value: str) -> str:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Date attendue au format YYYY-MM-DD.")
    parsed = datetime.strptime(value, "%Y-%m-%d")
    if parsed.strftime("%Y-%m-%d") != value:
        raise ValueError("Date attendue au format YYYY-MM-DD.")
    return parsed.strftime("%d%m%Y")


def classify_course(course: dict[str, Any]) -> str:
    # Les champs structurés priment sur le nom du prix.
    for key in ("specialite", "discipline", "libelle"):
        text = str(course.get(key) or "").upper().replace("É", "E")
        words = set(re.findall(r"[A-Z]+", text))
        if "MONTE" in words:
            return "trot_monte"
        if "ATTELE" in words:
            return "trot_attele"
        if words & {"OBSTACLE", "STEEPLE", "STEEPLECHASE", "HAIE", "HAIES", "CROSS"}:
            return "obstacle"
        if "PLAT" in words:
            return "plat"
    return "unknown"


def extract_meetings(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    root = payload.get("programme", payload)
    if not isinstance(root, dict):
        return []
    meetings = root.get("reunions")
    return meetings if isinstance(meetings, list) else []


def _get_json(url: str, opener: Callable[..., Any]) -> tuple[Any, bytes, int, str]:
    request = Request(url, headers={
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    })
    try:
        with opener(request, timeout=TIMEOUT_SECONDS) as response:
            status = response.status
            content_type = response.headers.get("Content-Type", "")
            if status != 200:
                raise RuntimeError(f"PMU HTTP {status}: {url}")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise RuntimeError("Réponse PMU supérieure à 8 Mo.")
            payload = json.loads(raw.decode("utf-8"))
            return payload, raw, status, content_type
    except HTTPError as exc:
        raise RuntimeError(f"PMU HTTP {exc.code}: {url}") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"PMU inaccessible: {exc}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Réponse PMU non JSON ou encodage inattendu.") from exc


def _url(path: str) -> str:
    return f"{BASE_URL}/{path}?{urlencode({'specialisation': 'INTERNET'})}"


def _arrival_numbers(value: Any) -> list[int]:
    """Flatten PMU ordreArrivee, which is a list of tied-position groups."""
    numbers: list[int] = []
    if not isinstance(value, list):
        return numbers
    for group in value:
        values = group if isinstance(group, list) else [group]
        for item in values:
            try:
                numbers.append(int(item))
            except (TypeError, ValueError):
                continue
    return numbers


def audit_official_result(participants_payload: Any, result_payload: Any) -> dict[str, Any]:
    """Cross-check all starters against PMU's official arrival and incident feed."""
    participants = (
        participants_payload.get("participants")
        if isinstance(participants_payload, dict) else None
    )
    if not isinstance(participants, list) or not participants:
        return {
            "status": "WARN", "participants_count": 0, "starters_count": 0,
            "non_starters_count": 0, "arrivals_count": 0,
            "incident_starters_count": 0, "missing_starters": [],
            "unknown_result_numbers": [], "duplicate_result_numbers": [],
            "reason": "Liste PMU des participants absente ou vide.",
        }
    if not isinstance(result_payload, dict):
        result_payload = {}

    starters: set[int] = set()
    non_starters: set[int] = set()
    participant_numbers: list[int] = []
    unknown_status_numbers: list[Any] = []
    missing_number_count = 0
    for index, runner in enumerate(participants):
        if not isinstance(runner, dict):
            unknown_status_numbers.append(f"index:{index}")
            continue
        raw_number = runner.get("numPmu")
        if raw_number in (None, ""):
            missing_number_count += 1
            number: int | None = None
        else:
            try:
                number = int(raw_number)
                participant_numbers.append(number)
            except (TypeError, ValueError):
                missing_number_count += 1
                number = None
        status_value = runner.get("statut")
        if status_value == "PARTANT" and number is not None:
            starters.add(number)
        elif status_value == "NON_PARTANT" and number is not None:
            non_starters.add(number)
        else:
            unknown_status_numbers.append(number if number is not None else f"index:{index}")
    duplicate_participant_numbers = sorted({
        number for number in participant_numbers if participant_numbers.count(number) > 1
    })

    arrival_numbers = _arrival_numbers(result_payload.get("ordreArrivee"))
    incidents = result_payload.get("incidents")
    incidents = incidents if isinstance(incidents, list) else []
    incident_numbers: set[int] = set()
    incident_number_list: list[int] = []
    incident_type_counts: dict[str, int] = {}
    for incident in incidents:
        if not isinstance(incident, dict):
            continue
        incident_type = str(incident.get("type") or "UNKNOWN")
        numbers = incident.get("numeroParticipants")
        if not isinstance(numbers, list):
            continue
        if incident_type == "NON_PARTANT":
            continue
        incident_type_counts[incident_type] = incident_type_counts.get(incident_type, 0) + len(numbers)
        for number in numbers:
            try:
                parsed_number = int(number)
                incident_numbers.add(parsed_number)
                incident_number_list.append(parsed_number)
            except (TypeError, ValueError):
                continue

    arrival_set = set(arrival_numbers)
    result_number_list = arrival_numbers + incident_number_list
    duplicates = sorted({
        number for number in result_number_list
        if result_number_list.count(number) > 1
    })
    covered = arrival_set | incident_numbers
    missing = sorted(starters - covered)
    unknown = sorted(covered - starters)
    definitive = (
        result_payload.get("arriveeDefinitive") is True
        or result_payload.get("isArriveeDefinitive") is True
    )
    result_status = str(result_payload.get("statut") or "")
    is_complete = (
        definitive and not missing and not unknown and not duplicates and bool(starters)
        and not unknown_status_numbers and not missing_number_count
        and not duplicate_participant_numbers
    )
    if is_complete:
        status = "PASS"
    else:
        status = "WARN"
    reasons = []
    if not definitive:
        reasons.append("Arrivée PMU non déclarée définitive.")
    if missing:
        reasons.append("Partants sans classement ni incident officiel.")
    if unknown:
        reasons.append("Numéros de résultat absents de la liste des partants.")
    if duplicates:
        reasons.append("Numéros dupliqués entre arrivée et incidents.")
    if not starters:
        reasons.append("Aucun partant PMU identifié.")
    if unknown_status_numbers:
        reasons.append("Statut PMU inconnu pour un ou plusieurs participants.")
    if missing_number_count:
        reasons.append("Numéro PMU absent ou invalide.")
    if duplicate_participant_numbers:
        reasons.append("Numéros PMU dupliqués dans les participants.")
    return {
        "status": status,
        "result_status": result_status,
        "arrivee_definitive": definitive,
        "participants_count": len(participants),
        "starters_count": len(starters),
        "non_starters_count": len(non_starters),
        "unknown_status_numbers": unknown_status_numbers,
        "missing_number_count": missing_number_count,
        "duplicate_participant_numbers": duplicate_participant_numbers,
        "arrivals_count": len(arrival_set),
        "incident_starters_count": len(incident_numbers),
        "incident_type_counts": dict(sorted(incident_type_counts.items())),
        "missing_starters": missing,
        "unknown_result_numbers": unknown,
        "duplicate_result_numbers": duplicates,
        "official_arrival_order": result_payload.get("ordreArrivee") or [],
        "reason": " ".join(reasons) if reasons else None,
    }

def scheduled_forecast(course, payload, category):
    """Conserver une prévision expérimentale horodatée ou une abstention explicite."""
    if any(data.get("arriveeDefinitive") or data.get("isArriveeDefinitive") or data.get("ordreArrivee")
           for data in (course, payload)):
        return {"status": "RESULT_PRESENT"}
    participants = payload["participants"]
    if any(r.get("statut") not in ("PARTANT", "NON_PARTANT") for r in participants):
        return {"status": "INVALID_FIELD"}
    if any(r.get("ordreArrivee") is not None or r.get("commentaireApresCourse")
           or r.get("incident") for r in participants if r.get("statut") == "PARTANT"):
        return {"status": "RESULT_PRESENT"}
    try:
        analysis = analyze_sport(participants, category)
    except ValueError as exc:
        return {"status": "INVALID_FIELD", "reason": str(exc)}
    generated = datetime.now(timezone.utc)
    if generated.timestamp() * 1000 >= course["heureDepart"]:
        return {"status": "TOO_LATE"}
    return {"generated_at": generated.isoformat(), "scheduled_ms": course["heureDepart"],
            "analysis": analysis, "status": analysis["status"]}


def run_audit(
    race_date: str,
    *,
    opener: Callable[..., Any] = urlopen,
    previous_checks=(),
) -> dict[str, Any]:
    token = date_token(race_date)
    programme_url = _url(f"programme/{token}")
    programme, raw, status, content_type = _get_json(programme_url, opener)
    received = datetime.now(timezone.utc)
    fetched_at = received.isoformat()
    now_ms = received.timestamp() * 1000
    programme_provenance = provenance_record(
        source_url=programme_url,
        fetched_at=fetched_at,
        http_status=status,
        content_type=content_type,
        raw_body=raw,
        payload=programme,
    )
    snapshots: list[dict[str, Any]] = [{
        "snapshot_type": "programme",
        "race_date": race_date,
        "meeting": None,
        "race": None,
        "provenance": programme_provenance,
        "payload": programme,
    }]

    selected: dict[str, dict[str, Any]] = {}
    for meeting in extract_meetings(programme):
        if not isinstance(meeting, dict):
            continue
        meeting_number = meeting.get("numOfficiel")
        courses = meeting.get("courses")
        if not isinstance(courses, list):
            continue
        for course in courses:
            if not isinstance(course, dict):
                continue
            category = classify_course(course)
            race_number = course.get("numOrdre") or course.get("numCourse")
            if category != "unknown" and meeting_number and race_number:
                if category in selected and priority(course, now_ms) >= priority(selected[category]["course"], now_ms):
                    continue
                selected[category] = {
                    "meeting": int(meeting_number),
                    "race": int(race_number),
                    "course": course,
                }

    checks: list[dict[str, Any]] = []
    for category, item in selected.items():
        meeting_number = item["meeting"]
        race_number = item["race"]
        participants_url = _url(
            f"programme/{token}/R{meeting_number}/C{race_number}/participants"
        )
        payload, body, http_status, response_type = _get_json(participants_url, opener)
        declared = item["course"].get("nombreDeclaresPartants")
        quality = audit_participants(payload, declared_count=declared if isinstance(declared, int) else None)
        provenance = provenance_record(
            source_url=participants_url,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            http_status=http_status,
            content_type=response_type,
            raw_body=body,
            payload=payload,
        )
        snapshots.append({
            "snapshot_type": "participants",
            "race_date": race_date,
            "meeting": meeting_number,
            "race": race_number,
            "provenance": provenance,
            "payload": payload,
        })
        capture = capture_status(item["course"], fetched_at, provenance["fetched_at"])
        forecast = None
        if capture == "BEFORE_SCHEDULE" and quality["status"] != "FAIL":
            forecast = scheduled_forecast(item["course"], payload, category)
        checks.append({
            "capture_status": capture,
            "forecast": forecast,
            "category": category,
            "meeting": meeting_number,
            "race": race_number,
            "race_name": item["course"].get("libelle"),
            "declared_count": declared,
            "quality": quality,
            "provenance": provenance,
        })

    # Contrôle séparé des résultats de la veille : l'ordre d'arrivée est
    # vérifié avant de considérer une course comme candidate au backtest.
    historical_date = (datetime.strptime(race_date, "%Y-%m-%d") - timedelta(days=1)).date().isoformat()
    history_checks: list[dict[str, Any]] = []
    history_error = None
    try:
        history_token = date_token(historical_date)
        history_url = _url(f"programme/{history_token}")
        history_programme, history_raw, history_status, history_type = _get_json(history_url, opener)
        history_selected: dict[str, dict[str, Any]] = {}
        targets = {(c["meeting"], c["race"]) for c in previous_checks
                   if (c.get("forecast") or {}).get("analysis")}
        for meeting in extract_meetings(history_programme):
            if not isinstance(meeting, dict):
                continue
            meeting_number = meeting.get("numOfficiel")
            courses = meeting.get("courses")
            if not isinstance(courses, list):
                continue
            for course in courses:
                if not isinstance(course, dict):
                    continue
                category = classify_course(course)
                race_number = course.get("numOrdre") or course.get("numCourse")
                if category != "unknown" and meeting_number and race_number:
                    chosen = (meeting_number, race_number) in targets
                    if category in history_selected and not chosen:
                        continue
                    history_selected[category] = {
                        "meeting": int(meeting_number), "race": int(race_number), "course": course
                    }
        for category, item in history_selected.items():
            meeting_number, race_number = item["meeting"], item["race"]
            participants_url = _url(
                f"programme/{history_token}/R{meeting_number}/C{race_number}/participants"
            )
            participants_payload, participants_body, participants_http, participants_type = _get_json(
                participants_url, opener
            )
            result_url = _url(f"programme/{history_token}/R{meeting_number}/C{race_number}")
            result_payload, result_body, result_http, result_type = _get_json(result_url, opener)
            participants_provenance = provenance_record(
                source_url=participants_url,
                fetched_at=datetime.now(timezone.utc).isoformat(),
                http_status=participants_http,
                content_type=participants_type,
                raw_body=participants_body,
                payload=participants_payload,
            )
            result_provenance = provenance_record(
                source_url=result_url,
                fetched_at=datetime.now(timezone.utc).isoformat(),
                http_status=result_http,
                content_type=result_type,
                raw_body=result_body,
                payload=result_payload,
            )
            snapshots.extend([
                {
                    "snapshot_type": "participants",
                    "race_date": historical_date,
                    "meeting": meeting_number,
                    "race": race_number,
                    "provenance": participants_provenance,
                    "payload": participants_payload,
                },
                {
                    "snapshot_type": "result",
                    "race_date": historical_date,
                    "meeting": meeting_number,
                    "race": race_number,
                    "provenance": result_provenance,
                    "payload": result_payload,
                },
            ])
            history_checks.append({
                "category": category,
                "meeting": meeting_number,
                "race": race_number,
                "race_name": item["course"].get("libelle"),
                "history_starters": audit_participants(participants_payload)["history_starters"],
                "arrival_audit": audit_official_result(participants_payload, result_payload),
                "participants_provenance": participants_provenance,
                "result_provenance": result_provenance,
            })
        if not history_checks:
            history_error = "Aucune course historique classifiable pour la date précédente."
    except (RuntimeError, ValueError) as exc:
        history_error = str(exc)

    categories_expected = ["trot_attele", "trot_monte", "plat", "obstacle"]
    missing = [category for category in categories_expected if category not in selected]
    failed = any(check["quality"]["status"] == "FAIL" for check in checks)
    current_warning = missing or any(check["quality"]["status"] == "WARN" for check in checks)
    history_warning = history_error is not None or any(
        check["arrival_audit"]["status"] != "PASS" for check in history_checks
    )
    status_value = "FAIL" if failed or not checks else ("WARN" if current_warning or history_warning else "PASS")

    return {
        "audit_version": "1.3",
        "source": "PMU_TURFINFO",
        "race_date": race_date,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "status": status_value,
        "programme_provenance": programme_provenance,
        "categories_checked": sorted(selected),
        "categories_not_present_today": missing,
        "checks": checks,
        "historical_date": historical_date,
        "historical_checks": history_checks,
        "historical_error": history_error,
        "snapshots": snapshots,
        "limitations": [
            "Les catégories absentes du programme du jour ne peuvent pas être validées ce jour-là.",
            "L'audit vérifie la disponibilité et la structure, pas l'exactitude sportive de chaque champ.",
            "Les endpoints Turfinfo ne constituent pas une API développeur contractuellement garantie.",
            "Le rapport local/artefact GitHub n'est pas un stockage durable de production.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit PMU Turfinfo en lecture seule.")
    parser.add_argument("--archive", action="store_true", help="Écrire et vérifier les snapshots D1")
    parser.add_argument("--date", default=datetime.now().astimezone().date().isoformat())
    parser.add_argument("--prior-dir", type=Path, help="Rapports planifiés antérieurs")
    parser.add_argument("--output", default="artifacts/pmu_live_audit.json")
    args = parser.parse_args()

    try:
        previous = []
        if args.prior_dir:
            yesterday = (datetime.strptime(args.date, "%Y-%m-%d").date() - timedelta(days=1)).isoformat()
            for file in sorted(args.prior_dir.glob("*/pmu_live_audit.json")):
                report = json.loads(file.read_text(encoding="utf-8"))
                if report.get("race_date") == yesterday:
                    previous.extend(report["checks"])
        result = run_audit(args.date, previous_checks=previous)
    except (ValueError, RuntimeError) as exc:
        print(f"ÉCHEC AUDIT PMU: {exc}", file=sys.stderr)
        return 1

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    result["pmu_status"] = result["status"]
    archive_url = os.getenv("CPK5_ARCHIVE_URL", "").strip()
    archive_token = os.getenv("CPK5_ARCHIVE_TOKEN", "").strip()
    archive_summary: dict[str, Any] = {"status": "disabled", "snapshots": 0}
    if args.archive and not (archive_url and archive_token):
        archive_summary = {"status": "FAIL", "reason": "Configuration D1 absente ou incomplète."}
    elif args.archive:
        stored = 0
        duplicates = 0
        archive_errors: list[str] = []
        for snapshot in result["snapshots"]:
            try:
                archived = archive_snapshot(
                    snapshot, archive_url=archive_url, token=archive_token
                )
                if archived.get("inserted"):
                    stored += 1
                else:
                    duplicates += 1
            except PMUArchiveError as exc:
                archive_errors.append(str(exc))
        readback_summary: dict[str, Any]
        if archive_errors:
            readback_summary = {"status": "SKIPPED", "reason": "Écriture D1 incomplète."}
        else:
            try:
                readback_summary = verify_snapshot_reads(
                    result["snapshots"], archive_url=archive_url, token=archive_token
                )
            except PMUArchiveError as exc:
                readback_summary = {"status": "FAIL", "error": str(exc)}
        archive_summary = {
            "status": "PASS" if not archive_errors and readback_summary.get("status") == "PASS" else "FAIL",
            "stored": stored,
            "duplicates": duplicates,
            "errors": archive_errors,
            "readback": readback_summary,
        }
    result["archive"] = archive_summary
    if archive_summary["status"] == "FAIL":
        result["status"] = "FAIL"
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if result["status"] == "WARN":
        print("::warning::Audit PMU incomplet, consulter le rapport JSON.")

    print(json.dumps({
        "status": result["status"],
        "archive": archive_summary,
        "race_date": result["race_date"],
        "categories_checked": result["categories_checked"],
        "categories_not_present_today": result["categories_not_present_today"],
        "historical_date": result["historical_date"],
        "historical_error": result["historical_error"],
        "historical_checks": [
            {
                "category": check["category"],
                "meeting": check["meeting"],
                "race": check["race"],
                "history_starters": check["history_starters"],
                **check["arrival_audit"],
            }
            for check in result["historical_checks"]
        ],
        "checks": [
            {
                "category": check["category"],
                "meeting": check["meeting"],
                "race": check["race"],
                "history_starters": check["quality"]["history_starters"],
                "capture_status": check["capture_status"],
                "forecast_status": (check["forecast"] or {}).get("status"),
                "quality_status": check["quality"]["status"],
                "participants_count": check["quality"]["participants_count"],
                "partants_count": check["quality"]["partants_count"],
                "non_partants_count": check["quality"]["non_partants_count"],
                "issues": check["quality"]["issues"],
            }
            for check in result["checks"]
        ],
        "output": str(output),
    }, ensure_ascii=False))
    return 1 if result["status"] == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
