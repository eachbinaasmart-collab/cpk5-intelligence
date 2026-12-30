import unittest

from app.pmu_history import read_history
from app.pmu_quality import audit_participants
from app.sporting_dataset import normalize_pmu_participant


def starter(**changes):
    return dict({"numPmu": 1, "idCheval": "H1", "nom": "A", "statut": "PARTANT",
                 "nombreCourses": 0, "nombreVictoires": 0, "nombrePlaces": 0,
                 "indicateurInedit": True, "dernierRapportDirect": {"rapport": 3}}, **changes)


class MusicTests(unittest.TestCase):
    def test_debut_has_no_measured_performance(self):
        row = normalize_pmu_participant(starter(), discipline="PLAT")
        self.assertEqual(row["music_parse_status"], "DEBUT")
        self.assertIsNone(row["music_history"]["top5_count"])
        self.assertNotIn("MUSIQUE_MANQUANTE", row["quality_flags"])

    def test_zero_alone_is_not_proof(self):
        for flag in (False, None, "true", 1):
            self.assertEqual(read_history(starter(indicateurInedit=flag))["status"], "MISSING")
        for value in (None, False, "0"):
            self.assertNotEqual(read_history(starter(nombreCourses=value))["status"], "DEBUT")

    def test_existing_history_and_debut_conflict(self):
        for update in ({"nombreCourses": 3}, {"musique": "1p"}, {"nombreVictoires": 1}):
            self.assertEqual(read_history(starter(**update))["status"], "CONFLICT")

    def test_partial_or_malformed_input_is_never_scored(self):
        for raw in ("1p?2p", "(25)", "10p", "1pXYZ", {}, 42):
            parsed = read_history({"musique": raw})
            self.assertEqual(parsed["status"], "INVALID")
            self.assertIsNone(parsed["top5_count"])

    def test_trot_mixed_and_year_marker(self):
        parsed = read_history({"musique": "Da 1m (25)0a5mDm(24)"})
        self.assertEqual((parsed["top5_count"], parsed["dq_count"]), (2, 2))
        self.assertEqual(len(parsed["runs"]), 5)
        self.assertEqual(parsed["runs"][2], {"discipline": "a", "code": "0", "year_marker": "25"})

    def test_obstacle_and_flat(self):
        parsed = read_history({"musique": "5s5sJs6sTsAh5h(25)8hAh1p"})
        self.assertEqual(parsed["top5_count"], 4)
        self.assertEqual(parsed["dq_count"], 0)

    def test_withdrawal_not_in_denominator_or_odds_warnings(self):
        withdrawn = starter(statut="NON_PARTANT", numPmu=2, idCheval="H2",
                            dernierRapportDirect={}, indicateurInedit=False)
        result = audit_participants({"participants": [starter(), withdrawn]})
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["history_starters"]["DEBUT"], 1)
        self.assertEqual(sum(result["history_starters"].values()), 1)
        self.assertEqual(normalize_pmu_participant(withdrawn, discipline="PLAT")["market_data_status"],
                         "NOT_APPLICABLE")

    def test_missing_remains_visible_for_confirmed_starter(self):
        runner = starter(nombreCourses=2, indicateurInedit=False, musique=" ", dernierRapportDirect=None)
        result = audit_participants({"participants": [runner]})
        self.assertEqual(result["history_starters"]["MISSING"], 1)
        self.assertEqual({i["code"] for i in result["issues"]}, {"HISTORY_MISSING", "ODDS_MISSING"})


class ReplayTests(unittest.TestCase):
    def test_replay_guards(self):
        from app.pmu_quality import provenance_record
        from scripts.replay_history import replay
        payload = {"participants": [starter()]}
        provenance = provenance_record(source_url="fixture", fetched_at="fixture", http_status=200,
                                       content_type="application/json", raw_body=b"", payload=payload)
        row = dict(snapshot_type="participants", race_date="2026-12-26", meeting=1, race=1,
                   payload=payload, provenance=provenance)
        self.assertEqual(replay({"snapshots": [row]})["totals"]["DEBUT"], 1)
        for rows in ([], [row, row], [dict(row, payload={})]):
            with self.assertRaises(ValueError):
                replay({"snapshots": rows})
