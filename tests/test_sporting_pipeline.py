import json
import sqlite3
import tempfile
import unittest
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

from app.pmu_archive_reader import ArchiveReader, SnapshotRef, verify_archive_row, sha_json, canonical_json
from app.pmu_archive import PMUArchiveError
from app.pmu_sporting_bridge import (prepare_pre_race, build_sporting_race, music_baseline,
                                      reconcile_official, SportingReview, BASELINE_VERSION)
from app.sporting_ledger import SportingLedger, FIXED, ADAPTIVE, replay_baseline, summarize
from app.sporting_math import brier
from scripts.pmu_capture_day import capture_day

UTC = timezone.utc
START = datetime(2026, 2, 1, 14, tzinfo=UTC)


def snapshot(kind, payload, at, *, race=1, id_suffix=""):
    token = "01022026"
    path = f"/rest/client/61/programme/{token}"
    m, n = None, None
    if kind != "programme":
        m, n = 1, race
        path += f"/R{m}/C{n}"
        if kind == "participants":
            path += "/participants"
    ref = SnapshotRef(f"{kind}-{race}-{at.hour}-{at.minute}-{id_suffix}", "2026-02-01",
                      kind, m, n, at.isoformat(), sha_json(payload))
    row = {**asdict(ref), "source_url": "https://online.turfinfo.api.pmu.fr"+path,
           "created_at": at.strftime("%Y-%m-%d %H:%M:%S"), "http_status": 200,
           "raw_sha256": "a"*64, "payload_json": canonical_json(payload)}
    return verify_archive_row(row, ref), row


def fixtures(*, race=1, start=START):
    before = start - timedelta(hours=1)
    after = start + timedelta(minutes=10)
    course = {"numOrdre": race, "discipline": "ATTELE", "specialite": "TROT_ATTELE",
              "heureDepart": int(start.timestamp()*1000), "distance": 2850,
              "nombreDeclaresPartants": 8, "statut": "COURSE_NON_PARTIE"}
    programme, _ = snapshot("programme", {"programme": {"reunions": [{"numOfficiel": 1, "courses": [course]}]}}, before, race=race)
    roster = {"participants": [{"numPmu": n, "idCheval": f"horse-{n}", "nom": f"Test {n}",
              "statut": "NON_PARTANT" if n == 8 else "PARTANT",
              "musique": "7a 8a 0a 1a 2a 1a 3a Da" if n <= 4 else "1a 2a 3a 4a 0a 1a",
              "handicapDistance": 0 if n <= 3 else 25, "dernierRapportDirect": {"rapport": 2.0*n}}
              for n in range(1,9)]}
    pre, _ = snapshot("participants", roster, before, race=race)
    post, _ = snapshot("participants", roster, after, race=race)
    result_data = {"statut": "ARRIVEE_DEFINITIVE_COMPLETE", "arriveeDefinitive": True,
                   "numOrdre": race, "discipline": "ATTELE", "heureDepart": int(start.timestamp()*1000),
                   "ordreArrivee": [[1], [3], [2], [5], [4], [6]],
                   "incidents": [{"type": "DISQUALIFIE_POUR_ALLURE_IRREGULIERE", "numeroParticipants": [7]},
                                 {"type": "NON_PARTANT", "numeroParticipants": [8]}]}
    result, _ = snapshot("result", result_data, after, race=race)
    evidence = {"reference": f"d1:{pre.ref.snapshot_id}", "observed_at": before}
    assessment = {**evidence, "score": 65, "explanation": "synthetic only"}
    review = SportingReview.model_validate({"handicap_encoding": "RELATIVE_M",
              "handicap_evidence": evidence,
              "runners": {n: {"class_assessment": assessment, "course_fit": assessment, "shoeing_assessment": assessment,
                             "prior_significant": evidence, "recovery": evidence, "availability": "confirmed_ready",
                             "availability_evidence": evidence} for n in range(1,8)}})
    return programme, pre, post, result, review


