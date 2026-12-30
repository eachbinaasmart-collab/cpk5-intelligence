"""Regression: intact D1 hashes cannot authenticate an invented settlement."""
import copy
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from app.pmu_archive_reader import ArchiveSnapshot, SnapshotRef, utc_time
from app.shadow_calibration import load_pairs
from scripts.live_pilot import freeze_shadow, settle, write_once
from test_shadow_research import quint_capture
from test_sporting_pipeline import START


class MemoryD1:
    def __init__(self, snapshots):
        self.refs = []
        self.rows = {}
        self.commitment = None
        self.settlement_commitment = None
        for i, raw in enumerate(snapshots):
            v = raw["provenance"]
            ref = SnapshotRef(f"test-{i}", raw["race_date"], raw["snapshot_type"],
                              raw["meeting"], raw["race"], v["fetched_at"], v["payload_sha256"])
            self.refs.append(dict(vars(ref), verified=True))
            self.rows[ref.snapshot_id] = ArchiveSnapshot(
                ref, utc_time(ref.fetched_at), raw["payload"], v["source_url"], v["raw_sha256"])

    def read(self, ref):
        row = self.rows[ref.snapshot_id]
        assert row.ref == ref
        return row

    def read_forecast_commitment(self, *, race_date, meeting, race):
        return self.commitment

    def read_settlement_commitment(self, **identity):
        return self.settlement_commitment


class IntegrityTests(unittest.TestCase):
    def test_server_commitment_and_reconciliation(self):
        pre, after, result = quint_capture()
        db = MemoryD1(pre["snapshots"] + [after, result])
        frozen = START - timedelta(minutes=10)
        forecast = freeze_shadow(pre, 1, 1, archive_refs=db.refs[:2], clock=lambda: frozen)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            fpath = p / "forecast.json"
            digest = write_once(fpath, forecast)
            settlement = settle(fpath, digest, participants_reader=lambda *_: after,
                                result_reader=lambda *_: result,
                                clock=lambda: START + timedelta(minutes=20))
            settlement["archive_refs"] = db.refs[2:]
            db.commitment = dict(race_date=forecast["race_date"], meeting=1, race=1,
                                 forecast_sha256=digest, scheduled_start=forecast["scheduled_start"],
                                 created_at=(frozen + timedelta(seconds=1)).isoformat())
            def check(body, label):
                path = p / (label + ".json")
                sha = write_once(path, body)
                db.settlement_commitment = dict(forecast_sha256=digest,settlement_sha256=sha,
                    created_at=(START+timedelta(minutes=21)).isoformat())
                return load_pairs([{"forecast": str(fpath), "forecast_sha256": digest,
                                    "settlement": str(path), "settlement_sha256": sha}], archive_reader=db)
            valid=check(settlement, "valid")[0]
            self.assertTrue(valid["d1_verified"])
            self.assertEqual(valid["available"], START+timedelta(minutes=21))
            pair={"forecast":str(fpath),"forecast_sha256":digest,
                  "settlement":str(p/"valid.json"),"settlement_sha256":valid["settlement_sha256"]}
            db.settlement_commitment["settlement_sha256"]="0"*64
            with self.assertRaises(ValueError):
                load_pairs([pair],archive_reader=db)
            for i, (field, value) in enumerate([
                ("actual_top5", [1, 3, 2, 5, 6]), ("incident_count", 0),
                ("classified_count", 5), ("result_sha256", "0"*64),
            ]):
                bad = copy.deepcopy(settlement)
                bad["official"][field] = value
                with self.subTest(field=field), self.assertRaises(ValueError):
                    check(bad, f"bad-{i}")
            bad = copy.deepcopy(settlement)
            bad["metrics"]["RIC_REDUCED"]["brier_q"] = 0.0
            with self.assertRaises(ValueError):
                check(bad, "bad-metric")
            db.commitment = dict(db.commitment, forecast_sha256="0"*64)
            with self.assertRaises(ValueError):
                check(settlement, "bad-commitment")
            db.commitment = dict(db.commitment, forecast_sha256=digest, created_at=START.isoformat())
            with self.assertRaises(ValueError):
                check(settlement, "late-commitment")
            db.commitment = None
            with self.assertRaises(ValueError):
                check(settlement, "missing-commitment")

            # Even if a fake local forecast had been hash-pinned, its
            # roster must agree with the four authentic archive rows.
            altered = copy.deepcopy(forecast)
            altered["roster"] = [list(x) for x in altered["roster"]]
            altered["roster"][0][1] = "invented-horse"
            altered_path = p / "altered-forecast.json"
            altered_sha = write_once(altered_path, altered)
            altered_settlement = dict(settlement, forecast_sha256=altered_sha)
            spath = p / "altered-settlement.json"
            ssha = write_once(spath, altered_settlement)
            db.commitment = dict(race_date=forecast["race_date"], meeting=1, race=1,
                forecast_sha256=altered_sha, scheduled_start=forecast["scheduled_start"],
                created_at=(frozen+timedelta(seconds=1)).isoformat())
            with self.assertRaises(ValueError):
                load_pairs([{"forecast":str(altered_path),"forecast_sha256":altered_sha,
                             "settlement":str(spath),"settlement_sha256":ssha}], archive_reader=db)

