"""Only invented contracts and designs."""
import unittest
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

from app.ric_full_design import Money, Race, derive_earnings, fit, predict
from test_ric_full_learned_contracts import T, fixture, learnt, check_registry


class Design(unittest.TestCase):
    def setUp(self):
        self.policy = learnt().support_policy
        self.races = {}
        for i, rain in enumerate((0, 2, 7, 11)):
            event = T - timedelta(days=4-i)
            rows = {str(h): dict(age=h, rain=rain, product=rain*1*1,
                                 interaction=h*rain, alias=100*h, margin=20-h)
                    for h in range(1, 7)}
            self.races[str(i)] = Race(str(i), "scope", event, event, "QUINTE_VERIFIED", rows, tuple(str(n) for n in range(1, 7)))

    def eligible(self, key):
        return self.races[key]

    def audit(self, *terms, cal=("2", "3"), target="4"):
        return fit(self, ("0", "1"), cal, target, "scope", T-timedelta(days=2.5),
                   T, self.policy, terms)

    def test_rank(self):
        a = self.audit("age", "alias", "margin", "rain", "product")
        self.assertEqual((a.reason, a.rank, a.constant), ("RANK_DEFICIENT", 1, ("rain", "product")))
        b = self.audit("age", "interaction")
        self.assertEqual((b.rank, b.support), (2, (2, 12, 6, 2)))
        self.assertEqual(predict(b).status, "ABSTAIN")
        self.assertIsNone(predict(b).uncertainty)
        self.assertEqual(self.audit("unknown").reason, "UNVERIFIED_DESIGN")

    def test_missing_calibration_terms_exclude_whole_race(self):
        rows = {str(h): {"not_age": 0} for h in range(1, 7)}
        self.races["2"] = replace(self.races["2"], rows=rows)
        result = self.audit("age", "interaction")
        self.assertEqual(result.support, (2, 12, 6, 1))
        self.assertEqual(result.exclusions, (("CALIBRATION", 0, "MISSING_TERM", "age"),
                                             ("CALIBRATION", 0, "MISSING_TERM", "interaction")))
        self.assertIsNone(result.rank)
        self.assertEqual(predict(result).status, "ABSTAIN")

    def test_each_phase_rejects_one_bad_value(self):
        for key, phase, support in [("1", "TRAIN", (1,6,6,2)), ("3", "CALIBRATION", (2,12,6,1))]:
            row = self.races[key].rows["6"]
            original = row["age"]
            for bad in (None, True, "1", float("nan"), float("inf"), -float("inf"), 10**500):
                with self.subTest(phase=phase, value=bad):
                    row["age"] = bad
                    result = self.audit("age", "interaction")
                    self.assertEqual(result.support, support)
                    self.assertEqual(result.exclusions[0][:2], (phase, 1))
                    self.assertIsNone(result.rank)
            row["age"] = original

    def test_calibration_roster_identity(self):
        race = self.races["2"]
        for changed in (replace(race, roster=race.roster + ("1",)),
                        replace(race, roster=(" ",) + race.roster[1:]),
                        replace(race, rows={**race.rows, "unexpected": {"age": 3}}),
                        replace(race, rows=dict(list(race.rows.items())[:-1]))):
            self.races["2"] = changed
            result = self.audit("age")
            self.assertEqual(result.exclusions, (("CALIBRATION", 0, "ROSTER_MISMATCH", None),))
            self.assertEqual(result.support[-1], 1)

    def test_cohorts(self):
        for ids, target in [(("1","3"),"4"), (("2","2"),"4"), (("2","3"),"3")]:
            self.assertEqual(self.audit("age", cal=ids, target=target).reason, "EMPTY_OR_OVERLAPPING_COHORTS")
        self.assertEqual(self.audit("age", cal=("2",)).reason, "INSUFFICIENT_SUPPORT")
        self.races["2"] = replace(self.races["2"], population="ORDINARY")
        self.assertEqual(self.audit("age").reason, "POPULATION_OR_CHRONOLOGY")
        del self.races["2"]
        self.assertEqual(self.audit("age").reason, "UNVERIFIED_DESIGN")

    def test_registry_shared_score(self):
        r = learnt()
        s = r.scenarios[0]
        term = s.score_terms[-1]
        refs = tuple(term.transforms[0].model_copy(update={"name": k}) for k in ("rain_mm","surface","going"))
        shared = term.model_copy(update={"transforms": refs})
        with self.assertRaisesRegex(ValueError, "SHARED_SCORE_TERM"):
            check_registry(r.model_copy(update={"scenarios": (s.model_copy(update={"score_terms": (shared,)}),)}))

    def test_lineage_and_units(self):
        source = fixture(learnt())[1].designation_source
        eur = Money(Decimal("3.21"), "EUR", source)
        cent = Money(Decimal(321), "CENT", source)
        cap = Money(Decimal(5), "EUR", source.model_copy(update={"reference":"CAP"}))
        for values in ((eur,), (cent,), (eur, cent)):
            e = derive_earnings(values, cap, T, capped=True)
            self.assertEqual(e.score_inputs, {"earnings_cent_v1":321})
            self.assertEqual((e.margin_cents, e.parents[-1]), (179, cap.source))
            self.assertIsNone(derive_earnings(values, None, T, capped=False).margin_cents)
        for bad in (replace(cent, unit="pmu_raw_unit"), replace(cent, amount=Decimal(1)),
                    replace(cent, source=source.model_copy(update={"captured_at":T+timedelta(days=1)}))):
            with self.assertRaises(ValueError):
                derive_earnings((eur,bad), cap, T, capped=True)
        with self.assertRaises(ValueError):
            derive_earnings((eur,), None, T, capped=True)
