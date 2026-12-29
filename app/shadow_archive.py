"""Verified write-through for private PMU snapshots used by SHADOW.

A successful POST is not accepted as archival proof: the exact D1 row is read
back and its identity, source URL, timestamps and payload fingerprint verified.
"""
from __future__ import annotations

from app.pmu_archive import archive_snapshot, PMUArchiveError
from app.pmu_archive_reader import ArchiveReader, SnapshotRef


def archive_and_verify(snapshot, *, archive_url, token, post_opener=None, get_opener=None):
    """Archive one raw PMU snapshot and return a restorable D1 reference.

    The two openers are injectable for deterministic tests. No payload is
    returned in the receipt; the raw payload remains in private D1.
    """
    if not isinstance(snapshot, dict):
        raise ValueError("Snapshot PMU invalide.")
    provenance = snapshot.get("provenance")
    if not isinstance(provenance, dict):
        raise ValueError("Provenance PMU absente.")
    stored = archive_snapshot(
        snapshot, archive_url=archive_url, token=token,
        **({"opener": post_opener} if post_opener is not None else {}),
    )
    snapshot_id = stored.get("snapshot_id")
    if not isinstance(snapshot_id, str) or not snapshot_id:
        raise PMUArchiveError("Identifiant D1 absent après écriture.")
    ref = SnapshotRef(
        snapshot_id=snapshot_id,
        race_date=snapshot["race_date"],
        snapshot_type=snapshot["snapshot_type"],
        meeting=snapshot.get("meeting"),
        race=snapshot.get("race"),
        fetched_at=provenance["fetched_at"],
        payload_sha256=provenance["payload_sha256"],
    )
    reader_kwargs = {"archive_url": archive_url, "token": token}
    if get_opener is not None:
        reader_kwargs["opener"] = get_opener
    restored = ArchiveReader(**reader_kwargs).read(ref)
    if restored.payload != snapshot.get("payload"):
        raise PMUArchiveError("Payload restauré différent du snapshot source.")
    return {
        "snapshot_id": ref.snapshot_id,
        "race_date": ref.race_date,
        "snapshot_type": ref.snapshot_type,
        "meeting": ref.meeting,
        "race": ref.race,
        "fetched_at": ref.fetched_at,
        "payload_sha256": ref.payload_sha256,
        "verified": True,
        "inserted": stored["inserted"],
    }


def restore_shadow_evidence(forecast, settlement, *, reader):
    """Restore all four raw PMU snapshots needed to reproduce a SHADOW race.

    Returns pre-race inputs and post-race evidence separately. The function
    refuses incomplete, duplicate or mismatched receipts rather than silently
    rebuilding a partial training record.
    """
    if not isinstance(forecast, dict) or not isinstance(settlement, dict):
        raise ValueError("Prévision/règlement SHADOW invalides.")
    if forecast.get("race_id") != settlement.get("race_id"):
        raise ValueError("Prévision et règlement de courses différentes.")
    receipts = list(forecast.get("archive_refs") or []) + list(settlement.get("archive_refs") or [])
    if len(receipts) != 4 or any(not isinstance(x, dict) or x.get("verified") is not True for x in receipts):
        raise PMUArchiveError("Restauration refusée : quatre reçus D1 vérifiés requis.")
    restored = []
    for receipt in receipts:
        ref = SnapshotRef(
            snapshot_id=receipt["snapshot_id"], race_date=receipt["race_date"],
            snapshot_type=receipt["snapshot_type"], meeting=receipt.get("meeting"),
            race=receipt.get("race"), fetched_at=receipt["fetched_at"],
            payload_sha256=receipt["payload_sha256"],
        )
        row = reader.read(ref)
        restored.append({
            "snapshot_type": ref.snapshot_type, "race_date": ref.race_date,
            "meeting": ref.meeting, "race": ref.race,
            "created_at": row.created_at.strftime("%Y-%m-%d %H:%M:%S"), "payload": row.payload,
            "provenance": {
                "source": "PMU_TURFINFO", "fetched_at": ref.fetched_at,
                "source_url": row.source_url, "raw_sha256": row.raw_sha256,
                "payload_sha256": ref.payload_sha256, "http_status": 200,
            },
        })
    counts = {
        "programme": sum(x["snapshot_type"] == "programme" for x in restored),
        "participants": sum(x["snapshot_type"] == "participants" for x in restored),
        "result": sum(x["snapshot_type"] == "result" for x in restored),
    }
    if counts != {"programme": 1, "participants": 2, "result": 1}:
        raise PMUArchiveError("Restauration refusée : composition des snapshots incorrecte.")
    source_refs = forecast.get("source_refs") or []
    pre_keys = {(x.get("snapshot_type"), x.get("payload_sha256"), x.get("fetched_at")) for x in source_refs}
    if len(pre_keys) != 2:
        raise PMUArchiveError("Restauration refusée : références pré-course absentes.")
    pre = [x for x in restored if (x["snapshot_type"], x["provenance"]["payload_sha256"], x["provenance"]["fetched_at"]) in pre_keys]
    post = [x for x in restored if x not in pre]
    if len(pre) != 2 or len(post) != 2 or {x["snapshot_type"] for x in post} != {"participants", "result"}:
        raise PMUArchiveError("Restauration refusée : chronologie pré/post-course ambiguë.")
    for item in restored:
        if item["race_date"] != forecast.get("race_date"):
            raise PMUArchiveError("Restauration refusée : date divergente.")
        if item["snapshot_type"] != "programme" and (item["meeting"], item["race"]) != (forecast.get("meeting"), forecast.get("race")):
            raise PMUArchiveError("Restauration refusée : course divergente.")
    return {"pre_race": {"snapshots": pre}, "post_race": {"snapshots": post}}
