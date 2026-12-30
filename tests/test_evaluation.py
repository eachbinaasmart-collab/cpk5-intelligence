import json
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from app.statistics_p5 import evaluate, summarize
from scripts.evaluate_sport import evaluate_reports
from scripts.pmu_live_audit import run_audit

DAY = "2026-12-26"
CLOCK = datetime(2026, 12, 26, 10, tzinfo=timezone.utc)
START = int(CLOCK.timestamp() * 1000) + 3600000


def inputs():
    music = ["1a2a3a", "2a2a1a", "8a6a1a", "Da4a2a", "0a7a5a", "7a8a9a", "6a7a8a", "9a8a7a"]
    return {"participants": [
        dict(numPmu=i, nom=f"H{i}", idCheval=f"H{i}", statut="PARTANT", musique=m,
             nombreCourses=10, nombreVictoires=1, nombrePlaces=2,
             dernierRapportDirect=dict(typePari="E_SIMPLE_GAGNANT", typeRapport="DIRECT",
                                       rapport=12-i, dateRapport=START-3600001))
        for i, m in enumerate(music, 1)]}


def programme():
    return {"reunions": [{"numOfficiel": 1, "courses": [
        dict(numOrdre=1, discipline="ATTELE", heureDepart=START-7200000),
        dict(numOrdre=2, discipline="ATTELE", heureDepart=START)]}]}


def collect(date, responses, previous=()):
    def opener(request, timeout):
        response = Mock(status=200, headers={"Content-Type": "application/json"})
        response.read.return_value = json.dumps(responses.pop(0)).encode()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        return response
    with patch("scripts.pmu_live_audit.datetime", wraps=datetime) as dt:
        dt.now.return_value = CLOCK.replace(day=int(date[-2:]))
        return run_audit(date, opener=opener, previous_checks=previous)


def reports(pre=None, post=None, **changes):
    today = collect(DAY, [programme(), pre or inputs(), {"reunions": []}])
    outcome = dict(arriveeDefinitive=True, heureDepart=START,
                   ordreArrivee=[[i] for i in (1, 2, 3, 6, 8, 4, 5, 7)])
    outcome.update(changes)
    tomorrow = collect("2026-12-27", [{"reunions": []}, programme(), post or inputs(), outcome],
                       today["checks"])
    # Les snapshots historiques sont présents même sans nouvelle course le lendemain.
    return today, tomorrow


