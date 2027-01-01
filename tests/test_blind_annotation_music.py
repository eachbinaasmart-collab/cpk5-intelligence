import copy
import hashlib
import unittest
from app.blind_annotation import worksheet,agree,arbitrate
from app.sporting_engine import music_diagnostic,music_features
class Tests(unittest.TestCase):
    def test_music(self):
        for value,status,count in [(None,"ABSENT",None),(" ","ABSENT",None),({}, "INVALID_FORMAT",None),
                                   ("1a?","INVALID_FORMAT",None),("1a2m3a","INSUFFICIENT_ATTELE",2),
                                   ("1a2a3a4a5a","SUFFICIENT",5)]:
            r=music_diagnostic(value)
            self.assertEqual((r["status"],r["attele_runs"]),(status,count))
            self.assertEqual(music_features(value) is not None,status=="SUFFICIENT")
    def test_blind(self):
        race="2026-12-31/R1/C6";plan={"schema":"cpk5-chronology-split-v1","training":[{"race_id":"2026-12-19/R1/C8"}],"validation":[{"race_id":race,"expected_comments":1}]}
        texts={"1":"A bien terminé"}
        ids=[dict(id="1",race_id=race,horse_number=1,horse_name="TEST",source="PMU",is_comment=True,text_sha256=hashlib.sha256(texts["1"].encode()).hexdigest())]
        a,b=[worksheet(plan,ids,texts,n) for n in ("A","B")]
        with self.assertRaises(ValueError):agree(plan,ids,texts,a,b)
        for r in (a,b):r["labels"][0].update(review_status="REVIEWED",gold=[])
        self.assertEqual(agree(plan,ids,texts,a,b)["exact_row_agreement"],1)
        with self.assertRaises(ValueError):agree(plan,ids,texts,a,a)
        b["labels"][0]["gold"]=[dict(start=0,end=len(texts["1"]),kind="FINISH_BEHAVIOR",value="FINISHED_WELL",polarity="AFFIRMED",phase="FINISH",line=None)]
        self.assertEqual(agree(plan,ids,texts,a,b)["disagreement_ids"],["1"])
        resolution={"reviewer_id":"C","reviewer_type":"QUALIFIED_HUMAN","qualification":"synthetic fixture","reviewed_without_model_output":True,"labels":[]}
        with self.assertRaises(ValueError):arbitrate(plan,ids,texts,a,b,resolution)
        resolution["labels"]=[dict(id="1",review_status="REVIEWED",gold=[],reason="Reviewed")]
        self.assertEqual(arbitrate(plan,ids,texts,a,b,resolution)["labels"][0]["gold"],[])

    def test_history_cutoff_identity_and_no_retroactive_imputation(self):
        from datetime import datetime,timedelta,timezone
        from types import SimpleNamespace as S
        from unittest.mock import patch
        from app.music_history import reconstruct_history
        start=datetime(2027,1,2,14,15,tzinfo=timezone.utc)
        cutoff=start-timedelta(minutes=20)
        past=start-timedelta(days=10)
        target=S(scheduled_start=start,captured_at=cutoff,roster=((1,"stable-1","PARTANT"),(2,"stable-2","PARTANT")))
        hist=S(race_id="historical",scheduled_start=past,roster=((3,"stable-1","PARTANT"),(1,"unrelated","PARTANT")))
        def snap(i,when):
            return S(created_at=when,fetched_at=when,ref=S(payload_sha256=str(i)*64),payload={"ordreArrivee":[[3],[1]],"incidents":[]})
        snapshots={n:snap(n,past) for n in range(1,5)}
        reader=S(read=lambda ref:snapshots[ref])
        with patch("app.music_history.prepare_pre_race",return_value=hist),patch("app.music_history.reconcile_official",return_value={"result_at":past}):
            res=reconstruct_history(target,[(1,2,3,4),(1,2,3,4)],reader=reader,cutoff=cutoff)
            self.assertEqual(res["verified_races"],1)
            self.assertEqual(res["rejected"],1)
            self.assertEqual([r["verified_starts"] for r in res["runners"]],[1,0])
            self.assertFalse(res["runners"][0]["complete_history"])
            snapshots[3]=snap(3,cutoff+timedelta(seconds=1))
            self.assertEqual(reconstruct_history(target,[(1,2,3,4)],reader=reader,cutoff=cutoff)["verified_races"],0)

    def test_preflight_rejects_post_start_and_classifies_all(self):
        from datetime import datetime,timedelta,timezone
        from scripts.music_preflight import inspect_day
        start=datetime(2027,1,2,14,15,tzinfo=timezone.utc);now=start-timedelta(minutes=30)
        c={"numOrdre":4,"discipline":"ATTELE","statut":"PROGRAMMEE","heureDepart":int(start.timestamp()*1000),
           "nombreDeclaresPartants":2,"paris":[{"typePari":"E_QUINTE_PLUS"}]}
        p={"payload":{"programme":{"reunions":[{"numOfficiel":1,"courses":[c]}]}},
           "provenance":{"fetched_at":now.isoformat(),"payload_sha256":"a"*64}}
        horses={"payload":{"participants":[{"numPmu":1,"nom":"A","idCheval":"a","statut":"PARTANT","musique":"1a2a3a4a5a"},
                    {"numPmu":2,"nom":"B","idCheval":"b","statut":"PARTANT","musique":None}]},
                "provenance":{"fetched_at":now.isoformat(),"payload_sha256":"b"*64}}
        kwargs={"programme_reader":lambda _:p,"participants_reader":lambda *_:horses}
        r=inspect_day("2027-01-02",clock=lambda:now,**kwargs)
        self.assertEqual(r["counts"],{"SUFFICIENT":1,"ABSENT":1})
        with self.assertRaises(ValueError):inspect_day("2027-01-02",clock=lambda:start,**kwargs)
        horses["payload"]["participants"][1]["ordreArrivee"]=1
        with self.assertRaises(ValueError):inspect_day("2027-01-02",clock=lambda:now,**kwargs)

    def test_impossible_gold_rejected_before_agreement_and_arbitration(self):
        from unittest.mock import patch
        race="2026-12-31/R1/C6";other="2026-12-12/R1/C8"
        plan={"schema":"cpk5-chronology-split-v1","training":[{"race_id":"2026-12-19/R1/C8"}],
              "validation":[{"race_id":race,"expected_comments":2},{"race_id":other,"expected_comments":1}]}
        texts={"1":"A suivi RIVAL","2":"A bien terminé","3":"A bien terminé"}
        ids=[dict(id=key,race_id=rid,horse_number=n,horse_name=name,source="PMU",is_comment=True,
                  text_sha256=hashlib.sha256(texts[key].encode()).hexdigest())
             for key,rid,n,name in (("1",race,1,"SUJET"),("2",race,2,"RIVAL"),("3",other,1,"AUTRE"))]
        a,b=[worksheet(plan,ids,texts,n) for n in ("A","B")]
        for review in (a,b):
            for row in review["labels"]:row.update(review_status="REVIEWED",gold=[])
        good=dict(start=0,end=len(texts["1"]),kind="POSITION_CHANGE",value="FOLLOWED_RIVAL",
                  polarity="AFFIRMED",phase=None,line=None,rival_name="RIVAL")
        a["labels"][0]["gold"]=[good]
        b["labels"][0]["gold"]=[good]
        with patch("app.chronology_evaluation.extract_chronology",side_effect=AssertionError("Blind review must not predict")):
            self.assertEqual(agree(plan,ids,texts,a,b)["exact_row_agreement"],3)
            # Even two identical forged labels must fail before any agreement.
            for k,v in (("kind","INVENTED"),("value","FINISHED_WELL"),("phase","INVENTED"),
                        ("polarity","MAYBE"),("line",True),("line",9),("rival_name","GHOST"),
                        ("rival_name","AUTRE"),("rival_name","SUJET"),("rival_name","rival")):
                forged=dict(good,**{k:v})
                left,right=copy.deepcopy(a),copy.deepcopy(b)
                for r in (left,right):r["labels"][0]["gold"]=[forged]
                with self.subTest(k=k,v=v),self.assertRaises(ValueError):agree(plan,ids,texts,left,right)
                # Valid differing reviews cannot launder invalid labels via arbitration.
                right=copy.deepcopy(b);right["labels"][0]["gold"]=[]
                resolution={"reviewer_id":"C","reviewer_type":"QUALIFIED_HUMAN","qualification":"synthetic fixture","reviewed_without_model_output":True,"labels":[dict(id="1",review_status="REVIEWED",gold=[forged],reason="review")]}
                with self.subTest(arbitration=k,v=v),self.assertRaises(ValueError):arbitrate(plan,ids,texts,a,right,resolution)
            # A valid semantic label can have a polarity not covered by grammar.
            for r in (a,b):r["labels"][0]["gold"]=[dict(good,polarity="NEGATED")]
            self.assertEqual(agree(plan,ids,texts,a,b)["exact_row_agreement"],3)

    def test_missing_d1_snapshot_isolated_with_sanitized_rejection(self):
        from datetime import datetime,timedelta,timezone
        from types import SimpleNamespace as S
        from unittest.mock import patch
        from app.music_history import reconstruct_history
        from app.pmu_archive import PMUArchiveError
        from app.pmu_archive_reader import SnapshotRef
        start=datetime(2027,1,2,14,15,tzinfo=timezone.utc);cutoff=start-timedelta(minutes=20)
        past=start-timedelta(days=10)
        target=S(scheduled_start=start,captured_at=cutoff,roster=((1,"stable-1","PARTANT"),))
        def refs(day):
            return tuple(SnapshotRef(f"PRIVATE-{day}-{i}",day,kind,None if i==0 else 1,None if i==0 else 2,
                                     past.isoformat(),"a"*64)
                         for i,kind in enumerate(("programme","participants","participants","result")))
        first,second=refs("2026-12-22"),refs("2026-12-23")
        def read(ref):
            if ref==first[2]:raise PMUArchiveError("Private diagnostic not publishable")
            return S(created_at=past,fetched_at=past,ref=ref,payload={"ordreArrivee":[[3]],"incidents":[]})
        hist=S(race_id="2026-12-23/R1/C2",scheduled_start=past,roster=((3,"stable-1","PARTANT"),))
        with patch("app.music_history.prepare_pre_race",return_value=hist),patch("app.music_history.reconcile_official",return_value={"result_at":past}):
            res=reconstruct_history(target,[first,second],reader=S(read=read),cutoff=cutoff)
            self.assertEqual((res["attempted"],res["rejected"],res["verified_races"]),(2,1,1))
            self.assertEqual(res["rejections"],[{"attempt":1,"race_id":"2026-12-22/R1/C2","stage":"POST_PARTICIPANTS","reason":"D1_ARCHIVE_UNAVAILABLE"}])
            self.assertEqual(res["runners"][0]["verified_starts"],1)
            self.assertFalse(res["complete_history"])
            self.assertNotIn("PRIVATE-",str(res));self.assertNotIn("Private diagnostic",str(res))
            limited=reconstruct_history(target,[first,second],reader=S(read=read),cutoff=cutoff,max_races=1)
            self.assertTrue(limited["budget_truncated"])
            self.assertEqual(limited["verified_races"],0)

