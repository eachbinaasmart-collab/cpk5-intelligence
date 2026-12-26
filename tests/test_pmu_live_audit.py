import json
import unittest
from unittest.mock import Mock

from scripts.pmu_live_audit import classify_course, date_token, extract_meetings, run_audit


class PMULiveAuditTests(unittest.TestCase):
    def test_date_token_is_strict(self):
        self.assertEqual(date_token("2026-12-26"), "26122026")
        for value in ("2026-1-5", "2026-02-30", "26-12-2026"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                date_token(value)

    def test_classifies_trot_and_galop_disciplines(self):
        self.assertEqual(classify_course({"discipline": "ATTELE"}), "trot_attele")
        self.assertEqual(classify_course({"specialite": "TROT_MONTE"}), "trot_monte")
        self.assertEqual(classify_course({"discipline": "PLAT"}), "plat")
        self.assertEqual(classify_course({"specialite": "OBSTACLE"}), "obstacle")

    def test_extract_meetings_accepts_wrapped_and_unwrapped_payloads(self):
        meetings = [{"numOfficiel": 1, "courses": []}]
        self.assertEqual(extract_meetings({"programme": {"reunions": meetings}}), meetings)
        self.assertEqual(extract_meetings({"reunions": meetings}), meetings)
        self.assertEqual(extract_meetings([]), [])

    def test_run_audit_selects_one_race_per_available_category(self):
        programme = {
            "programme": {
                "reunions": [{
                    "numOfficiel": 1,
                    "courses": [
                        {"numOrdre": 1, "discipline": "ATTELE", "nombreDeclaresPartants": 1},
                        {"numOrdre": 2, "discipline": "PLAT", "nombreDeclaresPartants": 1},
                    ],
                }]
            }
        }
        participant = {"participants": [{
            "idCheval": "H1", "nom": "CHEVAL", "numPmu": 1, "statut": "PARTANT",
            "musique": "1a", "nombreCourses": 1, "nombreVictoires": 1,
            "nombrePlaces": 1, "dernierRapportDirect": {"rapport": 2.0},
        }]}
        responses = [json.dumps(programme).encode(), json.dumps(participant).encode(), json.dumps(participant).encode()]

        def fake_open(_request, timeout):
            raw = responses.pop(0)
            response = Mock()
            response.status = 200
            response.headers = {"Content-Type": "application/json"}
            response.read.return_value = raw
            response.__enter__ = Mock(return_value=response)
            response.__exit__ = Mock(return_value=False)
            return response

        result = run_audit("2026-12-26", opener=fake_open)
        self.assertEqual(result["status"], "WARN")
        self.assertEqual(result["categories_checked"], ["plat", "trot_attele"])
        self.assertEqual(len(result["checks"]), 2)
        self.assertEqual(result["checks"][0]["quality"]["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
