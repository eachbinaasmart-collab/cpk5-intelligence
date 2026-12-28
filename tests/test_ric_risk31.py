"""Risk RIC 3.1: empirical archive pilot, exact tails, no look-ahead."""
import copy
import itertools
import json
import unittest
from pathlib import Path

import numpy as np
from pydantic import ValidationError

from app.ric_engine import RIC31Request, RICRace, simulate_ric, simulate_ric31, VERSION
from app.ric_risk import (RISK_VERSION,RiskContext,RiskHistoryRace,history_profile,
                          shift_to_rate,count_distribution,walk_forward)
from test_ric import example

HISTORY_PATH=Path(__file__).resolve().parents[1]/"data/research/pau_georges_pastre_2014_2025.json"


def context():
    return {"target":{"race_id":"2026-12-28/R1/C5","race_date":"2026-12-28",
                      "discipline":"HAIES","track":"PAU","race_family":"GEORGES_PASTRE_HANDICAP_4ANS",
                      "distance_m":3500},
            "historical_races":json.loads(HISTORY_PATH.read_text())}


def test_request():
    race=example()
    risk=context()
    risk["risk_mode"]="HISTORICAL_MIXTURE"
    race["race_id"]=risk["target"]["race_id"]
    for i,r in enumerate(race["runners"]):
        r["incident_q0"]=.05+i*.04
        # Same context effect for all allows ranking test; performance
        # loadings are still different in the synthetic seven-runner example.
        r["incident_loadings"]=[.3,-.3,.1,0]
    return {"race":race,"risk_context":risk}


