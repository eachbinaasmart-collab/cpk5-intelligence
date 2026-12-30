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


    def test_forecast_commitment_database_deadline_and_immutability(self):
        db = sqlite3.connect(":memory:")
        db.executescript(Path("cloudflare/d1/migrations/0002_shadow_forecast_commitments.sql").read_text())
        # Use exactly the SQL statement executed by the Worker.
        source = Path("cloudflare/d1/src/index.js").read_text()
        sql = source.split("INSERT OR IGNORE INTO shadow_forecast_commitments", 1)[1].split("`", 1)[0]
        sql = "INSERT OR IGNORE INTO shadow_forecast_commitments" + sql
        future = db.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now','+10 minutes')").fetchone()[0]
        past = db.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now','-10 minutes')").fetchone()[0]
        near = db.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now','+30 seconds')").fetchone()[0]
        self.assertEqual(db.execute(sql, ("2026-02-01",1,1,"a"*64,future,future)).rowcount, 1)
        self.assertEqual(db.execute(sql, ("2026-02-01",1,1,"b"*64,future,future)).rowcount, 0)
        self.assertEqual(db.execute(sql, ("2026-02-01",1,2,"b"*64,past,past)).rowcount, 0)
        self.assertEqual(db.execute(sql, ("2026-02-01",1,3,"b"*64,near,near)).rowcount, 0)
        sha, created = db.execute("SELECT forecast_sha256, created_at FROM shadow_forecast_commitments").fetchone()
        self.assertEqual(sha, "a"*64)
        self.assertLess(created, future)
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("UPDATE shadow_forecast_commitments SET forecast_sha256 = ?",("b"*64,))
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("DELETE FROM shadow_forecast_commitments")
        db.close()


if __name__ == "__main__":
    unittest.main()
