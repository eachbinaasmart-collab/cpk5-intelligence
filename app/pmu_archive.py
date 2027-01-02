"""Client optionnel d'archivage durable vers le Worker Cloudflare D1 CPK5."""
from __future__ import annotations

import json
import hashlib
import re
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

TIMEOUT_SECONDS = 15
ARCHIVE_USER_AGENT = "CPK5-Intelligence/1.0 (private D1 archive client)"


class PMUArchiveError(RuntimeError):
    pass


def _request_json(request: Request, opener: Callable[..., Any]) -> dict[str, Any]:
    try:
        with opener(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read(256_000)
            if response.status != 200:
                raise PMUArchiveError(f"Archive HTTP {response.status}")
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise PMUArchiveError("Réponse archive non JSON.") from exc
            if not isinstance(payload, dict):
                raise PMUArchiveError("Réponse archive inattendue.")
            return payload
    except HTTPError as exc:
        raise PMUArchiveError(f"Archive HTTP {exc.code}") from exc
    except (URLError, TimeoutError) as exc:
        raise PMUArchiveError(f"Archive inaccessible : {exc}") from exc


def archive_snapshot(
    snapshot: dict[str, Any],
    *,
    archive_url: str,
    token: str,
    opener: Callable[..., Any] = urlopen,
) -> dict[str, Any]:
    """Envoie un snapshot PMU public au stockage D1; n'envoie jamais le token dans le body."""
    if not archive_url or not token:
        raise ValueError("URL et token d'archive requis.")
    url = f"{archive_url.rstrip('/')}/v1/snapshots"
    # Preserve Python's canonical representation (including e.g. 2.0).
    try:
        canonical = json.dumps(snapshot["payload"], ensure_ascii=False, sort_keys=True,
                               separators=(",", ":"), allow_nan=False)
        if hashlib.sha256(canonical.encode()).hexdigest() != snapshot["provenance"]["payload_sha256"]:
            raise PMUArchiveError("Empreinte source incohérente avant archivage.")
    except (KeyError, TypeError, ValueError) as exc:
        raise PMUArchiveError("Snapshot invalide avant archivage.") from exc
    body = json.dumps({**snapshot, "payload_canonical_json": canonical}, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")
    request = Request(
        url,
        data=body,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "User-Agent": ARCHIVE_USER_AGENT,
        },
        method="POST",
    )
    try:
        with opener(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read(256_000)
            if response.status not in (200, 201):
                raise PMUArchiveError(f"Archive HTTP {response.status}")
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise PMUArchiveError("Réponse archive non JSON.") from exc
            if (not isinstance(payload, dict) or payload.get("status") != "stored"
                    or not isinstance(payload.get("inserted"), bool) or not payload.get("snapshot_id")):
                raise PMUArchiveError("Réponse archive inattendue.")
            return payload
    except HTTPError as exc:
        raise PMUArchiveError(f"Archive HTTP {exc.code}") from exc
    except (URLError, TimeoutError) as exc:
        raise PMUArchiveError(f"Archive inaccessible : {exc}") from exc


def verify_snapshot_reads(
    snapshots: list[dict[str, Any]],
    *,
    archive_url: str,
    token: str,
    opener: Callable[..., Any] = urlopen,
) -> dict[str, Any]:
    """Vérifie en GET authentifié que chaque empreinte attendue est lisible dans D1.

    La vérification ne demande jamais include_payload et ne modifie aucune ligne.
    """
    if not archive_url or not token:
        raise ValueError("URL et token d'archive requis.")
    if not snapshots:
        raise PMUArchiveError("Aucun snapshot à vérifier.")
    dates = set()
    missing = []
    for snapshot in snapshots:
        provenance = snapshot.get("provenance") or {}
        digest = provenance.get("payload_sha256")
        date = snapshot.get("race_date")
        if not isinstance(date, str) or not isinstance(digest, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", digest):
            raise PMUArchiveError("Date ou empreinte de snapshot invalide.")
        dates.add(date)
        expected = {key: snapshot.get(key) for key in ("race_date", "snapshot_type", "meeting", "race")}
        expected["payload_sha256"] = digest
        params = {"date": date, "type": expected["snapshot_type"], "payload_sha256": digest, "limit": 100}
        for key in ("meeting", "race"):
            if expected[key] is not None:
                params[key] = expected[key]
        if provenance.get("fetched_at"):
            params["fetched_at"] = provenance["fetched_at"]
        for key in ("fetched_at", "source_url", "raw_sha256"):
            if provenance.get(key):
                expected[key] = provenance[key]
        request = Request(
            f"{archive_url.rstrip('/')}/v1/snapshots?{urlencode(params)}",
            headers={"Accept": "application/json", "Authorization": f"Bearer {token}",
                     "User-Agent": ARCHIVE_USER_AGENT},
            method="GET",
        )
        rows = _request_json(request, opener).get("results")
        if not isinstance(rows, list):
            raise PMUArchiveError("Réponse GET D1 sans liste results.")
        if not any(isinstance(row, dict) and all(row.get(k) == v for k, v in expected.items())
                   for row in rows):
            missing.append(expected)
    return {
        "status": "PASS" if not missing else "WARN",
        "expected": len(snapshots),
        "verified": len(snapshots) - len(missing),
        "missing": missing,
        "dates_checked": sorted(dates),
    }
