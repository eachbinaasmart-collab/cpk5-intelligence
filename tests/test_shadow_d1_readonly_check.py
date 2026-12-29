import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from scripts.shadow_d1_readonly_check import audit_existing_snapshot


class ReadOnlyD1AuditTests(unittest.TestCase):
    def test_report_contains_integrity_proof_but_no_raw_payload_or_source_url(self):
        ref = SimpleNamespace(
            snapshot_id="private-id",
            race_date="2026-12-29",
            snapshot_type="programme",
            meeting=None,
            race=None,
            fetched_at="2026-12-29T08:00:00+00:00",
            payload_sha256="a" * 64,
        )
        restored = SimpleNamespace(
            created_at=datetime(2026, 12, 29, 8, 0, 1, tzinfo=timezone.utc),
            raw_sha256="b" * 64,
            payload={"sensitive": "raw-payload"},
            source_url="https://online.turfinfo.api.pmu.fr/private",
        )

        class Reader:
            def list_day_for_archive(self, race_date):
                self.race_date = race_date
                return [ref]

            def read(self, received_ref):
                self.received_ref = received_ref
                return restored

        report = audit_existing_snapshot(Reader(), "2026-12-29")
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["checked"], 1)
        self.assertEqual(report["restored"], 1)
        self.assertEqual(report["payload_integrity"], "PASS")
        self.assertEqual(report["source_identity"], "PASS")
        self.assertNotIn("payload", report)
        self.assertNotIn("source_url", report)
        self.assertNotIn("snapshot_id", report)

    def test_empty_d1_date_fails_closed(self):
        class Reader:
            def list_day_for_archive(self, race_date):
                return []

        with self.assertRaisesRegex(RuntimeError, "NO_EXISTING_SNAPSHOT_FOR_DATE"):
            audit_existing_snapshot(Reader(), "2026-12-29")


if __name__ == "__main__":
    unittest.main()
