"""P0-4: local research is never an authenticated validation observation."""
import copy
import unittest
from datetime import timedelta

from app.shadow_calibration import prior_fit, report_shadow, shrink
from test_sporting_pipeline import START


def example(i, *, trusted, training=False, fit=None):
    event = START + timedelta(days=i if not training else -i-2)
    p = [1, 1, 1, 1, .5, .5]
    # Distinct outcomes and incident scores expose accidental pooling.
    y = [1, 1, 1, 1, 1, 0] if trusted else [0, 1, 1, 1, 1, 1]
    module = {"version": "v1", "p5": dict(zip(map(str, range(1,7)), p)), "q": {"1": .5}}
    if fit is not None:
        module.update(calibration=fit, p5_calibrated=dict(zip(map(str,range(1,7)),shrink(p,fit["lambda"]))))
    return {"f":{"race_id":f"{'training-' if training else 'validation-'}{i}", "discipline":"ATTELE",
                 "locally_verified_at":(event-timedelta(minutes=5)).isoformat(),"modules":{"M":module}},
            "s":{"metrics":{"M":{"brier_q": .1 if trusted else .9}}},
            "nums":list(range(1,7)), "y":y, "event":event, "available":event+timedelta(minutes=30),
            "forecast_sha256":f"{i+1:064x}","settlement_sha256":f"{i+1000:064x}","d1_verified":trusted}


def module(report, population):
    return report["populations"][population]["by_discipline"]["ATTELE"]["modules"]["M/v1"]


class PopulationTests(unittest.TestCase):
    def test_59_authenticated_plus_many_local_never_counts_as_60(self):
        train=[example(i, trusted=True, training=True) for i in range(30)]
        fit=prior_fit(train,discipline="ATTELE",model="M",model_version="v1",cutoff=START,
                      target_race_id="future-block")
        fit["protocol"]="FIXED_CHRONOLOGICAL_BLOCK"
        trusted=[example(i, trusted=True, fit=fit) for i in range(1,60)]
        local=[example(i, trusted=False, fit=fit) for i in range(60,130)]
        report=report_shadow(train+trusted+local)
        auth=module(report,"D1_AUTHENTICATED")
        other=module(report,"LOCAL_UNAUTHENTICATED")
        self.assertNotIn("by_discipline",report)
        self.assertEqual(auth["calibrated_scored"],59)
        self.assertEqual(auth["raw_scored"],89)
        self.assertEqual(auth["chronological_holdouts"][0]["n"],59)
        self.assertFalse(auth["validation_milestone_met"])
        self.assertAlmostEqual(auth["mean_brier_q"],.1)
        self.assertAlmostEqual(other["mean_brier_q"],.9)
        self.assertEqual(other["raw_scored"],70)
        self.assertNotAlmostEqual(auth["raw_brier"],other["raw_brier"])
        self.assertFalse(other["validation_milestone_met"])
        report=report_shadow(train+trusted+[example(130, trusted=True, fit=fit)]+local)
        self.assertTrue(module(report,"D1_AUTHENTICATED")["validation_milestone_met"])

    def test_unverified_training_and_duplicate_races_cannot_validate(self):
        train=[example(i, trusted=True, training=True) for i in range(30)]
        fit=prior_fit(train,discipline="ATTELE",model="M",model_version="v1",cutoff=START,
                      target_race_id="future-block")
        fit["protocol"]="FIXED_CHRONOLOGICAL_BLOCK"
        trusted=[example(i, trusted=True, fit=fit) for i in range(1,61)]
        train[0]["d1_verified"]=False
        report=report_shadow(train+trusted)
        self.assertFalse(module(report,"D1_AUTHENTICATED")["validation_milestone_met"])
        self.assertEqual(module(report,"D1_AUTHENTICATED")["calibration_provenance_unverified"],60)
        with self.assertRaises(ValueError):
            report_shadow(train+trusted+[copy.deepcopy(trusted[0])])
