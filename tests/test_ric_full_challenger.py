"""All runner numbers, parameters, race identity and arrivals are fictitious."""
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from app.extension_contracts import FactorCell, FactorMatrixV1, FactorSpec, Provenance
from app.ric_full_challenger import (
    Scenario, SyntheticBaseline, SyntheticBinding, SyntheticRegistry, Term,
    compare_synthetic, evaluate, evaluate_public_observation, matrix_digest,
)

T = datetime(1900, 1, 1, 10, tzinfo=timezone.utc)
AGE, WINS = ("age", 1), ("wins", 1)


def matrix(kind="SYNTHETIC_TEST"):
    source = Provenance(provider="FIXTURE", provider_version=1, kind=kind,
                        reference="fixture", payload_sha256="a"*64,
                        available_at=T-timedelta(minutes=2), captured_at=T-timedelta(minutes=1))
    return FactorMatrixV1(
        race_id="1900-01-01/R1/C1", as_of=T, scheduled_start=T+timedelta(minutes=10),
        population="QUINTE_PLUS", roster=tuple(range(1, 8)),
        specs=tuple(FactorSpec(name=k[0], version=k[1], value_type="NUMBER") for k in (AGE,WINS)),
        cells=tuple(FactorCell(number=n, factor=k[0], factor_version=k[1],
                               status="OBSERVED", value=n if k==AGE else 2,
                               source=source) for n in range(1,8) for k in (AGE,WINS)))


def registry():
    # Arbitrary coefficients deliberately restricted to synthetic tests.
    return SyntheticRegistry("fixture.v1", (
        Scenario("A", 0.6, (Term("main", (AGE,), 1.5),
                            Term("interaction", (AGE,WINS), 0.5)), 1., -3.,
                 (Term("risk", (AGE,), 0.2),)),
        Scenario("B", 0.4, (Term("other", (AGE,), -0.5),), 1.5, -2., ()),
    ), seed=123, draws=2000)


def binding(m):
    return SyntheticBinding(m.race_id, m.as_of, tuple(sorted(m.roster)), matrix_digest(m))


def run(m=None, reg=None):
    m = m or matrix()
    return evaluate(m, registry=reg or registry(), binding=binding(m))


