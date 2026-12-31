"""Format d'archive CPK5 portable, vérifiable et indépendant de Google Drive."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from app.pmu_archive_reader import canonical_json, sha_json, SnapshotRef, verify_archive_row

FORMAT = "cpk5-drive-archive-v1"
MAX_ARCHIVE = 512 * 1024 * 1024
MAX_ENTRY = 2 * 1024 * 1024 * 1024
MAX_CAPTURE = 64 * 1024 * 1024
CHUNK = 1024 * 1024
CATEGORIES = {
    "raw": "01 - Données brutes PMU",
    "normalized": "02 - Données sportives normalisées",
    "forecasts": "03 - Prévisions avant départ",
    "results": "04 - Arrivées officielles",
    "learning": "05 - Historique d’apprentissage",
    "sqlite": "06 - Sauvegardes SQLite",
    "reports": "07 - Backtesting et rapports",
    "versions": "08 - Versions du modèle",
}
# Writers deliberately restricted to known project formats. Other folders are
# prepared, not fabricated or populated with arbitrary user files.
ENTRY_BY_CATEGORY = {"raw": "capture.json", "sqlite": "ledger.sqlite3", "reports": "report.json"}


class ArchiveIntegrityError(ValueError):
    pass


def digest_stream(f, *, limit=MAX_ENTRY):
    digest, size = hashlib.sha256(), 0
    while block := f.read(CHUNK):
        size += len(block)
        if size > limit:
            raise ArchiveIntegrityError("Taille maximale d'archive dépassée.")
        digest.update(block)
    return digest.hexdigest(), size


def digest_file(path, *, limit=MAX_ARCHIVE):
    with Path(path).open("rb") as f:
        return digest_stream(f, limit=limit)


def _load_json(path):
    if Path(path).stat().st_size > MAX_CAPTURE:
        raise ArchiveIntegrityError("JSON trop volumineux; fractionner la collecte.")
    try:
        return json.loads(Path(path).read_bytes())
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ArchiveIntegrityError("JSON CPK5 invalide.") from exc


def validate_capture(path):
    """Revalide les payloads PMU sans inventer d'instant d'insertion D1."""
    data = _load_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("snapshots"), list) or not data["snapshots"]:
        raise ArchiveIntegrityError("Rapport de capture PMU attendu.")
    for entry in data["snapshots"]:
        try:
            pr = entry["provenance"]
            ref = SnapshotRef("local-capture-validation-only", entry["race_date"], entry["snapshot_type"],
                              entry["meeting"], entry["race"], pr["fetched_at"], pr["payload_sha256"])
            if pr.get("source") != "PMU_TURFINFO":
                raise ArchiveIntegrityError("Source PMU attendue.")
            # Use the common structural/content verifier but never persist a
            # synthetic D1 reference or claim an archive insertion occurred.
            row = {**vars(ref), "source_url": pr["source_url"], "created_at": pr["fetched_at"],
                   "http_status": pr["http_status"], "raw_sha256": pr["raw_sha256"],
                   "payload_json": canonical_json(entry["payload"])}
            verify_archive_row(row, ref)
        except (KeyError, TypeError, ValueError) as exc:
            raise ArchiveIntegrityError("Snapshot PMU invalide dans la capture.") from exc
    verified_export=data.get("export_type")=="CPK5_D1_VERIFIED_EXPORT_V1"
    if verified_export:
        ids=[]
        for s in data["snapshots"]:
            try:
                snapshot_id=s["d1_receipt"]["reference"]["snapshot_id"]
                _find_archived_snapshot(data,snapshot_id)
                ids.append(snapshot_id)
            except (KeyError,TypeError,ValueError) as exc:
                raise ArchiveIntegrityError("Reçu D1 incomplet ou incohérent.") from exc
        if len(set(ids))!=len(ids):
            raise ArchiveIntegrityError("Reçus D1 dupliqués.")
    return {"source_kind": "D1_VERIFIED_EXPORT" if verified_export else "PMU_CAPTURE_EXPORT",
            "snapshot_count": len(data["snapshots"]),
            "d1_receipts_present_and_consistent": verified_export,
            "live_d1_reverified_by_packer": False}


def validate_report(path):
    data = _load_json(path)
    if not isinstance(data, dict) or not (
            {"forecast_races", "settled_races", "metrics"} <= set(data)
            or data.get("mode") == "HISTORICAL_REPLAY_ONLY" and "summary" in data):
        raise ArchiveIntegrityError("Rapport du pipeline CPK5 attendu.")
    return {"source_kind": "CPK5_EVALUATION_REPORT"}


def validate_ledger(path):
    """Contrôle structure et empreintes du journal pilote. Ce n'est pas une attestation externe."""
    try:
        with sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True) as db:
            if db.execute("PRAGMA quick_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
                raise ArchiveIntegrityError("Intégrité SQLite invalide.")
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"forecasts", "settlements"} <= tables:
                raise ArchiveIntegrityError("Le fichier n'est pas un journal CPK5.")
            counts = {}
            for table in ("forecasts", "settlements", "settlement_rejections"):
                if table not in tables:
                    continue
                rows = 0
                # Table name comes exclusively from the literal whitelist above.
                for payload, checksum in db.execute(f"SELECT payload, sha256 FROM {table}"):
                    if sha_json(json.loads(payload)) != checksum:
                        raise ArchiveIntegrityError("Empreinte du journal incohérente.")
                    rows += 1
                counts[table] = rows
            if db.execute("""SELECT 1 FROM settlements s JOIN forecasts f ON f.race_id=s.race_id
                             WHERE json_extract(s.payload,'$.forecast_sha256') IS NOT f.sha256 LIMIT 1""").fetchone():
                raise ArchiveIntegrityError("Rapprochement prévision/arrivée incohérent.")
    except (sqlite3.Error, json.JSONDecodeError) as exc:
        raise ArchiveIntegrityError("Journal SQLite illisible.") from exc
    return {"source_kind": "CPK5_PROSPECTIVE_LEDGER", "row_counts": counts,
            "external_attestation": False}


