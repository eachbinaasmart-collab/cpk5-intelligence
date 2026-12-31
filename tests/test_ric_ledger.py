"""Synthetic fixtures exercise the prospective protocol, not real performance."""
import copy
import json
import sqlite3
import tempfile
import unittest
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from app.pmu_archive_reader import sha_json
from app.ric_engine import VERSION, RICRace, simulate_ric
from app.ric_ledger import RICReview, evaluate_ric
from app.sporting_ledger import SportingLedger, FIXED, summarize
from test_ric import example
from test_sporting_pipeline import fixtures, snapshot, START


def ric_review(prog,pre,*,race_id="2026-02-01/R1/C1"):
    data=example()
    data.update(race_id=race_id,input_kind="DECLARED_EXPERIMENTAL_ESTIMATES")
    return {"race":data,"source_refs":[asdict(prog.ref),asdict(pre.ref)],
            "reviewed_at":pre.created_at+timedelta(minutes=1),
            "parameter_version":"test-synthetic-parameters",
            "parameter_provenance":"Artificial coefficients for fixture verification only."}


class RICLedgerTests(unittest.TestCase):
    def test_freeze_score_without_resimulation_and_paired_report(self):
        prog,pre,post,result,review=fixtures()
        # A synthetic official group equal to the already declared modal group.
        official={**result.payload,"ordreArrivee":[[3],[4],[5],[6],[7],[1]],
                  "incidents":[{"type":"DISQUALIFIE","numeroParticipants":[2]},
                               {"type":"NON_PARTANT","numeroParticipants":[8]}]}
        res,_=snapshot("result",official,result.fetched_at)
        now=[START-timedelta(minutes=5)]
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"prospective.sqlite3"
            ledger=SportingLedger(path,clock=lambda:now[0])
            first=ledger.forecast(prog,pre,review,ric_review=RICReview.model_validate(ric_review(prog,pre)))
            s=first["ric_frozen"]["simulation"]
            self.assertEqual(s["complete_draws"],50_000)
            self.assertEqual(sum(count for _,count in s["group_counts"]),50_000)
            self.assertEqual(first["predictions"][VERSION]["probability_basis"],"CONDITIONAL_ON_FIVE_FINISHERS")
            self.assertAlmostEqual(sum(first["predictions"][VERSION]["p5"].values()),5)
            # Archive cannot be modified through ordinary SQL writes.
            with sqlite3.connect(path) as db:
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("UPDATE forecasts SET payload='{}'")
            now[0]=START+timedelta(minutes=20)
            with patch("app.ric_ledger.simulate_ric",side_effect=AssertionError("No resimulation after result")):
                settled=SportingLedger(path,clock=lambda:now[0]).settle(prog,pre,post,res)
            self.assertEqual(settled["forecast_sha256"],sha_json(first))
            r=settled["metrics"][VERSION]["ric_metrics"]
            self.assertEqual(r["marginal_ticket"]["hits"],3)
            self.assertEqual(r["joint_ticket"]["hits"],5)
            self.assertEqual(r["ef_joint_ticket"]["hits"],5)
            self.assertTrue(r["joint_ticket"]["exact"])
            self.assertEqual(r["actual_group_count"],s["joint_mode"]["observed_draws"])
            self.assertAlmostEqual(r["incident_brier_conditional"],1/7)
            report=ledger.report()["metrics"]
            self.assertEqual(report["paired_comparisons"][f"{FIXED} vs {VERSION}"]["n"],1)
            self.assertEqual(report["models"][VERSION]["ric"]["joint_vs_marginal_paired"]["mean_hits_delta"],2)
            self.assertIsNone(report["paired_comparisons"][f"{FIXED} vs {VERSION}"]["exploratory_brier_delta_ci95"])

    def test_unknown_actual_group_and_ties_at_rank_boundaries(self):
        prog,pre,post,result,review=fixtures()
        payload={**result.payload,"ordreArrivee":[[1,2],[3,4],[5],[6]]}
        res,_=snapshot("result",payload,result.fetched_at)
        now=[START-timedelta(minutes=10)]
        with tempfile.TemporaryDirectory() as folder:
            ledger=SportingLedger(Path(folder)/"test.sqlite3",clock=lambda:now[0])
            first=ledger.forecast(prog,pre,review,ric_review=RICReview.model_validate(ric_review(prog,pre)))
            now[0]=START+timedelta(hours=1)
            settlement=ledger.settle(prog,pre,post,res)
            m=settlement["metrics"][VERSION]["ric_metrics"]
            self.assertEqual(m["actual_group_count"],0)
            self.assertEqual(m["actual_group_probability"],0)
            self.assertGreater(m["actual_group_probability_smoothed"],0)
            self.assertGreater(m["group_log_loss_smoothed"],0)
            self.assertIsNone(m["p1_brier_conditional"])
            self.assertIsNone(m["p3_brier_conditional"])
            self.assertEqual(ledger.report()["metrics"]["models"][VERSION]["ric"]["unseen_actual_groups"],1)
            # Histogram validation must detect a divergent count even without a database.
            tampered=copy.deepcopy(first["ric_frozen"])
            tampered["simulation"]["group_counts"][0][1]+=1
            with self.assertRaises(ValueError):
                evaluate_ric(tampered,first["predictions"][VERSION],set(range(1,8)),[1,2,3,4,5],payload)

    def test_review_mismatch_fails_and_retry_is_atomic(self):
        prog,pre,_,_,review=fixtures()
        now=START-timedelta(minutes=10)
        base=ric_review(prog,pre)
        variants=[]
        d=copy.deepcopy(base);d["race"]["input_kind"]="SYNTHETIC";variants.append(d)
        d=copy.deepcopy(base);d["race"]["race_id"]="another";variants.append(d)
        d=copy.deepcopy(base);d["race"]["runners"][0]["name"]="intruder";variants.append(d)
        d=copy.deepcopy(base);d["source_refs"][0]["snapshot_id"]="other";variants.append(d)
        d=copy.deepcopy(base);d["reviewed_at"]=START;variants.append(d)
        d=copy.deepcopy(base);d["reviewed_at"]=pre.created_at-timedelta(seconds=1);variants.append(d)
        with tempfile.TemporaryDirectory() as folder:
            ledger=SportingLedger(Path(folder)/"test.sqlite3",clock=lambda:now)
            for data in variants:
                with self.subTest(data=data["race"]["race_id"],time=data["reviewed_at"]):
                    with self.assertRaises(ValueError):
                        ledger.forecast(prog,pre,review,ric_review=RICReview.model_validate(data))
            self.assertEqual(ledger.report()["forecast_races"],0)
            record=ledger.forecast(prog,pre,review,ric_review=RICReview.model_validate(base))
            self.assertEqual(record["predictions"][VERSION]["status"],"EXPERIMENTAL")

    def test_simulator_conditional_counts_and_low_coverage_abstention(self):
        prog,pre,post,result,review=fixtures()
        base=ric_review(prog,pre)
        for r in base["race"]["runners"]:
            r["incident_q0"]=.5
        s=simulate_ric(RICRace.model_validate(base["race"]),include_group_counts=True)
        self.assertLess(s["conservation"]["p5_sum"],5)
        self.assertAlmostEqual(sum(r["p1_given_complete"] for r in s["runners"]),1)
        self.assertAlmostEqual(sum(r["p3_given_complete"] for r in s["runners"]),3)
        self.assertAlmostEqual(sum(r["p5_given_complete"] for r in s["runners"]),5)
        for r in s["runners"]:
            self.assertLessEqual(r["p1_given_complete"],r["p3_given_complete"])
            self.assertLessEqual(r["p3_given_complete"],r["p5_given_complete"])
        for r in base["race"]["runners"]:
            r["incident_q0"]=1
        now=[START-timedelta(minutes=10)]
        with tempfile.TemporaryDirectory() as folder:
            ledger=SportingLedger(Path(folder)/"test.sqlite3",clock=lambda:now[0])
            first=ledger.forecast(prog,pre,review,ric_review=RICReview.model_validate(base))
            self.assertEqual(first["predictions"][VERSION]["status"],"ABSTENTION")
            self.assertEqual(first["ric_frozen"]["simulation"]["complete_draws"],0)
            now[0]=START+timedelta(hours=1)
            settlement=ledger.settle(prog,pre,post,result)
            self.assertEqual(settlement["metrics"][VERSION]["status"],"ABSTENTION")

    def test_legacy_journal_and_readback_without_ric(self):
        prog,pre,post,result,review=fixtures()
        now=[START-timedelta(minutes=10)]
        with tempfile.TemporaryDirectory() as folder:
            old=SportingLedger(Path(folder)/"new.sqlite3",clock=lambda:now[0])
            source=old.forecast(prog,pre,review)
            source.pop("ric_frozen")
            source["predictions"].pop(VERSION)
            # Construct an old-format row prior to adding RIC, rather than edit
            # an existing immutable forecast in the same journal.
            legacy=SportingLedger(Path(folder)/"legacy.sqlite3",clock=lambda:now[0])
            payload,digest=legacy._encode(source)
            with legacy._connect() as db:
                db.execute("INSERT INTO forecasts VALUES(?,?,?,?)",(source["race_id"],source["forecast_at"],payload,digest))
            self.assertEqual(legacy.report()["forecast_not_offered"][VERSION],1)
            now[0]=START+timedelta(hours=1)
            settled=legacy.settle(prog,pre,post,result)
            self.assertEqual(settled["metrics"][VERSION]["status"],"NOT_OFFERED")
            self.assertEqual(legacy.report()["metrics"]["models"][VERSION]["not_offered"],1)
            # Existing settlements may also predate RIC; remain readable.
            settled["metrics"].pop(VERSION)
            self.assertEqual(summarize([settled])["models"][VERSION]["not_offered"],1)


if __name__=="__main__":
    unittest.main()
