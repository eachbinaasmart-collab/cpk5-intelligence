import copy
import json
from pathlib import Path

import unittest
from pydantic import ValidationError

from app.ric_holdout import HoldoutArchive, MODELS, forecasts, run_holdout
from app.ric_risk import RaceContext

DATA = Path(__file__).resolve().parents[1] / "data/research/vincennes_risk_2014_2026.json"


def raw():
    return json.loads(DATA.read_text(encoding="utf-8"))


def evaluate(data=None):
    return run_holdout(HoldoutArchive.model_validate(raw() if data is None else data))


class HoldoutTests(unittest.TestCase):
    def test_reviewed_archive_and_fixed_holdout(self):
        r = evaluate()
        assert (r["archive_races"], r["archive_starters"], r["archive_nonclassified"]) == (26, 454, 96)
        assert (r["overall"]["races"], r["overall"]["starters"], r["overall"]["actual_nonclassified"]) == (12, 211, 44)
        assert r["promotion"] == "NONE"
        self.assertAlmostEqual(r["overall"]["models"]["pooled_binomial"]["log_loss"], 1.8657435148772958)
        for family in r["families"].values():
            assert family["training_races"] == 7
            assert family["races"] == 6
            assert all(int(x[-4:]) <= 2020 for x in family["training_ids"])
        for row in r["races"]:
            assert row["date"] >= "2021-01-01"
            assert row["training_sha256"] == r["families"][row["family"]]["training_sha256"]
            for m in MODELS:
                d = row["models"][m]["distribution"]
                assert len(d) == row["starters"]+1
                self.assertAlmostEqual(sum(d), 1)
                assert min(d) >= 0


    def test_holdout_outcomes_cannot_change_any_forecast(self):
        data = raw()
        initial = evaluate(data)
        for r in data["races"]:
            if r["race_date"] >= "2021-01-01":
                r["nonclassified"] = r["starters"]-r["nonclassified"]
        changed = evaluate(data)
        for p, q in zip(initial["races"], changed["races"]):
            assert p["training_sha256"] == q["training_sha256"]
            for m in MODELS:
                assert p["models"][m]["distribution"] == q["models"][m]["distribution"]
        assert initial["overall"]["actual_nonclassified"] != changed["overall"]["actual_nonclassified"]


    def test_manifest_rejects_incomplete_or_invalid_cohort(self):
        for issue in ("missing", "duplicate", "wrong_discipline", "market", "mixed_origin", "wrong_distance"):
            with self.subTest(issue=issue):
                data = raw()
                if issue == "missing":
                    data["races"].pop()
                elif issue == "duplicate":
                    data["races"].append(copy.deepcopy(data["races"][0]))
                elif issue == "wrong_discipline":
                    data["races"][0]["discipline"] = "MONTE"
                elif issue == "market":
                    data["races"][0]["odds"] = 4
                elif issue == "mixed_origin":
                    data["races"][0]["source_kind"] = "SYNTHETIC"
                else:
                    data["races"][0]["distance_m"] = 2850
                with self.assertRaises(ValidationError):
                    HoldoutArchive.model_validate(data)


    def test_exclusions_and_minimum_train_count(self):
        data = raw()
        excluded = [r for r in data["races"] if r["race_family"] == "PRIX_AMERIQUE" and r["race_date"][:4] in ("2014", "2015", "2016")]
        data["races"] = [r for r in data["races"] if r not in excluded]
        data["exclusions"] = [{"race_family": r["race_family"], "year": int(r["race_date"][:4]),
                               "reason": "Synthetic exclusion for test", "sources": r["sources"]} for r in excluded]
        result = evaluate(data)
        assert result["families"]["PRIX_AMERIQUE"]["status"] == "INSUFFICIENT_TRAINING"
        assert result["overall"]["races"] == 6


    def test_direct_forecast_refuses_holdout_training(self):
        archive = HoldoutArchive.model_validate(raw())
        rows = [r for r in archive.races if r.race_family == "PRIX_AMERIQUE"]
        target = RaceContext.model_validate(rows[-1].model_dump(include=set(RaceContext.model_fields)))
        with self.assertRaisesRegex(ValueError, "frozen"):
            forecasts(rows[1:-1], target, rows[-1].starters)


class AuteuilHoldoutTests(unittest.TestCase):
    def data(self):
        return json.loads(DATA.with_name("auteuil_risk_2014_2026.json").read_text(encoding="utf-8"))

    def test_archive_and_frozen_results(self):
        r=run_holdout(HoldoutArchive.model_validate(self.data()))
        self.assertEqual(r["design"],"AUTEUIL_OBSTACLE")
        self.assertEqual((r["archive_races"],r["archive_starters"],r["archive_nonclassified"]),(25,324,91))
        self.assertEqual((r["overall"]["races"],r["overall"]["starters"],r["overall"]["actual_nonclassified"]),(12,150,42))
        self.assertEqual(r["families"]["GRAND_STEEPLE_PARIS"]["training_races"],7)
        self.assertEqual(r["families"]["GRANDE_COURSE_HAIES_AUTEUIL"]["training_races"],6)
        self.assertEqual(len(r["exclusions"]),1)
        self.assertEqual(r["exclusions"][0]["year"],2014)
        self.assertAlmostEqual(r["overall"]["models"]["pooled_binomial"]["log_loss"],1.7182,places=4)
        self.assertGreater(r["overall"]["models"]["ric_historical_mixture"]["log_loss"],r["overall"]["models"]["pooled_binomial"]["log_loss"])

    def test_no_leakage_from_holdout_outcomes(self):
        data=self.data()
        before=run_holdout(HoldoutArchive.model_validate(data))
        for r in data["races"]:
            if r["race_date"] >= "2021":
                r["nonclassified"]=r["starters"]-r["nonclassified"]
        after=run_holdout(HoldoutArchive.model_validate(data))
        for a,b in zip(before["races"],after["races"]):
            self.assertEqual(a["training_sha256"],b["training_sha256"])
            for m in MODELS:
                self.assertEqual(a["models"][m]["distribution"],b["models"][m]["distribution"])

    def test_manifest_is_not_interchangeable(self):
        for key,value in (("discipline","HAIES"),("distance_m",6100),("track","PAU"),
                          ("race_date","2014-10-18")):
            data=self.data()
            data["races"][0][key]=value
            with self.assertRaises(ValidationError):
                HoldoutArchive.model_validate(data)
        data=self.data()
        del data["exclusions"][:]
        with self.assertRaises(ValidationError):
            HoldoutArchive.model_validate(data)
        data=self.data()
        data["design"]="VINCENNES_TROT"
        with self.assertRaises(ValidationError):
            HoldoutArchive.model_validate(data)
