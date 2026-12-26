import json
import unittest
from unittest.mock import Mock

from scripts.pmu_live_audit import audit_official_result, classify_course, date_token, extract_meetings, run_audit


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

    def test_official_result_arrival_and_incidents_cover_all_starters(self):
        participants = {"participants": [
            {"numPmu": n, "statut": "NON_PARTANT" if n == 2 else "PARTANT"}
            for n in range(1, 15)
        ]}
        official = {
            "arriveeDefinitive": True,
            "statut": "ARRIVEE_DEFINITIVE_COMPLETE",
            "ordreArrivee": [[3], [12], [13], [9], [10], [4], [8], [6]],
            "incidents": [
                {"type": "NON_PARTANT", "numeroParticipants": [2]},
                {"type": "DISQUALIFIE_POUR_ALLURE_IRREGULIERE", "numeroParticipants": [1, 5, 7, 11, 14]},
            ],
        }
        result = audit_official_result(participants, official)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["starters_count"], 13)
        self.assertEqual(result["arrivals_count"], 8)
        self.assertEqual(result["incident_starters_count"], 5)
        self.assertEqual(result["missing_starters"], [])

    def test_official_result_identifies_true_missing_starters(self):
        participants = {"participants": [
            {"numPmu": 1, "statut": "PARTANT"},
            {"numPmu": 2, "statut": "PARTANT"},
            {"numPmu": 3, "statut": "PARTANT"},
        ]}
        official = {
            "arriveeDefinitive": True,
            "statut": "ARRIVEE_DEFINITIVE_COMPLETE",
            "ordreArrivee": [[1], [2]],
            "incidents": [],
        }
        result = audit_official_result(participants, official)
        self.assertEqual(result["status"], "WARN")
        self.assertEqual(result["missing_starters"], [3])

    def test_unknown_participant_status_blocks_reconciliation(self):
        participants = {"participants": [
            {"numPmu": 1, "statut": "PARTANT"},
            {"numPmu": 2, "statut": "INDETERMINE"},
        ]}
        official = {
            "arriveeDefinitive": True,
            "ordreArrivee": [[1]],
            "incidents": [],
        }
        result = audit_official_result(participants, official)
        self.assertEqual(result["status"], "WARN")
        self.assertEqual(result["unknown_status_numbers"], [2])

    def test_duplicate_result_number_blocks_reconciliation(self):
        participants = {"participants": [
            {"numPmu": 1, "statut": "PARTANT"},
            {"numPmu": 2, "statut": "PARTANT"},
        ]}
        official = {
            "arriveeDefinitive": True,
            "ordreArrivee": [[1], [2]],
            "incidents": [{"type": "TOMBE", "numeroParticipants": [2]}],
        }
        result = audit_official_result(participants, official)
        self.assertEqual(result["status"], "WARN")
        self.assertEqual(result["duplicate_result_numbers"], [2])

    def test_non_final_arrival_is_not_backtest_eligible(self):
        participants = {"participants": [{"numPmu": 1, "statut": "PARTANT"}]}
        official = {"arriveeDefinitive": False, "ordreArrivee": [[1]], "incidents": []}
        result = audit_official_result(participants, official)
        self.assertEqual(result["status"], "WARN")
        self.assertFalse(result["arrivee_definitive"])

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
        responses = [
            json.dumps(programme).encode(),
            json.dumps(participant).encode(),
            json.dumps(participant).encode(),
            json.dumps({"programme": {"reunions": []}}).encode(),
        ]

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
        self.assertEqual(
            [snapshot["snapshot_type"] for snapshot in result["snapshots"]],
            ["programme", "participants", "participants"],
        )


if __name__ == "__main__":
    unittest.main()
