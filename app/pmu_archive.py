"""Client optionnel d'archivage durable vers le Worker Cloudflare D1 CPK5."""
from __future__ import annotations

import json
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

TIMEOUT_SECONDS = 15


class PMUArchiveError(RuntimeError):
    pass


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
