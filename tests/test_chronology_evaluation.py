import unittest
from app.chronology_evaluation import evaluate_annotations
from app.qualitative_chronology import extract_chronology, LEGACY_VERSION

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
              "validation":[{"race_id":b,"expected_comments":2}]}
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
        result=evaluate_partition(plan,[val,dict(val,id="2")],split="validation")
        self.assertEqual(result["strict_tp"],2)
