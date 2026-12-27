import unittest
from copy import deepcopy

from app.pmu_quality import provenance_record
from app.sporting_engine import analyze_sport
from scripts.sport_archive import before, build_index
from scripts.replay_sport import run


def horse(n, music):
    return dict(idCheval=f"H{n}", numPmu=n, nom=f"Test {n}", statut="PARTANT",
                nombreCourses=8, musique=music)


def snapshot(day, kind, payload, fetched=None):
    proof = provenance_record(source_url="fixture", fetched_at=fetched or day+"T15:00:00+00:00",
                              http_status=200, content_type="application/json",
                              raw_body=b"", payload=payload)
    return dict(race_date=day, meeting=1, race=1, snapshot_type=kind,
                provenance=proof, payload=payload)


def report(day, *, final=True, fetched=None, winner=1):
    result = dict(discipline="ATTELE", arriveeDefinitive=final,
                  ordreArrivee=[[winner], [3-winner]], incidents=[])
    runners = dict(participants=[horse(1, "1a"), horse(2, "2a")])
    return dict(race_date=day, checks=[dict(meeting=1, race=1, category="ATTELE")],
                snapshots=[snapshot(day, "participants", runners),
                           snapshot(day, "result", result, fetched)])


class CoverageTests(unittest.TestCase):
    def test_leave_one_out_and_no_selection(self):
        rows = [horse(1, "1a"), horse(2, "DaDaDa"), horse(3, "DaDaDa")]
        result = analyze_sport(rows, "ATTELE")
        first = result["rows"][0]
        self.assertEqual(first["peer_mean"], 0)
        self.assertAlmostEqual(first["provisional_score"], 100 / 3, places=5)
        self.assertIsNone(first["score"])
        self.assertIsNone(first["p5_model_pct"])
        self.assertFalse(first["eligible_f"] or first["eligible_e"])
        self.assertEqual(result["coverage"]["assessed"], 3)
        self.assertEqual(result["scored"], 2)
        self.assertEqual(result["ticket"], [])

    def test_no_short_score_without_other_valid_starters(self):
        rows = [horse(1, "1m"), horse(2, "2m"), horse(3, "3a"), horse(4, "1m1m1m")]
        rows[-1]["statut"] = "NON_PARTANT"
        result = analyze_sport(rows, "MONTE")
        self.assertEqual(result["coverage"]["assessed"], 0)
        self.assertEqual(result["coverage"]["unassessed"], 3)

    def test_short_history_is_independent_of_odds_and_order(self):
        rows = [horse(1, "1m2m"), horse(2, "Dm"), horse(3, "3m")]
        result = analyze_sport(rows, "MONTE")
        self.assertEqual(result["rows"][0]["own_weight"], 0.5)
        for r in rows:
            r.update(dernierRapportDirect={"rapport": 22}, ordreArrivee=4)
        self.assertEqual(result, analyze_sport(rows[::-1], "MONTE"))

    def test_short_score_never_unblocks_ticket(self):
        rows = [horse(i+1, m) for i, m in enumerate(["1a2a3a", "1a1a1a", "8a7a1a",
                                                     "7a6a2a", "9a0a2a", "5a"])]
        result = analyze_sport(rows, "ATTELE")
        self.assertEqual(result["coverage"]["assessed"], 6)
        self.assertEqual(result["reasons"], ["INCOMPLETE_FIELD"])
        self.assertIsNone(result["simulation"])

    def test_verified_archive_replaces_instead_of_adding(self):
        past = [report(f"2026-11-0{i}") for i in (1, 2, 3)]
        current = report("2026-11-09")
        result = run(current, past + past)
        self.assertEqual(result["sport_coverage"]["strict"], 2)
        self.assertEqual(result["sport_coverage"]["archive_used"], 2)
        row = result["races"][0]["rows"][0]
        self.assertEqual(row["codes"], ["1", "1", "1"])
        self.assertEqual(len(row["archive_races"]), 3)

    def test_late_future_same_day_and_provisional_results_excluded(self):
        target = report("2026-11-09")["snapshots"][0]
        archives = [report("2026-11-09"), report("2026-11-10"), report("2026-11-06", final=False),
                    report("2026-11-08", fetched="2026-11-08T23:30:00+00:00")]
        self.assertEqual(before(build_index(archives), target), {})

    def test_mismatch_does_not_replace_music_or_debut(self):
        archives = [report(f"2026-11-0{i}") for i in (1, 2, 3)]
        history = before(build_index(archives), report("2026-11-09")["snapshots"][0])
        debut = horse(2, None)
        debut.update(indicateurInedit=True, nombreCourses=0)
        result = analyze_sport([horse(1, "2a"), debut], "ATTELE", verified_history=history)
        self.assertTrue(result["rows"][0]["archive_conflict"])
        self.assertEqual(result["rows"][1]["status"], "DEBUT")
        self.assertEqual(result["coverage"]["archive_used"], 0)

    def test_conflicting_reports_and_tampering_fail(self):
        first = report("2026-11-01")
        modified = deepcopy(first)
        modified["snapshots"][1]["payload"]["ordreArrivee"] = [[2], [1]]
        with self.assertRaises(ValueError):
            build_index([modified])
        with self.assertRaises(ValueError):
            build_index([first, report("2026-11-01", winner=2)])