def snapshot_ledger(source, destination):
    """SQLite Online Backup API; inclut le WAL sans copier un fichier actif."""
    source, destination = Path(source), Path(destination)
    if not source.is_file() or destination.exists():
        raise ArchiveIntegrityError("Source SQLite ou destination invalide.")
    try:
        with sqlite3.connect(source.resolve().as_uri()+"?mode=ro", uri=True, timeout=20) as src:
            with sqlite3.connect(destination) as dst:
                src.backup(dst)
                # Keep backup independent of source WAL files.
                dst.execute("PRAGMA journal_mode=DELETE")
        return validate_ledger(destination)
    except sqlite3.Error as exc:
        raise ArchiveIntegrityError("Sauvegarde SQLite cohérente impossible.") from exc


def _archive_info(path):
    digest, size = digest_file(path)
    return {"file": str(path), "sha256": digest, "size": size}


def _zipinfo(name):
    info = zipfile.ZipInfo(name, (1980,1,1,0,0,0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o600 << 16
    return info


def pack(source, outbox, category):
    """Produit un ZIP content-addressed; ne supprime jamais la source."""
    if category not in ENTRY_BY_CATEGORY:
        raise ArchiveIntegrityError("Catégorie non prise en charge par le producteur.")
    source, outbox = Path(source), Path(outbox)
    if not source.is_file():
        raise ArchiveIntegrityError("Fichier source absent.")
    outbox.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=outbox, prefix=".cpk5-") as tmp:
        tmp = Path(tmp)
        # Stage the exact input bytes before validation, avoiding TOCTOU between
        # hashing and compression. Database has its own online backup method.
        staged = tmp / ENTRY_BY_CATEGORY[category]
        if category == "sqlite":
            metadata = snapshot_ledger(source, staged)
        else:
            with source.open("rb") as inp, staged.open("xb") as out:
                total = 0
                while block := inp.read(CHUNK):
                    total += len(block)
                    if total > MAX_CAPTURE:
                        raise ArchiveIntegrityError("Fichier JSON trop grand.")
                    out.write(block)
            metadata = validate_capture(staged) if category == "raw" else validate_report(staged)
        payload_sha, payload_size = digest_file(staged, limit=MAX_ENTRY)
        manifest = {"format": FORMAT, "category": category, "metadata": metadata,
                    "entry": {"name": staged.name, "sha256": payload_sha, "size": payload_size}}
        archive = tmp/"bundle.zip"
        with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            z.writestr(_zipinfo("manifest.json"),canonical_json(manifest).encode())
            with z.open(_zipinfo(staged.name),"w",force_zip64=True) as dst, staged.open("rb") as src:
                while block := src.read(CHUNK):
                    dst.write(block)
        archive.chmod(0o600)
        digest, size = digest_file(archive)
        final = outbox/f"cpk5-{category}-{digest}.zip"
        # Publish atomically, without replacing an existing file.
        try:
            os.link(archive, final)
        except FileExistsError:
            if digest_file(final) != (digest,size):
                raise ArchiveIntegrityError("Collision ou fichier existant altéré.")
        return {**_archive_info(final), "manifest": manifest}


def inspect_archive(path, *, expected_sha=None):
    """Vérifie zip, manifeste, liste exacte des entrées et contenu décompressé."""
    digest, size = digest_file(path)
    if expected_sha is not None and digest != expected_sha:
        raise ArchiveIntegrityError("SHA-256 externe du ZIP différent.")
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            if len(infos) != 2 or len({i.filename for i in infos}) != 2 or "manifest.json" not in z.namelist():
                raise ArchiveIntegrityError("Structure d'archive CPK5 invalide.")
            if z.getinfo("manifest.json").file_size > 32_000:
                raise ArchiveIntegrityError("Manifeste trop volumineux.")
            manifest = json.loads(z.read("manifest.json"))
            if not isinstance(manifest,dict) or manifest.get("format") != FORMAT or manifest.get("category") not in ENTRY_BY_CATEGORY:
                raise ArchiveIntegrityError("Format ou catégorie d'archive inconnue.")
            entry = manifest.get("entry",{})
            name = ENTRY_BY_CATEGORY[manifest["category"]]
            if not isinstance(entry, dict) or entry.get("name") != name or set(z.namelist()) != {"manifest.json",name}:
                raise ArchiveIntegrityError("Nom d'entrée invalide.")
            info = z.getinfo(name)
            if type(entry.get("size")) is not int or info.file_size != entry["size"] or info.file_size > MAX_ENTRY:
                raise ArchiveIntegrityError("Taille d'entrée incohérente.")
            with z.open(name) as f:
                sha, actual = digest_stream(f)
            if sha != entry.get("sha256") or actual != info.file_size:
                raise ArchiveIntegrityError("SHA-256 interne différent.")
    except (zipfile.BadZipFile, ValueError, KeyError, TypeError, RuntimeError) as exc:
        if isinstance(exc, ArchiveIntegrityError):
            raise
        raise ArchiveIntegrityError("Archive ZIP invalide.") from exc
    return {"sha256":digest,"size":size,"manifest":manifest}


def restore_archive(path, destination, *, expected_sha=None):
    """Extrait exclusivement l'entrée attendue vers un nouveau fichier, jamais en place."""
    expected = inspect_archive(path, expected_sha=expected_sha)
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError("La destination existe; aucun écrasement.")
    destination.parent.mkdir(parents=True,exist_ok=True)
    entry = expected["manifest"]["entry"]
    fd, temp = tempfile.mkstemp(prefix=".cpk5-restore-",dir=destination.parent)
    try:
        with os.fdopen(fd,"wb") as out, zipfile.ZipFile(path) as z, z.open(entry["name"]) as src:
            while block := src.read(CHUNK):
                out.write(block)
        if digest_file(temp,limit=MAX_ENTRY) != (entry["sha256"],entry["size"]):
            raise ArchiveIntegrityError("Contenu restauré divergent.")
        cat = expected["manifest"]["category"]
        if cat == "sqlite":
            validate_ledger(temp)
        elif cat == "raw":
            validate_capture(temp)
        else:
            validate_report(temp)
        os.link(temp,destination)
    finally:
        Path(temp).unlink(missing_ok=True)
    return {"restored": str(destination), "archive_sha256": expected["sha256"], "category":cat}


def export_d1_snapshots(reader, refs, output):
    """Relecture GET authentifiée, conservation de l'identité et du created_at D1.

    Ne réécrit pas les lignes D1, ne fait aucune déclaration d'authenticité
    cryptographique de la source. Le fichier exporté ne contient aucun secret.
    """
    if not isinstance(refs,list) or not refs or len(refs)>100:
        raise ArchiveIntegrityError("Fournir de 1 à 100 références D1 exactes.")
    identities=set()
    entries=[]
    for raw in refs:
        ref=SnapshotRef(**raw)
        if ref.snapshot_id in identities:
            raise ArchiveIntegrityError("Référence D1 dupliquée.")
        identities.add(ref.snapshot_id)
        snapshot=reader.read(ref)
        entries.append({"snapshot_type":ref.snapshot_type,"race_date":ref.race_date,
                        "meeting":ref.meeting,"race":ref.race,
                        "provenance":{"source":"PMU_TURFINFO","source_url":snapshot.source_url,
                                      "fetched_at":ref.fetched_at,"http_status":200,
                                      "raw_sha256":snapshot.raw_sha256,"payload_sha256":ref.payload_sha256},
                        "d1_receipt":{"reference":vars(ref),"created_at":snapshot.created_at.isoformat(),
                                      "verification":"D1_GET_CONTENT_AND_CLOCK_CHECKED"},
                        "payload":snapshot.payload})
    data={"export_type":"CPK5_D1_VERIFIED_EXPORT_V1","snapshots":entries}
    output=Path(output)
    raw=canonical_json(data).encode()
    if len(raw)>MAX_CAPTURE:
        raise ArchiveIntegrityError("Export supérieur à 64 Mio; fractionner les références.")
    output.parent.mkdir(parents=True,exist_ok=True)
    # Exclusive creation; retain the complete export, never recreate lost times.
    fd=os.open(output,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    with os.fdopen(fd,"wb") as f:
        f.write(raw)
    return {"file":str(output),"snapshots":len(entries),"sha256":digest_file(output)[0]}


def archived_d1_snapshot(capture_path,snapshot_id):
    """Rejeu OFFLINE seulement, à partir d'une copie restaurée et d'un reçu D1.
    Ne pas utiliser comme preuve prospective ni l'appeler depuis freeze.
    """
    return _find_archived_snapshot(_load_json(capture_path),snapshot_id)


def _find_archived_snapshot(report,snapshot_id):
    if not isinstance(report,dict) or report.get("export_type")!="CPK5_D1_VERIFIED_EXPORT_V1":
        raise ArchiveIntegrityError("Export D1 vérifié requis, pas une capture brute.")
    matches=[s for s in report.get("snapshots",[]) if isinstance(s,dict)
             and s.get("d1_receipt",{}).get("reference",{}).get("snapshot_id")==snapshot_id]
    if len(matches)!=1:
        raise ArchiveIntegrityError("Snapshot D1 restauré absent ou ambigu.")
    s=matches[0]
    try:
        receipt=s["d1_receipt"]
        if receipt.get("verification")!="D1_GET_CONTENT_AND_CLOCK_CHECKED":
            raise ValueError("Reçu non vérifié.")
        ref=SnapshotRef(**receipt["reference"])
        provenance=s["provenance"]
        if any(s.get(k)!=getattr(ref,k) for k in ("snapshot_type","race_date","meeting","race")):
            raise ValueError("Identité de course divergente.")
        if any(provenance.get(k)!=getattr(ref,k) for k in ("fetched_at","payload_sha256")):
            raise ValueError("Provenance divergente.")
        return verify_archive_row({**vars(ref),"created_at":receipt["created_at"],
                                   "source_url":provenance["source_url"],"http_status":provenance["http_status"],
                                   "raw_sha256":provenance["raw_sha256"],"payload_json":canonical_json(s["payload"])},ref)
    except (KeyError,TypeError,ValueError) as exc:
        raise ArchiveIntegrityError("Reçu D1 restauré invalide.") from exc
