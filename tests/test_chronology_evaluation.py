import unittest
from app.chronology_evaluation import evaluate_annotations
from app.qualitative_chronology import extract_chronology, LEGACY_VERSION
from app.annotation_schema import TAXONOMY_VERSION, TAXONOMY_SHA256

class EvaluationTests(unittest.TestCase):
    def test_strict_and_coverage_are_distinct(self):
        # Short real formulation (PMU R1C8 19/12/2026, user-raised case).
        text="Rabattu en tête en bas de la descente, puis relégué sur une troisième ligne dans la montée"
        first=text.index(",");second=text.index("puis")
        gold=[dict(start=0,end=first,kind="POSITION",value="TOOK_LEAD",polarity="AFFIRMED",phase="BOTTOM_OF_DESCENT",line=None),
              dict(start=second,end=len(text),kind="POSITION_CHANGE",value="MOVED_BACK",polarity="AFFIRMED",phase="ASCENT",line=3)]
        row=dict(id="real-short-excerpt",text=text,gold=gold)
        self.assertEqual(evaluate_annotations([row],version=LEGACY_VERSION)["comments_with_events"],0)
        new=evaluate_annotations([row])
        self.assertEqual((new["strict_tp"],new["strict_fp"],new["strict_fn"]),(2,0,0))
        mismatch=dict(row,gold=[dict(gold[0],phase=None),gold[1]])
        result=evaluate_annotations([mismatch])
        self.assertEqual(result["comment_coverage"],1)
        self.assertEqual(result["strict_precision"],.5)
        self.assertEqual(result["strict_recall"],.5)

    def test_no_label_requires_explicit_gold(self):
        row={"id":"a","text":"A bien terminé.","gold":[]}
        self.assertEqual(evaluate_annotations([row])["strict_fp"],1)
        with self.assertRaises(KeyError):evaluate_annotations([dict(id="b",text="test")])
        with self.assertRaises(ValueError):evaluate_annotations([row,row])

    def test_manifest_exact_hash_no_substitution(self):
        import hashlib
        from app.chronology_evaluation import bind_manifest
        manifest={"schema":"cpk5-chronology-annotation-manifest-v1","labels":[
            {"id":"x","text_sha256":hashlib.sha256(b"abc").hexdigest(),"gold":[]}]}
        self.assertEqual(bind_manifest(manifest,{"x":"abc"})[0]["text"],"abc")
        with self.assertRaises(ValueError):bind_manifest(manifest,{"x":"abd"})
        with self.assertRaises(ValueError):bind_manifest(manifest,{})
    def test_ambiguity_negation_and_legacy(self):
        for text in ("Il aurait été relégué sur une troisième ligne",
                     "Un rival a progressé, puis relégué sur une troisième ligne",
                     "n'a pas été relégué sur une troisième ligne"):
            self.assertEqual(extract_chronology(text)["events"],[])
        self.assertEqual(extract_chronology("n'a pu s'exprimer dans la ligne droite")["events"][0]["polarity"],"NEGATED")

