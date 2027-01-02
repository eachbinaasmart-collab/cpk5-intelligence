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
from urllib.error import URLError, HTTPError

from app.pmu_archive import ARCHIVE_USER_AGENT, PMUArchiveError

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
        self._base = archive_url.rstrip("/")
        self._url = self._base + "/v1/snapshots"
        self._token = token
        self._opener = opener

    def _commitment_request(self, identity, body=None):
        url = self._base + "/v1/shadow-forecasts"
        method = "GET" if body is None else "POST"
        if body is None:
            url += "?" + urlencode(identity)
        request = Request(url, method=method, data=None if body is None else canonical_json(body).encode(),
                          headers={"Accept": "application/json", "Content-Type": "application/json",
                                   "User-Agent": ARCHIVE_USER_AGENT,
                                   "Authorization": f"Bearer {self._token}"})
        try:
            with self._opener(request, timeout=20) as response:
                if response.status != 200:
                    raise PMUArchiveError("Engagement de gel D1 refusé.")
                raw = response.read(8193)
            if len(raw) > 8192:
                raise PMUArchiveError("Engagement de gel D1 trop volumineux.")
            row = json.loads(raw)
        except (URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise PMUArchiveError("Engagement de gel D1 absent ou inaccessible.") from exc
        if (not isinstance(row, dict) or any(row.get(k) != v for k,v in identity.items())
                or not isinstance(row.get("forecast_sha256"), str) or not HASH.fullmatch(row["forecast_sha256"])):
            raise PMUArchiveError("Engagement de gel D1 divergent.")
        utc_time(row.get("scheduled_start"))
        utc_time(row.get("created_at"), db_clock=True)
        return row

    def read_forecast_commitment(self, *, race_date, meeting, race):
        identity = dict(race_date=race_date, meeting=meeting, race=race)
        return self._commitment_request(identity)

    def commit_forecast(self, forecast, digest, *, guard):
        identity = {k: forecast[k] for k in ("race_date", "meeting", "race")}
        document = canonical_json(forecast) + "\n"
        if hashlib.sha256(document.encode()).hexdigest() != digest:
            raise ValueError("Empreinte de gel locale divergente.")
        body = dict(identity, forecast_sha256=digest, scheduled_start=forecast["scheduled_start"])
        stored = self._commitment_request(identity, {**body, "forecast_json":document})
        readback = self.read_forecast_commitment(**identity)
        if (stored != readback or any(readback.get(k) != v for k,v in body.items())
                or not utc_time(forecast["frozen_at"]) <= utc_time(readback["created_at"], db_clock=True)
                       < utc_time(body["scheduled_start"]) - guard):
            raise PMUArchiveError("Gel D1 divergent, tardif ou non relu.")
        return readback

    def read_settlement_commitment(self, *, race_date, meeting, race):
        identity = dict(race_date=race_date, meeting=meeting, race=race)
        request = Request(self._base + "/v1/shadow-settlements?" + urlencode(identity),
                          method="GET", headers={"Accept":"application/json",
                          "Authorization":f"Bearer {self._token}", "User-Agent":ARCHIVE_USER_AGENT})
        try:
            with self._opener(request,timeout=20) as response:
                if response.status != 200:
                    raise PMUArchiveError("Preuve de règlement D1 absente.")
                raw = response.read(8193)
            if len(raw)>8192:
                raise ValueError("Preuve de règlement D1 hors budget.")
            row = json.loads(raw)
        except (URLError, OSError, TimeoutError, ValueError, PMUArchiveError):
            raise PMUArchiveError("Preuve de règlement D1 absente ou inaccessible.") from None
        if (not isinstance(row,dict) or any(row.get(k)!=v for k,v in identity.items()) or
                any(not isinstance(row.get(k),str) or not HASH.fullmatch(row[k])
                    for k in ("forecast_sha256","settlement_sha256"))):
            raise ValueError("Preuve de règlement D1 divergente.")
        utc_time(row.get("created_at"),db_clock=True)
        return row

    def _get_body(self, params, *, ordinary_index=False):
        url=self._base + "/v1/ordinary-index" if ordinary_index else self._url
        request = Request(url + "?" + urlencode(params), method="GET",
                          headers={"Accept": "application/json", "Authorization": f"Bearer {self._token}",
                                   "User-Agent": ARCHIVE_USER_AGENT})
        try:
            with self._opener(request, timeout=20) as response:
                if response.status != 200:
                    raise PMUArchiveError(f"Lecture archive HTTP {response.status}.")
                raw = response.read(MAX_READ + 1)
            if len(raw) > MAX_READ:
                raise PMUArchiveError("Réponse archive trop volumineuse.")
            body = json.loads(raw)
        except HTTPError as exc:
            if ordinary_index and exc.code==404:
                raise PMUArchiveError("ORDINARY_INDEX_LEGACY_WORKER") from None
            raise PMUArchiveError("Lecture archive impossible.") from None
        except (URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise PMUArchiveError("Lecture archive impossible.") from exc
        if not isinstance(body, dict) or not isinstance(body.get("results"), list):
            raise PMUArchiveError("Réponse archive invalide.")
        return body

    def _get(self, params):
        return self._get_body(params)["results"]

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

    def list_day_for_archive(self, race_date, *, max_pages=12):
        """Enumerate exact metadata with bounded, checked pagination.

        Old Workers remain usable when each type has fewer than 100 rows.
        A saturated legacy response or an exhausted page budget is never
        silently treated as complete. Day scans are not frozen transactions;
        later insertions are discovered by a subsequent full scan.
        """
        if date.fromisoformat(race_date).isoformat() != race_date or type(max_pages) is not int or not 3<=max_pages<=30:
            raise ValueError("Date/budget d'inventaire invalide.")
        fields=tuple(SnapshotRef.__dataclass_fields__)
        refs=[]; seen=set(); pages=0
        for kind in ("programme","participants","result"):
            after=None
            while True:
                if pages>=max_pages:
                    raise PMUArchiveError("DEFERRED_BUDGET : inventaire D1 incomplet; aucun résultat complet revendiqué.")
                params={"date":race_date,"type":kind,"limit":100,"order":"id"}
                if after is not None: params["after_id"]=after
                body=self._get_body(params); pages+=1
                rows=body["results"]
                if len(rows)>100: raise PMUArchiveError("Page D1 hors budget.")
                page=[SnapshotRef(**{k: row.get(k) for k in fields}) for row in rows]
                ids=[ref.snapshot_id for ref in page]
                if any(ref.race_date!=race_date or ref.snapshot_type!=kind for ref in page) or len(set(ids))!=len(ids) or seen.intersection(ids):
                    raise PMUArchiveError("Inventaire D1 incohérent.")
                if body.get("pagination")!="snapshot_id_asc_v1":
                    if after is not None or len(rows)>=100:
                        raise PMUArchiveError("PAGINATION_REQUIRED : Worker à mettre à jour; inventaire saturé.")
                    next_id=None  # old Worker: short, unfiltered-by-cursor page
                else:
                    if ids!=sorted(ids) or (after is not None and any(i<=after for i in ids)):
                        raise PMUArchiveError("Ordre de pagination D1 incohérent.")
                    next_id=body.get("next_after_id")
                    if next_id!=(ids[-1] if len(ids)==100 else None):
                        raise PMUArchiveError("Curseur D1 incohérent.")
                    if next_id is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",next_id):
                        raise PMUArchiveError("Curseur D1 invalide.")
                refs.extend(page); seen.update(ids)
                if next_id is None: break
                after=next_id
        return sorted(refs,key=lambda r:(r.snapshot_type,r.snapshot_id))



    def ordinary_index_page(self,race_date,*,after=0):
        """Persistent sequence cursor, metadata only. Each raw row stays untrusted."""
        if date.fromisoformat(race_date).isoformat()!=race_date or type(after) is not int or not 0<=after<10**15:
            raise ValueError("Curseur ordinaire invalide.")
        body=self._get_body({"date":race_date,"after":after},ordinary_index=True)
        rows=body["results"]; cursor=body.get("next_after")
        if body.get("pagination")!="ordinary_seq_v1" or len(rows)>100:
            raise PMUArchiveError("Index ordinaire incompatible.")
        out=[]; last=after;fields=tuple(SnapshotRef.__dataclass_fields__)
        for row in rows:
            seq=row.get("seq");m=row.get("indexed_meeting");n=row.get("indexed_race")
            ref=SnapshotRef(**{k:row.get(k) for k in fields})
            if (type(seq) is not int or not last<seq<10**15 or ref.race_date!=race_date
                    or ref.snapshot_type!="programme" or any(type(v) is not int or not 1<=v<=99 for v in (m,n))):
                raise PMUArchiveError("Référence index ordinaire divergente.")
            out.append((seq,m,n,ref));last=seq
        if cursor!=(last if len(rows)==100 else None) or cursor is not None and type(cursor) is not int:
            raise PMUArchiveError("Curseur index ordinaire divergent.")
        return out,cursor

    def list_ordinary_programmes(self,race_date,*,max_pages=30):
        """Restart-safe pages; never claim completeness if page budget exhausted."""
        if type(max_pages) is not int or not 1<=max_pages<=30:
            raise ValueError("Budget index invalide.")
        after=0;refs=set()
        for _ in range(max_pages):
            rows,after=self.ordinary_index_page(race_date,after=after)
            refs.update(ref for _,_,_,ref in rows)
            if after is None:
                return refs
        raise PMUArchiveError("DEFERRED_BUDGET : index ordinaire incomplet.")
