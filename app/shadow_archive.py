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
