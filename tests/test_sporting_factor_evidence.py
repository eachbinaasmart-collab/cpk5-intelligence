import unittest
from dataclasses import replace
from datetime import timedelta
from app.pmu_sporting_bridge import prepare_pre_race
from app.sporting_factor_evidence import factor_evidence
from app.sporting_effects import DeclaredRace
from app.sporting_foundation import Context
from app.ric_history import HistoricalRace
from test_sporting_pipeline import START, fixtures

class EvidenceTests(unittest.TestCase):
    def setUp(self):
        p, pre, *_ = fixtures()
        self.target = prepare_pre_race(p, pre)
        for raw in self.target.raw_starters:
            raw.update(deferre="FERRE", driver="Driver A")
        self.context = Context("VIN","GP","VOLTE",2850,"COURSE_A","MIXTE","5")
        self.cutoff = START-timedelta(minutes=10)
        event = START-timedelta(days=3)
        h = HistoricalRace("historical-test",event,event+timedelta(hours=2),2850,
                           (("horse-2",),("horse-1",),("horse-3",),("horse-4",),
                            ("horse-8","horse-9")),("horse-5",),("pg","pre","post","res"))
        attrs = {k:{"shoeing":"FERRE","driver":"Driver A"} for k in
                 ("horse-1","horse-2","horse-3","horse-4","horse-5","horse-8","horse-9")}
        self.race = DeclaredRace(h,self.context,(None,100000),event-timedelta(hours=1),
                                 "d1:pre:"+"a"*64,None,attrs,{},"ORDINARY",source_hashes=("b"*64,"a"*64,"c"*64,"d"*64))

    def report(self, rows):
        return factor_evidence(self.target,self.context,(None,100000),rows,as_of=self.cutoff)

    def test_source_and_pairs_and_missing(self):
        out = self.report([self.race])
        self.assertIsNone(out["public_p5"])
        self.assertEqual(out["covered_starters_by_factor"]["history"],5)
        first = out["runners"][0]
        self.assertEqual(first["factors"]["shoeing"]["top5_count"],1)
        self.assertEqual(first["factors"]["driver"]["observations"][0]["snapshot_refs"],["pg","pre","post","res"])
        self.assertEqual(first["confrontations"]["observations"][0]["comparison"],"BEHIND")
        self.assertNotIn(5,[o["rival_number"] for o in first["confrontations"]["observations"]])
        self.assertEqual(out["runners"][4]["factors"]["incidents"]["incident_count"],1)
        self.assertIsNone(out["runners"][5]["factors"]["history"]["top5_count"])
        self.assertIsNone(first["rhythm"]["learned_effect"])
        self.assertIsNone(first["factors"]["shoeing"]["learned_effect"])

    def test_context_missing_and_driver_mismatch(self):
        r=replace(self.race,context=replace(self.context,grade=None))
        out=self.report([r])
        self.assertEqual(out["covered_starters_by_factor"]["class"],0)
        self.assertEqual(out["covered_starters_by_factor"]["driver"],0)
        self.assertEqual(out["covered_starters_by_factor"]["course"],5)
        r=replace(self.race,runners={k:dict(v,driver=None) for k,v in self.race.runners.items()})
        self.assertEqual(self.report([r])["covered_starters_by_factor"]["driver"],0)

    def test_late_duplicate_and_unverified(self):
        h=self.race.history
        late=replace(self.race,history=replace(h,available_at=self.cutoff))
        self.assertEqual(self.report([late])["excluded"],{"late_or_target":1})
        self.assertEqual(self.report([replace(self.race,declaration_ref=None)])["excluded"],{"unverified_declaration":1})
        self.assertEqual(self.report([replace(self.race,quinte_status="UNKNOWN")])["excluded"],{"unverified_population":1})
        with self.assertRaises(ValueError): self.report([self.race,self.race])

    def test_boundary_tie_is_not_invented(self):
        h=self.race.history
        groups=h.finish_groups[:-1]+(("horse-6","horse-9"),)
        attrs=dict(self.race.runners)
        attrs["horse-6"]=attrs.pop("horse-8")
        r=replace(self.race,history=replace(h,finish_groups=groups),runners=attrs)
        factor=self.report([r])["runners"][5]["factors"]["history"]
        self.assertEqual(factor["top5_ambiguous"],1)
        self.assertIsNone(factor["top5_observed_fraction"])
        self.assertIsNone(factor["wilson_reference_not_predictive"])
