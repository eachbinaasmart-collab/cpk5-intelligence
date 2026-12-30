import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from urllib.parse import parse_qs, urlsplit

from app import main as api
from app.pmu_archive import PMUArchiveError, verify_snapshot_reads
from app.sporting_dataset import normalize_pmu_participant
from app.pmu_quality import audit_participants
from scripts import pmu_live_audit as live


class AuditTests(unittest.TestCase):
    def exercise(self, status="PASS", archive=True, configured=True, error=None):
        result = dict(status=status, snapshots=[{}], checks=[], historical_checks=[],
                      categories_checked=[], categories_not_present_today=[],
                      race_date="2026-12-26", historical_date="2026-12-25", historical_error=None)
        env = {"CPK5_ARCHIVE_TOKEN": "fake-token", "CPK5_ARCHIVE_URL": "https://example.org"} if configured else {}
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "report.json"
            argv = ["audit", "--output", str(output)] + (["--archive"] if archive else [])
            with (patch.dict(os.environ, env, clear=True), patch("sys.argv", argv),
                  patch.object(live, "run_audit", return_value=result),
                  patch.object(live, "archive_snapshot", side_effect=error, return_value={"inserted": True}) as write,
                  patch.object(live, "verify_snapshot_reads", return_value={"status": "PASS", "verified": 1}),
                  patch("builtins.print")):
                code = live.main()
            self.assertNotIn("fake-token", output.read_text())
            return code, json.loads(output.read_text()), write.call_count

    def test_no_write_by_default_even_with_secrets(self):
        code, report, calls = self.exercise(archive=False)
        self.assertEqual((code, report["archive"]["status"], calls), (0, "disabled", 0))

    def test_failure_cannot_be_downgraded(self):
        for status in ("PASS", "WARN", "FAIL"):
            code, report, _ = self.exercise(status, error=PMUArchiveError("offline"))
            self.assertEqual((code, report["pmu_status"], report["status"]), (1, status, "FAIL"))

    def test_success_preserves_warning_and_readback(self):
        code, report, calls = self.exercise("WARN")
        self.assertEqual((code, report["status"], calls), (0, "WARN", 1))
        self.assertEqual(report["archive"]["readback"]["verified"], 1)

    def test_explicit_archive_needs_configuration(self):
        code, report, calls = self.exercise(configured=False)
        self.assertEqual((code, report["archive"]["status"], calls), (1, "FAIL", 0))

    def test_targeted_read_requires_correct_collection_time(self):
        digest = "a" * 64
        row = dict(race_date="2026-12-26", snapshot_type="programme")
        stamp = "2026-12-26T04:00:00+00:00"
        snapshot = dict(row, provenance=dict(payload_sha256=digest, fetched_at=stamp))
        for actual, expected in [(stamp, "PASS"), ("older", "WARN")]:
            opener = MagicMock()
            response = opener.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = json.dumps({"results": [
                dict(row, fetched_at=actual, payload_sha256=digest)
            ]}).encode()
            report = verify_snapshot_reads([snapshot], archive_url="https://example.org", token="fake", opener=opener)
            params = parse_qs(urlsplit(opener.call_args.args[0].full_url).query)
            self.assertEqual(params["payload_sha256"], [digest])
            self.assertEqual(params["fetched_at"], [stamp])
            self.assertEqual(report["status"], expected)

    def test_empty_readback_not_successful(self):
        with self.assertRaises(PMUArchiveError):
            verify_snapshot_reads([], archive_url="https://example.org", token="fake")


    def test_public_audit_report_excludes_raw_payloads_and_keeps_fingerprints(self):
        from scripts.pmu_live_audit import public_audit_report
        raw_marker = "PRIVATE_RAW_PMU_PAYLOAD_DO_NOT_PUBLISH"
        source = {
            "status": "PASS",
            "programme_provenance": {
                "fetched_at": "2026-12-29T08:00:00+00:00",
                "source_url": "https://online.turfinfo.api.pmu.fr/private-path",
                "raw_sha256": "a" * 64, "payload_sha256": "b" * 64,
                "http_status": 200, "raw_bytes": 123,
            },
            "snapshots": [{
                "snapshot_type": "programme", "race_date": "2026-12-29",
                "meeting": None, "race": None,
                "provenance": {"fetched_at": "2026-12-29T08:00:00+00:00",
                               "raw_sha256": "a" * 64, "payload_sha256": "b" * 64,
                               "http_status": 200, "raw_bytes": 123},
                "payload": {"secret_test_marker": raw_marker},
            }],
            "checks": [{"quality": {"status": "PASS"}, "provenance": {"source_url": "private"}}],
            "historical_checks": [{"arrival_audit": {"status": "PASS"},
                                   "participants_provenance": {"source_url": "private"},
                                   "result_provenance": {"source_url": "private"}}],
        }
        safe = live.public_audit_report(source)
        encoded = json.dumps(safe)
        self.assertNotIn("snapshots", safe)
        self.assertNotIn(raw_marker, encoded)
        self.assertNotIn("source_url", encoded)
        self.assertEqual(safe["snapshot_manifest"][0]["payload_sha256"], "b" * 64)
        self.assertEqual(safe["snapshot_manifest"][0]["raw_sha256"], "a" * 64)
        self.assertIn("payload", source["snapshots"][0])


    def test_main_writes_sanitized_artifact_not_raw_pmu_payload(self):
        marker = "RAW_PRIVATE_PAYLOAD_MARKER"
        result = {
            "status": "PASS", "race_date": "2026-12-29",
            "categories_checked": [], "categories_not_present_today": [],
            "historical_date": "2026-12-28", "historical_error": None,
            "historical_checks": [], "checks": [],
            "programme_provenance": {"fetched_at": "2026-12-29T08:00:00+00:00",
                                     "raw_sha256": "a" * 64, "payload_sha256": "b" * 64,
                                     "http_status": 200, "raw_bytes": 10},
            "snapshots": [{
                "snapshot_type": "programme", "race_date": "2026-12-29",
                "meeting": None, "race": None,
                "provenance": {"fetched_at": "2026-12-29T08:00:00+00:00",
                               "raw_sha256": "a" * 64, "payload_sha256": "b" * 64,
                               "http_status": 200, "raw_bytes": 10},
                "payload": {"marker": marker},
            }],
        }
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "audit.json"
            argv = ["audit", "--output", str(output)]
            with (patch.dict(os.environ, {}, clear=True), patch("sys.argv", argv),
                  patch.object(live, "run_audit", return_value=result), patch("builtins.print")):
                self.assertEqual(live.main(), 0)
            encoded = output.read_text()
            report = json.loads(encoded)
            self.assertNotIn(marker, encoded)
            self.assertNotIn('"snapshots"', encoded)
            self.assertEqual(report["snapshot_manifest"][0]["payload_sha256"], "b" * 64)
            self.assertIn("payload", result["snapshots"][0])


