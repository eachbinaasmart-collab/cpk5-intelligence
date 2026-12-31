import copy
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from app.pmu_archive_reader import sha_json
from app.race_learning import repeated_errors, candidate_review
from app.shadow_calibration import load_pairs
from scripts.live_pilot import freeze_shadow, settle, write_once
from test_shadow_integrity import MemoryD1
from test_shadow_research import quint_capture
from test_sporting_pipeline import START


class RaceLearningTests(unittest.TestCase):
    def test_d1_replay_and_missing_dynamics(self):
        pre, after, result = quint_capture()
        for p in after["payload"]["participants"]:
            if p["numPmu"] == 1:
                p["commentaireApresCourse"] = "Commentaire synthétique de test"
        after["provenance"]["payload_sha256"] = sha_json(after["payload"])
        db=MemoryD1(pre["snapshots"]+[after,result])
        frozen=START-timedelta(minutes=10)
        f=freeze_shadow(pre,1,1,archive_refs=db.refs[:2],clock=lambda:frozen)
        plan=f["race_reasoning"]
        self.assertTrue(all(x["probabilities"] is None for x in plan["scenarios"].values()))
        self.assertEqual(set(plan["runners"]),set(f["modules"]["UNIFORM"]["p5"]))
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"f.json"; digest=write_once(path,f)
            s=settle(path,digest,participants_reader=lambda *_:after,result_reader=lambda *_:result,
                     clock=lambda:START+timedelta(minutes=20))
            s["archive_refs"]=db.refs[2:]
            review=s["race_review"]
            self.assertEqual(review["observations"]["1"]["official_comment_raw"],"Commentaire synthétique de test")
            self.assertIsNone(review["observations"]["1"]["final_acceleration"])
            self.assertTrue(all(e["cause"] is None for e in review["errors"]))
            self.assertFalse(any(e["module"]=="UNIFORM" for e in review["errors"]))
            db.commitment=dict(race_date=f["race_date"],meeting=1,race=1,forecast_sha256=digest,
                               scheduled_start=f["scheduled_start"],created_at=(frozen+timedelta(seconds=1)).isoformat())
            def verify(body, name):
                sp=Path(root)/name; sd=write_once(sp,body)
                db.settlement_commitment=dict(forecast_sha256=digest,settlement_sha256=sd,
                                              created_at=(START+timedelta(minutes=21)).isoformat())
                return load_pairs([dict(forecast=str(path),forecast_sha256=digest,settlement=str(sp),
                                        settlement_sha256=sd)],archive_reader=db)
            self.assertTrue(verify(s,"s.json")[0]["d1_verified"])
            altered=copy.deepcopy(s)
            altered["race_review"]["observations"]["1"]["final_acceleration"]="INVENTED"
            with self.assertRaises(ValueError):verify(altered,"bad.json")

    def test_recurrence_counts_races_and_blocks_future(self):
        context={"discipline":"ATTELE","start":"AUTOSTART","grade":"A","gain_band":[35000,245000]}
        err={"module":"MUSIC","version":"v1","direction":"OVERESTIMATED","observed_incident":None}
        def row(i,ctx=context,verified=True,at=START-timedelta(days=1)):
            return {"f":{"race_id":str(i)},"s":{"race_review":{"version":"cpk5-race-process-v1",
                 "context":ctx,"roster_modified":False,"top5_unique":True,"errors":[err,err]}},
                 "d1_verified":verified,"available":at,"forecast_sha256":"a"*64,"settlement_sha256":"b"*64}
        self.assertEqual(repeated_errors([row(1),row(2),row(3,at=START),row(4,verified=False),
                                           row(5,ctx=dict(context,grade=None))],cutoff=START),[])
        result=repeated_errors([row(1),row(2),row(3)],cutoff=START)
        self.assertEqual(result[0]["independent_races"],3)
        self.assertEqual(result[0]["pattern"],"CAUSE_UNKNOWN")
        with self.assertRaises(ValueError):repeated_errors([row(1),row(1)],cutoff=START)

    def test_candidate_never_auto_promotes(self):
        a={"common_brier":.2,"common_mean_hits":2,"common_5_of_5":1,"coverage":1}
        b=dict(a,common_brier=.19,common_mean_hits=2.1)
        report={"common_verified_scored":59,"modules":{"old":a,"new":b},
                "paired_deltas":{"new":{"old":{"brier_delta_ci95":[-.02,-.001],"hits_delta_ci95":[.01,.2]}}}}
        self.assertEqual(candidate_review(report,baseline="old",candidate="new"),"WAITING_INDEPENDENT_SAMPLE")
        report["common_verified_scored"]=60
        self.assertEqual(candidate_review(report,baseline="old",candidate="new"),"CANDIDATE_FOR_STATISTICAL_REVIEW_NOT_PROMOTION")
        b["coverage"]=.9
        self.assertEqual(candidate_review(report,baseline="old",candidate="new"),"KEEP_BASELINE")