class PartitionTests(unittest.TestCase):
    def test_no_race_leakage_and_per_type_metrics(self):
        from app.chronology_evaluation import validate_race_partitions,evaluate_partition
        a="2026-12-27/R1/C4";b="2026-12-31/R1/C6"
        plan={"schema":"cpk5-chronology-split-v1","training":[{"race_id":a}],
              "validation":[{"race_id":b,"expected_comments":2,"quinte_status":"QUINTE_PLUS","programme_evidence":{"hasEParis":True,"paris":[{"typePari":"E_QUINTE_PLUS"}]}}]}
        self.assertEqual(validate_race_partitions(plan)[b],"validation")
        with self.assertRaises(ValueError):validate_race_partitions(dict(plan,validation=[{"race_id":a}]))
        text="A bien terminé"
        row={"id":"1","race_id":a,"text":text,"gold":[dict(start=0,end=len(text),
                    kind="FINISH_BEHAVIOR",value="FINISHED_WELL",polarity="AFFIRMED",phase="FINISH",line=None)]}
        report=evaluate_partition(plan,[row],split="training")
        self.assertEqual(report["by_event_kind"]["FINISH_BEHAVIOR"]["precision"],1)
        self.assertEqual(report["by_event_value"]["FINISHED_WELL"]["recall"],1)
        with self.assertRaises(ValueError):evaluate_partition(plan,[row],split="validation")
        val=dict(row,race_id=b)
        with self.assertRaises(ValueError):evaluate_partition(plan,[val],split="validation")
        val["annotation_status"]="INDEPENDENT_REVIEWED"
        with self.assertRaises(ValueError):evaluate_partition(plan,[val],split="validation")
        with self.assertRaises(ValueError):
            evaluate_partition(plan,[val,dict(val,id="2")],split="validation")

    def test_reject_thirty_fictitious_comments_with_review_status(self):
        import json
        from pathlib import Path
        from app.chronology_evaluation import evaluate_partition
        plan=json.loads((Path(__file__).resolve().parents[1]/"data/research/chronology_split_v1.json").read_text())
        text="A bien terminé"
        gold=[dict(start=0,end=len(text),kind="FINISH_BEHAVIOR",value="FINISHED_WELL",
                   polarity="AFFIRMED",phase="FINISH",line=None)]
        rows=[dict(id=str(i),race_id=r["race_id"],text=text,gold=gold,
                   annotation_status="INDEPENDENT_REVIEWED")
              for r in plan["validation"] for i in range(1,16)]
        self.assertEqual(len(rows),30)
        with self.assertRaises(ValueError):
            evaluate_partition(plan,rows,split="validation")

    def test_pinned_reference_only_and_exact_roster_text_gold(self):
        # Synthetic trust root only inside this test; never approve a fake
        # reference in the actual repository.
        import hashlib,json,tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app.chronology_evaluation import evaluate_partition,_canonical_sha256
        a="2026-12-27/R1/C4";b="2026-12-31/R1/C6"
        plan={"schema":"cpk5-chronology-split-v1","training":[{"race_id":a}],
              "validation":[{"race_id":b,"expected_comments":2,"quinte_status":"QUINTE_PLUS","programme_evidence":{"hasEParis":True,"paris":[{"typePari":"E_QUINTE_PLUS"}]}}]}
        text="A bien terminé"
        gold=[dict(start=0,end=len(text),kind="FINISH_BEHAVIOR",value="FINISHED_WELL",
                   polarity="AFFIRMED",phase="FINISH",line=None)]
        labels=[dict(id=f"{b}/{i}",race_id=b,horse_number=i,horse_name=f"TEST {i}",
                     source="DATAHIPPIQUE",text_sha256=hashlib.sha256(text.encode()).hexdigest(),
                     is_comment=True,annotation_status="INDEPENDENT_REVIEWED",gold=gold)
                for i in (1,2)]
        rows=[dict(label,text=text) for label in labels]
        reference={"schema":"cpk5-chronology-validation-reference-v1",
                   "plan_sha256":_canonical_sha256(plan),"labels":labels,
                   "taxonomy_version":TAXONOMY_VERSION,"taxonomy_sha256":TAXONOMY_SHA256}
        reference["human_review"]={"reviewer_id":"synthetic","reviewer_type":"QUALIFIED_HUMAN","qualification":"synthetic fixture",
                                   "reviewed_without_model_output":True,"reviewed_rows":len(labels),"reasons_sha256":"0"*64}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"trust.json"
            root.write_text(json.dumps({"schema":"cpk5-chronology-validation-trust-v1",
                "plan_sha256":_canonical_sha256(plan),
                "approved_reference_sha256":_canonical_sha256(reference)}))
            with patch("app.chronology_evaluation._TRUST_FILE",root):
                result=evaluate_partition(plan,rows,split="validation",reference_manifest=reference)
                self.assertEqual(result["strict_tp"],2)
                self.assertEqual(result["validation_status"],"APPROVED_REFERENCE_MATCHED")
                self.assertEqual(result["semantic_tp"],2)
                missing=dict(reference);missing.pop("human_review")
                for bad in (missing,dict(reference,human_review=dict(reference["human_review"],reviewed_rows=1))):
                    original=root.read_text()
                    trust_payload=json.loads(original);trust_payload["approved_reference_sha256"]=_canonical_sha256(bad)
                    root.write_text(json.dumps(trust_payload))
                    with patch("app.chronology_evaluation.evaluate_annotations") as scorer:
                        with self.assertRaises(ValueError):evaluate_partition(plan,rows,split="validation",reference_manifest=bad)
                        scorer.assert_not_called()
                    root.write_text(original)

                self.assertEqual(result["validation_reference_sha256"],_canonical_sha256(reference))
                cases=[
                    [dict(rows[0],horse_number=99),rows[1]],
                    [dict(rows[0],horse_name="OTHER HORSE"),rows[1]],
                    [dict(rows[0],source="OTHER SOURCE"),rows[1]],
                    [dict(rows[0],text="invented"),rows[1]],
                    [dict(rows[0],text_sha256="0"*64),rows[1]],
                    [dict(rows[0],gold=[]),rows[1]],
                    [dict(rows[0],is_comment=False),rows[1]],
                    [rows[0],dict(rows[0],id="other")],
                    [rows[0]],
                ]
                for case in cases:
                    with self.subTest(case=case),self.assertRaises(ValueError):
                        evaluate_partition(plan,case,split="validation",reference_manifest=reference)
                forged=dict(reference,labels=[dict(labels[0],gold=[]),labels[1]])
                with self.assertRaises(ValueError):
                    evaluate_partition(plan,rows,split="validation",reference_manifest=forged)
                with self.assertRaises(ValueError):
                    evaluate_partition(dict(plan,validation=[{"race_id":b,"expected_comments":1,"quinte_status":"QUINTE_PLUS","programme_evidence":{"hasEParis":True,"paris":[{"typePari":"E_QUINTE_PLUS"}]}}]),
                                       rows[:1],split="validation",reference_manifest=reference)

    def test_caller_cannot_approve_own_thirty_row_reference(self):
        import hashlib,json
        from pathlib import Path
        from unittest.mock import patch
        from app.chronology_evaluation import evaluate_partition,_canonical_sha256
        plan=json.loads((Path(__file__).resolve().parents[1]/"data/research/chronology_split_v1.json").read_text())
        text="A bien terminé"
        gold=[dict(start=0,end=len(text),kind="FINISH_BEHAVIOR",value="FINISHED_WELL",
                   polarity="AFFIRMED",phase="FINISH",line=None)]
        labels=[dict(id=f"{r['race_id']}/{i}",race_id=r["race_id"],horse_number=i,
                     horse_name=f"FAKE {i}",source="DATAHIPPIQUE",
                     text_sha256=hashlib.sha256(text.encode()).hexdigest(),
                     is_comment=True,annotation_status="INDEPENDENT_REVIEWED",gold=gold)
                for r in plan["validation"] for i in range(1,16)]
        forged={"schema":"cpk5-chronology-validation-reference-v1",
                "plan_sha256":_canonical_sha256(plan),"labels":labels,
                   "taxonomy_version":TAXONOMY_VERSION,"taxonomy_sha256":TAXONOMY_SHA256}
        rows=[dict(label,text=text) for label in labels]
        with patch("app.chronology_evaluation.evaluate_annotations") as scorer:
            with self.assertRaises(ValueError):
                evaluate_partition(plan,rows,split="validation",reference_manifest=forged)
            scorer.assert_not_called()

    def test_rival_identity_is_scored_and_rosters_are_race_local(self):
        from app.chronology_evaluation import evaluate_annotations
        from app.qualitative_chronology import extract_chronology
        text="A progressé à l'abri d'ALPHA"
        e=extract_chronology(text,horse_name="BETA",roster_names=["BETA","ALPHA"])["events"][0]
        gold={**e,**e["evidence"]}
        row={"id":"B","race_id":"R1","horse_name":"BETA","text":text,"gold":[gold]}
        peer={"id":"A","race_id":"R1","horse_name":"ALPHA","text":"","gold":[],"is_comment":False}
        self.assertEqual(evaluate_annotations([row,peer])["strict_tp"],1)
        self.assertEqual(evaluate_annotations([row,dict(peer,race_id="R2")])["strict_tp"],0)
        altered=dict(row,gold=[dict(gold,rival_name="GAMMA")])
        r=evaluate_annotations([altered,peer])
        self.assertEqual((r["strict_tp"],r["strict_fp"],r["strict_fn"]),(0,1,1))

    def test_approved_digest_cannot_bypass_label_schema(self):
        import hashlib,json,tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app.chronology_evaluation import evaluate_partition,_canonical_sha256
        race="2026-12-31/R1/C6"
        plan={"schema":"cpk5-chronology-split-v1","training":[{"race_id":"2026-12-19/R1/C8"}],
              "validation":[{"race_id":race,"expected_comments":1,"quinte_status":"QUINTE_PLUS","programme_evidence":{"hasEParis":True,"paris":[{"typePari":"E_QUINTE_PLUS"}]}}]}
        text="A bien terminé"
        gold=[dict(start=0,end=len(text),kind="FINISH_BEHAVIOR",value="FINISHED_WELL",
                   polarity="AFFIRMED",phase="IMAGINARY",line=None)]
        label=dict(id="1",race_id=race,horse_number=1,horse_name="TEST",source="PMU",
                   text_sha256=hashlib.sha256(text.encode()).hexdigest(),is_comment=True,
                   annotation_status="INDEPENDENT_REVIEWED",gold=gold)
        ref={"schema":"cpk5-chronology-validation-reference-v1","plan_sha256":_canonical_sha256(plan),"labels":[label],
             "taxonomy_version":TAXONOMY_VERSION,"taxonomy_sha256":TAXONOMY_SHA256}
        ref["human_review"]={"reviewer_id":"synthetic","reviewer_type":"QUALIFIED_HUMAN","qualification":"synthetic fixture",
                             "reviewed_without_model_output":True,"reviewed_rows":1,"reasons_sha256":"0"*64}
        with tempfile.TemporaryDirectory() as d:
            trust=Path(d)/"trust.json"
            trust.write_text(json.dumps({"schema":"cpk5-chronology-validation-trust-v1",
                "plan_sha256":_canonical_sha256(plan),"approved_reference_sha256":_canonical_sha256(ref)}))
            with patch("app.chronology_evaluation._TRUST_FILE",trust),patch("app.chronology_evaluation.evaluate_annotations") as scorer:
                with self.assertRaises(ValueError):
                    evaluate_partition(plan,[dict(label,text=text)],split="validation",reference_manifest=ref)
                scorer.assert_not_called()

