"""Client PMU Turfinfo en lecture seule avec preuve de provenance."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.pmu_quality import provenance_record

BASE_URL = "https://online.turfinfo.api.pmu.fr/rest/client/61"
TIMEOUT_SECONDS = 20
MAX_RESPONSE_BYTES = 8_000_000
USER_AGENT = "CPK5-Intelligence/1.0 (PMU public data reader)"


class PMUError(RuntimeError):
    pass


def _get_snapshot(path: str) -> dict[str, Any]:
    url = f"{BASE_URL}/{path}?{urlencode({'specialisation': 'INTERNET'})}"
    request = Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            status = response.status
            content_type = response.headers.get("Content-Type", "")
            if status != 200:
                raise PMUError(f"PMU a répondu HTTP {status}")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise PMUError("Réponse PMU trop volumineuse (limite 8 Mo).")
            payload = json.loads(raw.decode("utf-8"))
            fetched_at = datetime.now(timezone.utc).isoformat()
            provenance = provenance_record(
                source_url=url,
                fetched_at=fetched_at,
                http_status=status,
                content_type=content_type,
                raw_body=raw,
                payload=payload,
            )
            return {"payload": payload, "provenance": provenance}
    except HTTPError as exc:
        raise PMUError(f"PMU HTTP {exc.code}") from exc
    except (URLError, TimeoutError) as exc:
        raise PMUError(f"PMU inaccessible : {exc}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PMUError("Réponse PMU non JSON ou encodage inattendu.") from exc


def _get_json(path: str) -> Any:
    """Compatibilité : renvoie uniquement le payload historique."""
    return _get_snapshot(path)["payload"]


def _date_token(race_date: str) -> str:
    try:
        parsed = datetime.strptime(race_date, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("Date attendue au format YYYY-MM-DD.") from exc
    if parsed.strftime("%Y-%m-%d") != race_date:
        raise ValueError("Date attendue au format YYYY-MM-DD.")
    return parsed.strftime("%d%m%Y")


def _participants_path(race_date: str, meeting: int, race: int) -> str:
    if meeting < 1 or meeting > 99 or race < 1 or race > 99:
        raise ValueError("Numéro de réunion ou de course invalide.")
    return f"programme/{_date_token(race_date)}/R{meeting}/C{race}/participants"


def get_programme(race_date: str) -> Any:
    return _get_json(f"programme/{_date_token(race_date)}")


def get_participants(race_date: str, meeting: int, race: int) -> Any:
    return _get_json(_participants_path(race_date, meeting, race))


def _course_path(race_date: str, meeting: int, race: int) -> str:
    if meeting < 1 or meeting > 99 or race < 1 or race > 99:
        raise ValueError("Numéro de réunion ou de course invalide.")
    return f"programme/{_date_token(race_date)}/R{meeting}/C{race}"


def get_course_result(race_date: str, meeting: int, race: int) -> Any:
    """Retourne l'arrivée officielle PMU et les incidents de la course."""
    return _get_json(_course_path(race_date, meeting, race))


def get_programme_snapshot(race_date: str) -> dict[str, Any]:
    return _get_snapshot(f"programme/{_date_token(race_date)}")


def get_participants_snapshot(race_date: str, meeting: int, race: int) -> dict[str, Any]:
    return _get_snapshot(_participants_path(race_date, meeting, race))


def get_course_result_snapshot(race_date: str, meeting: int, race: int) -> dict[str, Any]:
    """Retourne le résultat officiel avec la provenance de la réponse PMU."""
    return _get_snapshot(_course_path(race_date, meeting, race))
