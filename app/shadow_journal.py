"""Private D1 journal transport and restart recovery for SHADOW."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request
from urllib.error import HTTPError, URLError

from app.pmu_archive import ARCHIVE_USER_AGENT, PMUArchiveError
from app.pmu_archive_reader import ArchiveReader, canonical_json, utc_time, _default_open, HASH

MAX_READ = 4_000_000
KEYS = ("race_date", "meeting", "race")
PROOF = (*KEYS, "forecast_sha256", "scheduled_start", "created_at")
INDEX = (*PROOF, "settlement_sha256", "settlement_created_at")


def identity(row):
    values = tuple(row.get(k) for k in KEYS)
    if (not isinstance(values[0], str) or date.fromisoformat(values[0]).isoformat() != values[0] or
            any(type(n) is not int or not 1 <= n <= 99 for n in values[1:])):
        raise ValueError("Identité de journal D1 invalide.")
    return values


def as_query(row):
    return dict(zip(KEYS, identity(row)))


def encode_document(body):
    return canonical_json(body) + "\n"


def checked_document(text, digest):
    if not isinstance(text, str) or not isinstance(digest, str) or not HASH.fullmatch(digest):
        raise ValueError("Document D1 absent.")
    if hashlib.sha256(text.encode()).hexdigest() != digest:
        raise ValueError("Empreinte du journal D1 divergente.")
    body = json.loads(text)
    if not isinstance(body, dict) or encode_document(body) != text:
        raise ValueError("Document D1 non canonique.")
    return body


def write_exact(path, text):
    raw = text.encode()
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError("Fichier local différent du journal D1 ; aucun écrasement.")
        return
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())


class JournalHTTPError(PMUArchiveError):
    """Safe diagnostics: route and status only, never response or credentials."""
    def __init__(self, path, method, status):
        self.path = path if path in {
            "/v1/shadow-journal", "/v1/shadow-cycles", "/v1/shadow-settlements"
        } else "UNKNOWN"
        self.method = method if method in {"GET", "POST"} else "UNKNOWN"
        self.status = status if type(status) is int and 100 <= status <= 599 else None
        super().__init__("Requête du journal D1 refusée.")


class ShadowJournal:
    def __init__(self, archive_url, read_token, *, write_token=None, opener=_default_open):
        url = urlsplit(archive_url)
        if (url.scheme != "https" or not url.hostname or url.username or url.password or
                url.query or url.fragment or url.path not in ("", "/")):
            raise ValueError("Origine HTTPS du journal requise.")
        if not read_token or (write_token is not None and (not write_token or write_token == read_token)):
            raise ValueError("Jetons distincts du journal requis.")
        self.base = archive_url.rstrip("/")
        self.read_token = read_token
        self.write_token = write_token
        self.opener = opener

    def _request(self, path, *, params=None, body=None):
        token = self.read_token if body is None else self.write_token
        if not token:
            raise ValueError("Écriture du journal interdite au lecteur.")
        url = self.base + path + ("?" + urlencode(params) if params else "")
        req = Request(url, data=None if body is None else canonical_json(body).encode(),
                      headers={"Authorization": "Bearer " + token, "User-Agent": ARCHIVE_USER_AGENT,
                               "Accept": "application/json", "Content-Type": "application/json"},
                      method="GET" if body is None else "POST")
        try:
            with self.opener(req, timeout=25) as response:
                if response.status != 200:
                    raise JournalHTTPError(path, req.get_method(), response.status)
                raw = response.read(MAX_READ + 1)
            if len(raw) > MAX_READ:
                raise ValueError("Journal D1 hors budget.")
            result = json.loads(raw)
        except HTTPError as exc:
            raise JournalHTTPError(path, req.get_method(), exc.code) from None
        except JournalHTTPError:
            raise
        except (URLError, OSError, TimeoutError, ValueError, PMUArchiveError):
            raise PMUArchiveError("Journal D1 inaccessible ou invalide.") from None
        if not isinstance(result, dict):
            raise ValueError("Réponse du journal D1 invalide.")
        return result

    def listing(self, *, max_pages=40):
        after = None
        rows = []
        previous = None
        for _ in range(max_pages):
            params = {"limit": 50}
            if after is not None:
                params["after"] = after
            page = self._request("/v1/shadow-journal", params=params)
            entries = page.get("results")
            if not isinstance(entries, list) or len(entries) > 50:
                raise ValueError("Page du journal D1 invalide.")
            for entry in entries:
                key = identity(entry)
                if previous is not None and key <= previous:
                    raise ValueError("Inventaire du journal D1 non monotone.")
                if not isinstance(entry.get("forecast_sha256"), str) or not HASH.fullmatch(entry["forecast_sha256"]):
                    raise ValueError("Empreinte du journal absente.")
                rows.append(entry)
                previous = key
            expected = "|".join(map(str, previous)) if len(entries) == 50 else None
            after = page.get("next_after")
            if after != expected:
                raise ValueError("Curseur du journal D1 invalide.")
            if after is None:
                return rows
        raise PMUArchiveError("Inventaire du journal D1 incomplet : budget dépassé.")

    def read_race(self, row):
        result = self._request("/v1/shadow-journal", params=as_query(row))
        if identity(result) != identity(row) or any(result.get(k) != row.get(k) for k in INDEX if k in row):
            raise ValueError("Identité du journal D1 divergente.")
        forecast = checked_document(result.get("forecast_json"), result.get("forecast_sha256"))
        key = identity(result)
        race_id = f"{key[0]}/R{key[1]}/C{key[2]}"
        if (identity(forecast) != key or forecast.get("race_id") != race_id or
                forecast.get("scheduled_start") != result.get("scheduled_start") or
                not utc_time(forecast["frozen_at"]) <= utc_time(result["created_at"], db_clock=True) <
                    utc_time(forecast["scheduled_start"]) - timedelta(seconds=60)):
            raise ValueError("Gel durable divergent ou tardif.")
        if result.get("settlement_sha256") is not None:
            settlement = checked_document(result.get("settlement_json"), result["settlement_sha256"])
            if (settlement.get("race_id") != race_id or settlement.get("forecast_sha256") != result["forecast_sha256"] or
                    not utc_time(forecast["scheduled_start"]) < utc_time(settlement["available_at"]) <=
                    utc_time(result["settlement_created_at"], db_clock=True)):
                raise ValueError("Règlement durable divergent ou tardif.")
        elif result.get("settlement_json") is not None or result.get("settlement_created_at") is not None:
            raise ValueError("Règlement D1 incomplet.")
        return result

    def restore(self, root, *, active_day=None, deadline=None, clock=None):
        """Rebuild exact bytes and receipts from D1; never overwrite divergent files."""
        root = Path(root).resolve()
        rows = self.listing()
        for row in rows:
            if active_day is not None and row["race_date"] != active_day and row.get("settlement_sha256") is not None:
                continue
            if deadline is not None and (clock is None or clock()>=deadline):
                raise PMUArchiveError("INTEGRITY_BUDGET_DEFERRED")
            result = self.read_race(row)
            day, meeting, race = identity(result)
            folder = root / day / f"R{meeting}" / f"C{race}"
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            write_exact(folder/"forecast.json", result["forecast_json"])
            write_exact(folder/"forecast-receipt.json", encode_document({
                "sha256":result["forecast_sha256"],"d1_commitment":{k:result[k] for k in PROOF}}))
            if result.get("settlement_sha256") is not None:
                write_exact(folder/"settlement.json", result["settlement_json"])
                write_exact(folder/"settlement-receipt.json", encode_document({"sha256":result["settlement_sha256"]}))
        return len(rows)

    def save_forecast(self, forecast, digest, *, guard):
        if not self.write_token:
            raise ValueError("Journal en lecture seule.")
        writer = ArchiveReader(self.base, self.write_token, opener=self.opener)
        proof = writer.commit_forecast(forecast, digest, guard=guard)
        row = self.read_race(proof)
        if row["forecast_json"] != encode_document(forecast):
            raise ValueError("Prévision durable différente du gel local.")
        return proof

    def save_settlement(self, forecast, settlement, digest):
        raw = encode_document(settlement)
        if hashlib.sha256(raw.encode()).hexdigest() != digest:
            raise ValueError("Empreinte de règlement locale divergente.")
        request = {**as_query(forecast), "forecast_sha256":settlement["forecast_sha256"],
                   "settlement_sha256":digest, "settlement_json":raw}
        proof = self._request("/v1/shadow-settlements",body=request)
        row = self.read_race(request)
        if row["settlement_json"] != raw or proof.get("created_at") != row["settlement_created_at"]:
            raise ValueError("Règlement durable différent du règlement local.")
        return proof

    def latest_cycle(self, race_date, *, max_pages=12):
        """Read the most recent independently timed cycle; bounded daily scan."""
        after=None
        latest=None
        for _ in range(max_pages):
            params={"race_date":race_date,"limit":100}
            if after is not None:
                params["after"]=after
            page=self._request("/v1/shadow-cycles",params=params)
            rows=page.get("results")
            if not isinstance(rows,list) or len(rows)>100:
                raise ValueError("Page de cycles D1 invalide.")
            previous=after
            for row in rows:
                digest=row.get("cycle_sha256")
                if (row.get("race_date")!=race_date or not isinstance(digest,str)
                        or not HASH.fullmatch(digest) or (previous is not None and digest<=previous)):
                    raise ValueError("Inventaire des cycles D1 non monotone.")
                previous=digest
                key=(utc_time(row["created_at"],db_clock=True),digest)
                if latest is None or key>latest[0]:
                    latest=(key,row)
            after=page.get("next_after")
            if after!=(previous if len(rows)==100 else None):
                raise ValueError("Curseur des cycles D1 invalide.")
            if after is None:
                if latest is None:
                    return None
                row=latest[1]
                saved=self._request("/v1/shadow-cycles",params={"race_date":race_date,
                                                               "cycle_sha256":row["cycle_sha256"]})
                if any(saved.get(k)!=row.get(k) for k in ("race_date","cycle_sha256","created_at")):
                    raise ValueError("Cycle D1 divergent.")
                return checked_document(saved.get("cycle_json"),row["cycle_sha256"])
        raise PMUArchiveError("Inventaire des cycles D1 incomplet.")

    def save_cycle(self, race_date, report):
        body = {**report,"race_date":race_date}
        raw = encode_document(body)
        digest = hashlib.sha256(raw.encode()).hexdigest()
        request = {"race_date":race_date,"cycle_sha256":digest,"cycle_json":raw}
        proof = self._request("/v1/shadow-cycles",body=request)
        row = self._request("/v1/shadow-cycles",params={"race_date":race_date,"cycle_sha256":digest})
        if (row.get("cycle_json") != raw or row.get("cycle_sha256") != digest or
                row.get("race_date") != race_date or row.get("created_at") != proof.get("created_at")):
            raise ValueError("Cycle durable divergent.")
        return proof