class PopulationTests(unittest.TestCase):
    def test_official_plan_separates_and_rejects_unknown(self):
        import json,copy
        from pathlib import Path
        from app.chronology_evaluation import validation_populations
        plan=json.loads((Path(__file__).resolve().parents[1]/"data/research/chronology_split_v1.json").read_text())
        self.assertEqual(validation_populations(plan),{"2026-12-31/R1/C6":"QUINTE_PLUS","2026-12-12/R1/C8":"ORDINARY"})
        for status in ("QUINTE_PLUS","UNKNOWN",None):
            altered=copy.deepcopy(plan);altered["validation"][1]["quinte_status"]=status
            with self.assertRaises(ValueError):validation_populations(altered)
        altered=copy.deepcopy(plan);altered["validation"][1].pop("programme_evidence")
        with self.assertRaises(ValueError):validation_populations(altered)

    def test_mixed_reference_never_pools_metrics(self):
        import hashlib,json,tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app.chronology_evaluation import evaluate_partition,_canonical_sha256
        q,o="2026-12-31/R1/C6","2026-12-12/R1/C8"
        plan={"schema":"cpk5-chronology-split-v1","training":[{"race_id":"2026-12-19/R1/C8"}],
              "validation":[{"race_id":r,"expected_comments":1,"quinte_status":status,
                "programme_evidence":{"hasEParis":True,"paris":[{"typePari":kind}]}}
                for r,status,kind in ((q,"QUINTE_PLUS","E_QUINTE_PLUS"),(o,"ORDINARY","E_SUPER_PICK5"))]}
        text="A bien terminé"
        event=dict(start=0,end=len(text),kind="FINISH_BEHAVIOR",value="FINISHED_WELL",
                   polarity="AFFIRMED",phase="FINISH",line=None)
        labels=[dict(id=r,race_id=r,horse_number=1,horse_name="TEST",source="SYNTHETIC",
                     text_sha256=hashlib.sha256(text.encode()).hexdigest(),is_comment=True,
                     annotation_status="INDEPENDENT_REVIEWED",gold=gold)
                for r,gold in ((q,[]),(o,[event]))]
        reference={"schema":"cpk5-chronology-validation-reference-v1","plan_sha256":_canonical_sha256(plan),
                   "labels":labels,"taxonomy_version":TAXONOMY_VERSION,"taxonomy_sha256":TAXONOMY_SHA256}
        rows=[dict(l,text=text) for l in labels]
        reference["human_review"]={"reviewer_id":"synthetic","reviewer_type":"QUALIFIED_HUMAN","qualification":"synthetic fixture",
                                   "reviewed_without_model_output":True,"reviewed_rows":len(labels),"reasons_sha256":"0"*64}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"trust.json"
            root.write_text(json.dumps({"schema":"cpk5-chronology-validation-trust-v1",
                "plan_sha256":_canonical_sha256(plan),"approved_reference_sha256":_canonical_sha256(reference)}))
            with patch("app.chronology_evaluation._TRUST_FILE",root):
                result=evaluate_partition(plan,rows,split="validation",reference_manifest=reference)
                self.assertEqual((result["rows"],result["strict_tp"],result["strict_fp"]),(1,0,1))
                self.assertEqual(result["scope"],"QUINTE_PLUS_ONLY")
                aux=result["auxiliary_ordinary"]
                self.assertEqual((aux["rows"],aux["strict_tp"],aux["strict_fp"]),(1,1,0))
                with self.assertRaises(ValueError):evaluate_partition(plan,rows[:1],split="validation",reference_manifest=reference)