class EvaluationTests(unittest.TestCase):
    def test_round_trip_first_future_race_and_blocks(self):
        today, tomorrow = reports()
        self.assertEqual(today["checks"][0]["race"], 2)
        self.assertEqual(tomorrow["historical_checks"][0]["race"], 2)
        result = evaluate_reports([tomorrow, today, today, tomorrow])
        self.assertEqual(result["exclusions"], {})
        row = result["races"][0]
        self.assertEqual(row["hits"], 3)
        self.assertEqual(row["block_hits"], {"F": 2, "E": 1})
        self.assertEqual(row["favorites"], [8, 7, 6, 5, 4])
        self.assertEqual(row["favorite_hits"], 2)
        self.assertEqual(row["errors"]["missed_favorites"], [6, 8])
        self.assertEqual(result["summary"]["paired_market"]["mean_difference"], 1)
        self.assertEqual(result["summary"]["tickets"], 1)
        self.assertEqual(sum(b["n"] for b in result["summary"]["calibration"]), 8)

    def test_brier_uses_probabilities_not_percent_and_includes_abstentions(self):
        analysis = dict(status="ABSTAIN", ticket=[], rows=[
            dict(number=n, status="SCORED", block=None, p5_model_pct=50)
            for n in range(1, 11)])
        row = evaluate(analysis, [1, 2, 3, 4, 5], {})
        result = summarize([row])
        self.assertEqual(result["brier"], .25)
        self.assertEqual(result["calibration"][0]["observed"], .5)
        self.assertEqual(result["p5_runners"], 10)
        self.assertIsNone(result["mean_hits"])
        self.assertEqual(result["abstentions"], 1)

    def test_no_ticket_or_probability_is_not_a_zero_score(self):
        data = inputs()
        data["participants"][0]["musique"] = "1a"
        summary = evaluate_reports(reports(pre=data))["summary"]
        self.assertEqual(summary["abstentions"], 1)
        self.assertIsNone(summary["brier"])
        self.assertIsNone(summary["mean_hits"])

    def test_ties_and_late_quotes_exclude_only_market(self):
        for change in [dict(rapport=8), dict(dateRapport=START), dict(rapport=None)]:
            data = inputs()
            data["participants"][2]["dernierRapportDirect"].update(change)
            summary = evaluate_reports(reports(pre=data))["summary"]
            self.assertEqual(summary["paired_market"]["races"], 0)
            self.assertEqual(summary["tickets"], 1)

    def test_results_missing_or_provisional(self):
        a, b = reports(arriveeDefinitive=False)
        self.assertEqual(evaluate_reports([a])["exclusions"], {"AWAITING_RESULT": 1})
        self.assertEqual(evaluate_reports([a, b])["exclusions"], {"NOT_FINAL_OR_INCOMPLETE": 1})
        a["checks"][0].pop("forecast")
        self.assertEqual(evaluate_reports([a, b])["exclusions"], {"NO_SAVED_FORECAST": 1})

    def test_tie_on_fifth_place(self):
        outcome = [[1], [2], [3], [4], [5, 6], [7], [8]]
        result = evaluate_reports(reports(ordreArrivee=outcome))
        self.assertEqual(result["exclusions"], {"TIE_OR_INCOMPLETE": 1})

    def test_identity_change_and_late_withdrawal(self):
        post = inputs()
        post["participants"][0]["idCheval"] = "Other"
        self.assertEqual(evaluate_reports(reports(post=post))["exclusions"], {"STARTERS_CHANGED": 1})
        post = inputs()
        post["participants"][-1]["statut"] = "NON_PARTANT"
        outcome = [[i] for i in range(1, 8)]
        self.assertEqual(evaluate_reports(reports(post=post, ordreArrivee=outcome))["exclusions"],
                         {"STARTERS_CHANGED": 1})

    def test_no_retroactive_prediction(self):
        a, b = reports()
        a["checks"][0]["forecast"]["generated_at"] = DAY+"T11:00:00+00:00"
        self.assertEqual(evaluate_reports([a, b])["exclusions"], {"BAD_FORECAST_TIME": 1})

    def test_rejects_conflicting_outcomes(self):
        a, b = reports()
        _, other = reports(ordreArrivee=[[i] for i in range(1, 9)])
        self.assertEqual(evaluate_reports([a, b, other])["exclusions"], {"CONFLICTING_RESULTS": 1})

    def test_invalid_probability_and_corrupt_snapshot(self):
        a, b = reports()
        invalid = deepcopy(a)
        invalid["checks"][0]["forecast"]["analysis"]["rows"][0]["p5_model_pct"] = 110
        self.assertEqual(evaluate_reports([invalid, b])["exclusions"], {"INVALID_P5": 1})
        a["snapshots"][1]["payload"]["participants"].pop()
        with self.assertRaises(ValueError):
            evaluate_reports([a, b])

    def test_repeated_errors_count_only_comparable_races(self):
        a, b = reports()
        scored = evaluate_reports([a, b])["races"][0]
        unpaired = inputs()
        unpaired["participants"][0]["dernierRapportDirect"] = None
        other = evaluate_reports(reports(pre=unpaired))["races"][0]
        summary = summarize([scored, other])
        self.assertIn("missed_top5", summary["repeated_errors"])
        self.assertNotIn("missed_favorites", summary["repeated_errors"])
        self.assertEqual(summary["error_frequency"]["missed_favorites"]["comparable_races"], 1)
        self.assertEqual(summary["error_frequency"]["missed_top5"]["affected_races"], 2)

    def test_earliest_saved_forecast_is_used(self):
        a, b = reports()
        later = deepcopy(a)
        later["checks"][0]["forecast"]["generated_at"] = DAY+"T10:01:00+00:00"
        result = evaluate_reports([later, a, b])
        self.assertEqual(result["races"][0]["generated_ms"], CLOCK.timestamp()*1000)
        self.assertEqual(result["candidate_races"], 1)
