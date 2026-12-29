"""Synthetic tests only; no claims about real predictive performance."""
import unittest
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from math import fsum

from pydantic import ValidationError
from app.ric_engine import RICRace,simulate_ric
from app.ric_history import HistoricalRace,fit_confrontations,graph_coverage,history_from_archives
from test_sporting_pipeline import fixtures,START


def example():
    excluded=[{1,2},{3,4},{3,5},{4,6}]
    return {
        "race_id":"synthetic-ric", "input_kind":"SYNTHETIC", "seed":2026,"simulations":50_000,
        "scenarios":[{"name":f"S{j+1}","prior_weight":w,"z":[float(i==j) for i in range(4)]}
                     for j,w in enumerate((.35,.30,.20,.15))],
        "runners":[{"number":n,"name":f"Test {n}","class_form":0,"adaptation":0,
                    "performance_loadings":[-3 if n in e else 3 for e in excluded],
                    "sigma_performance":.01,"sigma_epistemic":0,"incident_q0":0,
                    "incident_loadings":[0]*4,"eligible_e":n<=5,"eligible_f":n>=5,
                    "evidence":"synthetic"} for n in range(1,8)]
    }


class SimulationTests(unittest.TestCase):
    def test_marginals_and_joint_are_different(self):
        data=example()
        result=simulate_ric(RICRace.model_validate(data))
        self.assertEqual(sorted(result["marginal_ticket"]["numbers"]),[1,2,5,6,7])
        self.assertEqual(result["joint_mode"]["numbers"],[3,4,5,6,7])
        self.assertAlmostEqual(result["joint_mode"]["p_joint"],.35,delta=.01)
        self.assertAlmostEqual(result["marginal_ticket"]["p_joint"],.30,delta=.01)
        self.assertEqual(result["conservation"],{"p1_sum":1.,"p3_sum":3.,"p5_sum":5.,"p5_given_complete_sum":5.})
        for row in result["runners"]:
            self.assertTrue(0<=row["p1"]<=row["p3"]<=row["p5"]<=1)
            self.assertIsNone(row["p5_market"])
            self.assertIsNone(row["CPK5"])
        ef=result["selection_ef"]
        self.assertEqual(ef["marginal_ticket"]["numbers"],[1,2,5,6,7])
        self.assertEqual(ef["joint_ticket"]["numbers"],[3,4,5,6,7])
        self.assertEqual(ef["joint_ticket"]["E"],[3,4,5])
        self.assertEqual(ef["joint_ticket"]["F"],[6,7])
        data["runners"].reverse()
        self.assertEqual(result,simulate_ric(RICRace.model_validate(data)))

    def test_fewer_finishers_and_no_finishers(self):
        data=example()
        data["runners"]=data["runners"][:5]
        for r in data["runners"]:
            r["incident_q0"]=.5
        result=simulate_ric(RICRace.model_validate(data))
        self.assertAlmostEqual(result["conservation"]["p5_sum"],2.5,delta=.03)
        self.assertAlmostEqual(result["p_at_least_five_finishers"],.5**5,delta=.005)
        self.assertEqual(result["conservation"]["p5_given_complete_sum"],5.)
        self.assertAlmostEqual(fsum(row["p5"] for row in result["runners"]),result["conservation"]["p5_sum"])
        self.assertEqual(result["joint_mode"]["p_joint_given_complete"],1.)
        for r in data["runners"]:
            r["incident_q0"]=1
        result=simulate_ric(RICRace.model_validate(data))
        self.assertEqual(result["conservation"]["p5_sum"],0)
        self.assertIsNone(result["conservation"]["p5_given_complete_sum"])
        self.assertIsNone(result["joint_mode"])
        self.assertEqual(result["selection_ef"]["status"],"ABSTENTION")

    def test_pace_dependence_and_missing_evidence(self):
        data=example()
        data["scenarios"][0]["field_pace_sensitivity"]=3
        with self.assertRaises(ValidationError):
            RICRace.model_validate(data)
        for r in data["runners"]:
            r["pace_pressure"]=1
            r["eligible_e"]=None
            r["eligible_f"]=None
        result=simulate_ric(RICRace.model_validate(data))
        self.assertGreater(result["scenarios"][0]["model_weight"],.9)
        self.assertEqual(result["selection_ef"]["status"],"ABSTENTION")
        data["runners"][0]["odds"]=2
        with self.assertRaises(ValidationError):
            RICRace.model_validate(data)

    def test_incidents_depend_on_scenario(self):
        data=example()
        for r in data["runners"]:
            r["incident_q0"]=.2
            r["incident_loadings"]=[3,-3,-3,-3]
        res=simulate_ric(RICRace.model_validate(data))
        for r in res["runners"]:
            self.assertAlmostEqual(r["p_incident"],r["p_incident_model"],delta=.01)
        self.assertLess(res["p_at_least_five_finishers"],.85)


