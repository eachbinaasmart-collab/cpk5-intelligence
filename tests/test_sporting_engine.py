from copy import deepcopy
import unittest

from fastapi import HTTPException

from app.main import SportingInput, sporting_analysis
from app.sporting_engine import analyze_sport


def field():
    music = ["1a2a3a", "2a2a1a", "8a6a1a", "Da4a2a", "0a7a5a", "7a8a9a", "6a7a8a", "9a8a7a"]
    return [dict(numPmu=n, nom=f"H{n}", idCheval=n, statut="PARTANT", musique=m,
                 nombreCourses=8) for n, m in enumerate(music, 1)]


class SportingTests(unittest.TestCase):
    def test_blocks_and_reserves(self):
        result = analyze_sport(field(), "TROT_ATTELÉ")
        self.assertEqual(result["status"], "EXPERIMENTAL_SELECTION")
        self.assertEqual(set(result["ticket"]), {1, 2, 3, 4, 5})
        self.assertEqual(set(result["reserves"]), {6, 7, 8})
        self.assertEqual([r["block"] for r in result["rows"][:5]], ["F", "F", "E", "E", "E"])
        self.assertAlmostEqual(sum(r["p5_model_pct"] for r in result["rows"]), 500, delta=0.005)
        self.assertFalse(result["calibrated"])

    def test_independent_of_market_results_and_input_order(self):
        rows = field()
        original = analyze_sport(rows, "ATTELE")
        for i, r in enumerate(rows):
            r.update(dernierRapportDirect={"rapport": 1000 - i}, dernierRapportReference={"rapport": i},
                     ordreArrivee=8-i, cote=0.01, rank=i, gainsParticipant={"gainsCarriere": 1e8})
        self.assertEqual(analyze_sport(rows[::-1], "ATTELE"), original)

    def test_withdrawn_preserved_and_excluded(self):
        rows = field()
        original = analyze_sport(rows, "ATTELE")
        rows.append(dict(numPmu=9, nom="NP", statut="NON_PARTANT", musique="1a1a1a"))
        result = analyze_sport(rows, "ATTELE")
        self.assertEqual(result["ticket"], original["ticket"])
        self.assertEqual(result["rows"][:-1], original["rows"])
        self.assertIsNone(result["rows"][-1]["p5_model_pct"])

    def test_mounted_form_ignores_harness_racing(self):
        rows = field()
        rows[0]["musique"] = "Da1mDa2mDa(25)5m"
        row = analyze_sport(rows, "MONTE")["rows"][0]
        self.assertEqual(row["codes"], ["1", "2", "5"])
        self.assertEqual(row["dq_count"], 0)
        self.assertEqual(row["top5_count"], 3)

    def test_obstacle_and_flat_are_distinct(self):
        rows = field()
        rows[0]["musique"] = "2p1h2s3cAh4h"
        for discipline, n in [("HAIES", 3), ("OBSTACLE", 5), ("PLAT", 1)]:
            row = analyze_sport(rows, discipline)["rows"][0]
            self.assertEqual(row["matching_runs"], n)

    def test_insufficient_information_stops_race_probabilities(self):
        for raw, state in [(None, "MISSING"), ("1a", "INSUFFICIENT_HISTORY"), ("1a?2a", "INVALID")]:
            rows = field()
            rows[0]["musique"] = raw
            result = analyze_sport(rows, "ATTELE")
            self.assertEqual(result["rows"][0]["status"], state)
            self.assertIn("INCOMPLETE_FIELD", result["reasons"])
            self.assertEqual(result["ticket"], [])
            self.assertTrue(all(r["p5_model_pct"] is None for r in result["rows"]))

    def test_debut_not_imputed(self):
        rows = field()
        rows[0].update(musique=None, indicateurInedit=True, nombreCourses=0)
        result = analyze_sport(rows, "ATTELE")
        self.assertEqual(result["rows"][0]["status"], "DEBUT")
        self.assertIsNone(result["rows"][0]["score"])

    def test_no_forced_recovery_and_tied_probabilities(self):
        rows = field()
        for r in rows:
            r["musique"] = "1a2a3a"
        result = analyze_sport(rows, "ATTELE")
        self.assertEqual(result["reasons"], ["INSUFFICIENT_E"])
        self.assertEqual(result["ticket"], [])
        self.assertEqual({r["p5_model_pct"] for r in result["rows"]}, {62.5})

    def test_high_incident_rate_blocks_recovery(self):
        rows = field()
        rows[2]["musique"] = "DaDa1a"
        result = analyze_sport(rows, "ATTELE")
        self.assertFalse(result["rows"][2]["eligible_e"])
        self.assertAlmostEqual(result["rows"][2]["dq_rate"], 2/3, places=4)
        self.assertIn("INSUFFICIENT_E", result["reasons"])

    def test_recency_and_incidents(self):
        rows = field()
        rows[0]["musique"] = "1a2a8a"
        rows[1]["musique"] = "8a2a1a"
        rows[2]["musique"] = "Da2a1a"
        a, b, c = analyze_sport(rows, "ATTELE")["rows"][:3]
        self.assertGreater(a["form"], b["form"])
        self.assertGreater(b["reliability"], c["reliability"])

    def test_invalid_inputs(self):
        for change in [dict(numPmu=2), dict(idCheval="2"), dict(statut="UNKNOWN"), dict(nom=" ")]:
            rows = field()
            rows[0].update(change)
            with self.assertRaises(ValueError):
                analyze_sport(rows, "ATTELE")
        with self.assertRaises(HTTPException) as caught:
            sporting_analysis(SportingInput(participants=field(), discipline="unknown"))
        self.assertEqual(caught.exception.status_code, 422)

    def test_no_mutation_or_short_ticket(self):
        rows = field()[:4]
        before = deepcopy(rows)
        result = sporting_analysis(SportingInput(participants=rows, discipline="ATTELE"))
        self.assertEqual(rows, before)
        self.assertIn("FEWER_THAN_FIVE_STARTERS", result["reasons"])
        self.assertEqual(result["ticket"], [])

    def test_latest_win_is_not_a_recovery_candidate(self):
        rows = field()
        rows[2]["musique"] = "1aDa1a"
        row = analyze_sport(rows, "ATTELE")["rows"][2]
        self.assertFalse(row["eligible_e"])
        self.assertEqual(row["rebound"], 0)

    def test_replay_does_not_use_arrival(self):
        from app.pmu_quality import provenance_record
        from scripts.replay_sport import run
        payload = {"participants": field()}
        proof = provenance_record(source_url="fixture", fetched_at="fixture", http_status=200,
                                  content_type="application/json", raw_body=b"", payload=payload)
        report = dict(race_date="2026-12-26", checks=[dict(meeting=1, race=2, category="trot_attele")],
                      snapshots=[dict(snapshot_type="participants", race_date="2026-12-26",
                                      meeting=1, race=2, payload=payload, provenance=proof)])
        result = run(report)
        report["checks"][0]["arrival_audit"] = {"ordreArrivee": [[8], [7]]}
        self.assertEqual(run(report), result)
        self.assertEqual(result["mode"], "RETROSPECTIVE_ONLY")
