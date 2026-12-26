""""Client optionnel d'archivage durable vers le Worker Cloudflare D1 CPK5."""
from __future__ import annotations

import json
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

TIMEOUT_SECONDS = 15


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
    body = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    request = Request(
        url,
        data=body,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "User-Agent": "CPK5-Intelligence/1.0 (PMU archive writer)",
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
            if not isinstance(payload, dict) or payload.get("status") != "stored":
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
    expected_by_date: dict[str, set[tuple[str, int | None, int | None, str]]] = {}
    for snapshot in snapshots:
        provenance = snapshot.get("provenance") or {}
        fingerprint = provenance.get("payload_sha256")
        race_date = snapshot.get("race_date")
        if not isinstance(race_date, str) or not isinstance(fingerprint, str):
            raise PMUArchiveError("Snapshot sans date ou empreinte payload_sha256.")
        expected_by_date.setdefault(race_date, set()).add((
            str(snapshot.get("snapshot_type") or ""),
            snapshot.get("meeting") if isinstance(snapshot.get("meeting"), int) else None,
            snapshot.get("race") if isinstance(snapshot.get("race"), int) else None,
            fingerprint,
        ))

    verified = 0
    missing: list[dict[str, Any]] = []
    for race_date, expected in sorted(expected_by_date.items()):
        query = urlencode({"date": race_date, "limit": "100"})
        request = Request(
            f"{archive_url.rstrip('/')}/v1/snapshots?{query}",
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "CPK5-Intelligence/1.0 (D1 read-only verification)",
            },
            method="GET",
        )
        payload = _request_json(request, opener)
        rows = payload.get("results")
        if not isinstance(rows, list):
            raise PMUArchiveError("Réponse GET D1 sans liste results.")
        available = {
            (
                str(row.get("snapshot_type") or ""),
                row.get("meeting") if isinstance(row.get("meeting"), int) else None,
                row.get("race") if isinstance(row.get("race"), int) else None,
                str(row.get("payload_sha256") or ""),
            )
            for row in rows if isinstance(row, dict)
        }
        for item in expected:
            if item in available:
                verified += 1
            else:
                missing.append({
                    "date": race_date,
                    "snapshot_type": item[0],
                    "meeting": item[1],
                    "race": item[2],
                    "payload_sha256": item[3],
                })
    return {
        "status": "PASS" if not missing else "WARN",
        "expected": sum(len(items) for items in expected_by_date.values()),
        "verified": verified,
        "missing": missing,
        "dates_checked": sorted(expected_by_date),
    }
