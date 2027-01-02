import copy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from math import comb
import unittest

from scripts.quinte_cohort import evaluate, no_duplicate_keys, SCHEMA, MODEL_KEYS, fit_corpus_sha256

EPOCH = datetime(2035, 1, 1, tzinfo=timezone.utc)
NOW = (EPOCH + timedelta(days=200)).isoformat()


def at(day, hour=0):
    return (EPOCH + timedelta(days=day, hours=hour)).isoformat()


def enrolled(day):
    return {"race_id": (EPOCH + timedelta(days=day)).date().isoformat()+"/R1/C1",
            "registered_at_utc": at(day, 8), "scheduled_start_utc": at(day, 14),
            "declared_population": "QUINTE_PLUS"}


def synthetic_receipt(record, *, candidate="SCORED"):
    rid, start = record["race_id"], record["scheduled_start_utc"]
    d = datetime.fromisoformat(start)
    t = lambda hours: (d + timedelta(hours=hours)).isoformat()
    n = 10
    dist = {str(k): comb(5,k)*comb(5,5-k)/comb(n,5) for k in range(6)}
    c = {"decision": "RAW_RESEARCH", "raw": {"hits": 3, "brier_p5": .2},
         "experimental_calibrated": None}
    m = {"decision": "RAW_RESEARCH", "raw": {"hits": 2, "brier_p5": .3},
         "experimental_calibrated": None}
    c_health = "RAW_RESEARCH"
    if candidate == "ABSTENTION":
        c.update(decision="ABSTENTION", raw=None)
        c_health = "ABSTENTION"
    return {"race_id": rid, "mode": "SHADOW_D1_RACE_HEALTH_RECEIPT_V1",
            "status": "PASS", "read_only": True, "sporting_validation": "NOT_ESTABLISHED",
            "public_decision": "ABSTENTION", "public_selection": None,
            "market_policy": "EXCLUDED", "engine_revision": "a"*40,
            "forecast_sha256": sha256((rid+"f").encode()).hexdigest(),
            "settlement_sha256": sha256((rid+"s").encode()).hexdigest(),
            "frozen_at_utc": t(-1), "server_forecast_created_at_utc": t(-.9),
            "scheduled_start_utc": start, "server_settlement_created_at_utc": t(1),
            "restored": 4, "required": 4, "snapshot_types": {"programme":1,"participants":2,"result":1},
            "official_arrival_reconciled": True, "roster_reconciled": True,
            "late_nonstarter_count": 0,
            "modules": {"RIC_FULL":{"version":"test","decision":c_health},
                        "MUSIC":{"version":"music-test","decision":"RAW_RESEARCH"}},
            "sporting_aggregate": {"race_id":rid, "scope":"QUINTE_PLUS_ONLY",
                "selection_policy":"FROZEN_P5_DESC_NUM_ASC", "sporting_validation":"NOT_ESTABLISHED",
                "status":"DESCRIPTIVE_SCORED", "starters_at_freeze":n,
                "uniform_reference":{"expected_hits":2.5,"brier_p5":.25,"hits_distribution":dist},
                "modules":{"RIC_FULL":c,"MUSIC":m}}}


def phase(name, first, count, *, close=False):
    return {"name":name, "opened_at_utc":at(first), "closed_at_utc":at(first+count, 1) if close else None,
            "engine_revision":"a"*40, "candidate_module":"RIC_FULL", "candidate_version":"test",
            "candidate_variant":"raw", "music_version":"music-test",
            "min_paired_races":{"PILOT":2,"CALIBRATION":30,"VALIDATION":60}[name],
            "races":[enrolled(i) for i in range(first, first+count)]}


def plan(*phases):
    return {"schema":SCHEMA,"training_race_ids":[],"phases":list(phases)}


def all_receipts(p):
    return {r["race_id"]:synthetic_receipt(r) for ph in p["phases"] for r in ph["races"]}


