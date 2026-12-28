import json
from pathlib import Path
import unittest

from pydantic import ValidationError

from app.ric_holdout import HoldoutArchive, MODELS, run_holdout
from app.ric_label_holdout import LabelArchive, exchangeable_probabilities, label_holdout

DATA = Path(__file__).resolve().parents[1] / "data/research"


def inputs():
    return tuple(json.loads((DATA / f"handicap_{k}_2014_2026.json").read_text())
                 for k in ("risk", "labels"))


def evaluate(raw=None):
    h, l = inputs() if raw is None else raw
    return label_holdout(HoldoutArchive.model_validate(h), LabelArchive.model_validate(l))


class HandicapHoldoutTests(unittest.TestCase):
    def test_archive_and_result(self):
        h, _ = inputs()
        r = run_holdout(HoldoutArchive.model_validate(h))
        self.assertEqual((r["archive_races"],r["archive_starters"],r["archive_nonclassified"]),(26,444,75))
        self.assertEqual((r["overall"]["races"],r["overall"]["starters"],r["overall"]["actual_nonclassified"]),(12,201,31))
        self.assertEqual(r["families"]["GRAND_HANDICAP_DEAUVILLE"]["training_nonclassified"],0)
        self.assertAlmostEqual(r["overall"]["models"]["ric_mean_shift"]["log_loss"],.9802180477614736)
        self.assertEqual(r["promotion"],"NONE")

    def test_label_scores_and_mass(self):
        r = evaluate()
        self.assertEqual((r["archive_races"],r["archive_starts"]),(26,444))
        self.assertEqual((r["overall"]["races"],r["overall"]["starts"]),(12,201))
        self.assertEqual(r["validation"],"EXCHANGEABLE_REFERENCE_ONLY")
        self.assertEqual(r["promotion"],"NONE")
        self.assertAlmostEqual(r["overall"]["models"]["pooled_binomial"]["p5"]["brier"],.2092151197194721)
        for row in r["races"]:
            for m in MODELS:
                p = row["probabilities"][m]
                self.assertLessEqual(row["starters"]*p["p5"],5+1e-10)
                self.assertLessEqual(p["q"]+p["p5"],1+1e-10)
                self.assertGreater(p["q"],0)

    def test_short_arrival_exact_mass(self):
        self.assertEqual(exchangeable_probabilities([0,0,0,1]),{"q":1.,"p5":0.})
        p = exchangeable_probabilities([.25,0,0,0,0,0,.75])
        self.assertAlmostEqual(p["q"],.75)
        self.assertAlmostEqual(p["p5"],1.25/6)
        for d in ([],[1.],[-.1,1.1],[.5,.6],[float("nan"),1.]):
            with self.assertRaises(ValueError):
                exchangeable_probabilities(d)

    def test_holdout_labels_and_counts_cannot_change_predictions(self):
        data = inputs()
        before = evaluate(data)
        for risk, labels in zip(data[0]["races"], data[1]["races"]):
            if risk["race_date"] >= "2021":
                # Flip the target counts and reassign ranks; training unchanged.
                n = risk["starters"]
                risk["nonclassified"] = n-risk["nonclassified"]
                for i, r in enumerate(labels["runners"]):
                    r["rank"] = i+1 if i < n-risk["nonclassified"] else None
        after = evaluate(data)
        for a,b in zip(before["races"],after["races"]):
            self.assertEqual(a["training_sha256"],b["training_sha256"])
            self.assertEqual(a["probabilities"],b["probabilities"])
        self.assertNotEqual(before["overall"],after["overall"])

    def test_wrong_labels_rejected(self):
        for issue in ("duplicate", "rank_gap", "missing", "market", "missing_race",
                      "wrong_count", "np_overlap", "wrong_id", "unknown_rank"):
            h,l = inputs()
            row = l["races"][0]
            if issue == "duplicate":
                row["runners"][0]["number"] = row["runners"][1]["number"]
            elif issue == "rank_gap":
                row["runners"][0]["rank"] = 60
            elif issue == "missing":
                row["runners"].pop()
            elif issue == "market":
                row["runners"][0]["odds"] = 2
            elif issue == "missing_race":
                l["races"].pop()
            elif issue == "wrong_count":
                h["races"][0]["nonclassified"] = 1
            elif issue == "np_overlap":
                row["nonstarters"].append(row["runners"][0]["number"])
            elif issue == "wrong_id":
                row["race_id"] = "unknown"
            elif issue == "unknown_rank":
                del row["runners"][0]["rank"]
            with self.subTest(issue=issue), self.assertRaises((ValueError, ValidationError)):
                evaluate((h,l))

    def test_swapped_family_rejected(self):
        h,_ = inputs()
        h["races"][0]["discipline"] = "STEEPLE"
        with self.assertRaises(ValidationError):
            HoldoutArchive.model_validate(h)
