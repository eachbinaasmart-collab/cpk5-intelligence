import copy
import hashlib
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from app.pmu_archive_reader import sha_json
from app.shadow_calibration import fit_lambda,shrink,prior_fit,load_pairs,report_shadow
from scripts.live_pilot import freeze_shadow,freeze_guarded,shadow_inventory,settle,write_once
from test_live_pilot import capture
from test_sporting_pipeline import START


def quint_capture(discipline="ATTELE"):
    pre,post,result=capture()
    c=pre["snapshots"][0]["payload"]["programme"]["reunions"][0]["courses"][0]
    c.update(paris=[{"typePari":"E_QUINTE_PLUS","codePari":"E_QUINTE_PLUS"}],hasEParis=True)
    if discipline=="PLAT":
        c.update(discipline="PLAT",specialite="PLAT")
        result["payload"]["discipline"]="PLAT"
    for s in pre["snapshots"]+[result]:
        s["provenance"]["payload_sha256"]=sha_json(s["payload"])
    return pre,post,result


class ShadowResearchTests(unittest.TestCase):
    def test_exact_example(self):
        p=[1,1,1,1,.5,.5]
        a=[1,1,1,1,1,0];b=[0,1,1,1,1,1]
        fit=fit_lambda([(p,a),(p,b)])
        self.assertAlmostEqual(fit["lambda"],.25)
        self.assertEqual(shrink(p,fit["lambda"]),[.875,.875,.875,.875,.75,.75])
        self.assertEqual(sum(shrink(p,fit["lambda"])),5)
        self.assertAlmostEqual(fit["brier_raw_train"],.1666666666667)
        self.assertAlmostEqual(fit["brier_calibrated_train"],.1354166666667)
        self.assertAlmostEqual(fit["brier_uniform_train"],.1388888888889)
        self.assertIsNone(fit_lambda([([5/6]*6,a)])["lambda"])
        with self.assertRaises(ValueError):
            fit_lambda([(p,[0]*6)])
        with self.assertRaises(ValueError):
            shrink([1]*6,.5)

    def test_future_results_and_versions_excluded(self):
        cutoff=START
        def row(i,*,late=False,version="v1"):
            return {"f":{"race_id":str(i),"discipline":"ATTELE","modules":{"M":{"version":version,
                         "p5":dict(zip(map(str,range(1,7)),[1,1,1,1,.5,.5]))}}},
                    "nums":list(range(1,7)),"y":[1,1,1,1,1,0],
                    "event":cutoff-timedelta(days=2+i),
                    "available":cutoff+timedelta(seconds=1) if late else cutoff-timedelta(days=1),
                    "forecast_sha256":"a"*64,"settlement_sha256":"b"*64,"d1_verified":True}
        rows=[row(i) for i in range(29)]+[row(29,late=True),row(30,version="v2")]
        args=dict(discipline="ATTELE",model="M",model_version="v1",cutoff=cutoff,target_race_id="target")
        self.assertEqual(prior_fit(rows,**args)["n"],29)
        self.assertEqual(prior_fit(rows,**args)["status"],"ABSTENTION")
        rows.append(row(31))
        local=row(32); local["d1_verified"]=False; rows.append(local)
        fit=prior_fit(rows,**args)
        self.assertEqual(fit["n"],30)
        self.assertEqual(fit["status"],"EXPERIMENTAL")
        self.assertNotIn("32",[r["race_id"] for r in fit["training"]])
        self.assertNotIn("29",[r["race_id"] for r in fit["training"]])

    def test_freeze_and_settle_no_rerun(self):
        pre,post,result=quint_capture()
        clock=lambda:START-timedelta(minutes=10)
        self.assertEqual(shadow_inventory(pre,clock=clock)["courses"][0]["status"],"ELIGIBLE_TO_ATTEMPT")
        f=freeze_shadow(pre,1,1,clock=clock)
        self.assertEqual(f["public_status"],"ABSTENTION")
        self.assertIsNone(f["selection"])
        self.assertIsNone(f["modules"]["RIC_FULL"]["p5"])
        self.assertEqual(f["modules"]["MUSIC"]["calibration"]["status"],"ABSTENTION")
        self.assertAlmostEqual(sum(f["modules"]["UNIFORM"]["p5"].values()),5)
        self.assertIsNone(freeze_guarded(pre,1,1,clock=clock)["p5"])
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"f.json"; settled=Path(d)/"s.json"
            digest=write_once(path,f)
            with patch("scripts.live_pilot.simulate_ric",side_effect=AssertionError("No replay")):
                s=settle(path,digest,participants_reader=lambda *a:post,result_reader=lambda *a:result,
                         clock=lambda:START+timedelta(minutes=20))
            sd=write_once(settled,s)
            manifest=[{"forecast":str(path),"forecast_sha256":digest,"settlement":str(settled),"settlement_sha256":sd}]
            rows=load_pairs(manifest)
            report=report_shadow(rows)["populations"]["LOCAL_UNAUTHENTICATED"]["by_discipline"]["ATTELE"]
            self.assertEqual(report["settled_quinte_races"],1)
            self.assertAlmostEqual(s["metrics"]["UNIFORM"]["brier_p5"],(5/7)*(2/7))
            self.assertIsNotNone(s["metrics"]["RIC_REDUCED"]["brier_q"])
            self.assertIsNone(s["metrics"]["RIC_FULL"]["brier_p5"])
            with self.assertRaises(ValueError): load_pairs(manifest+manifest)
            with self.assertRaises(ValueError): load_pairs([dict(manifest[0],forecast_sha256="0"*64)])

    def test_short_arrival_scores_q_not_conditional_p5(self):
        pre,post,result=quint_capture()
        f=freeze_shadow(pre,1,1,clock=lambda:START-timedelta(minutes=10))
        result["payload"]["ordreArrivee"]=[[1],[2],[3],[4]]
        result["payload"]["incidents"]=[{"type":"DISQUALIFIE","numeroParticipants":[5,6,7]},
                                       {"type":"NON_PARTANT","numeroParticipants":[8]}]
        result["provenance"]["payload_sha256"]=sha_json(result["payload"])
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"f.json"
            digest=write_once(path,f)
            s=settle(path,digest,participants_reader=lambda *a:post,result_reader=lambda *a:result,
                     clock=lambda:START+timedelta(minutes=20))
            self.assertIsNone(s["official"]["actual_top5"])
            self.assertIsNone(s["metrics"]["UNIFORM"]["brier_p5"])
            self.assertIsNotNone(s["metrics"]["RIC_REDUCED"]["brier_q"])

    def test_cycle_is_idempotent_and_settles_automatically(self):
        from scripts.shadow_cycle import cycle
        pre,post,result=quint_capture()
        current=[START-timedelta(minutes=10)]
        readers=dict(clock=lambda:current[0],programme_reader=lambda *a:pre["snapshots"][0],
                     participants_reader=lambda *a:pre["snapshots"][1] if current[0]<START else post,
                     result_reader=lambda *a:result)
        with tempfile.TemporaryDirectory() as d:
            first=cycle("2026-02-01",d,archive_required=False,**readers)
            self.assertIn("FROZEN_SHADOW",[r["status"] for r in first["entries"]])
            second=cycle("2026-02-01",d,archive_required=False,**readers)
            self.assertIn("ALREADY_FROZEN",[r["status"] for r in second["entries"]])
            current[0]=START+timedelta(minutes=20)
            closed=cycle("2026-02-01",d,archive_required=False,**readers)
            self.assertIn("SETTLED_SHADOW",[r["status"] for r in closed["entries"]])
            self.assertEqual(len(list(Path(d).rglob("forecast.json"))),1)
            self.assertEqual(len(list(Path(d).rglob("settlement.json"))),1)
        with tempfile.TemporaryDirectory() as d:
            late=cycle("2026-02-01",d,archive_required=False,**readers)
            self.assertIn("MISSED_PRE_START",[r["status"] for r in late["entries"]])
            self.assertEqual(len(list(Path(d).rglob("forecast.json"))),0)

    def test_plat_uniform_only_and_ordinary_rejected(self):
        pre,_,_=quint_capture("PLAT")
        clock=lambda:START-timedelta(minutes=10)
        f=freeze_shadow(pre,1,1,clock=clock)
        self.assertEqual(f["discipline"],"PLAT")
        self.assertIsNone(f["modules"]["MUSIC"]["p5"])
        self.assertIsNotNone(f["modules"]["UNIFORM"]["p5"])
        with self.assertRaises(ValueError):
            freeze_guarded(pre,1,1,clock=clock)
        pre,_,_=capture()
        with self.assertRaises(ValueError):
            freeze_shadow(pre,1,1,clock=clock)


if __name__=="__main__":
    unittest.main()