class ArchivePipelineTests(unittest.TestCase):
    def test_get_exact_row_and_verify_content(self):
        s, row = snapshot("participants", {"participants": [], "value": 2.0}, START)
        response = Mock(status=200)
        response.read.return_value = json.dumps({"results":[row]}).encode()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        opener = Mock(return_value=response)
        reader = ArchiveReader("https://archive.example.test", "fake", opener=opener)
        self.assertEqual(reader.read(s.ref).payload["value"], 2.0)
        request = opener.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertIn("include_payload=1", request.full_url)
        self.assertNotIn("fake", request.full_url)
        self.assertEqual(request.get_header("Authorization"), "Bearer fake")
        row["payload_json"] = '{"participants":[],"value":2}'
        with self.assertRaises(ValueError):
            verify_archive_row(row, s.ref)
        row["payload_json"] = canonical_json(s.payload)
        row["source_url"] = row["source_url"].replace("/C1", "/C2")
        with self.assertRaises(ValueError):
            verify_archive_row(row, s.ref)

    def test_late_archive_rejected_even_with_backdated_fetch(self):
        programme, pre, *_ = fixtures()
        self.assertRaises(ValueError, prepare_pre_race, programme, replace(pre, created_at=START))
        # Same exact source, early capture and archive accepted.
        prepared = prepare_pre_race(programme, pre)
        self.assertEqual(prepared.starter_numbers, set(range(1,8)))

    def test_baseline_independent_of_odds_and_review_verified(self):
        programme, pre, _, _, review = fixtures()
        baseline = music_baseline(prepare_pre_race(programme, pre))
        newer = json.loads(json.dumps(pre.payload))
        for p in newer["participants"]:
            p["dernierRapportDirect"]["rapport"] *= 100
        modified, _ = snapshot("participants", newer, pre.fetched_at, id_suffix="other")
        self.assertEqual(baseline, music_baseline(prepare_pre_race(programme, modified)))
        full = build_sporting_race(programme, pre, review)
        self.assertEqual([r.handicap_m for r in full.runners], [0,0,0,25,25,25,25])
        with self.assertRaises(ValueError):
            build_sporting_race(programme, modified, review)

    def test_strict_reconciliation_and_tie_boundary(self):
        programme, pre, post, result, _ = fixtures()
        p = prepare_pre_race(programme, pre)
        self.assertEqual(reconcile_official(p, post, result)["actual_top5"], [1,3,2,5,4])
        variants = [
            {"ordreArrivee": [[1],[3],[2],[5],[4,6]]},  # tied for last slot
            {"ordreArrivee": [[1],[3],[2],[5],[4],[4]]},  # duplicated
            {"arriveeDefinitive": False},
            {"incidents": [{"type": "UNKNOWN","numeroParticipants": [7]}]},
            {"ordreArrivee": [[1],[3],[2],[5],[4],[99]]},
            {"heureDepart": int((START - timedelta(hours=2)).timestamp()*1000)},
        ]
        for edits in variants:
            with self.subTest(edits=edits):
                bad, _ = snapshot("result", {**result.payload, **edits}, result.fetched_at)
                with self.assertRaises(ValueError):
                    reconcile_official(p, post, bad)
        roster = json.loads(json.dumps(post.payload))
        roster["participants"][0]["statut"] = "NON_PARTANT"
        late, _ = snapshot("participants", roster, post.fetched_at)
        with self.assertRaises(ValueError):
            reconcile_official(p, late, result)

    def test_prospective_ledger_and_immutable_prediction(self):
        prog, pre, post, result, review = fixtures()
        now = [START - timedelta(minutes=10)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"journal.sqlite3"
            ledger = SportingLedger(path, clock=lambda: now[0])
            first = ledger.forecast(prog, pre, review)
            self.assertEqual(first["predictions"][FIXED]["status"], "EXPERIMENTAL")
            self.assertEqual(first["predictions"][ADAPTIVE]["status"], "EXPERIMENTAL")
            with self.assertRaises(ValueError):
                ledger.forecast(prog, pre)
            with sqlite3.connect(path) as db:
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("UPDATE forecasts SET payload='changed'")
            now[0] = START + timedelta(minutes=20)
            s = ledger.settle(prog, pre, post, result)
            p5 = {int(n): p for n,p in first["predictions"][ADAPTIVE]["p5"].items()}
            self.assertAlmostEqual(s["metrics"][ADAPTIVE]["brier"], brier(p5, s["actual_top5"]))
            self.assertTrue(s["gamma_updated"])
            self.assertNotEqual(s["calibration_before"]["posterior"], s["calibration_after"]["posterior"])
            self.assertEqual(ledger.report()["settled_races"], 1)
            with self.assertRaises(ValueError):
                ledger.settle(prog, pre, post, result)
            reopened = SportingLedger(path, clock=lambda: now[0])
            self.assertEqual(reopened.report()["metrics"]["models"][FIXED]["evaluated"], 1)
            # Cannot backfill a prediction for an already run race.
            second = fixtures(race=2)
            with self.assertRaises(ValueError):
                reopened.forecast(second[0], second[1], second[4])

    def test_replay_is_separate_from_prospective_journal(self):
        prog, pre, post, result, _ = fixtures()
        replay = replay_baseline(prog,pre,post,result)
        self.assertEqual(replay["status"], "HISTORICAL_REPLAY_NOT_PROSPECTIVE")
        summary = summarize([replay])
        self.assertEqual(summary["models"][BASELINE_VERSION]["evaluated"], 1)
        self.assertEqual(summary["models"][FIXED]["evaluated"], 0)

    def test_forecast_cutoff_and_missing_full_model(self):
        prog, pre, post, result, _ = fixtures()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"journal.sqlite3"
            now = [START - timedelta(seconds=20)]
            ledger=SportingLedger(path, clock=lambda:now[0])
            with self.assertRaises(ValueError):
                ledger.forecast(prog,pre)
            now[0] = START - timedelta(minutes=10)
            record=ledger.forecast(prog,pre)
            self.assertEqual(record["predictions"][FIXED]["status"],"ABSTENTION")
            self.assertEqual(record["predictions"][BASELINE_VERSION]["status"],"EXPERIMENTAL")
            now[0] = START+timedelta(hours=1)
            settlement=ledger.settle(prog,pre,post,result)
            self.assertFalse(settlement["gamma_updated"])

    def test_two_predictions_scored_as_frozen_after_state_changes(self):
        first = fixtures()
        second = fixtures(race=2, start=START+timedelta(minutes=30))
        now = [START-timedelta(minutes=5)]
        with tempfile.TemporaryDirectory() as tmp:
            ledger = SportingLedger(Path(tmp)/"journal.sqlite3",clock=lambda:now[0])
            a = ledger.forecast(first[0],first[1],first[4])
            b = ledger.forecast(second[0],second[1],second[4])
            self.assertEqual(a["calibration_before"],b["calibration_before"])
            now[0]=START+timedelta(minutes=60)
            x=ledger.settle(*first[:4])
            y=ledger.settle(*second[:4])
            self.assertEqual(x["calibration_after"],y["calibration_before"])
            self.assertNotEqual(b["calibration_before"],y["calibration_before"])
            p5={int(n):p for n,p in b["predictions"][ADAPTIVE]["p5"].items()}
            self.assertAlmostEqual(y["metrics"][ADAPTIVE]["brier"],brier(p5,y["actual_top5"]))
            self.assertEqual(set(y["metrics"][FIXED]["ef_variant_hits"]),{"0","1","2","3"})
            report=ledger.report(start=(START+timedelta(minutes=1)).isoformat())
            self.assertEqual(report["settled_races"],1)
            self.assertEqual(report["metrics"]["models"][FIXED]["evaluated"],1)

    def test_reconciliation_rejection_is_kept_and_retry_can_succeed(self):
        programme, pre, post, result, review = fixtures()
        now = [START-timedelta(minutes=5)]
        with tempfile.TemporaryDirectory() as tmp:
            ledger = SportingLedger(Path(tmp)/"journal.sqlite3",clock=lambda:now[0])
            ledger.forecast(programme,pre,review)
            now[0]=START+timedelta(minutes=60)
            invalid,_=snapshot("result",{**result.payload,"arriveeDefinitive":False},result.fetched_at,id_suffix="not-final")
            with self.assertRaises(ValueError):
                ledger.settle(programme,pre,post,invalid)
            self.assertEqual(ledger.report()["unresolved_reconciliations"],1)
            self.assertEqual(ledger.report()["pending_races"],0)
            ledger.settle(programme,pre,post,result)
            self.assertEqual(ledger.report()["unresolved_reconciliations"],0)
            self.assertEqual(ledger.report()["settled_races"],1)

    def test_capture_budget_and_no_postrace_pre_snapshot(self):
        programme, pre, _, _, _ = fixtures()
        course = programme.payload["programme"]["reunions"][0]["courses"][0]
        course2 = {**course, "numOrdre": 2, "heureDepart": course["heureDepart"]+3600000}
        source = {"payload":{"programme":{"reunions":[{"numOfficiel":1,"courses":[course,course2]}]}},
                  "provenance":{"fetched_at":pre.ref.fetched_at}}
        get_programme = lambda _: source
        get_participants = Mock(return_value={"payload":pre.payload, "provenance":{"fetched_at":pre.ref.fetched_at}})
        report=capture_day("2026-02-01","pre",max_races=1,programme_reader=get_programme,
                           participants_reader=get_participants,clock=lambda:START-timedelta(minutes=5))
        self.assertEqual(report["captured"], 1)
        self.assertEqual(get_participants.call_count, 1)
        self.assertIn("BUDGET_EXCLUDED", [r["status"] for r in report["checks"]])