class SportTests(unittest.TestCase):
    def test_mounted_rider(self):
        for discipline in ["TROT_MONTE", "MONTE", "monté"]:
            self.assertEqual(normalize_pmu_participant({}, discipline=discipline)["person_role"], "jockey")

    def test_invalid_prices(self):
        for price in [True, 0, 1, "a", float("inf"), None]:
            row = {"dernierRapportDirect": {"rapport": price}}
            self.assertEqual(normalize_pmu_participant(row, discipline="PLAT")["market_data_status"], "INVALID")
            self.assertIn("ODDS_INVALID", [i["code"] for i in audit_participants({"participants": [row]})["issues"]])

    def simulate(self, reverse=False, partial=False, odds=2):
        runners = [dict(number=n, name=str(n), odds=odds+n, class_fit=60, form=n*10,
                        consistency=50, distance_fit=50, jockey_top5=40, trainer_top5=50,
                        reliability=80, group1=20) for n in range(1, 9)]
        if partial:
            del runners[0]["form"]
        with tempfile.TemporaryDirectory() as tmp, patch.object(api, "DB_PATH", str(Path(tmp)/"test.db")):
            api.init_db()
            return api.analyze(api.RaceInput(runners=runners[::-1] if reverse else runners, simulations=5000))

    def test_reproducible_under_reordering(self):
        self.assertEqual(self.simulate()["results"], self.simulate(reverse=True)["results"])

    def test_no_market_leakage(self):
        self.assertEqual(*[[r["p5_model"] for r in self.simulate(odds=x)["results"]] for x in [2, 45]])

    def test_missing_score_suspends_ratios(self):
        result = self.simulate(partial=True)
        self.assertFalse(result["sport_complete"])
        self.assertTrue(all(r["cpk5"] is None for r in result["results"]))
        self.assertEqual(next(r for r in result["results"] if r["number"] == 1)["missing_features"], ["form"])

    def test_race_name_cannot_override_discipline(self):
        self.assertEqual(live.classify_course({"discipline": "PLAT", "libelle": "Prix de Monte Carlo"}), "plat")
        self.assertEqual(live.classify_course({"specialite": "TROT_MONTÉ"}), "trot_monte")

    def test_tied_weights_return_identical_p5(self):
        values = api.top5_probabilities([1] * 10, 1234, api.np.random.default_rng(100))
        api.np.testing.assert_allclose(values, [50] * 10)

    def test_bad_identity_returns_report_not_exception(self):
        report = audit_participants({"participants": [{"numPmu": [], "idCheval": {}}]})
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("INVALID_ID", [i["code"] for i in report["issues"]])

    def test_unqualified_galop_is_not_necessarily_flat(self):
        self.assertEqual(live.classify_course({"discipline": "GALOP"}), "unknown")