class SemanticAgreementTests(unittest.TestCase):
    def test_multiset_and_human_review_even_when_agreed(self):
        r="2026-12-31/R1/C6"
        plan={"schema":"cpk5-chronology-split-v1","training":[{"race_id":"2026-12-19/R1/C8"}],
              "validation":[{"race_id":r,"expected_comments":2,"quinte_status":"QUINTE_PLUS",
                "programme_evidence":{"hasEParis":True,"paris":[{"typePari":"E_QUINTE_PLUS"}]}}]}
        texts={"1":"A bien terminé puis a bien terminé","2":"A bien terminé"}
        ids=[dict(id=k,race_id=r,horse_number=int(k),horse_name="TEST "+k,source="SYNTHETIC",is_comment=True,
                  text_sha256=hashlib.sha256(t.encode()).hexdigest()) for k,t in texts.items()]
        a,b=[worksheet(plan,ids,texts,n) for n in ("A","B")]
        e=dict(start=0,end=14,kind="FINISH_BEHAVIOR",value="FINISHED_WELL",polarity="AFFIRMED",phase="FINISH",line=None)
        for w in (a,b):
            for row in w["labels"]:row.update(review_status="REVIEWED",gold=[e])
        b["labels"][0]["gold"]=[dict(e,start=2)]
        result=agree(plan,ids,texts,a,b)["by_population"]["QUINTE_PLUS"]
        self.assertEqual(result["offsets_only_ids"],["1"])
        self.assertEqual(result["semantic"]["positive_agreement_f1"],1)
        a["labels"][0]["gold"].append(dict(e,start=20,end=len(texts["1"])))
        result=agree(plan,ids,texts,a,b)["by_population"]["QUINTE_PLUS"]
        self.assertEqual(result["semantic_disagreement_ids"],["1"])
        self.assertEqual(result["semantic"]["first_only"],1)
        human={"reviewer_id":"C","reviewer_type":"QUALIFIED_HUMAN","qualification":"synthetic fixture",
               "reviewed_without_model_output":True,"labels":[dict(id="1",review_status="REVIEWED",gold=[e],reason="reviewed")]}
        with self.assertRaises(ValueError):arbitrate(plan,ids,texts,a,b,human)
        human["labels"].append(dict(id="2",review_status="REVIEWED",gold=[],reason="human rejects both"))
        ref=arbitrate(plan,ids,texts,a,b,human)
        self.assertEqual(ref["human_review"]["reviewed_rows"],2)
        self.assertEqual(ref["labels"][1]["gold"],[])
        with self.assertRaises(ValueError):arbitrate(plan,ids,texts,a,b,dict(human,reviewer_type="AI"))