class GraphTests(unittest.TestCase):
    def test_archive_reconciled_and_separate_incidents(self):
        programme,pre,post,result,_=fixtures()
        history=history_from_archives(programme,pre,post,result)
        self.assertEqual(history.incidents,("horse-7",))
        self.assertNotIn("horse-8",history.incidents)
        fit=fit_confrontations([history],as_of=START+timedelta(days=1),target_distance_m=2850)
        rows={h["horse_id"]:h for h in fit["horses"]}
        self.assertGreater(rows["horse-1"]["class_log_odds"],rows["horse-6"]["class_log_odds"])
        self.assertIsNone(rows["horse-7"]["class_log_odds"])
        self.assertGreater(rows["horse-7"]["incident_q_smoothed"],rows["horse-1"]["incident_q_smoothed"])
        self.assertTrue(graph_coverage(fit,["horse-1","horse-6"])["eligible_graph"])
        self.assertFalse(graph_coverage(fit,["horse-1","horse-7"])["eligible_graph"])
        with self.assertRaises(ValueError):
            fit_confrontations([history],as_of=START,target_distance_m=2850)
        with self.assertRaises(ValueError):
            fit_confrontations([history],as_of=START+timedelta(days=1),target_distance_m=2850,target_race_id=history.race_id)
        with self.assertRaises(ValueError):
            fit_confrontations([history,history],as_of=START+timedelta(days=1),target_distance_m=2850)
        with self.assertRaises(ValueError):
            fit_confrontations([replace(history,available_at=datetime(2026,1,1))],as_of=START,target_distance_m=2850)

    def test_recency_comparability_ties_and_disconnected(self):
        cutoff=START
        def race(rid,age,distance,groups):
            return HistoricalRace(rid,cutoff-timedelta(days=age),cutoff-timedelta(hours=1),distance,groups,(),("synthetic",))
        a=race("recent",1,2850,(("A","B"),("C",),("D",),("E",)))
        b=race("old",365,1600,(("E",),("D",),("C",),("A","B")))
        c=race("disjoint",1,2850,(("F",),("G",),("H",),("I",),("J",)))
        fit=fit_confrontations([a,b,c],as_of=cutoff,target_distance_m=2850)
        rows={h["horse_id"]:h for h in fit["horses"]}
        self.assertEqual(rows["A"]["class_log_odds"],rows["B"]["class_log_odds"])
        self.assertGreater(rows["A"]["class_log_odds"],rows["E"]["class_log_odds"])
        self.assertEqual(fit["components"],2)
        self.assertFalse(graph_coverage(fit,["A","F"])["eligible_graph"])
        weights={r["race_id"]:r["weight"] for r in fit["race_weights"]}
        self.assertNotIn("old",weights)
        self.assertEqual(fit["excluded_old"],["old"])
        self.assertAlmostEqual(weights["recent"],2**(-1/180))
        late=replace(a,available_at=cutoff+timedelta(seconds=1))
        with self.assertRaises(ValueError):
            fit_confrontations([late],as_of=cutoff,target_distance_m=2850)


if __name__=="__main__":
    unittest.main()
