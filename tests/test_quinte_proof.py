"""Synthetic only. No D1 credentials or real pilot evidence."""
from datetime import timedelta
from types import SimpleNamespace
import unittest

from scripts.quinte_proof import _verify
from scripts.quinte_enrollment import canonical, digest
import test_quinte_enrollment as fixture


class SyntheticProof(unittest.TestCase):
    def setUp(self):
        base = fixture.EnrollmentTests()
        base.setUp()
        self.e = base.enroll
        self.sha = self.e.save_cycle(fixture.DAY,
                                      base.report)["cycle_sha256"]
        self.writes = base.j.writes
        start = fixture.START
        pre = start - timedelta(minutes=15)
        post = start + timedelta(minutes=5)
        self.commit = pre + timedelta(seconds=3)
        self.data = {base.ref.snapshot_id: base.archive}
        key = dict(race_date=fixture.DAY, meeting=1, race=4, scheduled_start=start.isoformat())
        rid = fixture.DAY + "/R1/C4"

        def snap(kind, at):
            sid = "synthetic-" + kind + at.isoformat()
            payload = {"synthetic": sid}
            m, r = (None, None) if kind == "programme" else (1, 4)
            ref = fixture.Ref(sid, fixture.DAY, kind, m, r, at.isoformat(), digest(canonical(payload)))
            self.data[sid] = SimpleNamespace(ref=ref, payload=payload, fetched_at=at, created_at=at)
            return dict(vars(ref), verified=True)

        self.f = dict(key, race_id=rid, market_policy="EXCLUDED", status="FROZEN_SHADOW_RESEARCH",
                      private_research_only=True, quinte_evidence={"status": "QUINTE_PLUS"},
                      locally_verified_at=pre.isoformat(), frozen_at=pre.isoformat(),
                      archive_refs=[snap("programme", pre), snap("participants", pre)])
        self.s = dict(race_id=rid, status="SETTLED_SHADOW_RESEARCH", quinte_status="QUINTE_PLUS",
                      available_at=post.isoformat(), score="synthetic",
                      archive_refs=[snap("participants", post), snap("result", post)])
        self.row = dict(key, settlement_created_at=post.isoformat())
        base.reader.read = lambda ref: self.data[ref.snapshot_id]
        base.j.read_race = lambda key: self.row
        base.reader.read_forecast_commitment = lambda **kw: dict(
            key, created_at=self.commit.isoformat(), forecast_sha256=self.row["forecast_sha256"])

    def run_proof(self, race=4):
        self.row["created_at"] = self.commit.isoformat()
        for name, body in (("forecast", self.f), ("settlement", self.s)):
            raw = canonical(body) + "\n"
            self.row[name + "_json"] = raw
            self.row[name + "_sha256"] = digest(raw)
            self.s["forecast_sha256"] = self.row["forecast_sha256"]
        return _verify(self.e, self.sha, 1, race, pair=lambda *a, **kw: {"score": "synthetic"})

    def test_valid_and_read_only(self):
        proof = self.run_proof()
        self.assertLess(proof["feature_as_of"], proof["freeze_committed_at"])
        self.assertEqual(proof["pilot_settled_credit"], 0)
        self.assertEqual(self.e.journal.writes, self.writes)

    def test_ordinary(self):
        self.assertRaises(ValueError, self.run_proof, 5)

    def test_deadline(self):
        self.commit = fixture.START - timedelta(seconds=60)
        self.assertRaises(ValueError, self.run_proof)

    def test_post_as_feature(self):
        self.f["archive_refs"][1] = self.s["archive_refs"][0]
        self.assertRaises(ValueError, self.run_proof)

    def test_late_archive(self):
        self.data[self.f["archive_refs"][0]["snapshot_id"]].created_at = self.commit
        self.assertRaises(ValueError, self.run_proof)

    def test_payload(self):
        self.data[self.s["archive_refs"][1]["snapshot_id"]].payload = {}
        self.assertRaises(ValueError, self.run_proof)

    def test_replay(self):
        self.s["score"] = "altered"
        self.assertRaises(ValueError, self.run_proof)

    def test_population_switch(self):
        self.f["quinte_evidence"]["status"] = "ORDINARY"
        self.assertRaises(ValueError, self.run_proof)

    def test_early_feature(self):
        self.f["locally_verified_at"] = (fixture.START - timedelta(minutes=31)).isoformat()
        self.assertRaises(ValueError, self.run_proof)

    def test_missing_snapshot(self):
        self.s["archive_refs"].pop()
        self.assertRaises(ValueError, self.run_proof)

    def test_inconsistent_commitment(self):
        read = self.e.reader.read_forecast_commitment
        self.e.reader.read_forecast_commitment = lambda **kw: dict(read(**kw), forecast_sha256="0"*64)
        self.assertRaises(ValueError, self.run_proof)

    def test_write_token_refused(self):
        self.e.journal.write_token = "synthetic"
        self.assertRaises(ValueError, self.run_proof)