class CohortTests(unittest.TestCase):
    def setUp(self):
        self.plan = plan(phase("PILOT", 1, 2))
        self.receipts = all_receipts(self.plan)
        self.rid = next(iter(self.receipts))

    def report(self, p=None, r=None, missed=None, as_of=NOW):
        return evaluate(self.plan if p is None else p, self.receipts if r is None else r,
                        {} if missed is None else missed, as_of=as_of)

    def test_pilot_diagnostic_not_certification(self):
        self.receipts[self.rid] = synthetic_receipt(self.plan["phases"][0]["races"][0],candidate="ABSTENTION")
        report = self.report()
        stage = report["phases"][0]
        self.assertEqual(report["certification"],"NOT_ESTABLISHED")
        self.assertTrue(stage["minimum_met"])
        self.assertEqual(stage["verified_receipts"],2)
        self.assertEqual(stage["candidate_states_on_eligible"]["ABSTENTION"],1)
        self.assertEqual(stage["candidate_score_coverage"],.5)
        self.assertEqual(stage["matched"]["races"],1)
        self.assertEqual(stage["music_vs_uniform"]["races"],2)
        self.assertEqual(stage["matched"]["candidate_minus_music_hits"]["mean"],1)
        self.assertIsNone(stage["candidate"]["hits"]["bootstrap_95pct_race_iid"])

    def test_missed_capture_in_denominator(self):
        self.receipts.pop(self.rid)
        stage = self.report(missed={self.rid:"MISSED_CAPTURE"})["phases"][0]
        self.assertEqual(stage["registered"],2)
        self.assertEqual(stage["capture_coverage"],.5)
        self.assertEqual(stage["counts"]["MISSED_CAPTURE"],1)
        self.assertFalse(stage["minimum_met"])

    def test_future_and_awaiting_not_counted(self):
        # Register the second race only after time of enrollment.
        p = copy.deepcopy(self.plan)
        p["phases"][0]["races"][1]["registered_at_utc"]=at(1,9)
        stage=self.report(p=p,r={},as_of=at(1,15))["phases"][0]
        self.assertEqual(stage["counts"],{"AWAITING_RECEIPT":1,"FUTURE":1})
        self.assertEqual(stage["verified_receipts"],0)

    def test_late_nonstarter_exclusion_preserved(self):
        r = self.receipts[self.rid]
        r["late_nonstarter_count"]=1
        r["sporting_aggregate"].update(status="EXCLUDED_ROSTER_CHANGED",modules=None,uniform_reference=None)
        stage=self.report()["phases"][0]
        self.assertEqual(stage["verified_receipts"],2)
        self.assertEqual(stage["candidate_scored"],1)
        self.assertEqual(stage["counts"]["EXCLUDED_ROSTER_CHANGED"],1)

    def test_ordinary_or_error_aggregate_never_counts(self):
        for scope,status in (("ORDINARY","DESCRIPTIVE_SCORED"),("QUINTE_PLUS_ONLY","ERROR_INVALID_AGGREGATE")):
            with self.subTest(scope=scope,status=status):
                r=copy.deepcopy(self.receipts)
                r[self.rid]["sporting_aggregate"].update(scope=scope,status=status)
                with self.assertRaises(ValueError):self.report(r=r)

    def test_late_freeze_and_registration_rejected(self):
        r=copy.deepcopy(self.receipts)
        r[self.rid]["server_forecast_created_at_utc"]=r[self.rid]["scheduled_start_utc"]
        with self.assertRaises(ValueError):self.report(r=r)
        p=copy.deepcopy(self.plan)
        p["phases"][0]["races"][0]["registered_at_utc"]=at(1,13.5)
        with self.assertRaises(ValueError):self.report(p=p)

    def test_model_version_and_receipt_checks(self):
        for key,val in (("engine_revision","b"*40),("restored",3),("read_only",False),
                        ("forecast_sha256","not-a-digest"),("roster_reconciled",False)):
            with self.subTest(key=key):
                r=copy.deepcopy(self.receipts);r[self.rid][key]=val
                with self.assertRaises(ValueError):self.report(r=r)
        r=copy.deepcopy(self.receipts);r[self.rid]["modules"]["RIC_FULL"]["version"]="changed"
        with self.assertRaises(ValueError):self.report(r=r)

    def test_duplicate_ids_receipts_and_training_overlap(self):
        p=copy.deepcopy(self.plan)
        p["training_race_ids"]=[self.rid]
        with self.assertRaises(ValueError):self.report(p=p)
        p=copy.deepcopy(self.plan);p["phases"][0]["races"].append(p["phases"][0]["races"][0])
        with self.assertRaises(ValueError):self.report(p=p)
        r=copy.deepcopy(self.receipts)
        other=next(k for k in r if k!=self.rid)
        r[other]["forecast_sha256"]=r[self.rid]["forecast_sha256"]
        with self.assertRaises(ValueError):self.report(r=r)
        r=copy.deepcopy(self.receipts);r["2035-08-01/R1/C1"]=r[self.rid]
        with self.assertRaises(ValueError):self.report(r=r)

    def test_tampered_uniform_and_invalid_scores(self):
        r=copy.deepcopy(self.receipts);r[self.rid]["sporting_aggregate"]["uniform_reference"]["expected_hits"]=5
        with self.assertRaises(ValueError):self.report(r=r)
        r=copy.deepcopy(self.receipts);r[self.rid]["sporting_aggregate"]["modules"]["RIC_FULL"]["raw"]["hits"]=6
        with self.assertRaises(ValueError):self.report(r=r)

    def test_missing_calibrated_variant_not_raw_fallback(self):
        p=copy.deepcopy(self.plan);p["phases"][0]["candidate_variant"]="experimental_calibrated"
        stage=self.report(p=p)["phases"][0]
        self.assertEqual(stage["candidate_states_on_eligible"]["VARIANT_UNAVAILABLE"],2)
        self.assertEqual(stage["candidate_scored"],0)

    def test_closed_thresholds_and_no_skip(self):
        p=plan(phase("PILOT",1,2),phase("CALIBRATION",4,30))
        with self.assertRaises(ValueError):self.report(p=p,r=all_receipts(p))
        p=plan(phase("PILOT",1,1,close=True))
        with self.assertRaises(ValueError):self.report(p=p,r=all_receipts(p))
        p=plan(phase("PILOT",1,2,close=True),phase("CALIBRATION",4,30,close=True))
        r=all_receipts(p);record=p["phases"][1]["races"][0]
        r[record["race_id"]]=synthetic_receipt(record,candidate="ABSTENTION")
        with self.assertRaises(ValueError):self.report(p=p,r=r)

    def test_complete_synthetic_three_cohorts_and_calibration_lock(self):
        p=plan(phase("PILOT",1,2,close=True),phase("CALIBRATION",4,30,close=True),phase("VALIDATION",36,60))
        v=p["phases"][2]
        v["calibration_lock"]={"frozen_at_utc":at(35),"artifact_sha256":"f"*64,
            "fit_race_ids":[r["race_id"] for r in p["phases"][1]["races"]],
            **{k:v[k] for k in ("engine_revision","candidate_module","candidate_version","candidate_variant")}}
        r=all_receipts(p)
        for record in v["races"]:
            r[record["race_id"]]["calibration_artifact_sha256"]="f"*64
        source={k:p["phases"][1][k] for k in MODEL_KEYS}
        fit=[{"race_id":rec["race_id"],"forecast_sha256":r[rec["race_id"]]["forecast_sha256"],
              "settlement_sha256":r[rec["race_id"]]["settlement_sha256"]} for rec in p["phases"][1]["races"]]
        v["calibration_lock"].update(fit_source=source,transformation_version="synthetic-test",
                                     fit_corpus_sha256=fit_corpus_sha256(source,fit))
        wrong=copy.deepcopy(p)
        wrong["phases"][2]["candidate_module"]="RIC_REDUCED"
        wrong["phases"][2]["calibration_lock"]["candidate_module"]="RIC_REDUCED"
        with self.assertRaises(ValueError): self.report(p=wrong,r=r)
        # Even with 60 scores, missing MUSIC means zero paired comparisons.
        missing_music=copy.deepcopy(r)
        for rec in v["races"]:
            rr=missing_music[rec["race_id"]]
            rr["modules"]["MUSIC"]["decision"]="ABSTENTION"
            rr["sporting_aggregate"]["modules"]["MUSIC"]={"decision":"ABSTENTION","raw":None,"experimental_calibrated":None}
        closed=copy.deepcopy(p);closed["phases"][2]["closed_at_utc"]=at(97)
        stage=self.report(p=closed,r=missing_music)["phases"][-1]
        self.assertTrue(stage["minimum_met"])
        self.assertFalse(stage["benchmark_comparison_ready"])
        self.assertFalse(stage["validation_comparable"])
        self.assertEqual(stage["matched"]["races"],0)
        # Without the artifact binding, current PR #30 receipts are insufficient.
        missing=copy.deepcopy(r)
        del missing[v["races"][0]["race_id"]]["calibration_artifact_sha256"]
        with self.assertRaises(ValueError):self.report(p=p,r=missing)
        stages=self.report(p=p,r=r)["phases"]
        self.assertEqual([s["verified_receipts"] for s in stages],[2,30,60])
        self.assertTrue(stages[-1]["minimum_met"])
        self.assertEqual(stages[-1]["matched"]["races"],60)
        self.assertEqual(stages[-1]["matched"]["candidate_minus_music_hits"]["bootstrap_95pct_race_iid"],[1,1])
        self.assertEqual(stages[-1]["candidate"]["hits_distribution_counts"]["3"],60)
        v["calibration_lock"]["fit_race_ids"][0]=v["races"][0]["race_id"]
        with self.assertRaises(ValueError):self.report(p=p,r=r)

    def test_overlap_closed_phase_and_lock_chronology(self):
        p=plan(phase("PILOT",1,2,close=True),phase("CALIBRATION",3,30))
        with self.assertRaises(ValueError):self.report(p=p,r=all_receipts(p))

    def test_no_private_passthrough_and_duplicate_json_keys(self):
        self.receipts[self.rid]["secret"]="DO-NOT-PRINT"
        self.receipts[self.rid]["sporting_aggregate"]["modules"]["RIC_FULL"]["raw"]["p5"]={"private":.9}
        result=json.dumps(self.report())
        self.assertNotIn("DO-NOT-PRINT",result)
        self.assertNotIn('"p5"',result)
        with self.assertRaises(ValueError):json.loads('{"a":1,"a":2}',object_pairs_hook=no_duplicate_keys)


if __name__ == "__main__":
    unittest.main()