class Risk31Tests(unittest.TestCase):
    def test_history_counts_and_chronology(self):
        ctx=RiskContext.model_validate(context())
        p=history_profile(ctx)
        self.assertEqual((p["races"],p["actual_starts"],p["actual_nonclassified"]),(12,185,63))
        self.assertEqual((p["recent_five"]["starts"],p["recent_five"]["nonclassified"]),(75,19))
        self.assertAlmostEqual(p["historical_raw_rate"],63/185)
        self.assertAlmostEqual(sum(s["weight"] for s in p["scenarios"]),1)
        self.assertGreater(p["scenarios"][-1]["weight"],p["scenarios"][0]["weight"])
        self.assertGreater(p["scenarios"][0]["target_rate"],p["scenarios"][-1]["target_rate"])
        self.assertLess(p["mixture_rate"],p["historical_raw_rate"])
        self.assertEqual(p["risk_mode"],"MEAN_SHIFT")
        self.assertEqual(p["dispersion_diagnostic"]["excess_rho_nonnegative"],0)
        variants=[]
        c=context();c["historical_races"][0]["race_date"]="2026-12-28";variants.append(c)
        c=context();c["historical_races"][0]["race_date"]="2027-01-01";variants.append(c)
        c=context();c["historical_races"][0]["race_id"]=c["target"]["race_id"];variants.append(c)
        c=context();c["historical_races"].append(c["historical_races"][0]);variants.append(c)
        c=context();c["historical_races"][0]["discipline"]="STEEPLE";variants.append(c)
        c=context();c["historical_races"][0]["track"]="AUTEUIL";variants.append(c)
        c=context();c["historical_races"][0]["race_family"]="autre";variants.append(c)
        c=context();c["historical_races"][0]["distance_m"]=3600;variants.append(c)
        c=context();c["historical_races"][0]["nonclassified"]=17;variants.append(c)
        c=context();c["historical_races"][0]["odds"]=2;variants.append(c)
        c=context();c["historical_races"]=c["historical_races"][:4];variants.append(c)
        for c in variants:
            with self.assertRaises(ValidationError):
                RiskContext.model_validate(c)

    def test_shift_preserves_odds_ratios_and_calibrates_mean(self):
        a=np.array([[-2.,0.,1.],[-1.8,.1,1.3]])
        weights=np.array([.2,.8])
        delta,q=shift_to_rate(a,weights,.35)
        self.assertAlmostEqual(float(weights@q.mean(axis=1)),.35,places=12)
        np.testing.assert_allclose(np.log(q/(1-q))-a,delta,atol=1e-10)
        _,more=shift_to_rate(a,weights,.6)
        self.assertTrue(np.all(more>q))
        _,extreme=shift_to_rate(np.array([[-10000.,10000.]]),np.array([1.]),.75)
        self.assertAlmostEqual(float(extreme.mean()),.75,places=10)

    def test_exact_count_law_by_enumeration(self):
        q=[.12,.3,.5,.7]
        exact=np.zeros(5)
        for outcomes in itertools.product((0,1),repeat=len(q)):
            exact[sum(outcomes)]+=np.prod([p if event else 1-p for p,event in zip(q,outcomes)])
        np.testing.assert_allclose(count_distribution(q),exact,atol=1e-14)
        self.assertAlmostEqual(count_distribution(q)@np.arange(5),sum(q))

    def test_calibrated_simulation_keeps_individual_order_and_conservation(self):
        data=test_request()
        old=simulate_ric(RICRace.model_validate(data["race"]))
        self.assertEqual(old["model_version"],VERSION)
        result=simulate_ric31(RIC31Request.model_validate(data))
        self.assertEqual(result["model_version"],RISK_VERSION)
        risk=result["risk_calibration"]
        analytic=risk["calibrated_risk_exact"]
        self.assertAlmostEqual(analytic["expected_nonclassified"],risk["profile"]["mixture_rate"]*7,places=10)
        self.assertAlmostEqual(analytic["expected_nonclassified"],sum(r["p_incident_model"] for r in result["runners"]),places=10)
        self.assertAlmostEqual(sum(analytic["distribution"].values()),1)
        self.assertAlmostEqual(risk["risk_mc_expected"],analytic["expected_nonclassified"],delta=.05)
        self.assertAlmostEqual(risk["legacy_risk_exact"]["expected_nonclassified"],sum(r["p_incident_model"] for r in old["runners"]),places=10)
        self.assertEqual(risk["risk_mc_tail_at_least_9"],0)
        self.assertEqual(result["conservation"]["p5_given_complete_sum"],5)
        self.assertTrue(all(r["p5_market"] is None and r["CPK5"] is None for r in result["runners"]))
        q=[r["p_incident_model"] for r in result["runners"]]
        self.assertEqual(q,sorted(q))
        self.assertGreater(result["runners"][0]["p5_sensitivity"]["historical_risk_contexts"]["contexts"],1)
        data["race"]["runners"].reverse()
        data["risk_context"]["historical_races"].reverse()
        self.assertEqual(result,simulate_ric31(RIC31Request.model_validate(data)))

    def test_risk_tail_more_than_nine_and_real_input_guard(self):
        data=test_request()
        race=data["race"]
        template=race["runners"][0]
        race["runners"]=[{**template,"number":i,"name":f"Test {i}","incident_q0":2.18/18,
                          "incident_loadings":[0]*4,"eligible_e":False,"eligible_f":False} for i in range(1,19)]
        result=simulate_ric31(RIC31Request.model_validate(data))
        risk=result["risk_calibration"]
        a,b=risk["legacy_risk_exact"],risk["calibrated_risk_exact"]
        self.assertAlmostEqual(a["expected_nonclassified"],2.18)
        self.assertGreater(b["p_at_least_9"],a["p_at_least_9"])
        self.assertAlmostEqual(b["p_at_least_9"],risk["risk_mc_tail_at_least_9"],delta=.01)
        invalid=copy.deepcopy(data);invalid["race"]["runners"][0]["incident_q0"]=0
        with self.assertRaises(ValidationError):
            RIC31Request.model_validate(invalid)
        invalid=copy.deepcopy(data);invalid["race"]["race_id"]="mismatch"
        with self.assertRaises(ValidationError):
            RIC31Request.model_validate(invalid)
        invalid=copy.deepcopy(data);invalid["race"]["input_kind"]="DECLARED_EXPERIMENTAL_ESTIMATES"
        for r in invalid["risk_context"]["historical_races"]:
            r["source_kind"]="SYNTHETIC"
        with self.assertRaises(ValidationError):
            RIC31Request.model_validate(invalid)

    def test_mean_shift_default_and_mixture_stress_have_same_mean(self):
        data=test_request()
        data["risk_context"].pop("risk_mode")
        r=simulate_ric31(RIC31Request.model_validate(data))
        c=r["risk_calibration"]
        self.assertEqual(c["profile"]["risk_mode"],"MEAN_SHIFT")
        self.assertEqual(len(c["context_diagnostics"]),1)
        self.assertEqual(c["calibrated_risk_exact"],c["mean_shift_risk_exact"])
        self.assertAlmostEqual(c["mean_shift_risk_exact"]["expected_nonclassified"],
                               c["historical_mixture_risk_exact"]["expected_nonclassified"],places=9)
        self.assertGreater(c["historical_mixture_risk_exact"]["variance_nonclassified"],
                           c["mean_shift_risk_exact"]["variance_nonclassified"])

    def test_walk_forward_does_not_use_target_or_future(self):
        rows=[RiskHistoryRace.model_validate(r) for r in context()["historical_races"]]
        results=walk_forward(rows)
        self.assertEqual(results["n"],7)
        self.assertEqual(results["races"][0]["training_races"],5)
        self.assertEqual(results["races"][-1]["training_races"],11)
        # Modify a held-out target count: its predicted expected value must
        # remain unchanged; later forecasts may learn this result.
        new=rows.copy()
        new[5]=new[5].model_copy(update={"nonclassified":0})
        altered=walk_forward(new)
        self.assertEqual(results["races"][0]["expected_nonclassified"],altered["races"][0]["expected_nonclassified"])
        self.assertNotEqual(results["races"][1]["expected_nonclassified"],altered["races"][1]["expected_nonclassified"])


if __name__=="__main__":
    unittest.main()
