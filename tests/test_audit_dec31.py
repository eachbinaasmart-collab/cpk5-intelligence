"""Regression cases for the 30/12 audit. Synthetic fixtures, not live proof."""
import tempfile
import unittest
from pathlib import Path
from datetime import timedelta

from app.pmu_archive_reader import sha_json
from app.sporting_foundation import course_context
from app.shadow_calibration import fixed_cutoff, prior_fit, report_shadow, load_pairs
from scripts.live_pilot import freeze_shadow, settle, write_once
from test_shadow_population import example, module
from test_shadow_research import quint_capture
from test_sporting_pipeline import START


class AuditDec31(unittest.TestCase):
    def test_grade_exclusion_is_not_grade_and_start_not_inferred(self):
        c={"conditions":"Course C Pour juments de 5 ans, n'ayant pas été placées de Groupe I."}
        self.assertEqual(course_context(c).grade,"COURSE_C")
        self.assertEqual(course_context(c).start,"INCONNU")
        self.assertIsNone(course_context({"conditions":"Pour les chevaux non placés de Groupe I"}).grade)
        self.assertIsNone(course_context({"conditions":"Course C / Groupe II"}).grade)

    def test_fixed_cutoff_stable_and_auth_only(self):
        rows=[example(i,trusted=True,training=True) for i in range(30)]
        args=dict(discipline="ATTELE",model="M",model_version="v1",observed=START)
        self.assertIsNone(fixed_cutoff(rows[:-1]+[example(99,trusted=False,training=True)],**args))
        cutoff=fixed_cutoff(rows,**args)
        self.assertIsNotNone(cutoff)
        self.assertEqual(fixed_cutoff(rows+[example(1,trusted=True)],**dict(args,observed=START+timedelta(days=2))),cutoff)
        fit=prior_fit(rows,discipline="ATTELE",model="M",model_version="v1",cutoff=cutoff,target_race_id="future-block")
        fit["protocol"]="FIXED_CHRONOLOGICAL_BLOCK"
        report=report_shadow(rows+[example(i,trusted=True,fit=fit) for i in range(1,61)])
        self.assertTrue(module(report,"D1_AUTHENTICATED")["validation_milestone_met"])
        self.assertEqual(module(report,"D1_AUTHENTICATED")["top5_hits_distribution"]["5"],90)

    def test_late_nonstarter_kept_separate_and_no_q_penalty(self):
        pre,post,result=quint_capture()
        f=freeze_shadow(pre,1,1,clock=lambda:START-timedelta(minutes=10))
        next(p for p in post["payload"]["participants"] if p["numPmu"]==6)["statut"]="NON_PARTANT"
        result["payload"]["ordreArrivee"]=[[1],[3],[2],[5],[4]]
        result["payload"]["incidents"].append({"type":"NON_PARTANT","numeroParticipants":[6]})
        for raw in (post,result):
            raw["provenance"]["payload_sha256"]=sha_json(raw["payload"])
        with tempfile.TemporaryDirectory() as d:
            fp=Path(d)/"f.json";sp=Path(d)/"s.json"
            fs=write_once(fp,f)
            s=settle(fp,fs,participants_reader=lambda *a:post,result_reader=lambda *a:result,
                     clock=lambda:START+timedelta(minutes=20))
            self.assertEqual(s["official"]["late_nonstarters"],[6])
            self.assertEqual(s["official"]["incident_count"],1)
            ss=write_once(sp,s)
            rows=load_pairs([dict(forecast=str(fp),forecast_sha256=fs,settlement=str(sp),settlement_sha256=ss)])
            pop=report_shadow(rows)["populations"]["LOCAL_UNAUTHENTICATED"]
            self.assertEqual(pop["roster_modified_races"],1)
            self.assertFalse(pop["by_discipline"])
            self.assertEqual(pop["by_discipline_roster_modified"]["ATTELE"]["settled_quinte_races"],1)
            self.assertIsNotNone(f["modules"]["RIC_REDUCED"].get("joint_candidate"))
            next(p for p in post["payload"]["participants"] if p["numPmu"]==6)["idCheval"]="UNKNOWN"
            post["provenance"]["payload_sha256"]=sha_json(post["payload"])
            with self.assertRaises(ValueError):
                settle(fp,fs,participants_reader=lambda *a:post,result_reader=lambda *a:result,
                       clock=lambda:START+timedelta(minutes=20))
