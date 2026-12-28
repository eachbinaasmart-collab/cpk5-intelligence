import unittest
from app.ric_individual_validation import _metrics, _summarize, individual_validation

class IndividualValidationTests(unittest.TestCase):
    def test_exchangeable_reference_is_independent_of_observed_rate(self):
        a=_metrics([(0.1,1),(0.5,0)])
        b=_metrics([(0.1,0),(0.5,0)])
        self.assertAlmostEqual(a["predicted_rate"],.3)
        self.assertEqual(a["predicted_rate"],b["predicted_rate"])
        self.assertNotEqual(a["observed_rate"],b["observed_rate"])
        self.assertAlmostEqual(a["baseline_brier"],(.7**2+.3**2)/2)

    def test_uniform_and_informative(self):
        uniform=_summarize([[(.5,0),(.5,1)]])
        self.assertEqual(uniform["brier_skill"],0)
        self.assertEqual(uniform["ties"],1)
        strong=_summarize([[(.1,0),(.9,1)]])
        self.assertAlmostEqual(strong["brier_skill"],.96)
        self.assertEqual(strong["better_races"],1)
        self.assertEqual(strong["bins"][9]["starts"],1)
        weak=_summarize([[(.9,0),(.1,1)]])
        self.assertLess(weak["brier_skill"],0)
        self.assertEqual(weak["worse_races"],1)

    def test_equal_race_weights_and_empty(self):
        out=_summarize([[(.5,1)],[(0.,0)]*4])
        self.assertAlmostEqual(out["brier"],.125)
        self.assertEqual(out["starts"],5)
        self.assertIsNone(_summarize([])["brier_skill"])
        self.assertIsNone(_summarize([[(0.,0)]])["brier_skill"])
        self.assertEqual(individual_validation({},[])["models"]["cpk5-ric-3.1-experimental"]["q"]["races"],0)

    def test_invalid_pairs_rejected(self):
        for p,y in ((float("nan"),1),(-.1,0),(1.1,1),(.5,2),(.5,True)):
            with self.assertRaises(ValueError):
                _metrics([(p,y)])
