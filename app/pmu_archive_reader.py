"""Lecture exacte, authentifiée et sans écriture des snapshots D1.

Le serveur D1 et ses horodatages constituent la frontière de confiance.
Une empreinte de contenu ne prouve pas à elle seule l'origine PMU.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import URLError

from app.pmu_archive import PMUArchiveError

MAX_READ = 8_000_000
HASH = re.compile(r"[a-f0-9]{64}")
SOURCE_HOST = "online.turfinfo.api.pmu.fr"


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha_json(value):
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def utc_time(value: str, *, db_clock=False):
    if not isinstance(value, str):
        raise ValueError("Horodatage manquant.")
    # SQLite CURRENT_TIMESTAMP est UTC et ne contient pas de fuseau.
    if db_clock and re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", value):
        dt = datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    else:
        dt = datetime.fromisoformat(value)
    if dt.utcoffset() is None:
        raise ValueError("Fuseau horaire obligatoire.")
    return dt.astimezone(timezone.utc)


@dataclass(frozen=True)
class SnapshotRef:
    snapshot_id: str
    race_date: str
    snapshot_type: str
    meeting: int | None
    race: int | None
    fetched_at: str
    payload_sha256: str

    def __post_init__(self):
        if not isinstance(self.snapshot_id, str) or not self.snapshot_id.strip():
            raise ValueError("Identifiant archive manquant.")
        if date.fromisoformat(self.race_date).isoformat() != self.race_date:
            raise ValueError("Date invalide.")
        if self.snapshot_type not in {"programme", "participants", "result"}:
            raise ValueError("Type de snapshot invalide.")
        if self.snapshot_type == "programme":
            if self.meeting is not None or self.race is not None:
                raise ValueError("Programme sans R/C.")
        elif any(type(n) is not int or not 1 <= n <= 99 for n in (self.meeting, self.race)):
            raise ValueError("R/C invalide.")
        utc_time(self.fetched_at)
        if not isinstance(self.payload_sha256, str) or not HASH.fullmatch(self.payload_sha256):
            raise ValueError("SHA-256 invalide.")


@dataclass(frozen=True)
class ArchiveSnapshot:
    ref: SnapshotRef
    created_at: datetime
    payload: dict
    source_url: str
    raw_sha256: str

    @property
    def fetched_at(self):
        return utc_time(self.ref.fetched_at)


def verify_archive_row(row: dict, ref: SnapshotRef) -> ArchiveSnapshot:
    """Vérifie l'identité de la ligne, l'URL PMU et l'intégrité du JSON relu."""
    if not isinstance(row, dict):
        raise ValueError("Ligne D1 invalide.")
    if any(row.get(k) != v for k, v in vars(ref).items()):
        raise ValueError("Référence D1 et ligne divergentes.")
    if row.get("http_status") != 200 or not isinstance(row.get("raw_sha256"), str) or not HASH.fullmatch(row["raw_sha256"]):
        raise ValueError("Métadonnées source invalides.")
    url = urlsplit(row.get("source_url", ""))
    token = date.fromisoformat(ref.race_date).strftime("%d%m%Y")
    suffix = f"/programme/{token}"
    if ref.snapshot_type != "programme":
        suffix += f"/R{ref.meeting}/C{ref.race}"
        if ref.snapshot_type == "participants":
            suffix += "/participants"
    if (url.scheme != "https" or url.netloc != SOURCE_HOST or url.fragment
            or not re.fullmatch(r"/rest/client/\d+" + re.escape(suffix), url.path)):
        raise ValueError("URL source incompatible avec la course.")
    try:
        payload = json.loads(row["payload_json"])
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Payload D1 manquant/invalide.") from exc
    if not isinstance(payload, dict) or sha_json(payload) != ref.payload_sha256:
        raise ValueError("Empreinte du payload différente: ligne exclue.")
    created = utc_time(row.get("created_at"), db_clock=True)
    if created < utc_time(ref.fetched_at).replace(microsecond=0):
        raise ValueError("Horodatages D1 incohérents.")
    return ArchiveSnapshot(ref, created, payload, row["source_url"], row["raw_sha256"])


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise PMUArchiveError("Redirection archive refusée.")


def _default_open(request, *, timeout):
    return build_opener(_NoRedirect).open(request, timeout=timeout)


class ArchiveReader:
    def __init__(self, archive_url, token, *, opener=_default_open):
        url = urlsplit(archive_url)
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("URL HTTPS de l'archive requise.")
        if not token:
            raise ValueError("Jeton archive requis.")
        self._url = archive_url.rstrip("/") + "/v1/snapshots"
        self._token = token
        self._opener = opener

    def _get(self, params):
        request = Request(self._url + "?" + urlencode(params), method="GET",
                          headers={"Accept": "application/json", "Authorization": f"Bearer {self._token}"})
        try:
            with self._opener(request, timeout=20) as response:
                if response.status != 200:
                    raise PMUArchiveError(f"Lecture archive HTTP {response.status}.")
                raw = response.read(MAX_READ + 1)
            if len(raw) > MAX_READ:
                raise PMUArchiveError("Réponse archive trop volumineuse.")
            body = json.loads(raw)
        except (URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise PMUArchiveError("Lecture archive impossible.") from exc
        if not isinstance(body, dict) or not isinstance(body.get("results"), list):
            raise PMUArchiveError("Réponse archive invalide.")
        return body["results"]

    def read(self, ref: SnapshotRef):
        # Compatible avec le Worker déjà présent; filtre avant LIMIT sur date,
        # type, empreinte et instant. Jamais récupérer une ligne par approximation.
        params = dict(date=ref.race_date, type=ref.snapshot_type,
                      fetched_at=ref.fetched_at, payload_sha256=ref.payload_sha256,
                      include_payload=1, limit=10)
        if ref.meeting is not None:
            params.update(meeting=ref.meeting, race=ref.race)
        rows = self._get(params)
        matches = [r for r in rows if isinstance(r, dict) and r.get("snapshot_id") == ref.snapshot_id]
        if len(matches) != 1:
            raise PMUArchiveError("Snapshot exact absent ou ambigu.")
        return verify_archive_row(matches[0], ref)

    def list_metadata(self, race_date, snapshot_type, meeting=None, race=None):
        if date.fromisoformat(race_date).isoformat() != race_date or snapshot_type not in {"programme", "participants", "result"}:
            raise ValueError("Date/type invalide.")
        if (meeting is None) != (race is None) or (meeting is not None and any(
                type(n) is not int or not 1 <= n <= 99 for n in (meeting, race))):
            raise ValueError("R/C invalide.")
        params = {"date": race_date, "type": snapshot_type, "limit": 100}
        if meeting is not None:
            params.update(meeting=meeting, race=race)
        rows = self._get(params)
        fields = tuple(SnapshotRef.__dataclass_fields__)
        refs = [vars(SnapshotRef(**{k: row.get(k) for k in fields})) for row in rows]
        return {"references": refs, "potentially_truncated": len(rows) >= 100}
