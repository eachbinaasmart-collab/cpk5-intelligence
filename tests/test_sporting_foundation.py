import copy
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from app.ric_history import HistoricalRace
from app.sporting_foundation import (course_context, comparable, runner_context,
    ReviewedCourse, evidence_report, finish_order_diagnostic)
from app.pmu_sporting_bridge import _course
from app.pmu_archive_reader import sha_json
from scripts.live_pilot import prepare_capture, freeze_guarded, write_once, settle
from test_live_pilot import capture
from test_sporting_pipeline import START


def enriched_fixture():
    pre, post, result = capture()
    c = _course(pre["snapshots"][0]["payload"], 1, 1)
    c.update(conditions="Course E Pour les chevaux de 4 ans", conditionSexe="MIXTE",
             categorieParticularite="AUTOSTART", distance=2100, distanceUnit="METRE",
             parcours="GRANDE PISTE", hippodrome={"codeHippodrome":"VIN"})
    for p in pre["snapshots"][1]["payload"]["participants"]:
        p.update(deferre="DEFERRE_ANTERIEURS", placeCorde=p["numPmu"])
    for s in pre["snapshots"]:
        s["provenance"]["payload_sha256"] = sha_json(s["payload"])
    return pre, post, result, c


class SportingFoundationTests(unittest.TestCase):
    def test_missing_and_exact_context(self):
        pre, _, _, c = enriched_fixture()
        a = course_context(c)
        for key, value in [("categorieParticularite", "UNKNOWN"), ("distance", 2700),
                           ("conditions", "Course F Pour les chevaux de 4 ans"),
                           ("parcours", "PETITE PISTE"), ("conditionSexe", None),
                           ("hippodrome", {"codeHippodrome":"AUTRE"})]:
            self.assertFalse(comparable(a, course_context(dict(c, **{key:value}))), key)
        self.assertEqual(runner_context({"deferre":"UNKNOWN", "placeCorde":True}),
                         {"shoeing":None,"position":None})

    def test_temporal_gate_and_all_starters(self):
        pre, _, _, c = enriched_fixture()
        now = START - timedelta(minutes=10)
        p, _, _ = prepare_capture(pre, 1, 1, now)
        a = course_context(c)
        runners = {h: runner_context(next(x for x in p.raw_starters if x["numPmu"] == n))
                   for n,h,status in p.roster if status == "PARTANT"}
        horses = tuple(runners)
        def hist(i, *, at=None, event=None, ctx=a, exclude_last=False):
            active = horses[:-1] if exclude_last else horses
            h = HistoricalRace(f"historical-{i}", event or now-timedelta(days=i+2), at or now-timedelta(days=i+1), 2100,
                               tuple((n,) for n in active), (), ("synthetic-ref",))
            return ReviewedCourse(h,ctx,{n:runners[n] for n in active},"PRE_RACE_DECLARED","synthetic-ref")
        rows = [hist(1),hist(2),hist(3)]
        report = evidence_report(p,c,rows,as_of=now)
        self.assertEqual(report["covered_starters"],len(horses))
        self.assertEqual(report["coverage_status"],"DATA_GATE_SATISFIED")
        self.assertEqual(report["status"],"ABSTENTION_UNCALIBRATED")
        self.assertIsNone(report["selection"])
        blocked = evidence_report(p,c,[hist(1),hist(2),hist(3,at=now)],as_of=now)
        self.assertEqual(blocked["coverage_status"],"INSUFFICIENT_DATA")
        self.assertEqual(blocked["excluded_late"],["historical-3"])
        blocked = evidence_report(p,c,[hist(1),hist(2),hist(3,exclude_last=True)],as_of=now)
        self.assertEqual(blocked["covered_starters"],len(horses)-1)
        self.assertIsNone(blocked["selection"])
        old=hist(4,at=now-timedelta(days=1),event=now-timedelta(days=365))
        late=hist(5,at=now+timedelta(minutes=1),event=now-timedelta(days=1))
        gate=evidence_report(p,c,[old,late],as_of=now)
        self.assertEqual(gate["excluded_old"],["historical-4"])
        self.assertEqual(gate["excluded_late"],["historical-5"])
        self.assertEqual(gate["comparable_races"],0)
        # Final-only cards are not verified declarations of shoeing/slot.
        final=ReviewedCourse(rows[0].history,a,rows[0].runners)
        self.assertEqual(evidence_report(p,c,[final],as_of=now)["comparable_declared_races"],0)
        # Duplicate evidence is not an additional start.
        with self.assertRaises(ValueError):
            evidence_report(p,c,[hist(1),hist(1)],as_of=now)

    def test_volte_explicit_and_unknown_never_infer_slot(self):
        pre, _, _, c = enriched_fixture()
        c.update(categorieParticularite="EUROPEENNE",
                 conditions="COURSE E Pour les chevaux de 4 ans. Départ volté.")
        ctx = course_context(c)
        self.assertEqual(ctx.start, "VOLTE")
        self.assertEqual(ctx.grade, "COURSE_E")
        self.assertEqual(course_context(dict(c, conditions="Course E de 4 ans")).start, "INCONNU")
        self.assertEqual(course_context(dict(c, categorieParticularite="AUTOSTART")).start, "INCONNU")
        now = START-timedelta(minutes=10)
        pre["snapshots"][0]["provenance"]["payload_sha256"] = sha_json(pre["snapshots"][0]["payload"])
        prepared, _, _ = prepare_capture(pre, 1, 1, now)
        gate = evidence_report(prepared, c, [], as_of=now)
        self.assertEqual(gate["position_policy"], "NOT_APPLICABLE_VOLTE")
        for runner in gate["runners"]:
            self.assertIsNone(runner["position"])
            self.assertNotIn("POSITION_EVIDENCE", runner["missing"])
        self.assertIsNone(gate["selection"])

    def test_guarded_freeze_settle_has_no_prediction(self):
        pre, post, result, c = enriched_fixture()
        c.update(paris=[{"typePari":"E_QUINTE_PLUS","codePari":"E_QUINTE_PLUS"}],hasEParis=True)
        pre["snapshots"][0]["provenance"]["payload_sha256"] = sha_json(pre["snapshots"][0]["payload"])
        f = freeze_guarded(pre,1,1,clock=lambda:START-timedelta(minutes=10))
        self.assertEqual(f["status"],"FROZEN_ABSTENTION_LOCAL")
        self.assertEqual(f["quinte_evidence"]["status"],"QUINTE_PLUS")
        self.assertIsNone(f["p5"])
        self.assertIsNone(f["selection"])
        self.assertEqual(f["sporting_coverage"]["covered_starters"],0)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"f.json"
            digest=write_once(path,f)
            settled=settle(path,digest,participants_reader=lambda *a: post,
                          result_reader=lambda *a: result,clock=lambda:START+timedelta(minutes=20))
            self.assertEqual(settled["status"],"SETTLED_ABSTENTION_LOCAL")
            self.assertEqual(settled["scoring"],"NOT_APPLICABLE_ABSTENTION")
            self.assertEqual(settled["quinte_status"],"QUINTE_PLUS")
            self.assertNotIn("ric_marginal",settled)

    def test_finish_pairwise_diagnostic_incident_independence(self):
        ranks=[[1],[2],[3],[4],[5],[6],[7],[8]]
        scores={i:float(i) for i in range(1,10)}
        x=finish_order_diagnostic(scores,ranks)
        self.assertEqual(x["all_finisher_pairs"]["discordant"],28)
        self.assertEqual(x["top5_vs_other_finishers"]["discordant"],15)
        scores[9]=1e10 # unclassified horse, no change
        self.assertEqual(finish_order_diagnostic(scores,ranks),x)
        # Ex aequo on the frontier must not manufacture a top5.
        self.assertIsNone(finish_order_diagnostic(scores,[[1],[2],[3],[4],[5,6],[7],[8]])["top5_vs_other_finishers"])


if __name__ == "__main__":
    unittest.main()
