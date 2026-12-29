import copy
import hashlib
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from app.pmu_archive_reader import sha_json
from scripts.live_pilot import freeze, settle, write_once
from test_sporting_pipeline import fixtures, START


def row(s):
    return {"snapshot_type": s.ref.snapshot_type, "race_date": s.ref.race_date,
            "meeting": s.ref.meeting, "race": s.ref.race, "payload": s.payload,
            "provenance": {"source": "PMU_TURFINFO", "fetched_at": s.ref.fetched_at,
                           "source_url": s.source_url, "raw_sha256": s.raw_sha256,
                           "payload_sha256": sha_json(s.payload), "http_status": 200}}


def capture():
    programme, pre, post, result, _ = fixtures()
    meeting = programme.payload["programme"]["reunions"][0]
    meeting["hippodrome"] = {"code": "VINCENNES"}
    meeting["courses"][0]["libelle"] = "SYNTHETIC ONLY"
    return {"snapshots": [row(programme), row(pre)]}, row(post), row(result)


class LivePilotTests(unittest.TestCase):
    def test_real_data_adapter_invariants_and_market_isolation_synthetic(self):
        pre, _, _ = capture()
        clock = lambda: START - timedelta(minutes=10)
        f = freeze(pre, 1, 1, clock=clock)
        self.assertEqual(f["source"], "LOCAL_PMU_DIRECT")
        self.assertEqual(f["ric31"]["status"], "ABSTENTION")
        self.assertEqual(f["ric_reduced"]["selection_ef"]["status"], "ABSTENTION")
        self.assertAlmostEqual(f["ric_reduced"]["conservation"]["p5_given_complete_sum"], 5)
        changed = copy.deepcopy(pre)
        for p in changed["snapshots"][1]["payload"]["participants"]:
            p["dernierRapportDirect"]["rapport"] *= 500
        s = changed["snapshots"][1]
        s["provenance"]["payload_sha256"] = sha_json(s["payload"])
        g = freeze(changed, 1, 1, clock=clock)
        self.assertEqual(f["ric_reduced"], g["ric_reduced"])
        self.assertEqual(f["baseline"], g["baseline"])
        self.assertNotEqual(f["source_refs"], g["source_refs"])

    def test_timing_and_mutated_payload_fail_closed(self):
        pre, _, _ = capture()
        with self.assertRaises(ValueError):
            freeze(pre, 1, 1, clock=lambda: START - timedelta(seconds=59))
        s = copy.deepcopy(pre)
        s["snapshots"][1]["payload"]["participants"][0]["musique"] = "1a1a1a1a1a"
        with self.assertRaises(ValueError):
            freeze(s, 1, 1, clock=lambda: START - timedelta(minutes=5))
        times = iter([START - timedelta(minutes=2), START - timedelta(seconds=60)])
        with self.assertRaises(ValueError):
            freeze(pre, 1, 1, clock=lambda: next(times))

    def test_settlement_uses_hash_and_frozen_probabilities(self):
        pre, post, result = capture()
        f = freeze(pre, 1, 1, clock=lambda: START - timedelta(minutes=10))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "frozen.json"
            digest = write_once(path, f)
            self.assertEqual(digest, hashlib.sha256(path.read_bytes()).hexdigest())
            with self.assertRaises(FileExistsError):
                write_once(path, f)
            readers = dict(participants_reader=lambda *args: post, result_reader=lambda *args: result,
                           clock=lambda: START + timedelta(minutes=20))
            with self.assertRaises(ValueError):
                settle(path, "0"*64, **readers)
            with patch("scripts.live_pilot.simulate_ric", side_effect=AssertionError("No rerun")):
                report = settle(path, digest, **readers)
            self.assertEqual(report["official"]["actual_top5"], [1,3,2,5,4])
            self.assertEqual(report["official"]["incident_count"], 1)
            self.assertTrue(report["official"]["result_reference"].startswith("local-"))
            self.assertEqual(report["incident_risk"]["observed"], 1)
            self.assertEqual(report["forecast_sha256"], digest)
            self.assertEqual(report["ric_marginal"]["hits"], len(set(f["ric_reduced"]["marginal_ticket"]["numbers"]) & {1,2,3,4,5}))
            result["payload"]["arriveeDefinitive"] = False
            result["provenance"]["payload_sha256"] = sha_json(result["payload"])
            with self.assertRaises(ValueError):
                settle(path, digest, **readers)


if __name__ == "__main__":
    unittest.main()
