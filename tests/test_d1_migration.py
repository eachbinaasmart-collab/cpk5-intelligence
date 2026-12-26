import sqlite3
import unittest
from pathlib import Path


class D1MigrationTests(unittest.TestCase):
    def test_initial_migration_creates_indexed_idempotent_snapshot_table(self):
        migration = Path("cloudflare/d1/migrations/0001_initial.sql").read_text(encoding="utf-8")
        connection = sqlite3.connect(":memory:")
        connection.executescript(migration)
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(pmu_snapshots)")
        }
        self.assertTrue({
            "snapshot_id", "snapshot_type", "race_date", "fetched_at",
            "source_url", "raw_bytes", "raw_sha256", "payload_sha256", "payload_json",
        }.issubset(columns))
        connection.execute(
            """INSERT INTO pmu_snapshots
            (snapshot_id, snapshot_type, race_date, fetched_at, source_url,
             http_status, content_type, raw_bytes, raw_sha256, payload_sha256, payload_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ("one", "result", "2026-12-25", "2026-12-26T00:00:00Z",
             "https://online.turfinfo.api.pmu.fr/rest/client/61/result",
             200, "application/json", 42, "a" * 64, "b" * 64, "{}"),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            connection.execute(
                """INSERT INTO pmu_snapshots
                (snapshot_id, snapshot_type, race_date, fetched_at, source_url,
                 http_status, content_type, raw_bytes, raw_sha256, payload_sha256, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                ("two", "result", "2026-12-25", "2026-12-26T00:00:00Z",
                 "https://online.turfinfo.api.pmu.fr/rest/client/61/result",
                 200, "application/json", 42, "a" * 64, "b" * 64, "{}"),
            )
        connection.close()


if __name__ == "__main__":
    unittest.main()
