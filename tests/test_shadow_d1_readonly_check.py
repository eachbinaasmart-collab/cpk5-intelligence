import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from scripts.shadow_d1_readonly_check import audit_existing_snapshot


class ReadOnlyD1AuditTests(unittest.TestCase):
    def test_restores_every_indexed_snapshot_without_exposing_raw_content(self):
        refs = [
            SimpleNamespace(snapshot_id="private-programme", race_date="2026-12-29",
                            snapshot_type="programme", meeting=None, race=None,
                            fetched_at="2026-12-29T08:00:00+00:00", payload_sha256="a" * 64),
            SimpleNamespace(snapshot_id="private-participants", race_date="2026-12-29",
                            snapshot_type="participants", meeting=1, race=1,
                            fetched_at="2026-12-29T08:05:00+00:00", payload_sha256="c" * 64),
            SimpleNamespace(snapshot_id="private-result", race_date="2026-12-29",
                            snapshot_type="result", meeting=1, race=1,
                            fetched_at="2026-12-29T14:00:00+00:00", payload_sha256="e" * 64),
        ]
        restored = SimpleNamespace(
            created_at=datetime(2026, 12, 29, 8, 0, 1, tzinfo=timezone.utc),
            raw_sha256="b" * 64,
            payload={"sensitive": "raw-payload"},
            source_url="https://online.turfinfo.api.pmu.fr/private",
        )

        class Reader:
            def __init__(self):
                self.read_refs = []

            def list_day_for_archive(self, race_date):
                self.race_date = race_date
                return refs

            def read(self, received_ref):
                self.read_refs.append(received_ref)
                return restored

        reader = Reader()
        report = audit_existing_snapshot(reader, "2026-12-29")
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["checked"], 3)
        self.assertEqual(report["restored"], 3)
        self.assertEqual(report["by_type"], {"programme": 1, "participants": 1, "result": 1})
        self.assertEqual(len(reader.read_refs), 3)
        self.assertTrue(report["inventory_complete"])
        self.assertTrue(report["read_only"])
        self.assertNotIn("raw-payload", str(report))
        self.assertNotIn("source_url", str(report))
        self.assertNotIn("snapshot_id", str(report))

    def test_empty_d1_date_fails_closed(self):
        class Reader:
            def list_day_for_archive(self, race_date):
                return []

        with self.assertRaisesRegex(RuntimeError, "NO_EXISTING_SNAPSHOT_FOR_DATE"):
            audit_existing_snapshot(Reader(), "2026-12-29")


if __name__ == "__main__":
    unittest.main()
