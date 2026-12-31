"""Verified write-through for private PMU snapshots used by SHADOW.

A successful POST is not accepted as archival proof: the exact D1 row is read
back and its identity, source URL, timestamps and payload fingerprint verified.
"""
from __future__ import annotations

from app.pmu_archive import archive_snapshot, PMUArchiveError
from app.pmu_archive_reader import ArchiveReader, SnapshotRef, utc_time, canonical_json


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
    pre_receipts = list(forecast.get("archive_refs") or [])
    post_receipts = list(settlement.get("archive_refs") or [])
    receipts = pre_receipts + post_receipts
    if len(receipts) != 4 or any(not isinstance(x, dict) or x.get("verified") is not True for x in receipts):
        raise PMUArchiveError("Restauration refusée : quatre reçus D1 vérifiés requis.")
    if len(pre_receipts) != 2 or len(post_receipts) != 2 or len({x["snapshot_id"] for x in receipts}) != 4:
        raise PMUArchiveError("Restauration refusée : reçus dupliqués ou phases incorrectes.")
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
    if pre != restored[:2] or post != restored[2:] or {x["snapshot_type"] for x in pre} != {"programme", "participants"}:
        raise PMUArchiveError("Restauration refusée : références de phase divergentes.")
    for item in restored:
        if item["race_date"] != forecast.get("race_date"):
            raise PMUArchiveError("Restauration refusée : date divergente.")
        if item["snapshot_type"] != "programme" and (item["meeting"], item["race"]) != (forecast.get("meeting"), forecast.get("race")):
            raise PMUArchiveError("Restauration refusée : course divergente.")
    return {"pre_race": {"snapshots": pre}, "post_race": {"snapshots": post}}


def verify_shadow_pair(forecast, settlement, forecast_sha256, *, reader):
    """Reconcile frozen identity, all official labels and scores before training.

    D1 is the trust boundary. A local hash or successful archive restore alone
    never proves when the specific frozen probabilities existed.
    """
    from scripts.live_pilot import prepare_capture, local_snapshot, score_shadow, unique, GUARD
    from app.pmu_sporting_bridge import reconcile_official
    from app.quinte_cohort import freeze_quinte_status, QUINTE_PLUS

    f, s = forecast, settlement
    frozen, observed, start, available = map(utc_time, (
        f["frozen_at"], f["locally_verified_at"], f["scheduled_start"], s["available_at"]))
    evidence = restore_shadow_evidence(f, s, reader=reader)
    pre = evidence["pre_race"]["snapshots"]
    post = evidence["post_race"]["snapshots"]
    if not observed <= frozen < start - GUARD or any(
            utc_time(x["created_at"], db_clock=True) > observed for x in pre):
        raise ValueError("Chronologie D1 pré-course invalide.")
    if any(not start < utc_time(x["created_at"], db_clock=True) <= available for x in post):
        raise ValueError("Chronologie D1 post-course invalide.")

    prepared, programme, participants = prepare_capture(evidence["pre_race"],
        f["meeting"], f["race"], observed, shadow=True)
    expected = {k: getattr(prepared, k) for k in (
        "race_id", "race_date", "meeting", "race", "distance_m", "discipline",
        "pmu_discipline", "track", "course_label", "roster")}
    expected.update(scheduled_start=prepared.scheduled_start.isoformat(),
                    captured_at=prepared.captured_at.isoformat(),
                    source_refs=[vars(programme.ref), vars(participants.ref)],
                    quinte_evidence=freeze_quinte_status(programme, prepared, frozen))
    if (any(canonical_json(f.get(k)) != canonical_json(v) for k, v in expected.items())
            or expected["quinte_evidence"]["status"] != QUINTE_PLUS):
        raise ValueError("Prévision divergente du programme ou roster D1 restauré.")

    if "race_review" in s and "race_reasoning" not in f:
        raise ValueError("Mémoire post-course sans raisonnement figé.")
    if "race_reasoning" in f:
        from app.race_learning import freeze_reasoning
        if canonical_json(f["race_reasoning"]) != canonical_json(freeze_reasoning(prepared, programme, f["modules"], version=f["race_reasoning"]["version"])):
            raise ValueError("Raisonnement figé divergent du programme D1.")

    identity = dict(race_date=prepared.race_date, meeting=prepared.meeting, race=prepared.race)
    proof = reader.read_forecast_commitment(**identity)
    if (not isinstance(proof, dict) or any(proof.get(k) != v for k,v in identity.items())
            or proof.get("forecast_sha256") != forecast_sha256
            or proof.get("scheduled_start") != f["scheduled_start"]):
        raise ValueError("Empreinte de gel D1 indépendante absente ou divergente.")
    committed = utc_time(proof["created_at"], db_clock=True)
    if not frozen <= committed < start - GUARD:
        raise ValueError("Gel D1 hors délai.")

    def restored_post(kind):
        raw = unique(post, kind, prepared.meeting, prepared.race)
        actual = utc_time(raw["created_at"], db_clock=True)
        return local_snapshot(raw, max(actual, utc_time(raw["provenance"]["fetched_at"])))
    after, result = restored_post("participants"), restored_post("result")
    official = reconcile_official(prepared, after, result, forecast_at=committed,
                                  require_unique_top5=False, allow_late_nonstarters=True)
    # Legacy local settlement time denotes completion of local validation,
    # not a server timestamp. Check against the independent D1 lower bound.
    result_at = utc_time(s["official"]["result_at"])
    if not official["result_at"] <= result_at <= available:
        raise ValueError("Disponibilité de l'arrivée divergente des archives D1.")
    official["result_reference"] = result.ref.snapshot_id
    official["result_at"] = s["official"]["result_at"]
    expected_settlement = score_shadow(f, official, result, forecast_sha256, available, after=after)
    for key, value in expected_settlement.items():
        if canonical_json(s.get(key)) != canonical_json(value):
            raise ValueError("Règlement SHADOW divergent des archives D1 : " + key)
    return expected_settlement
