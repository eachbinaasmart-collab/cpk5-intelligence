import unittest
from dataclasses import replace
from datetime import timedelta
from app.sporting_factor_evidence import near_class_evidence, factor_evidence
from app.sporting_foundation import Context, course_context
from app.sporting_effects import gain_band
import test_sporting_factor_evidence as fixtures_module

class NearClassTests(unittest.TestCase):
    def setUp(self):
        self.target = Context("VIN","GRANDE PISTE","VOLTE",2700,"COURSE_D","TOUS_CHEVAUX","9 à 11")
        self.past = replace(self.target,condition_age="9 à 10")
        self.tb, self.hb = (None,190000),(None,189000)

    def compare(self, target=None, past=None, tb=None, hb=None, **dates):
        return near_class_evidence(target or self.target,past or self.past,tb or self.tb,hb or self.hb,
            **dict({"target_date":"2027-01-02","historical_date":"2026-12-01"},**dates))

    def test_bressuire_nozay_normalized_exact_delta(self):
        x=self.compare()
        self.assertEqual(x["status"],"NEAR_CONFIRMED")
        self.assertEqual(x["historical_ages_at_target_year"],[10,11])
        self.assertEqual(x["age_cohort_jaccard"],2/3)
        self.assertAlmostEqual(x["relative_gain_endpoint_gaps"]["upper"],1000/190000)
        self.assertIsNone(x["relative_gain_endpoint_gaps"]["lower"])
        self.assertIsNone(x["learned_weight"])

    def test_real_pmu_context_unknown_start_is_candidate(self):
        # The official programme does not say volté. Do not infer from absence
        # of autostart or the European category.
        def card(age, cap, particularity):
            return {"conditions":f"Course D Pour {age} ans, n'ayant pas gagné {cap}.",
                "parcours":"GRANDE PISTE","distance":2700,"distanceUnit":"METRE",
                "conditionSexe":"TOUS_CHEVAUX","categorieParticularite":particularity}
        t=card("9, 10 et 11","190.000","EUROPEENNE")
        h=card("9 et 10","189.000","INCONNU")
        meeting={"hippodrome":{"code":"VIN"}}
        x=self.compare(course_context(t,meeting=meeting),course_context(h,meeting=meeting),gain_band(t),gain_band(h))
        self.assertEqual(x["status"],"NEAR_CANDIDATE_START_UNKNOWN")
        self.assertFalse(x["start_confirmed"])
        self.assertAlmostEqual(x["relative_gain_endpoint_gaps"]["upper"],1000/190000)

    def test_unknown_and_incompatible_dimensions(self):
        for field,value in [("grade","COURSE_E"),("distance",2850),("layout",None),("track","ENG"),("sex","FEMELLES"),
                            ("condition_age",None),("start","AUTOSTART")]:
            with self.subTest(field=field):
                self.assertIsNone(self.compare(past=replace(self.past,**{field:value})))
        self.assertIsNone(self.compare(hb=(None,170000)))
        self.assertIsNone(self.compare(hb=(100,189000)))
        self.assertIsNone(self.compare(hb=(None,None)))
        self.assertIsNone(self.compare(historical_date="2027-01-03"))
        self.assertIsNone(self.compare(historical_date="not-a-date"))
        self.assertIsNone(self.compare(past=replace(self.past,condition_age="7,9")))

    def test_nonconsecutive_ages_not_filled(self):
        x=self.compare(target=replace(self.target,condition_age="9,11"),
                       past=replace(self.past,condition_age="8,10"))
        self.assertEqual(x["historical_ages_at_target_year"],[9,11])

    def test_report_separates_strict_confirmed_and_candidates(self):
        f=fixtures_module.EvidenceTests();f.setUp()
        target=replace(f.target,race_date="2027-01-02")
        # Rebase the synthetic timestamps into the actual chronological years.
        delta=timedelta(days=335)
        target=replace(target,scheduled_start=target.scheduled_start+delta,
                       captured_at=target.captured_at+delta,archived_at=target.archived_at+delta)
        cutoff=f.cutoff+delta
        event=cutoff-timedelta(days=32)
        h=replace(f.race.history,race_id="2026-12-01/R1/C1",event_at=event,
                  available_at=event+timedelta(hours=2))
        row=replace(f.race,history=h,context=self.past,gain_band=self.hb,
                    declared_at=event-timedelta(hours=1))
        def report(context, row):
            return factor_evidence(target,context,self.tb,[row],as_of=cutoff)
        out=report(self.target,row)
        first=out["runners"][0]
        near=first["near_class_evidence"]
        self.assertEqual(near["starts"],1)
        self.assertEqual(near["same_shoeing"]["starts"],1)
        self.assertEqual(near["same_driver"]["starts"],1)
        self.assertEqual(first["factors"]["class"]["starts"],0)
        self.assertEqual(first["factors"]["shoeing"]["starts"],0)
        self.assertEqual(first["factors"]["driver"]["starts"],0)
        self.assertIsNone(near["learned_effect"])
        self.assertIsNone(out["public_p5"])
        self.assertEqual(first["confrontations"]["observations"][0]["near_class_proximity"]["status"],"NEAR_CONFIRMED")
        out=report(replace(self.target,start="INCONNU"),replace(row,context=replace(self.past,start="INCONNU")))
        near=out["runners"][0]["near_class_evidence"]
        self.assertEqual(near["starts"],0)
        self.assertEqual(near["candidate_starts"],1)
        self.assertEqual(near["same_shoeing"]["starts"],0)
        self.assertEqual(near["status"],"CANDIDATE_ONLY_START_UNKNOWN")
        self.assertIsNone(near["top5_count"])
        self.assertEqual(near["unconfirmed_candidates"][0]["same_driver"],True)
        strict=report(self.target,replace(row,context=self.target,gain_band=self.tb))["runners"][0]
        self.assertEqual(strict["factors"]["class"]["starts"],1)
        self.assertEqual(strict["near_class_evidence"]["starts"],0)
