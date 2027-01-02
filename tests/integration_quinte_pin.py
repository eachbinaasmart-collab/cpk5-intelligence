"""Offline integration only. Run with -I -B and a clean detached engine worktree."""
from datetime import timedelta
from pathlib import Path
import sys
import tempfile
import unittest

root = Path(sys.argv.pop(1)).resolve()
project = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(project), str(project / "tests")]
from scripts.quinte_proof import require_engine, verify
from scripts.quinte_enrollment import Enrollment, canonical, digest
from test_quinte_enrollment import Journal

sys.path[:0] = [str(root), str(root / "tests")]
require_engine()
from test_shadow_integrity import MemoryD1, START, quint_capture
from scripts.live_pilot import freeze_shadow, shadow_inventory, settle, write_once
from app.pmu_archive_reader import SnapshotRef
from app.quinte_cohort import programme_status, PRE_START


class SyntheticPinnedReplay(unittest.TestCase):
    def test_exact_replay_and_rehashed_divergence(self):
        pre, after, result = quint_capture()
        programme = pre["snapshots"][0]
        db = MemoryD1(pre["snapshots"] + [after, result, programme])
        observed = START - timedelta(minutes=50)
        frozen = START - timedelta(minutes=10)
        end = START + timedelta(minutes=20)
        day = programme["race_date"]
        inventory = shadow_inventory(pre, clock=lambda: observed)
        journal = Journal()
        journal.created = observed.isoformat()
        enrollment = Enrollment(journal, db, SnapshotRef, programme_status, PRE_START, day, lambda: observed)
        report = dict(mode="SHADOW_RESEARCH_CYCLE", race_date=day, programme_status="VERIFIED",
                      market_policy="EXCLUDED", attempts=0, inventory=inventory,
                      inventory_archive_ref=db.refs[4], inventory_signature=digest(canonical(inventory["courses"])),
                      entries=[dict(race_id=inventory["courses"][0]["race_id"], status="WAITING_WINDOW")])
        cycle = enrollment.save_cycle(day, report)["cycle_sha256"]
        enrollment.clock = lambda: end
        f = freeze_shadow(pre, 1, 1, archive_refs=db.refs[:2], clock=lambda: frozen)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "forecast.json"
            sha = write_once(path, f)
            s = settle(path, sha, participants_reader=lambda *_: after,
                       result_reader=lambda *_: result, clock=lambda: end)
            raw = path.read_text()
        s["archive_refs"] = db.refs[2:4]
        db.commitment = dict(race_date=day, meeting=1, race=1, forecast_sha256=sha,
                             scheduled_start=f["scheduled_start"], created_at=(frozen+timedelta(seconds=1)).isoformat())

        def read_race(key):
            body = canonical(s) + "\n"
            return dict(db.commitment, forecast_json=raw, settlement_json=body,
                        settlement_sha256=digest(body), settlement_created_at=end.isoformat())

        journal.read_race = read_race
        binding = verify(enrollment, cycle, 1, 1)
        self.assertEqual(binding["replay_revision"], require_engine())
        self.assertEqual(binding["pilot_settled_credit"], 0)
        s["official"]["actual_top5"].reverse()
        with self.assertRaisesRegex(ValueError, "divergent des archives D1 : official"):
            verify(enrollment, cycle, 1, 1)
        self.assertEqual(journal.writes, 1)


if __name__ == "__main__":
    unittest.main()
