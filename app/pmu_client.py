"""Client minimal en lecture seule des endpoints publics PMU Turfinfo.

Ces endpoints sont ceux utilisés par le site PMU, pas une API développeur
contractuellement garantie. Conserver les réponses brutes et tolérer leur évolution.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = "https://online.turfinfo.api.pmu.fr/rest/client/61"
TIMEOUT_SECONDS = 20
USER_AGENT = "CPK5-Intelligence/1.0 (PMU public data reader)"


class PMUError(RuntimeError):
    pass


def _get_json(path: str) -> Any:
    url = f"{BASE_URL}/{path}?{urlencode({'specialisation': 'INTERNET'})}"
    request = Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            if response.status != 200:
                raise PMUError(f"PMU a répondu HTTP {response.status}")
            raw = response.read(8_000_001)
            if len(raw) > 8_000_000:
                raise PMUError("Réponse PMU trop volumineuse (limite 8 Mo).")
            return json.loads(raw.decode("utf-8"))
    except HTTPError as exc:
        raise PMUError(f"PMU HTTP {exc.code}") from exc
    except (URLError, TimeoutError) as exc:
        raise PMUError(f"PMU inaccessible : {exc}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PMUError("Réponse PMU non JSON ou encodage inattendu.") from exc


def _date_token(race_date: str) -> str:
    try:
        parsed = datetime.strptime(race_date, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("Date attendue au format YYYY-MM-DD.") from exc
    if parsed.strftime("%Y-%m-%d") != race_date:
        raise ValueError("Date attendue au format YYYY-MM-DD.")
    return parsed.strftime("%d%m%Y")


def get_programme(race_date: str) -> Any:
    """Retourne le programme PMU brut pour la date demandée."""
    return _get_json(f"programme/{_date_token(race_date)}")


def get_participants(race_date: str, meeting: int, race: int) -> Any:
    """Retourne les participants PMU bruts d'une réunion/course."""
    if meeting < 1 or meeting > 99 or race < 1 or race > 99:
        raise ValueError("Numéro de réunion ou de course invalide.")
    token = _date_token(race_date)
    return _get_json(f"programme/{token}/R{meeting}/C{race}/participants")
