import unittest
from datetime import datetime, timezone

from pydantic import ValidationError
from app.sporting_engine import (SportingRace, analyze_sporting, music_features,
                                 snapshot_digest)
from app.sporting_math import Runner, pl_distribution, optimize_ef, brier, bayes_update
from app.sporting_calibration import (initial_state, freeze_for_offline_review,
                                      observe_official_result, predict_frozen)


def race_data():
    t = "2026-01-01T12:00:00Z"
    evidence = {"reference": "synthetic-test-only", "observed_at": t}
    assessment = {**evidence, "score": 65, "explanation": "synthetic test"}
    runners = []
    for i in range(1, 8):
        runners.append({"number": i, "name": f"Test {i}", "handicap_m": 0 if i <= 3 else 25,
                        "music": "7a 8a 0a 1a 2a 1a 3a Da" if i <= 4 else "1a 2a 3a 4a 0a 1a",
                        "class_assessment": assessment, "course_fit": assessment,
                        "shoeing_assessment": assessment, "prior_significant": evidence,
                        "recovery": evidence, "availability": "confirmed_ready",
                        "availability_evidence": evidence})
    return {"race_id": "test-race", "discipline": "ATTELE", "source": "PMU",
            "snapshot_kind": "PRE_RACE_DECLARED", "snapshot_reference": "synthetic-only",
            "captured_at": t, "scheduled_start": "2026-01-01T13:00:00Z", "runners": runners}


class TestSportingV2(unittest.TestCase):
    def test_music_discipline_incidents(self):
        m = music_features("1a 0a Dm Da (25) 3a 10a")
        self.assertEqual(m["starts"], 5)
        self.assertAlmostEqual(m["reliability"], .8)
        self.assertAlmostEqual(m["top5_rate"], .4)
        self.assertIsNone(music_features("1a 2a invalid 3a 4a 5a"))
        self.assertIsNone(music_features("1a 2a 3a 4a 1m"))
        self.assertEqual(music_features("1a 2a 3a Ga Aa")["reliability"], .6)

    def test_exact_marginals_small_race(self):
        r = [Runner(i, 50, 0 if i <= 2 else 25, True, True) for i in range(1, 5)]
        d = pl_distribution(r, 0, k=2, target=[1, 3])
        self.assertAlmostEqual(sum(d["p5"].values()), 2)
        self.assertAlmostEqual(d["target_set_probability"], 1/6)
        self.assertAlmostEqual(d["front_count"][1], 4/6)
        self.assertGreater(pl_distribution(r, .5, k=2)["expected_front"], d["expected_front"])
        q = bayes_update(r, [0,.5], [.5,.5], [1,2])
        self.assertGreater(q["posterior_mean"], .25)

    def test_sports_only_ef_and_reorder(self):
        race = SportingRace(**race_data())
        result = analyze_sporting(race)
        self.assertAlmostEqual(sum(r["p5_model"] for r in result["runners"]), 5)
        self.assertTrue(all(r["p5_market"] is None and r["CPK5"] is None for r in result["runners"]))
        ticket = result["selection_ef"]
        self.assertEqual(ticket["status"], "OK")
        self.assertEqual(len(ticket["E"]), 3)
        self.assertEqual(len(ticket["F"]), 2)
        self.assertFalse(set(ticket["E"]) & set(ticket["F"]))
        self.assertGreaterEqual(sum(n <= 3 for n in ticket["priority"]), 2)
        data = race_data()
        data["runners"].reverse()
        self.assertEqual(result, analyze_sporting(SportingRace(**data)))

    def test_input_rejects_market_and_future(self):
        for key in ("odds", "market", "score_ia", "result"):
            data = race_data()
            data["runners"][0][key] = 2
            with self.assertRaises(ValidationError):
                SportingRace(**data)
        data = race_data()
        data["captured_at"] = data["scheduled_start"]
        with self.assertRaises(ValidationError):
            SportingRace(**data)
        data = race_data()
        data["runners"][0]["prior_significant"] = {"reference": "test", "observed_at": "2026-01-01T14:00:00Z"}
        with self.assertRaises(ValidationError):
            SportingRace(**data)

    def test_missing_abstain_and_no_force(self):
        data = race_data()
        del data["runners"][0]["class_assessment"]
        out = analyze_sporting(SportingRace(**data))
        self.assertEqual(out["status"], "ABSTENTION")
        self.assertTrue(all(r["p5_model"] is None for r in out["runners"]))
        data = race_data()
        for r in data["runners"]:
            r["availability"] = "long_layoff_no_prep"
        out = analyze_sporting(SportingRace(**data))
        self.assertEqual(out["selection_ef"]["status"], "ABSTENTION")
        self.assertEqual(len(out["free_top5"]), 5)

    def test_offline_learning_chronology(self):
        data = race_data()
        race = SportingRace(**data)
        frozen = freeze_for_offline_review(race, "synthetic-review")
        initial = initial_state()
        next_state, m = observe_official_result(initial, frozen, [1,2,3,4,5],
                                               datetime(2026,1,1,14,tzinfo=timezone.utc), "synthetic-result")
        self.assertEqual(m["brier_before_update"], brier(m["prediction_before_update"]["p5"], [1,2,3,4,5]))
        self.assertEqual(next_state.processed, ("test-race",))
        self.assertNotEqual(initial.posterior, next_state.posterior)
        with self.assertRaises(ValueError):
            predict_frozen(next_state, frozen)
        data["race_id"] = "another-race"
        with self.assertRaises(ValueError):
            predict_frozen(next_state, freeze_for_offline_review(SportingRace(**data), "review"))
        data["snapshot_kind"] = "RETROSPECTIVE"
        with self.assertRaises(ValueError):
            freeze_for_offline_review(SportingRace(**data), "review")

    def test_api_route(self):
        from app.main import app
        # route registration works without extra HTTP client dependencies
        paths = app.openapi()["paths"]
        self.assertIn("/api/v2/sporting/analyze", paths)
