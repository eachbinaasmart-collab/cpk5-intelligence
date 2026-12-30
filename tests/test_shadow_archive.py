import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from app.pmu_archive_reader import canonical_json, sha_json
from app.shadow_archive import archive_and_verify
from app.pmu_archive import PMUArchiveError


def response(status, body):
    r = Mock()
    r.status = status
    r.read.return_value = json.dumps(body).encode()
    r.__enter__ = Mock(return_value=r)
    r.__exit__ = Mock(return_value=False)
    return r


class ShadowArchiveTests(unittest.TestCase):
    def snapshot(self):
        payload = {"programme": {"reunions": []}}
        raw = canonical_json(payload).encode()
        return {
            "snapshot_type": "programme",
            "race_date": "2026-12-29",
            "meeting": None,
            "race": None,
            "provenance": {
                "source_url": "https://online.turfinfo.api.pmu.fr/rest/client/61/programme/29122026",
                "fetched_at": "2026-12-29T08:00:00+00:00",
                "http_status": 200,
                "content_type": "application/json",
                "raw_sha256": hashlib.sha256(raw).hexdigest(),
                "payload_sha256": sha_json(payload),
            },
            "payload": payload,
        }

    def test_post_is_not_enough_exact_d1_readback_required(self):
        s = self.snapshot()
        row = {
            "snapshot_id": "d1-123",
            "race_date": s["race_date"],
            "snapshot_type": s["snapshot_type"],
            "meeting": None,
            "race": None,
            "fetched_at": s["provenance"]["fetched_at"],
            "payload_sha256": s["provenance"]["payload_sha256"],
            "created_at": "2026-12-29 08:00:01",
            "source_url": s["provenance"]["source_url"],
            "raw_sha256": s["provenance"]["raw_sha256"],
            "http_status": 200,
            "payload_json": canonical_json(s["payload"]),
        }
        post = Mock(return_value=response(201, {
            "status": "stored", "inserted": True, "snapshot_id": "d1-123"
        }))
        get = Mock(return_value=response(200, {"results": [row]}))
        receipt = archive_and_verify(s, archive_url="https://cpk5.example.workers.dev",
                                     token="secret", post_opener=post, get_opener=get)
        self.assertTrue(receipt["verified"])
        self.assertEqual(receipt["snapshot_id"], "d1-123")
        self.assertEqual(receipt["payload_sha256"], s["provenance"]["payload_sha256"])
        self.assertEqual(post.call_count, 1)
        self.assertEqual(get.call_count, 1)
        self.assertEqual(get.call_args.args[0].get_method(), "GET")

    def test_missing_readback_fails_closed(self):
        s = self.snapshot()
        post = Mock(return_value=response(201, {
            "status": "stored", "inserted": True, "snapshot_id": "d1-123"
        }))
        get = Mock(return_value=response(200, {"results": []}))
        with self.assertRaises(PMUArchiveError):
            archive_and_verify(s, archive_url="https://cpk5.example.workers.dev",
                               token="secret", post_opener=post, get_opener=get)

    def test_tampered_payload_fails_readback_verification(self):
        s = self.snapshot()
        row = {
            "snapshot_id": "d1-123", "race_date": s["race_date"],
            "snapshot_type": s["snapshot_type"], "meeting": None, "race": None,
            "fetched_at": s["provenance"]["fetched_at"],
            "payload_sha256": s["provenance"]["payload_sha256"],
            "created_at": "2026-12-29 08:00:01",
            "source_url": s["provenance"]["source_url"],
            "raw_sha256": s["provenance"]["raw_sha256"], "http_status": 200,
            "payload_json": canonical_json({"programme": {"reunions": ["tampered"]}}),
        }
        post = Mock(return_value=response(201, {
            "status": "stored", "inserted": True, "snapshot_id": "d1-123"
        }))
        get = Mock(return_value=response(200, {"results": [row]}))
        with self.assertRaises(ValueError):
            archive_and_verify(s, archive_url="https://cpk5.example.workers.dev",
                               token="secret", post_opener=post, get_opener=get)


    def test_cycle_archives_pre_and_post_snapshots_and_persists_receipts(self):
        from datetime import timedelta
        from unittest.mock import patch
        from test_shadow_research import quint_capture
        from test_sporting_pipeline import START
        from scripts.shadow_cycle import cycle

        pre, post, result = quint_capture()
        current = [START - timedelta(minutes=10)]
        seen = []
        from app.pmu_archive_reader import ArchiveSnapshot, SnapshotRef
        rows = {}
        commitments = {}
        reader = Mock()
        reader.read.side_effect = lambda ref: rows[ref.snapshot_id]
        def fake_commit(f, digest, **kwargs):
            proof = {k:f[k] for k in ("race_date","meeting","race","scheduled_start")}
            proof.update(forecast_sha256=digest, created_at=current[0].isoformat())
            commitments[f["race_id"]] = proof
            return proof
        reader.commit_forecast.side_effect = fake_commit
        reader.read_forecast_commitment.side_effect = lambda **kw: commitments[
            f"{kw['race_date']}/R{kw['meeting']}/C{kw['race']}"]
        def fake_archive(snapshot, **kwargs):
            seen.append(snapshot["snapshot_type"])
            receipt = {
                "snapshot_id": "d1-" + str(len(seen)),
                "race_date": snapshot["race_date"],
                "snapshot_type": snapshot["snapshot_type"],
                "meeting": snapshot.get("meeting"), "race": snapshot.get("race"),
                "fetched_at": snapshot["provenance"]["fetched_at"],
                "payload_sha256": snapshot["provenance"]["payload_sha256"],
                "verified": True, "inserted": True,
            }
            ref = SnapshotRef(**{k:receipt[k] for k in SnapshotRef.__dataclass_fields__})
            v = snapshot["provenance"]
            rows[ref.snapshot_id] = ArchiveSnapshot(ref, current[0], snapshot["payload"],
                                                  v["source_url"], v["raw_sha256"])
            return receipt
        readers = dict(
            clock=lambda: current[0],
            programme_reader=lambda *_: pre["snapshots"][0],
            participants_reader=lambda *_: pre["snapshots"][1] if current[0] < START else post,
            result_reader=lambda *_: result,
        )
        with tempfile.TemporaryDirectory() as d, patch("scripts.shadow_cycle.archive_and_verify", side_effect=fake_archive), patch(
                "scripts.shadow_cycle.ArchiveReader", return_value=reader):
            first = cycle("2026-02-01", d, **readers, archive_required=True,
                          archive_url="https://cpk5.example.workers.dev", archive_token="secret")
            self.assertIn("FROZEN_SHADOW", [x["status"] for x in first["entries"]])
            forecast = json.loads(next(Path(d).rglob("forecast.json")).read_text())
            self.assertEqual({x["snapshot_type"] for x in forecast["archive_refs"]},
                             {"programme", "participants"})
            current[0] = START + timedelta(minutes=20)
            second = cycle("2026-02-01", d, **readers, archive_required=True,
                           archive_url="https://cpk5.example.workers.dev", archive_token="secret")
            self.assertIn("SETTLED_SHADOW", [x["status"] for x in second["entries"]])
            settlement = json.loads(next(Path(d).rglob("settlement.json")).read_text())
            self.assertEqual({x["snapshot_type"] for x in settlement["archive_refs"]},
                             {"participants", "result"})
            self.assertTrue(all(x["verified"] for x in forecast["archive_refs"] + settlement["archive_refs"]))
            self.assertTrue({"programme", "participants", "result"} <= set(seen))
            # A restart re-reads independent proof and all four snapshots.
            from scripts.shadow_cycle import _receipts
            from app.shadow_calibration import load_pairs
            sfile=next(Path(d).rglob("settlement.json"))
            reader.read_settlement_commitment.return_value={
                "forecast_sha256":settlement["forecast_sha256"],
                "settlement_sha256":hashlib.sha256(sfile.read_bytes()).hexdigest(),
                "created_at":(current[0]+timedelta(seconds=1)).isoformat()}
            _, pairs, issues = _receipts(Path(d), archive_reader=reader)
            self.assertEqual(issues, [])
            self.assertTrue(load_pairs(pairs, archive_reader=reader)[0]["d1_verified"])

    def test_cycle_archive_required_rejects_missing_credentials(self):
        from scripts.shadow_cycle import cycle
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                cycle("2026-02-01", d, archive_required=True)


    def test_restore_four_snapshots_and_reproduce_pre_race_roster(self):
        from types import SimpleNamespace
        from datetime import timedelta
        from test_shadow_research import quint_capture
        from test_sporting_pipeline import START
        from scripts.live_pilot import freeze_shadow, prepare_capture
        from app.shadow_archive import restore_shadow_evidence

        pre, post, result = quint_capture()
        raw_rows = [pre["snapshots"][0], pre["snapshots"][1], post, result]
        refs = []
        objects = {}
        for index, snap in enumerate(raw_rows):
            sid = "restore-" + str(index)
            v = snap["provenance"]
            refs.append({
                "snapshot_id": sid, "race_date": snap["race_date"],
                "snapshot_type": snap["snapshot_type"], "meeting": snap.get("meeting"),
                "race": snap.get("race"), "fetched_at": v["fetched_at"],
                "payload_sha256": v["payload_sha256"], "verified": True, "inserted": True,
            })
            created = (START - timedelta(minutes=12) if index < 2 else START + timedelta(minutes=2)).replace(tzinfo=None)
            objects[sid] = SimpleNamespace(payload=snap["payload"], source_url=v["source_url"],
                                           raw_sha256=v["raw_sha256"], created_at=created)
        class Reader:
            def read(self, ref):
                item = objects[ref.snapshot_id]
                self.asserted = True
                return item

        forecast = freeze_shadow(pre, 1, 1, clock=lambda: START - timedelta(minutes=10))
        forecast["archive_refs"] = refs[:2]
        settlement = {"race_id": forecast["race_id"], "archive_refs": refs[2:]}
        restored = restore_shadow_evidence(forecast, settlement, reader=Reader())
        prepared, _, _ = prepare_capture(restored["pre_race"], 1, 1, START - timedelta(minutes=10), shadow=True)
        self.assertEqual(prepared.roster, forecast["roster"])
        self.assertEqual(len(restored["pre_race"]["snapshots"]), 2)
        self.assertEqual(len(restored["post_race"]["snapshots"]), 2)


if __name__ == "__main__":
    unittest.main()

