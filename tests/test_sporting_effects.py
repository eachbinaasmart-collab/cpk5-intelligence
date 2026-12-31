import unittest
from dataclasses import replace
from datetime import timedelta

from app.ric_history import HistoricalRace
from app.sporting_foundation import Context
from app.sporting_effects import DeclaredRace, Geometry, fit_effects, gain_band, declared_from_archives
from test_sporting_pipeline import START, fixtures, snapshot
from app.pmu_sporting_bridge import _course
from copy import deepcopy


class EffectsTests(unittest.TestCase):
    def test_gain_band_and_only_declared_gains(self):
        program,pre,after,result,_=fixtures()
        raw=deepcopy(program.payload)
        c=_course(raw,1,1)
        c.update(conditions="Course E Pour chevaux de 4 ans, n’ayant pas gagné 49.000.",
                 categorieParticularite="AUTOSTART",conditionSexe="MIXTE",distanceUnit="METRE",
                 parcours="GRANDE PISTE",hippodrome={"codeHippodrome":"VIN"})
        program,_=snapshot("programme",raw,program.fetched_at)
        before=deepcopy(pre.payload);final=deepcopy(after.payload)
        before["participants"][0].update(gainsParticipant={"gainsCarriere":100},deferre="FERRE",age=4,placeCorde=1)
        final["participants"][0].update(gainsParticipant={"gainsCarriere":999999},deferre="DEFERRE_ANTERIEURS",age=4,placeCorde=1)
        pre,_=snapshot("participants",before,pre.fetched_at)
        after,_=snapshot("participants",final,after.fetched_at)
        race=declared_from_archives(program,pre,after,result)
        self.assertEqual(race.gain_band,(None,49000))
        self.assertEqual(race.runners["horse-1"]["gains_carriere_raw"],100)
        self.assertEqual(race.runners["horse-1"]["shoeing"],"FERRE")
        self.assertEqual(race.final_attributes["horse-1"]["shoeing"],"DEFERRE_ANTERIEURS")
        self.assertIsNone(gain_band({"conditions":"Recul de 25 m à 49.000. ayant gagné au moins 30.000."}))
        self.assertIsNone(gain_band({"conditions":"Course E"}))

    def test_gain_range_with_elliptical_upper_limit(self):
        from test_pmu_context_dominik import DOMINIK
        self.assertEqual(gain_band({"conditions":DOMINIK}),(35000,245000))
        self.assertEqual(gain_band({"conditions":"Pour 5 et 6 ans, ayant gagné au moins 35 000 €, mais pas 245 000 €."}),(35000,245000))
        self.assertEqual(gain_band({"conditions":"ayant gagné au moins 35.000"}),(35000,None))
        self.assertIsNone(gain_band({"conditions":"ayant gagné au moins 35.000, mais pas 30.000"}))
        self.assertIsNone(gain_band({"conditions":"ayant gagné au moins 35.000, mais pas 245.000 ou 300.000"}))
        self.assertIsNone(gain_band({"conditions":"ayant gagné au moins 35.000, mais pas 245.000. n'ayant pas gagné 250.000"}))

    def test_pooled_fit_and_temporal_gates(self):
        ctx=Context("VIN","GRANDE PISTE","AUTOSTART",2100,"COURSE_E","MIXTE","4")
        horses=[str(n) for n in range(6)]
        def race(i):
            event=START-timedelta(days=i+2)
            ranks=tuple((h,) for h in horses if h!=horses[i%6])
            hist=HistoricalRace(f"synthetic-{i}",event,event+timedelta(hours=1),2100,ranks,
                                (horses[i%6],),("synthetic-only",))
            runners={h:{"shoeing":"FERRE" if (j+i)%2 else "DEFERRE_ANTERIEURS",
                        "position":1+(j+i)%6,"age":4,"gains_carriere_raw":1000+j*100,
                        "driver":None,"trainer":None} for j,h in enumerate(horses)}
            return DeclaredRace(hist,ctx,(None,49000),event-timedelta(hours=1),"synthetic-pre",
                                Geometry(3,"synthetic-geometry",event-timedelta(hours=2)),runners,{},"ORDINARY")
        rows=[race(i) for i in range(30)]
        args=dict(target_context=ctx,target_gain_band=(None,49000),as_of=START)
        reserved=replace(rows[0],quinte_status="QUINTE_PLUS")
        unknown=replace(rows[1],quinte_status="UNKNOWN")
        self.assertEqual(fit_effects([reserved,unknown]+rows[2:],**args)["excluded"]["not_verified_ordinary"],2)
        missing=replace(rows[0],geometry=None)
        out=fit_effects([missing]+rows[1:],**args)
        self.assertEqual(out["eligible_races"],29)
        self.assertEqual(out["excluded"]["geometry"],1)
        self.assertIsNone(out["public_p5"])
        late=replace(rows[0],history=replace(rows[0].history,available_at=START))
        old=replace(rows[1],history=replace(rows[1].history,event_at=START-timedelta(days=365)),
                    declared_at=START-timedelta(days=366))
        out=fit_effects([late,old]+rows[2:],**args)
        self.assertEqual(out["excluded"],{"old":1,"late_or_target":1})
        fit=fit_effects(rows,**args)
        self.assertEqual(fit["eligible_races"],30)
        self.assertEqual(fit["status"],"EXPERIMENTAL_ASSOCIATIONS_ONLY")
        self.assertEqual(fit["risk_model"]["status"],"EXPERIMENTAL_ASSOCIATIONS_ONLY")
        self.assertEqual(fit["ranking_model"]["status"],"EXPERIMENTAL_ASSOCIATIONS_ONLY")
        self.assertGreater(fit["within_line_pairs"],0)
        self.assertIn("shoe:FERRE",fit["risk_model"]["effects"])
        self.assertIsNone(fit["public_p5"])
        # Volté observations form a separate shoeing stratum without geometry.
        volte = replace(ctx, start="VOLTE")
        volt_rows = [replace(r, context=volte, geometry=None,
                     runners={h:dict(v, position=None) for h,v in r.runners.items()})
                     for r in rows]
        result = fit_effects(volt_rows, **dict(args, target_context=volte))
        self.assertEqual(result["eligible_races"],30)
        self.assertEqual(result["status"],"EXPERIMENTAL_ASSOCIATIONS_ONLY")
        self.assertEqual(result["within_line_pairs"],0)
        self.assertGreater(result["classified_pairs"],0)
        self.assertIn("shoe:FERRE",result["risk_model"]["effects"])
        self.assertFalse(any(k.startswith("slot:") for k in result["risk_model"]["effects"]))
        blocked = fit_effects(volt_rows, **args)
        self.assertEqual(blocked["eligible_races"],0)



if __name__=="__main__":
    unittest.main()
