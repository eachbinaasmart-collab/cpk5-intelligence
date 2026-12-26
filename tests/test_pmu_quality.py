import unittest

from app.pmu_quality import audit_participants, provenance_record


class PMUQualityTests(unittest.TestCase):
    def _runner(self, number, status="PARTANT"):
        return {
            "idCheval": f"HORSE-{number}",
            "nom": f"CHEVAL {number}",
            "numPmu": number,
            "statut": status,
            "musique": "1a2a3a",
            "nombreCourses": 10,
            "nombreVictoires": 2,
            "nombrePlaces": 5,
            "dernierRapportDirect": {"rapport": 12.0},
        }

    def test_participants_complete_with_one_non_runner(self):
        payload = {"participants": [self._runner(1), self._runner(2, "NON_PARTANT")]}
        result = audit_participants(payload, declared_count=2)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["partants_count"], 1)
        self.assertEqual(result["non_partants_count"], 1)

    def test_declared_count_mismatch_fails(self):
        result = audit_participants({"participants": [self._runner(1)]}, declared_count=2)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("DECLARED_COUNT_MISMATCH", [x["code"] for x in result["issues"]])

    def test_duplicate_runner_numbers_fail(self):
        result = audit_participants({"participants": [self._runner(1), self._runner(1)]})
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("DUPLICATE_NUMPMU", [x["code"] for x in result["issues"]])

    def test_missing_market_quote_is_warning_not_failure(self):
        runner = self._runner(1)
        runner["dernierRapportDirect"] = None
        result = audit_participants({"participants": [runner]})
        self.assertEqual(result["status"], "WARN")
        self.assertIn("ODDS_MISSING", [x["code"] for x in result["issues"]])

    def test_missing_musique_is_warning_not_identity_failure(self):
        runner = self._runner(1)
        del runner["musique"]
        result = audit_participants({"participants": [runner]})
        self.assertEqual(result["status"], "WARN")
        self.assertIn("HISTORY_MISSING", [x["code"] for x in result["issues"]])

    def test_missing_identity_field_fails(self):
        runner = self._runner(1)
        del runner["nom"]
        result = audit_participants({"participants": [runner]})
        self.assertEqual(result["status"], "FAIL")

    def test_provenance_hashes_exact_raw_bytes(self):
        raw = b'{"participants":[]}'
        record = provenance_record(
            source_url="https://example.invalid/pmu",
            fetched_at="2026-12-25T12:00:00+00:00",
            http_status=200,
            content_type="application/json",
            raw_body=raw,
            payload={"participants": []},
        )
        self.assertEqual(record["raw_sha256"], "e467e7e4f61984909063448319a4e4fcc506aa7987c5d5f50c3395ef602e71b7")
        self.assertEqual(record["raw_bytes"], len(raw))
        self.assertEqual(record["source"], "PMU_TURFINFO")


if __name__ == "__main__":
    unittest.main()