class RicFullTests(unittest.TestCase):
    def test_repeatable_and_permutation_invariant(self):
        m = matrix()
        a = run(m)
        b = run(m.model_copy(update={"cells": tuple(reversed(m.cells)),
                                     "roster": tuple(reversed(m.roster)),
                                     "specs": tuple(reversed(m.specs))}))
        self.assertEqual(a, b)
        self.assertEqual(a.report_sha256, b.report_sha256)
        self.assertNotEqual(a.report_sha256, run(m, replace(registry(), seed=345)).report_sha256)

    def test_rank_and_probabilities(self):
        r = run()
        self.assertEqual(r.status, "SYNTHETIC_TEST_ONLY")
        self.assertFalse(r.certified)
        self.assertEqual([x.rank for x in r.runners], list(range(1,8)))
        self.assertEqual({x.number for x in r.runners}, set(range(1,8)))
        self.assertEqual([x.p5 for x in r.runners], sorted([x.p5 for x in r.runners],reverse=True))
        self.assertLessEqual(sum(x.p5 for x in r.runners),5+1e-12)
        for x in r.runners:
            self.assertLessEqual(x.p5+x.incident_probability,1+1e-12)
            self.assertLessEqual(x.mc_interval_95[0],x.p5)
            self.assertGreaterEqual(x.mc_interval_95[1],x.p5)
            self.assertEqual(len(x.scenario_p5),2)

    def test_interactions_and_separate_risk(self):
        r = run()
        horse = next(x for x in r.runners if x.number==3)
        v = {(x.scenario,x.channel,x.term):x.value for x in horse.contributions}
        self.assertEqual(v["A","SCORE","interaction"],3.)
        self.assertAlmostEqual(v["A","INCIDENT_LOGIT","risk"],0.6)

    def test_scenario_changes_probabilities(self):
        reg = registry()
        a = reg.scenarios[0]
        b = reg.scenarios[1]
        only_a = run(reg=replace(reg,scenarios=(replace(a,weight=1.),)))
        only_b = run(reg=replace(reg,scenarios=(replace(b,weight=1.),)))
        self.assertNotEqual([x.number for x in only_a.runners],
                            [x.number for x in only_b.runners])

    def test_no_artificial_fill_if_all_incidents(self):
        reg = registry()
        a = replace(reg.scenarios[0], weight=1., incident_intercept=1000.)
        r = run(reg=replace(reg,scenarios=(a,)))
        self.assertTrue(all(x.p5==0 and x.incident_probability==1 and
                            x.conditional_mean_finish is None for x in r.runners))

    def comparison(self, r):
        order=tuple(range(1,8))
        bs=tuple(SyntheticBaseline(name,r.race_id,r.cutoff,r.matrix_sha256,
                                  tuple((n,5/7) for n in order),order)
                 for name in ("MUSIC","RIC_REDUCED"))
        return compare_synthetic(r,official_fixture_order=order,baselines=bs)["RIC_FULL"]

    def test_all_incident_regression_no_false_five_or_perfect_order(self):
        reg=registry()
        a=replace(reg.scenarios[0],weight=1.,incident_intercept=1000.)
        r=run(reg=replace(reg,scenarios=(a,)))
        self.assertTrue(all(x.rank is None for x in r.runners))
        metrics=self.comparison(r)
        self.assertIsNone(metrics["hits"])
        self.assertIsNone(metrics["finish_order_inversions"])
        self.assertAlmostEqual(metrics["brier"],5/7)
        self.assertEqual(metrics["positive_p5_count"],0)
        self.assertEqual(metrics["defined_finish_positions"],0)

    def test_four_possible_finishers_no_artificial_top5(self):
        reg=registry()
        a=replace(reg.scenarios[0],weight=1.,incident_intercept=-4500.,
                  incident_terms=(Term("risk_test",(AGE,),1000.),))
        r=run(reg=replace(reg,scenarios=(a,)))
        metrics=self.comparison(r)
        self.assertIsNone(metrics["hits"])
        self.assertEqual(metrics["positive_p5_count"],4)
        self.assertEqual(metrics["defined_finish_positions"],4)
        self.assertIsNone(metrics["finish_order_inversions"])
        self.assertEqual(metrics["top5_reason"],"FEWER_THAN_FIVE_POSITIVE_P5")

    def test_partial_order_independently_unavailable(self):
        reg=registry()
        a=replace(reg.scenarios[0],weight=1.,incident_intercept=-6500.,
                  incident_terms=(Term("risk_test",(AGE,),1000.),))
        r=run(reg=replace(reg,scenarios=(a,)))
        metrics=self.comparison(r)
        self.assertEqual(metrics["positive_p5_count"],6)
        self.assertEqual(metrics["defined_finish_positions"],6)
        self.assertIsNone(metrics["finish_order_inversions"])
        self.assertEqual(metrics["finish_order_reason"],"UNDEFINED_CONDITIONAL_FINISH")

    def test_tied_boundary_and_order_not_number_tiebreak(self):
        r=run()
        r=replace(r,runners=tuple(replace(x,p5=5/7,conditional_mean_finish=3.) for x in r.runners))
        metrics=self.comparison(r)
        self.assertIsNone(metrics["hits"])
        self.assertEqual(metrics["top5_reason"],"TIED_TOP5_BOUNDARY")
        self.assertIsNone(metrics["finish_order_inversions"])

    def test_reserved_id_with_real_timestamps_rejected(self):
        m=matrix()
        now=T.replace(year=2027)
        cells=tuple(c.model_copy(update={"source":c.source.model_copy(update={
            "available_at":now-timedelta(minutes=2),"captured_at":now-timedelta(minutes=1)})})
            for c in m.cells)
        bad=m.model_copy(update={"as_of":now,"scheduled_start":now+timedelta(minutes=10),"cells":cells})
        r=run(bad)
        self.assertEqual(r.status,"ABSTAIN")
        self.assertIn("SYNTHETIC_TIMESTAMP_OUTSIDE_RESERVED_DAY",r.reasons)
        self.assertEqual(r.simulations,0)

    def test_reserved_fixture_source_date_outside_window(self):
        m=matrix()
        c=m.cells[0]
        old=c.source.model_copy(update={"available_at":T-timedelta(days=1),
                                        "captured_at":T-timedelta(days=1)})
        r=run(m.model_copy(update={"cells":(c.model_copy(update={"source":old}),*m.cells[1:])}))
        self.assertEqual(r.status,"ABSTAIN")
        self.assertIn("SYNTHETIC_TIMESTAMP_OUTSIDE_RESERVED_DAY",r.reasons)

    def test_duplicate_factor_product_rejected(self):
        reg=registry()
        a=reg.scenarios[0]
        a=replace(a,weight=1.,score_terms=(*a.score_terms,Term("reversed",(WINS,AGE),0.5)))
        with self.assertRaisesRegex(ValueError,"DUPLICATE_TERM_FACTORS"):
            run(reg=replace(reg,scenarios=(a,)))

    def test_real_and_retrospective_abstain_even_with_test_registry(self):
        for kind in ("D1_VERIFIED_PRE_RACE","OFFICIAL_PUBLIC_RETROSPECTIVE"):
            with self.subTest(kind=kind):
                r = run(matrix(kind))
                self.assertEqual(r.status,"ABSTAIN")
                self.assertIn("REAL_EVIDENCE_AUTHENTICATION_NOT_CONNECTED",r.reasons)
                self.assertTrue(all(x.rank is None and x.p5 is None for x in r.runners))

    def test_missing_not_zero(self):
        m=matrix()
        c=m.cells[0]
        missing=FactorCell(number=c.number,factor=c.factor,factor_version=c.factor_version,
                           status="MISSING",missing_reason="UNVERIFIED")
        r=run(m.model_copy(update={"cells":(missing,*m.cells[1:])}))
        self.assertIn("REQUIRED_FACTOR_MISSING",r.reasons)
        self.assertEqual(r.simulations,0)
        self.assertIn("age@1:UNVERIFIED",r.runners[0].missing)

    def test_no_registry_no_binding(self):
        r=evaluate(matrix())
        self.assertEqual(r.status,"ABSTAIN")
        self.assertIn("NO_VERIFIED_EFFECT_REGISTRY",r.reasons)
        self.assertIn("NO_MATCHING_SYNTHETIC_BINDING",r.reasons)

    def test_mismatched_identity_roster_or_commitment(self):
        m=matrix()
        for b in (replace(binding(m),race_id="1900-01-01/R1/C2"),
                  replace(binding(m),roster=(1,2,3,4,5,6,9)),
                  replace(binding(m),matrix_sha256="0"*64),
                  replace(binding(m),cutoff=T-timedelta(seconds=1))):
            self.assertEqual(evaluate(m,registry=registry(),binding=b).status,"ABSTAIN")

    def test_post_cutoff_rejected(self):
        m=matrix()
        c=m.cells[0]
        late=c.source.model_copy(update={"captured_at":T+timedelta(seconds=1)})
        bad=m.model_copy(update={"cells":(c.model_copy(update={"source":late}),*m.cells[1:])})
        with self.assertRaises(ValueError):
            evaluate(bad)

    def test_duplicate_or_incomplete_roster_cells_rejected(self):
        m=matrix()
        for cells in (m.cells[:-1],(*m.cells,m.cells[0])):
            with self.assertRaises(ValueError):
                evaluate(m.model_copy(update={"cells":cells}))

    def test_market_factor_not_registered(self):
        reg=registry()
        s=replace(reg.scenarios[0],score_terms=(Term("market",(("odds",1),),1.),))
        with self.assertRaisesRegex(ValueError,"UNREGISTERED_TERM"):
            run(reg=replace(reg,scenarios=(s,reg.scenarios[1])))

    def test_invalid_parameters_never_default(self):
        reg=registry()
        for s in (replace(reg.scenarios[0],weight=0.9),
                  replace(reg.scenarios[0],noise_sd=0.),
                  replace(reg.scenarios[0],incident_intercept=float("nan"))):
            with self.assertRaises(ValueError):
                run(reg=replace(reg,scenarios=(s,reg.scenarios[1])))

    def test_ordinary_population_abstains(self):
        m=matrix().model_copy(update={"population":"ORDINARY"})
        self.assertIn("POPULATION_NOT_TARGET",run(m).reasons)

    def test_real_date_cannot_be_relabelled_synthetic(self):
        m=matrix().model_copy(update={"race_id":"2030-01-01/R1/C1"})
        self.assertIn("NOT_RESERVED_SYNTHETIC_RACE",run(m).reasons)

    def test_public_observation_abstention_and_exclusion(self):
        o={"schema_version":"cpk5.sporting-observation.v1",
           "race_id":"2030-01-01/R1/C1", "population":"QUINTE_PLUS",
           "phase":"OFFICIAL_PUBLIC_CURRENT_UNAUTHENTICATED",
           "observed_at":"2030-01-01T09:00:00+00:00",
           "scheduled_start":"2030-01-01T10:00:00+00:00",
           "authenticated":False,"model_eligible":False,
           "roster":[{"number":1,"horse_id":"fiction-1","name":"private-fixture",
                      "status":"PARTANT","factors":{"pace":{"status":"MISSING","value":None,"missing_reason":"HISTORICAL_EVIDENCE_NOT_JOINED"},
                                                    "age":{"status":"OBSERVED","value":4}}},
                     {"number":2,"horse_id":"fiction-2","status":"NON_PARTANT"}]}
        a=evaluate_public_observation(o)
        self.assertEqual(a.status,"ABSTAIN")
        self.assertEqual(len(a.runners),1)
        self.assertEqual(a.runners[0].missing,("pace:HISTORICAL_EVIDENCE_NOT_JOINED",))
        self.assertIsNone(a.runners[0].rank)
        self.assertIsNone(a.runners[0].p5)
        self.assertNotIn("private-fixture",repr(a))
        for population in ("ORDINARY","UNKNOWN"):
            self.assertIn("POPULATION_NOT_TARGET",evaluate_public_observation({**o,"population":population}).reasons)
        with self.assertRaisesRegex(ValueError,"INVALID_PUBLIC_ROSTER"):
            evaluate_public_observation({**o,"roster":[o["roster"][0]]*2})
        with self.assertRaisesRegex(ValueError,"INVALID_PUBLIC_OBSERVATION"):
            evaluate_public_observation({**o,"model_eligible":True})

    def test_mock_provider_and_comparator_reservation(self):
        m=matrix()
        c=m.cells[0]
        cs=(c.model_copy(update={"source":c.source.model_copy(update={"provider":"other"})}),*m.cells[1:])
        self.assertIn("SYNTHETIC_PROVIDER_NOT_RESERVED",run(m.model_copy(update={"cells":cs})).reasons)
        r=run()
        with self.assertRaisesRegex(ValueError,"NO_SYNTHETIC_FORECAST"):
            self.comparison(replace(r,race_id="2027-01-02/R1/C1"))

    def test_comparison_paired_and_distinguishes_ordinals(self):
        r=run()
        order=tuple(range(1,8))
        probs=tuple((n,5/7) for n in order)
        baselines=tuple(SyntheticBaseline(name,r.race_id,r.cutoff,r.matrix_sha256,probs,
                                          tuple(reversed(order))) for name in ("MUSIC","RIC_REDUCED"))
        res=compare_synthetic(r,official_fixture_order=order,baselines=baselines)
        self.assertEqual(set(res),{"RIC_FULL","UNIFORM","MUSIC","RIC_REDUCED"})
        self.assertAlmostEqual(res["UNIFORM"]["brier"],(5/7)*(2/7))
        self.assertEqual(res["MUSIC"]["finish_order_inversions"],21)
        self.assertIsNone(res["UNIFORM"]["finish_order_inversions"])
        with self.assertRaisesRegex(ValueError,"NOT_PAIRED"):
            compare_synthetic(r,official_fixture_order=order,
                              baselines=(replace(baselines[0],matrix_sha256="0"*64),baselines[1]))
        with self.assertRaisesRegex(ValueError,"ROSTER_MISMATCH"):
            compare_synthetic(r,official_fixture_order=order[:-1],baselines=baselines)


if __name__=="__main__":
    unittest.main()
