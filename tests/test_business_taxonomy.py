"""The gold standard must not inherit the parser's blind spots."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from app.annotation_schema import (EVENT_TYPES, TAXONOMY_VERSION, TAXONOMY_SHA256,
                                   taxonomy_manifest, validate_gold_event)
from app.blind_annotation import worksheet, agree, arbitrate
from app.chronology_evaluation import evaluate_partition, _canonical_sha256


class BusinessTaxonomyTests(unittest.TestCase):
    def setUp(self):
        self.race="2026-12-31/R1/C6"
        self.plan={"schema":"cpk5-chronology-split-v1","training":[{"race_id":"2026-12-19/R1/C8"}],
                   "validation":[{"race_id":self.race,"expected_comments":2,"quinte_status":"QUINTE_PLUS","programme_evidence":{"hasEParis":True,"paris":[{"typePari":"E_QUINTE_PLUS"}]}}]}
        self.texts={"1":"A été dépassé à mi-ligne droite","2":"Est parti en retrait"}
        self.ids=[dict(id=k,race_id=self.race,horse_number=int(k),horse_name="TEST "+k,source="SYNTHETIC",
                       is_comment=True,text_sha256=hashlib.sha256(t.encode()).hexdigest())
                  for k,t in self.texts.items()]
        self.events=[dict(start=0,end=len(self.texts["1"]),kind="POSITION_CHANGE",value="OVERTAKEN",
                          polarity="AFFIRMED",phase="MID_HOME_STRAIGHT",line=None),
                     dict(start=0,end=len(self.texts["2"]),kind="POSITION",value="STARTED_BEHIND",
                          polarity="AFFIRMED",phase="DEPARTURE",line=None)]

    def test_frozen_taxonomy_includes_all_historical_gold_and_is_not_generated(self):
        self.assertEqual(TAXONOMY_SHA256,"cf2d9b30f2129e0aca226c0b8f84e865c430bd3e12bdf56fed2f93fed7590d32")
        path=Path(__file__).resolve().parents[1]/"data/research/chronology_provisional_audit.json"
        old=json.loads(path.read_text())
        def collect(value):
            if isinstance(value,dict):
                if "kind" in value and "value" in value:yield (value["kind"],value["value"])
                for item in value.values():yield from collect(item)
            elif isinstance(value,list):
                for item in value:yield from collect(item)
        self.assertTrue(set(collect(old))<=EVENT_TYPES)
        with patch("app.qualitative_chronology.V5_COMPILED",[]),patch("app.qualitative_chronology.V5_STAGES",{}):
            self.assertIn(("POSITION_CHANGE","OVERTAKEN"),EVENT_TYPES)
            self.assertIn(("POSITION","STARTED_BEHIND"),EVENT_TYPES)
            self.assertEqual(_canonical_sha256(taxonomy_manifest()),TAXONOMY_SHA256)
            for e in self.events:validate_gold_event(e,horse_name="TEST 1",roster_names=["TEST 1","TEST 2"])

    def test_blind_review_keeps_unsupported_events_and_rejects_taxonomy_edits(self):
        a,b=[worksheet(self.plan,self.ids,self.texts,n) for n in ("A","B")]
        for review in (a,b):
            for row,e in zip(review["labels"],self.events):row.update(review_status="REVIEWED",gold=[e])
        with patch("app.chronology_evaluation.extract_chronology",side_effect=AssertionError("No predictions in review")):
            self.assertEqual(agree(self.plan,self.ids,self.texts,a,b)["exact_row_agreement"],2)
            for bad in ("taxonomy","taxonomy_version","taxonomy_sha256"):
                changed=copy.deepcopy(b);changed.pop(bad)
                with self.assertRaises(ValueError):agree(self.plan,self.ids,self.texts,a,changed)
            changed=copy.deepcopy(b);changed["taxonomy"]["event_types"]["POSITION_CHANGE"].remove("OVERTAKEN")
            with self.assertRaises(ValueError):agree(self.plan,self.ids,self.texts,a,changed)
            resolution={"reviewer_id":"C","reviewer_type":"QUALIFIED_HUMAN","qualification":"synthetic fixture",
                        "reviewed_without_model_output":True,"labels":[]}
            with self.assertRaises(ValueError):arbitrate(self.plan,self.ids,self.texts,a,b,resolution)
            resolution["labels"]=[dict(id=k,review_status="REVIEWED",gold=[e],reason="synthetic review")
                                  for k,e in zip(self.texts,self.events)]
            ref=arbitrate(self.plan,self.ids,self.texts,a,b,resolution)
            self.assertEqual(ref["taxonomy_sha256"],TAXONOMY_SHA256)
            self.assertEqual([l["gold"][0]["value"] for l in ref["labels"]],["OVERTAKEN","STARTED_BEHIND"])

    def test_unsupported_events_count_as_false_negatives_in_approved_evaluation(self):
        labels=[dict(row,annotation_status="INDEPENDENT_REVIEWED",gold=[event])
                for row,event in zip(self.ids,self.events)]
        ref={"schema":"cpk5-chronology-validation-reference-v1","plan_sha256":_canonical_sha256(self.plan),
             "taxonomy_version":TAXONOMY_VERSION,"taxonomy_sha256":TAXONOMY_SHA256,"labels":labels}
        ref["human_review"]={"reviewer_id":"synthetic","reviewer_type":"QUALIFIED_HUMAN","qualification":"synthetic fixture",
                             "reviewed_without_model_output":True,"reviewed_rows":len(labels),"reasons_sha256":"0"*64}
        rows=[dict(label,text=self.texts[label["id"]]) for label in labels]
        with tempfile.TemporaryDirectory() as d:
            trust=Path(d)/"synthetic-trust.json"
            trust.write_text(json.dumps({"schema":"cpk5-chronology-validation-trust-v1",
                "plan_sha256":_canonical_sha256(self.plan),"approved_reference_sha256":_canonical_sha256(ref)}))
            with patch("app.chronology_evaluation._TRUST_FILE",trust):
                report=evaluate_partition(self.plan,rows,split="validation",reference_manifest=ref)
                self.assertEqual((report["strict_tp"],report["strict_fn"],report["strict_recall"]),(0,2,0))
                for value in ("OVERTAKEN","STARTED_BEHIND"):
                    self.assertEqual(report["by_event_value"][value]["fn"],1)
                    self.assertEqual(report["by_event_value"][value]["recall"],0)
                # Even a digest matching an obsolete taxonomy cannot bypass the gate.
                obsolete=dict(ref,taxonomy_sha256="0"*64)
                trust.write_text(json.dumps({"schema":"cpk5-chronology-validation-trust-v1",
                    "plan_sha256":_canonical_sha256(self.plan),"approved_reference_sha256":_canonical_sha256(obsolete)}))
                with self.assertRaises(ValueError):
                    evaluate_partition(self.plan,rows,split="validation",reference_manifest=obsolete)
