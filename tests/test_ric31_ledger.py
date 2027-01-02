"""Artificial D1 fixtures: protocol validation, no empirical performance claim."""
import copy
import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch, Mock

from app.drive_archive import validate_ledger, snapshot_ledger
from app.pmu_archive_reader import sha_json
from app.pmu_sporting_bridge import prepare_pre_race
from app.ric_engine import VERSION,RISK_VERSION
from app.ric31_ledger import RIC31Ledger,RIC31Review
from app.quinte_cohort import QUINTE_PLUS, ORDINARY, UNKNOWN, programme_status, frozen_cohort, freeze_quinte_status
from app.sporting_ledger import SportingLedger
from test_ric_ledger import ric_review
from test_sporting_pipeline import fixtures,snapshot,START


def case(*,discipline="HAIE",short=False,tie=False,mode="MEAN_SHIFT",race=1,paris=None):
    programme,pre,post,result,_=fixtures(race=race)
    prog=copy.deepcopy(programme.payload)
    meeting=prog["programme"]["reunions"][0]
    meeting["hippodrome"]={"code":"PAU"}
    normalized,speciality={"ATTELE":("ATTELE","TROT_ATTELE"),"MONTE":("MONTE","TROT_MONTE"),
                           "HAIE":("HAIES","OBSTACLE"),"STEEPLECHASE":("STEEPLE","OBSTACLE"),
                           "PLAT":("PLAT","PLAT")}[discipline]
    meeting["courses"][0].update(discipline=discipline,specialite=speciality,libelle="Test family",distance=3500)
    if paris is not None:
        meeting["courses"][0].update(paris=[{"typePari":x,"codePari":x} for x in paris],hasEParis=True)
    programme,_=snapshot("programme",prog,programme.fetched_at,race=race)
    official=copy.deepcopy(result.payload)
    official["discipline"]=discipline
    if short:
        official["ordreArrivee"]=[[1],[2],[3]]
        official["incidents"]=[{"type":"ARRETE","numeroParticipants":[4,5,6]},
                               {"type":"TOMBE","numeroParticipants":[7]},
                               {"type":"NON_PARTANT","numeroParticipants":[8]}]
    if tie:
        official["ordreArrivee"]=[[1],[2],[3],[4],[5,6]]
    result,_=snapshot("result",official,result.fetched_at,race=race)
    data=ric_review(programme,pre,race_id=f"2026-02-01/R1/C{race}")
    data["race"]["simulations"]=10000
    for i,r in enumerate(data["race"]["runners"]):
        r["incident_q0"]=.07+.02*i
    target={"race_id":data["race"]["race_id"],"race_date":"2026-02-01","discipline":normalized,
            "track":"PAU","race_family":"TEST_FAMILY","distance_m":3500}
    history=[]
    for i in range(5):
        date=f"{2020+i}-02-01"
        history.append({**target,"race_date":date,"race_id":date+"/R1/C1","starters":10,
                        "nonclassified":3+i%2,"source_kind":"DECLARED_HISTORICAL_RESULT",
                        "sources":["fixture-only"],"note":"Artificial fixture, not real data."})
    data.update(risk_context={"target":target,"historical_races":history,"risk_mode":mode},
                family_evidence="Synthetic comparable family for test only.")
    return programme,pre,post,result,data


