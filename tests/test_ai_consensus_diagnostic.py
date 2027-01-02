import copy, hashlib, unittest
from app.blind_annotation import worksheet
from app.ai_consensus_diagnostic import compare_three_ai
class Tests(unittest.TestCase):
    def setUp(self):
        race="2026-12-31/R1/C6"
        self.plan={"schema":"cpk5-chronology-split-v1","training":[{"race_id":"2026-12-19/R1/C8"}],
          "validation":[{"race_id":race,"expected_comments":1,"quinte_status":"QUINTE_PLUS",
            "programme_evidence":{"hasEParis":True,"paris":[{"typePari":"E_QUINTE_PLUS"}]}}]}
        t="A bien terminé puis a bien terminé"
        self.texts={"1":t}
        self.ids=[dict(id="1",race_id=race,horse_number=1,horse_name="TEST",source="SYNTHETIC",is_comment=True,text_sha256=hashlib.sha256(t.encode()).hexdigest())]
        e=dict(start=0,end=14,kind="FINISH_BEHAVIOR",value="FINISHED_WELL",polarity="AFFIRMED",phase="FINISH",line=None)
        self.r=[worksheet(self.plan,self.ids,self.texts,n) for n in ("A","B","C")]
        for w in self.r:
            w["review_provenance"]="AI_BLIND_SEPARATE_CONTEXT_NOT_HUMAN_APPROVED"
            w["labels"][0].update(review_status="REVIEWED",gold=[dict(e)])
    def runit(self):return compare_three_ai(self.plan,self.ids,self.texts,self.r)
    def test_unanimous_not_approved(self):
        r=self.runit()
        self.assertIsNone(r["approved_reference_sha256"]);self.assertTrue(r["not_model_performance"])
        self.assertTrue(r["rows"][0]["all_three_exact_agreement"])
        self.assertEqual(r["rows"][0]["candidate_event_support"][0]["majority_count"],1)
        self.assertEqual(r["rows"][0]["human_review_status"],"PENDING")
        self.assertNotIn("gold",r["rows"][0])
    def test_offsets_and_multiplicity(self):
        self.r[1]["labels"][0]["gold"][0]["start"]=2
        self.r[0]["labels"][0]["gold"].append(dict(self.r[0]["labels"][0]["gold"][0],start=20,end=len(self.texts["1"])))
        r=self.runit()["rows"][0]["candidate_event_support"][0]
        self.assertEqual(r["majority_count"],1);self.assertEqual(r["max_count"],2);self.assertTrue(r["requires_review"])
    def test_singleton_unresolved(self):
        for w in self.r[1:]:w["labels"][0]["gold"]=[]
        e=self.runit()["rows"][0]["candidate_event_support"][0]
        self.assertEqual(e["majority_count"],0);self.assertTrue(e["requires_review"])
    def test_missing_duplicate_and_unreviewed_rejected(self):
        for bad in [self.r[:2],[self.r[0],self.r[0],self.r[2]]]:
            with self.assertRaises(ValueError):compare_three_ai(self.plan,self.ids,self.texts,bad)
        self.r[2]["labels"][0]["review_status"]="PENDING"
        with self.assertRaises(ValueError):self.runit()
    def test_mutated_comment_and_provenance_rejected(self):
        self.r[2]["labels"][0]["text_sha256"]="0"*64
        with self.assertRaises(ValueError):self.runit()
        self.r[2]["labels"][0]["text_sha256"]=self.ids[0]["text_sha256"]
        self.r[2]["review_provenance"]="AI_BLIND_HUMAN_APPROVED"
        with self.assertRaises(ValueError):self.runit()
    def test_no_model_invocation(self):
        from unittest.mock import patch
        with patch("app.chronology_evaluation.evaluate_annotations") as scoring:
            self.runit();scoring.assert_not_called()

    def test_majority_span_does_not_erase_third_reviewer_dissent(self):
        self.r[2]["labels"][0]["gold"][0]["start"]=2
        e=self.runit()["rows"][0]["candidate_event_support"][0]
        self.assertEqual(e["majority_count"],1)
        self.assertEqual(e["unanimous_count"],1)
        self.assertTrue(e["requires_targeted_arbitration"])
        self.assertEqual(e["disagreement_reasons"],["EVIDENCE_SPAN_DISSENT"])
        self.assertTrue(e["requires_review"])
    def test_unanimous_still_pending_human_and_no_text_leak(self):
        import json
        r=self.runit()
        e=r["rows"][0]["candidate_event_support"][0]
        self.assertTrue(e["requires_review"]);self.assertFalse(e["requires_targeted_arbitration"])
        self.assertNotIn(self.texts["1"],json.dumps(r,ensure_ascii=False))
        self.assertTrue(r["human_review_required_all_rows"])
        self.assertEqual(r["population_summary"]["QUINTE_PLUS"]["human_review_pending"],1)
