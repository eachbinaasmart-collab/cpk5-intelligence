import unittest

import numpy as np

from app.main import Runner, sport_score, top5_probabilities


class P5ModelInvariantTests(unittest.TestCase):
    def test_top5_probability_mass_is_500_percent_for_fields_over_five(self):
        probabilities = top5_probabilities(
            [1, 2, 3, 4, 5, 6, 7, 8], 30000, np.random.default_rng(42)
        )
        self.assertAlmostEqual(float(probabilities.sum()), 500.0, delta=1.0)
        self.assertTrue(np.all((probabilities >= 0) & (probabilities <= 100)))

    def test_all_runners_have_100_percent_when_field_has_five_or_fewer(self):
        probabilities = top5_probabilities(
            [1, 2, 3, 4], 1000, np.random.default_rng(42)
        )
        np.testing.assert_allclose(probabilities, [100, 100, 100, 100])

    def test_higher_single_weight_increases_top5_probability(self):
        baseline = top5_probabilities(
            [1, 1, 1, 1, 1, 1, 1, 1], 50000, np.random.default_rng(7)
        )
        stronger = top5_probabilities(
            [3, 1, 1, 1, 1, 1, 1, 1], 50000, np.random.default_rng(7)
        )
        self.assertGreater(stronger[0], baseline[0])

    def test_sport_score_uses_only_explicit_sporting_features(self):
        runner = Runner(
            number=1, name="TEST", odds=2.0, class_fit=80, form=70,
            consistency=60, distance_fit=50, jockey_top5=40,
            trainer_top5=30, reliability=20, group1=10,
        )
        expected = 0.20*80 + 0.20*70 + 0.15*60 + 0.12*50 + 0.10*40 + 0.08*30 + 0.10*20 + 0.05*10
        self.assertAlmostEqual(sport_score(runner), expected)
        self.assertAlmostEqual(sport_score(runner), sport_score(runner.model_copy(update={"odds": 50.0})))


if __name__ == "__main__":
    unittest.main()
