import unittest

import numpy as np

from ric_full_batch import TRAIN, _balanced, fit_batch, fixture, proof


def changed(batch, index, **fields):
    races = list(batch.races)
    r = races[index].model_copy(update=fields)
    races[index] = r.model_copy(update={
        "pre": proof(r.key, "SYNTHETIC_PRE", r.pre.minute, r.roster, r.features),
        "result": proof(r.key, "SYNTHETIC_RESULT", r.result.minute, r.finish, r.incidents)})
    return batch.model_copy(update={"races": tuple(races)})


class BatchTest(unittest.TestCase):
    def setUp(self):
        self.batch = fixture()

    def test_train_only_transforms_and_losses(self):
        a = fit_batch(self.batch)
        self.assertEqual((a.pair.observations, a.incident.observations, a.short_fields), (40, 26, 1))
        self.assertEqual(a.transform_keys, TRAIN)
        self.assertIsNone(a.calibration_loss)
        self.assertIsNone(a.holdout_loss)
        for d in (a.pair, a.incident):
            self.assertLess(d.train_loss, d.uniform_loss)
        for i in (4, 5):
            r = self.batch.races[i]
            rows = tuple((h, 1000., -2000., 3000.) for h in r.roster)
            self.assertEqual(fit_batch(changed(self.batch, i, features=rows, finish=r.finish[::-1])), a)
        r = self.batch.races[0]
        b = fit_batch(changed(self.batch, 0, finish=r.finish[::-1]))
        self.assertNotEqual(a.pair, b.pair)
        self.assertEqual(a.incident, b.incident)
        self.assertEqual(a.location, b.location)

    def test_group_weight_invariant_to_block_replication(self):
        left = [((-1.,), 0), ((2.,), 1)]
        right = [((1.,), 0), ((2.,), 0)]
        a, b = _balanced([left, right]), _balanced([left*13, right])
        np.testing.assert_allclose(a.coefficients, b.coefficients, atol=1e-10)
        self.assertAlmostEqual(a.train_loss, b.train_loss)

    def test_invalid_split_identity_and_labels_even_with_new_digest(self):
        r = self.batch.races[0]
        for fields in (dict(phase="CAL"), dict(key=self.batch.races[1].key),
                       dict(finish=r.finish[:-1]), dict(incidents=r.incidents+r.finish[:1]),
                       dict(roster=r.roster[:-1]+r.roster[:1]),
                       dict(features=r.features[:-1]), dict(pre=r.pre.model_copy(update={"minute":r.start}))):
            with self.assertRaises(ValueError):
                fit_batch(changed(self.batch, 0, **fields))
        cal = self.batch.races[4]
        with self.assertRaisesRegex(ValueError, "IDENTITY_LEAK"):
            fit_batch(changed(self.batch, 4, roster=r.roster, features=r.features,
                              finish=r.finish, incidents=r.incidents))
        with self.assertRaisesRegex(ValueError, "PROVENANCE"):
            fit_batch(self.batch.model_copy(update={"races": (
                r.model_copy(update={"result": cal.result}), *self.batch.races[1:])}))
        with self.assertRaises(ValueError):
            fit_batch(self.batch.model_copy(update={"version":"unknown"}))

    def test_rank_and_short_fields(self):
        alias = short = self.batch
        for i, r in enumerate(self.batch.races[:4]):
            alias = changed(alias, i, features=tuple((h, x, x*2, z) for h,x,_,z in r.features))
            short = changed(short, i, finish=r.finish[:4], incidents=r.incidents+r.finish[4:])
        with self.assertRaisesRegex(ValueError, "NON_IDENTIFIABLE"):
            fit_batch(alias)
        with self.assertRaisesRegex(ValueError, "INSUFFICIENT_FINISH_GROUPS"):
            fit_batch(short)
