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
        programme,participants=pre["snapshots"]
        programme["payload"]["programme"]["reunions"][0]["courses"][0]["typeDepart"]="AUTOSTART"
        for p in participants["payload"]["participants"]:
            p["placeCorde"]=p["numPmu"]
            p["deferre"]="FERRE" if p["numPmu"]==1 else "UNKNOWN_TEST"
        for raw in (programme,participants):
            raw["provenance"]["payload_sha256"]=sha_json(raw["payload"])
        for p in after["payload"]["participants"]:
            if p["numPmu"] == 1:
                p["commentaireApresCourse"] = {"texte":"A pris la tête en bas de la descente, a reculé sur une troisième ligne en montée, puis a bien terminé.", "source":"DATAHIPPIQUE"}
            elif p["numPmu"] == 2:
                p["commentaireApresCourse"] = "Commentaire ancien format"
            elif p["numPmu"] == 3:
                p["commentaireApresCourse"] = {"texte":42,"source":[]}
        after["provenance"]["payload_sha256"] = sha_json(after["payload"])
        db=MemoryD1(pre["snapshots"]+[after,result])
        frozen=START-timedelta(minutes=10)
        f=freeze_shadow(pre,1,1,archive_refs=db.refs[:2],clock=lambda:frozen)
        plan=f["race_reasoning"]
        self.assertTrue(all(x["probabilities"] is None for x in plan["scenarios"].values()))
        self.assertEqual(set(plan["runners"]),set(f["modules"]["UNIFORM"]["p5"]))
        self.assertEqual(plan["declared_features"]["1"],{"shoeing":"FERRE","autostart_slot_declared":1})
        self.assertIsNone(plan["declared_features"]["2"]["shoeing"])
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"f.json"; digest=write_once(path,f)
            s=settle(path,digest,participants_reader=lambda *_:after,result_reader=lambda *_:result,
                     clock=lambda:START+timedelta(minutes=20))
            s["archive_refs"]=db.refs[2:]
            review=s["race_review"]
            self.assertEqual(review["observations"]["1"]["official_comment_raw"],
                             "A pris la tête en bas de la descente, a reculé sur une troisième ligne en montée, puis a bien terminé.")
            timeline=review["observations"]["1"]["comment_chronology"]
            self.assertEqual([e["value"] for e in timeline["events"]],["TOOK_LEAD","MOVED_BACK","FINISHED_WELL"])
            self.assertEqual(timeline["events"][1]["line"],3)
            self.assertEqual(timeline["source"],"DATAHIPPIQUE")
            self.assertIsNone(review["observations"]["1"]["intermediate_positions"])
            self.assertEqual(review["observations"]["1"]["official_comment_source"],"DATAHIPPIQUE")
            self.assertEqual(review["observations"]["1"]["comment_evidence_kind"],"QUALITATIVE_COMMENT")
            self.assertEqual(review["observations"]["2"]["official_comment_raw"],"Commentaire ancien format")
            self.assertIsNone(review["observations"]["2"]["official_comment_source"])
            self.assertIsNone(review["observations"]["3"]["official_comment_raw"])
            self.assertIsNone(review["observations"]["3"]["official_comment_source"])
            self.assertIsNone(review["observations"]["1"]["final_acceleration"])
            self.assertIsNone(review["observations"]["1"]["pace"])
            self.assertIsNone(review["observations"]["1"]["elapsed_ms"])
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
            altered=copy.deepcopy(s)
            altered["race_review"]["observations"]["1"]["official_comment_source"]="INVENTED"
            with self.assertRaises(ValueError):verify(altered,"bad-source.json")
            altered=copy.deepcopy(s)
            altered["race_review"]["observations"]["1"]["comment_chronology"]["events"][0]["evidence"]["text"]="FAKE"
            with self.assertRaises(ValueError):verify(altered,"bad-span.json")

    def test_feature_residuals_with_controls_and_cutoff(self):
        context={"discipline":"ATTELE","start":"AUTOSTART","grade":"A","gain_band":[35000,245000]}
        nums=list(map(str,range(1,7)))
        ps=[.9,.9,.9,.9,.8,.6]
        y=[1,1,1,1,0,1]
        def row(i,ctx=context,verified=True,at=START-timedelta(days=1)):
            runners={n:{"MUSIC":{"p5":p,"version":"v1","basis":"RAW_CONDITIONAL"}} for n,p in zip(nums,ps)}
            features={n:{"shoeing":"FERRE" if n in ("1","5") else "DEFERRE_ANTERIEURS",
                         "autostart_slot_declared":None} for n in nums}
            obs={n:{"model_residuals":{"MUSIC":{"p5_observed_minus_expected":a-p}}}
                 for n,p,a in zip(nums,ps,y)}
            errs=[{"number":5,"module":"MUSIC","direction":"OVERESTIMATED"},
                  {"number":6,"module":"MUSIC","direction":"UNDERESTIMATED"}]
            return {"f":{"race_id":str(i),"modules":{"MUSIC":{}},
                         "race_reasoning":{"version":"cpk5-race-process-v2","runners":runners,
                                           "declared_features":features}},
                    "s":{"race_review":{"version":"cpk5-race-process-v2","context":ctx,
                       "roster_modified":False,"top5_unique":True,"errors":errs,"observations":obs}},
                    "d1_verified":verified,"available":at,"forecast_sha256":"a"*64,"settlement_sha256":"b"*64}
        rows=[row(1),row(2),row(3,at=START),row(4,verified=False),row(5,ctx=dict(context,grade=None))]
        result=repeated_errors(rows,cutoff=START)
        ferro=next(r for r in result if r["level"]=="FERRE")
        self.assertEqual(ferro["matched_races"],2)
        self.assertEqual(ferro["status"],"INSUFFICIENT_MATCHED_RACES")
        rows.append(row(6))
        ferro=next(r for r in repeated_errors(rows,cutoff=START) if r["level"]=="FERRE")
        self.assertEqual(ferro["matched_races"],3)
        self.assertEqual(ferro["group"]["starts"],6)
        self.assertEqual(ferro["group"]["without_selection_error"],3)
        self.assertAlmostEqual(ferro["group"]["mean_residual"],-.35)
        self.assertAlmostEqual(ferro["other_known_levels"]["mean_residual"],.175)
        self.assertAlmostEqual(ferro["equal_race_mean_residual_delta"],-.525)
        self.assertEqual(ferro["cause"],"UNKNOWN")
        self.assertEqual(ferro["negative_races"],3)
        self.assertEqual(ferro["status"],"FEATURE_ASSOCIATION_FOR_PARALLEL_TEST_ONLY")
        for band in ([None,245000],[35000,None]):
            open_rows=[row(i,ctx=dict(context,gain_band=band)) for i in range(3)]
            out=repeated_errors(open_rows,cutoff=START)
            self.assertEqual(next(r for r in out if r["level"]=="FERRE")["matched_races"],3)
        for band in (None,[None,None],[35000,35000],[False,245000]):
            self.assertEqual(repeated_errors([row(1,ctx=dict(context,gain_band=band))],cutoff=START),[])
        # Different limits must not be pooled.
        self.assertTrue(all(r["matched_races"]==1 for r in repeated_errors([
            row(1,ctx=dict(context,gain_band=[None,245000])),
            row(2,ctx=dict(context,gain_band=[35000,None]))],cutoff=START)))
        with self.assertRaises(ValueError):repeated_errors([row(1),row(1)],cutoff=START)

    def test_legacy_frozen_reasoning_stays_readable(self):
        from app.race_learning import freeze_reasoning, LEGACY_VERSION
        from scripts.live_pilot import prepare_capture
        pre,after,result=quint_capture()
        frozen=START-timedelta(minutes=10)
        f=freeze_shadow(pre,1,1,clock=lambda:frozen)
        prepared,programme,_=prepare_capture(pre,1,1,frozen,shadow=True)
        f["race_reasoning"]=freeze_reasoning(prepared,programme,f["modules"],version=LEGACY_VERSION)
        self.assertNotIn("declared_features",f["race_reasoning"])
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"f.json"; digest=write_once(path,f)
            s=settle(path,digest,participants_reader=lambda *_:after,result_reader=lambda *_:result,
                    clock=lambda:START+timedelta(minutes=20))
            self.assertEqual(s["race_review"]["version"],LEGACY_VERSION)
            self.assertNotIn("proximity_profile",s["race_review"])
    def test_comment_normalization_fails_closed(self):
        from app.race_learning import normalize_pmu_comment
        for value in (None, 42, [], {"texte":[],"source":42}, " "):
            self.assertEqual(normalize_pmu_comment(value),(None,None))
        self.assertEqual(normalize_pmu_comment({"texte":"  texte  ","source":"DATAHIPPIQUE"}),
                         ("  texte  ","DATAHIPPIQUE"))
        self.assertEqual(normalize_pmu_comment({"texte":"texte"}),("texte",None))

    def test_v2_object_comment_not_retroactively_inserted(self):
        from app.race_learning import freeze_reasoning, FEATURE_VERSION
        from scripts.live_pilot import prepare_capture
        pre,after,result=quint_capture()
        after["payload"]["participants"][0]["commentaireApresCourse"]={"texte":"test","source":"DATAHIPPIQUE"}
        after["provenance"]["payload_sha256"]=sha_json(after["payload"])
        frozen=START-timedelta(minutes=10)
        f=freeze_shadow(pre,1,1,clock=lambda:frozen)
        prepared,programme,_=prepare_capture(pre,1,1,frozen,shadow=True)
        f["race_reasoning"]=freeze_reasoning(prepared,programme,f["modules"],version=FEATURE_VERSION)
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"f.json"; digest=write_once(path,f)
            s=settle(path,digest,participants_reader=lambda *_:after,result_reader=lambda *_:result,
                    clock=lambda:START+timedelta(minutes=20))
            obs=s["race_review"]["observations"]["1"]
            self.assertIsNone(obs["official_comment_raw"])
            self.assertNotIn("official_comment_source",obs)
            self.assertIn("proximity_profile",s["race_review"])

    def test_v3_comment_no_retroactive_chronology(self):
        from app.race_learning import freeze_reasoning, COMMENT_VERSION
        from scripts.live_pilot import prepare_capture
        pre,after,result=quint_capture()
        after["payload"]["participants"][0]["commentaireApresCourse"]={"texte":"A bien terminé","source":"DATAHIPPIQUE"}
        after["provenance"]["payload_sha256"]=sha_json(after["payload"])
        frozen=START-timedelta(minutes=10)
        f=freeze_shadow(pre,1,1,clock=lambda:frozen)
        prepared,programme,_=prepare_capture(pre,1,1,frozen,shadow=True)
        f["race_reasoning"]=freeze_reasoning(prepared,programme,f["modules"],version=COMMENT_VERSION)
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"f.json"; digest=write_once(path,f)
            s=settle(path,digest,participants_reader=lambda *_:after,result_reader=lambda *_:result,
                    clock=lambda:START+timedelta(minutes=20))
            obs=s["race_review"]["observations"]["1"]
            self.assertEqual(obs["official_comment_source"],"DATAHIPPIQUE")
            self.assertEqual(obs["comment_interpretation"],"NOT_PARSED")
            self.assertNotIn("comment_chronology",obs)

    def test_v4_chronology_is_reproducible(self):
        from app.race_learning import freeze_reasoning, CHRONOLOGY_VERSION
        from scripts.live_pilot import prepare_capture
        pre,after,result=quint_capture()
        after["payload"]["participants"][0]["commentaireApresCourse"]={"texte":"Relégué sur une troisième ligne","source":"DATAHIPPIQUE"}
        after["provenance"]["payload_sha256"]=sha_json(after["payload"])
        frozen=START-timedelta(minutes=10)
        f=freeze_shadow(pre,1,1,clock=lambda:frozen)
        prepared,programme,_=prepare_capture(pre,1,1,frozen,shadow=True)
        f["race_reasoning"]=freeze_reasoning(prepared,programme,f["modules"],version=CHRONOLOGY_VERSION)
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"f.json"; digest=write_once(path,f)
            s=settle(path,digest,participants_reader=lambda *_:after,result_reader=lambda *_:result,
                    clock=lambda:START+timedelta(minutes=20))
            obs=s["race_review"]["observations"]["1"]
            self.assertEqual(obs["comment_chronology"]["version"],"cpk5-comment-chronology-v1")
            self.assertEqual(obs["comment_chronology"]["events"],[])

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

    def test_v6_frozen_forecast_never_uses_v4_comment_grammar(self):
        from app.race_learning import freeze_reasoning, CHRONOLOGY_V6, VERSION
        from scripts.live_pilot import prepare_capture
        pre,after,result=quint_capture()
        after["payload"]["participants"][0]["commentaireApresCourse"]={
            "texte":"A progressé sans abri","source":"DATAHIPPIQUE"}
        after["provenance"]["payload_sha256"]=sha_json(after["payload"])
        frozen=START-timedelta(minutes=10)
        old=freeze_shadow(pre,1,1,clock=lambda:frozen)
        prepared,programme,_=prepare_capture(pre,1,1,frozen,shadow=True)
        old["race_reasoning"]=freeze_reasoning(prepared,programme,old["modules"],version=CHRONOLOGY_V6)
        new=copy.deepcopy(old)
        new["race_reasoning"]=freeze_reasoning(prepared,programme,new["modules"],version=VERSION)
        with tempfile.TemporaryDirectory() as root:
            for name,f,expected,grammar in (("old",old,[],"cpk5-comment-chronology-v3"),
                ("new",new,["EFFORT_WITHOUT_COVER"],"cpk5-comment-chronology-v5")):
                path=Path(root)/(name+".json"); digest=write_once(path,f)
                s=settle(path,digest,participants_reader=lambda *_:after,result_reader=lambda *_:result,
                         clock=lambda:START+timedelta(minutes=20))
                obs=s["race_review"]["observations"]["1"]
                self.assertEqual(obs["comment_chronology"]["version"],grammar)
                self.assertEqual([e["value"] for e in obs["comment_chronology"]["events"]],expected)
                self.assertIsNone(obs["pace"])
                self.assertIsNone(obs["final_acceleration"])

    def test_v7_replays_without_v5_rival_enrichment(self):
        from app.race_learning import freeze_reasoning, CHRONOLOGY_V7, VERSION
        from scripts.live_pilot import prepare_capture
        pre,after,result=quint_capture()
        peers=after["payload"]["participants"]
        peers[1]["nom"]="ALPHA"
        pre["snapshots"][1]["payload"]["participants"][1]["nom"]="ALPHA"
        pre["snapshots"][1]["provenance"]["payload_sha256"]=sha_json(pre["snapshots"][1]["payload"])
        peers[0]["commentaireApresCourse"]={"texte":"A progressé à l'abri de "+peers[1]["nom"].upper(),"source":"DATAHIPPIQUE"}
        after["provenance"]["payload_sha256"]=sha_json(after["payload"])
        frozen=START-timedelta(minutes=10)
        old=freeze_shadow(pre,1,1,clock=lambda:frozen)
        prepared,programme,_=prepare_capture(pre,1,1,frozen,shadow=True)
        with tempfile.TemporaryDirectory() as root:
            for version,expected in ((CHRONOLOGY_V7,[]),(VERSION,["EFFORT_WITH_COVER"])):
                f=copy.deepcopy(old)
                f["race_reasoning"]=freeze_reasoning(prepared,programme,f["modules"],version=version)
                path=Path(root)/(version+".json");digest=write_once(path,f)
                s=settle(path,digest,participants_reader=lambda *_:after,result_reader=lambda *_:result,
                         clock=lambda:START+timedelta(minutes=20))
                events=s["race_review"]["observations"]["1"]["comment_chronology"]["events"]
                self.assertEqual([e["value"] for e in events],expected)
                if events:self.assertEqual(events[0]["rival_name"],peers[1]["nom"])