class RIC31LedgerTests(unittest.TestCase):
    def test_short_arrival_risk_scored_and_no_resimulation(self):
        prog,pre,post,res,data=case(short=True)
        now=[START-timedelta(minutes=10)]
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"ric31.sqlite"
            ledger=RIC31Ledger(path,clock=lambda:now[0])
            first=ledger.forecast(prog,pre,RIC31Review.model_validate(data))
            self.assertEqual(first["discipline"],"HAIES")
            self.assertEqual(set(first["simulations"]),{VERSION,RISK_VERSION})
            self.assertEqual(first["historical_evidence"],"DECLARED_NOT_INDEPENDENTLY_AUTHENTICATED")
            with self.assertRaises(ValueError):
                ledger.forecast(prog,pre,RIC31Review.model_validate(data))
            with sqlite3.connect(path) as db:
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("UPDATE forecasts SET payload='{}'")
            now[0]=START+timedelta(hours=1)
            with patch("app.ric31_ledger.simulate_ric",side_effect=AssertionError("No replay")),patch("app.ric31_ledger.simulate_ric31",side_effect=AssertionError("No replay")):
                s=RIC31Ledger(path,clock=lambda:now[0]).settle(prog,pre,post,res)
            self.assertEqual(s["forecast_sha256"],sha_json(first))
            self.assertEqual(s["official"]["classified_count"],3)
            self.assertEqual(s["official"]["incident_count"],4)
            self.assertIsNone(s["actual_top5"])
            self.assertFalse(s["automatic_coefficient_update"])
            self.assertEqual(s["metrics"][RISK_VERSION]["unconditional_p5"]["occupied_places"],3)
            self.assertIsNone(s["metrics"][RISK_VERSION]["conditional_top5"])
            self.assertEqual(sum(y for p,y in s["metrics"][RISK_VERSION]["incident_probability_pairs"]),4)
            self.assertEqual(s["risk_count_comparisons"]["ACTIVE_31"]["observed"],4)
            self.assertAlmostEqual(s["risk_count_comparisons"]["ACTIVE_31"]["expected"],sum(p for p,y in s["metrics"][RISK_VERSION]["incident_probability_pairs"]))
            self.assertGreater(s["risk_count_comparisons"]["MEAN_SHIFT"]["expected"],s["risk_count_comparisons"]["LEGACY"]["expected"])
            report=ledger.report()["metrics"]["cohorts"]["HAIES/MEAN_SHIFT"]
            self.assertEqual(report["short_arrivals"],1)
            self.assertEqual(report["models"][RISK_VERSION]["incident_n"],1)
            self.assertEqual(report["models"][RISK_VERSION]["conditional_top5_n"],0)
            self.assertEqual(report["paired_rank_comparison"]["unconditional_p5"]["n"],1)
            for model in (VERSION,RISK_VERSION):
                individual=report["individual_validation"]["models"][model]
                self.assertEqual(individual["q"]["starts"],7)
                self.assertEqual(individual["p5_unconditional"]["races"],1)
                self.assertEqual(individual["p5_conditional"]["races"],0)
                self.assertAlmostEqual(individual["p5_unconditional"]["observed_rate"],3/7)
                self.assertAlmostEqual(individual["p5_unconditional"]["brier"],report["models"][model]["mean_unconditional_p5_brier"])
                self.assertEqual(sum(b["starts"] for b in individual["q"]["bins"]),7)
            self.assertEqual(validate_ledger(path)["row_counts"]["settlements"],1)
            backup=Path(folder)/"backup.sqlite"
            snapshot_ledger(path,backup)
            self.assertEqual(RIC31Ledger(backup).report(),ledger.report())
            with self.assertRaises(ValueError):
                SportingLedger(path)
            with self.assertRaises(ValueError):
                ledger.settle(prog,pre,post,res)

    def test_boundary_tie_keeps_risk_and_abstains_from_p5(self):
        prog,pre,post,res,data=case(tie=True,mode="HISTORICAL_MIXTURE",discipline="STEEPLECHASE")
        now=[START-timedelta(minutes=10)]
        with tempfile.TemporaryDirectory() as folder:
            ledger=RIC31Ledger(Path(folder)/"ric31.sqlite",clock=lambda:now[0])
            ledger.forecast(prog,pre,RIC31Review.model_validate(data))
            now[0]=START+timedelta(hours=1)
            s=ledger.settle(prog,pre,post,res)
            self.assertEqual(s["official"]["incident_count"],1)
            self.assertIsNone(s["actual_top5"])
            self.assertIsNone(s["metrics"][RISK_VERSION]["unconditional_p5"])
            self.assertIsNone(s["metrics"][RISK_VERSION]["conditional_top5"])
            report=ledger.report()["metrics"]["cohorts"]["STEEPLE/HISTORICAL_MIXTURE"]
            self.assertEqual(report["boundary_ties"],1)
            individual=report["individual_validation"]["models"][RISK_VERSION]
            self.assertEqual(individual["q"]["races"],1)
            self.assertEqual(individual["p5_unconditional"]["races"],0)
            self.assertEqual(individual["p5_conditional"]["races"],0)

    def test_complete_group_metrics(self):
        prog,pre,post,res,data=case(discipline="ATTELE")
        now=[START-timedelta(minutes=10)]
        with tempfile.TemporaryDirectory() as folder:
            ledger=RIC31Ledger(Path(folder)/"ric31.sqlite",clock=lambda:now[0])
            ledger.forecast(prog,pre,RIC31Review.model_validate(data))
            now[0]=START+timedelta(hours=1)
            s=ledger.settle(prog,pre,post,res)
            self.assertEqual(s["actual_top5"],[1,3,2,5,4])
            self.assertIsNotNone(s["metrics"][RISK_VERSION]["conditional_top5"])
            m=s["metrics"][RISK_VERSION]["conditional_top5"]["metrics"]
            self.assertEqual(len(m["marginal_ticket"]["numbers"]),5)
            self.assertGreater(m["actual_group_probability_smoothed"],0)
            self.assertIsNotNone(m["ef_marginal_ticket"])
            report=ledger.report()["metrics"]["cohorts"]["ATTELE/MEAN_SHIFT"]
            self.assertEqual(report["paired_rank_comparison"]["conditional_top5"]["n"],1)
            individual=report["individual_validation"]["models"][RISK_VERSION]
            self.assertAlmostEqual(individual["p5_conditional"]["predicted_rate"],5/7)
            self.assertAlmostEqual(individual["p5_conditional"]["brier"],report["models"][RISK_VERSION]["mean_conditional_p5_brier"])

    def test_quinte_cohorts_are_frozen_and_separated(self):
        # Synthetic pre-start equivalents of the observed R1C1/R1C8
        # programme types. Not a retroactively dated 29 Dec forecast.
        common=["E_SIMPLE_GAGNANT","E_SIMPLE_PLACE","E_COUPLE_GAGNANT",
                "E_COUPLE_PLACE","E_DEUX_SUR_QUATRE","E_MINI_MULTI","E_REPORT_PLUS"]
        specs=[(1,common+["E_TIERCE","E_QUARTE_PLUS","E_QUINTE_PLUS"],QUINTE_PLUS),
               (8,common+["E_TRIO"],ORDINARY),(9,None,UNKNOWN)]
        now=[START-timedelta(minutes=10)]
        with tempfile.TemporaryDirectory() as folder:
            ledger=RIC31Ledger(Path(folder)/"ric31.sqlite",clock=lambda:now[0])
            cases=[]
            for num,types,expected in specs:
                prog,pre,post,res,data=case(discipline="ATTELE",race=num,paris=types)
                f=ledger.forecast(prog,pre,RIC31Review.model_validate(data))
                self.assertEqual(frozen_cohort(f),expected)
                self.assertEqual(f["quinte_evidence"]["programme_ref"],asdict(prog.ref))
                cases.append((prog,pre,post,res,expected))
            # A separate pending abstention: it must not be scored as zero.
            prog,pre,_,_,data=case(discipline="ATTELE",race=10,paris=common+["E_QUINTE_PLUS"])
            abstention={"status":"ABSTENTION","p5":None,"free_top5":None,
                        "selection_ef":{"status":"ABSTENTION"}}
            with patch("app.ric31_ledger.conditional_prediction",return_value=abstention):
                ledger.forecast(prog,pre,RIC31Review.model_validate(data))
            now[0]=START+timedelta(hours=1)
            for prog,pre,post,res,expected in cases:
                s=ledger.settle(prog,pre,post,res)
                self.assertEqual(s["quinte_status"],expected)
            report=ledger.report()
            cohorts=report["metrics"]["by_quinte_status"]
            self.assertEqual({k:v["forecast_races"] for k,v in cohorts.items()},
                             {QUINTE_PLUS:2,ORDINARY:1,UNKNOWN:1})
            self.assertEqual(cohorts[QUINTE_PLUS]["settled_races"],1)
            self.assertEqual(cohorts[QUINTE_PLUS]["pending_races"],1)
            for m in (VERSION,RISK_VERSION):
                metrics=cohorts[QUINTE_PLUS]["models"][m]
                self.assertEqual(metrics["abstention_races"],1)
                self.assertEqual(metrics["selection_coverage"],.5)
                self.assertEqual(metrics["conditional_top5_n"],1)
                self.assertEqual(sum(metrics["marginal_hits_distribution"].values()),1)
                self.assertIsNotNone(metrics["mean_conditional_p5_brier"])
            self.assertEqual(report["metrics"]["coverage_denominator"],"FROZEN_LEDGER_RACES_ONLY")

    def test_quinte_unknown_and_legacy(self):
        self.assertEqual(frozen_cohort({}),UNKNOWN)
        self.assertEqual(programme_status({"paris":[],"hasEParis":True}),UNKNOWN)
        self.assertEqual(programme_status({"paris":[{"typePari":"NEW_GAME"}],"hasEParis":True}),UNKNOWN)
        self.assertEqual(programme_status({"paris":[{"typePari":"E_SIMPLE_PLACE"}]}),UNKNOWN)
        self.assertEqual(programme_status({"paris":[{"typePari":"E_QUINTE_PLUS","codePari":"E_TRIO"}],"hasEParis":True}),UNKNOWN)
        self.assertEqual(programme_status({"paris":[{"typePari":"E_SUPER_PICK5"}],"hasEParis":True}),ORDINARY)
        self.assertEqual(programme_status({"paris":[{"typePari":x} for x in ("SIMPLE_GAGNANT","E_SIMPLE_GAGNANT","SUPER_PICK5","E_SUPER_PICK5")],"hasEParis":True}),ORDINARY)
        self.assertEqual(programme_status({"paris":[{"typePari":x} for x in ("SIMPLE_GAGNANT","E_SIMPLE_GAGNANT","NEW_GAME")],"hasEParis":True}),UNKNOWN)
        self.assertEqual(programme_status({"paris":[{"typePari":"E_QUINTE_PLUS"}],"hasEParis":True}),QUINTE_PLUS)

    def test_quinte_observation_not_a_pre_start_proof(self):
        prog,pre,_,_,_=case(discipline="ATTELE",paris=["E_QUINTE_PLUS"])
        prepared=prepare_pre_race(prog,pre,ric31=True)
        self.assertEqual(freeze_quinte_status(prog,prepared,START)["status"],UNKNOWN)
        self.assertEqual(freeze_quinte_status(prog,prepared,prog.fetched_at-timedelta(seconds=1))["status"],UNKNOWN)
        # A legacy/faulty record cannot rely on a designation with no matching source.
        evidence=freeze_quinte_status(prog,prepared,START-timedelta(minutes=10))
        self.assertEqual(evidence["status"],QUINTE_PLUS)
        self.assertEqual(frozen_cohort({"quinte_evidence":evidence,"source_refs":[]}),UNKNOWN)
        altered=copy.deepcopy(prog.payload)
        altered["programme"]["reunions"][0]["courses"][0]["statut"]="ETAT_INCONNU"
        other,_=snapshot("programme",altered,prog.fetched_at)
        other_prepared=prepare_pre_race(other,pre,ric31=True)
        self.assertEqual(freeze_quinte_status(other,other_prepared,START-timedelta(minutes=10))["status"],UNKNOWN)

    def test_guard_context_cutoff_and_wrong_database(self):
        prog,pre,post,res,data=case()
        with tempfile.TemporaryDirectory() as folder:
            missing=Path(folder)/"missing.sqlite"
            with self.assertRaises(ValueError):
                RIC31Ledger(missing,create=False)
            self.assertFalse(missing.exists())
            empty=Path(folder)/"empty.sqlite";empty.touch()
            with self.assertRaises(ValueError):
                RIC31Ledger(empty,create=False)
            old=Path(folder)/"v2.sqlite"
            SportingLedger(old)
            with self.assertRaises(ValueError):
                RIC31Ledger(old)
            now=[START-timedelta(minutes=10)]
            ledger=RIC31Ledger(Path(folder)/"ric31.sqlite",clock=lambda:now[0])
            variants=[]
            for key,val in (("track","OTHER"),("distance_m",3600),("discipline","PLAT"),("race_date","2026-02-02")):
                d=copy.deepcopy(data)
                d["risk_context"]["target"][key]=val
                for h in d["risk_context"]["historical_races"]:
                    if key!="race_date":
                        h[key]=val
                variants.append(d)
            d=copy.deepcopy(data);d["reviewed_at"]=START;variants.append(d)
            d=copy.deepcopy(data);d["race"]["input_kind"]="SYNTHETIC";variants.append(d)
            for d in variants:
                with self.assertRaises(ValueError):
                    ledger.forecast(prog,pre,RIC31Review.model_validate(d))
            self.assertEqual(ledger.report()["forecast_races"],0)
            now[0]=START-timedelta(seconds=30)
            with self.assertRaises(ValueError):
                ledger.forecast(prog,pre,RIC31Review.model_validate(data))
            # No galop protocol inferred by the legacy engine.
            with self.assertRaises(ValueError):
                prepare_pre_race(prog,pre)
            # Plat not yet observed/validated in the source review.
            p,pre,_,_,_=case(discipline="PLAT")
            with self.assertRaises(ValueError):
                prepare_pre_race(p,pre,ric31=True)

    def test_cli_manifest_roundtrip(self):
        from scripts.sporting_pipeline import main
        prog,pre,post,res,data=case(short=True,discipline="MONTE")
        now=[START-timedelta(minutes=10)]
        with tempfile.TemporaryDirectory() as folder:
            db=Path(folder)/"ric31.sqlite"
            manifest=Path(folder)/"manifest.json"
            snapshots={x.ref.snapshot_id:x for x in (prog,pre,post,res)}
            reader=Mock()
            reader.read.side_effect=lambda ref:snapshots[ref.snapshot_id]
            manifest.write_text(json.dumps({"programme":asdict(prog.ref),"pre":asdict(pre.ref),
                      "after":asdict(post.ref),"result":asdict(res.ref),"ric31_review":RIC31Review.model_validate(data).model_dump(mode="json")}))
            def run(command):
                args=["sporting_pipeline",command,"--db",str(db)]
                if command!="report-31":
                    args+=["--manifest",str(manifest)]
                with patch("sys.argv",args),patch("scripts.sporting_pipeline.ArchiveReader",return_value=reader),patch(
                    "scripts.sporting_pipeline.RIC31Ledger",side_effect=lambda path,**kwargs:RIC31Ledger(path,clock=lambda:now[0],**kwargs)),contextlib.redirect_stdout(io.StringIO()) as out:
                    main()
                    return json.loads(out.getvalue())
            self.assertEqual(run("freeze-31")["discipline"],"MONTE")
            now[0]=START+timedelta(hours=1)
            self.assertEqual(run("settle-31")["official"]["incident_count"],4)
            self.assertEqual(run("report-31")["settled_races"],1)

    def test_unknown_incident_or_late_nonstarter_rejected(self):
        prog,pre,post,res,data=case()
        now=[START-timedelta(minutes=10)]
        with tempfile.TemporaryDirectory() as folder:
            ledger=RIC31Ledger(Path(folder)/"ric31.sqlite",clock=lambda:now[0])
            ledger.forecast(prog,pre,RIC31Review.model_validate(data))
            now[0]=START+timedelta(hours=1)
            raw=copy.deepcopy(res.payload)
            raw["incidents"][0]["type"]="UNKNOWN"
            bad,_=snapshot("result",raw,res.fetched_at,id_suffix="unknown")
            with self.assertRaises(ValueError):
                ledger.settle(prog,pre,post,bad)
            raw=copy.deepcopy(post.payload)
            raw["participants"][0]["statut"]="NON_PARTANT"
            late,_=snapshot("participants",raw,post.fetched_at,id_suffix="late")
            with self.assertRaises(ValueError):
                ledger.settle(prog,pre,late,res)
            self.assertEqual(ledger.report()["unresolved_reconciliations"],1)
            ledger.settle(prog,pre,post,res)
            self.assertEqual(ledger.report()["unresolved_reconciliations"],0)


if __name__=="__main__":
    unittest.main()
