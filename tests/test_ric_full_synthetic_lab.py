import unittest

import numpy as np

from ric_full_synthetic_lab import CALIBRATION, HOLDOUT, TRAIN, _estimate, experiment
from app.ric_full_design import predict


class SyntheticLab(unittest.TestCase):
    def test_reproducible_training_only(self):
        pair, incident = experiment()
        self.assertEqual((pair, incident), experiment())
        self.assertEqual((pair.observations, incident.observations), (36, 24))
        for result in (pair, incident):
            self.assertTrue(np.isfinite(result.coefficients).all())
            self.assertLess(result.train_loss, result.uniform_loss)
            self.assertFalse(hasattr(result, "p5"))
        # Also beat the constant incident frequency on the fixture.
        rate = 5 / 24
        self.assertLess(incident.train_loss, -rate*np.log(rate) - (1-rate)*np.log(1-rate))
        self.assertEqual(predict(None).status, "ABSTAIN")

    def test_ridge_and_label_reversal_on_separated_data(self):
        rows = [[-2], [-1], [1], [2]]
        labels = [0, 0, 1, 1]
        slope = _estimate(rows, labels).coefficients[0]
        self.assertTrue(0 < slope < np.inf)
        self.assertLess(_estimate(rows, labels, 1.).coefficients[0], slope)
        self.assertAlmostEqual(_estimate(rows, labels[::-1]).coefficients[0], -slope)
        for penalty in (0, -1, np.nan, np.inf):
            with self.assertRaises(ValueError):
                _estimate(rows, labels, penalty)

    def test_alias_and_shared_term_fail_before_ridge(self):
        for rows in ([[1, 100], [2, 200]], [[1, 0], [-1, 0]], [[1, 1], [1, 1]]):
            with self.assertRaisesRegex(ValueError, "NON_IDENTIFIABLE"):
                _estimate(rows, [0, 1])
        with self.assertRaises(ValueError):
            _estimate([[np.nan], [1]], [0, 1])

    def test_no_mixed_relabelled_or_external_partitions(self):
        for change in (dict(train=TRAIN + CALIBRATION), dict(train=TRAIN + HOLDOUT),
                       dict(calibration=TRAIN), dict(holdout=CALIBRATION),
                       dict(holdout=TRAIN), dict(train=TRAIN[:-1] + TRAIN[:1]),
                       dict(train=("external",)), dict(calibration=HOLDOUT, holdout=CALIBRATION)):
            with self.assertRaisesRegex(ValueError, "RESERVED_SPLIT_REQUIRED"):
                experiment(**change)
