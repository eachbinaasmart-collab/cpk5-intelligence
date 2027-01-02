import json
import unittest
from pathlib import Path

from app.ric_reviewed_result import ReviewedRace, reconcile_reviewed_result

FIXTURE = Path(__file__).parent / "fixtures/suisse_normande_2025_reviewed.json"


def fixture():
    return json.loads(FIXTURE.read_text())


def run(data):
    return reconcile_reviewed_result(ReviewedRace.model_validate(data))


class ReviewedResultTests(unittest.TestCase):
    def test_real_dot_case(self):
        r=run(fixture())
        self.assertEqual(r["actual_starters"],16)
        self.assertEqual(r["status_counts"]["RANKED"],16)
        self.assertEqual(r["nonclassified"],0)
        self.assertEqual(r["observed_q_rate"],0)
        self.assertTrue(r["full_rank_labels_eligible"])
        self.assertEqual([x["number"] for x in sorted(r["labels"],key=lambda x:x["rank"])[10:]],
                         [6,16,15,9,2,4])

    def test_unresolved_missing_not_incident(self):
        d=fixture()
        for row in d["sources"][1]["observations"][10:]:
            row.update(status="UNKNOWN",rank=None)
        r=run(d)
        self.assertEqual(r["status_counts"]["UNKNOWN"],6)
        self.assertEqual(r["confirmed_nonclassified"],0)
        self.assertIsNone(r["nonclassified"])
        self.assertFalse(r["q_labels_eligible"])
        self.assertFalse(r["full_rank_labels_eligible"])

    def test_explicit_unplaced_or_finished_without_rank_not_incident(self):
        d=fixture()
        for s in d["sources"]:
            for i,row in enumerate(s["observations"][10:]):
                row.update(status="UNPLACED" if i<3 else "FINISHED_UNRANKED",rank=None)
        r=run(d)
        self.assertEqual(r["nonclassified"],0)
        self.assertEqual(r["status_counts"]["UNPLACED"],3)
        self.assertEqual(r["status_counts"]["FINISHED_UNRANKED"],3)
        self.assertTrue(r["q_labels_eligible"])
        self.assertFalse(r["full_rank_labels_eligible"])
        self.assertIsNone(r["labels"])

    def test_explicit_incident_and_nonstarter_differ(self):
        d=fixture()
        for s in d["sources"]:
            s["actual_starters"]=15
            s["observations"][-2].update(status="INCIDENT",rank=None,incident="FALL")
            s["observations"][-1].update(status="NONSTARTER",rank=None)
        r=run(d)
        self.assertEqual(r["nonclassified"],1)
        self.assertEqual(r["status_counts"]["NONSTARTER"],1)
        self.assertAlmostEqual(r["observed_q_rate"],1/15)
        self.assertTrue(r["full_rank_labels_eligible"])

    def test_rank_and_incident_conflict(self):
        d=fixture()
        d["sources"][0]["observations"][-1].update(status="INCIDENT",incident="FALL")
        with self.assertRaisesRegex(ValueError,"Contradictory"):
            run(d)

    def test_zero_missing_and_unsupported_admin_sanction_rejected(self):
        for update in ({"rank":0}, {"status":"INCIDENT","rank":None},
                       {"status":"INCIDENT","rank":None,"incident":"ADMINISTRATIVE_LATER"}):
            d=fixture()
            d["sources"][0]["observations"][0].update(update)
            with self.subTest(update=update),self.assertRaises(ValueError):
                run(d)

    def test_sources_must_reconcile_race_and_roster(self):
        for k,v in (("race_id","wrong"),("actual_starters",15),("source_ref",fixture()["sources"][0]["source_ref"])):
            d=fixture()
            d["sources"][1][k]=v
            with self.subTest(k=k),self.assertRaises(ValueError):
                run(d)

    def test_rank_mismatch_rejected(self):
        d=fixture()
        d["sources"][0]["observations"][0]["rank"]=2
        with self.assertRaisesRegex(ValueError,"Contradictory"):
            run(d)
