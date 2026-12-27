import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from app.capture import capture_status, priority
from app.main import SportingInput, sporting_analysis
from app.sport_context import add_context
from app.sporting_engine import analyze_sport
from scripts.pmu_live_audit import scheduled_forecast


def runner(**fields):
    return dict({"nom": "Test", "numPmu": 1, "statut": "PARTANT", "idCheval": "H",
                 "driver": "A. TEST", "entraineur": "T", "nombreCourses": 4,
                 "nombreVictoires": 1, "musique": "1m2m4mDa",
                 "gainsParticipant": {"gainsCarriere": 12000}}, **fields)


COURSE = {"hippodrome": {"codeHippodrome": "VIN"}, "distance": 2175, "distanceUnit": "METRE"}


class ContextTests(unittest.TestCase):
    def test_career_and_change_of_discipline(self):
        data = sporting_analysis(SportingInput(participants=[runner()], discipline="PLAT", course=COURSE))
        row = data["rows"][0]
        self.assertIsNone(row["score"])
        context = row["context"]
        self.assertEqual(context["career"]["win_rate"], .25)
        self.assertEqual(context["career"]["earnings_per_start_raw"], 3000)
        self.assertEqual(context["profile"], "OTHER_DISCIPLINE_ONLY")
        self.assertEqual(context["other_disciplines"]["m"]["top5"], 3)
        self.assertEqual(context["other_disciplines"]["a"]["dq"], 1)

    def test_no_fake_percentages_for_debut(self):
        debut = runner(musique=None, nombreCourses=0, nombreVictoires=0, indicateurInedit=True)
        out = sporting_analysis(SportingInput(participants=[debut], discipline="ATTELE"))
        context = out["rows"][0]["context"]
        self.assertEqual(context["profile"], "DEBUT")
        self.assertEqual(context["rider_role"], "driver")
        self.assertIsNone(context["career"]["earnings_per_start_raw"])
        self.assertIsNone(context["trainer"]["top5_rate"])
        self.assertEqual(out["ticket"], [])

    def test_context_does_not_modify_selection(self):
        rows = [runner()]
        base = analyze_sport(rows, "MONTE")
        past = dict(track="VIN", distance_m=2175, code="2", trainer="T", rider="A. TEST", discipline="m")
        history = {"H": [past, dict(past, code="D", distance_m=2100)],
                   "B": [dict(past, discipline="a"), dict(past, code="6")]}
        calculated = add_context(analyze_sport(rows, "MONTE"), rows, COURSE, history)
        context = calculated["rows"][0].pop("context")
        calculated.pop("context")
        self.assertEqual(base, calculated)
        self.assertEqual(context["rider_role"], "jockey")
        self.assertEqual(context["rider"]["starts"], 3)
        self.assertEqual(context["trainer"]["top5"], 1)
        self.assertEqual(context["distance_m"]["starts"], 1)
        self.assertEqual(context["track"]["starts"], 2)
        self.assertEqual(context["track"]["dq"], 1)

    def test_context_rejects_invalid_values(self):
        rows = [runner(nombreVictoires=5, gainsParticipant={"gainsCarriere": -1})]
        out = sporting_analysis(SportingInput(participants=rows, discipline="MONTE",
                                              course=dict(COURSE, distanceUnit="MILE")))
        self.assertIsNone(out["context"]["distance_m"])
        career = out["rows"][0]["context"]["career"]
        self.assertIsNone(career["win_rate"])
        self.assertIsNone(career["earnings_per_start_raw"])


class TimingTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
        self.ms = int(self.now.timestamp() * 1000)
        self.start = {"heureDepart": self.ms + 60000}

    def test_priority_and_timestamp_boundary(self):
        self.assertLess(priority(self.start, self.ms), priority({}, self.ms))
        self.assertLess(priority(self.start, self.ms), priority({"heureDepart": self.ms}, self.ms))
        t = self.now.isoformat()
        self.assertEqual(capture_status(self.start, t, t), "BEFORE_SCHEDULE")
        self.assertEqual(capture_status(self.start, t, "2026-12-27T13:01:00+01:00"), "AT_OR_AFTER_SCHEDULE")
        self.assertEqual(capture_status(self.start, t, "2026-12-27T12:00:00"), "UNKNOWN")

    def test_late_forecast_rejected_and_abstention_preserved(self):
        with patch("scripts.pmu_live_audit.datetime") as clock:
            clock.now.return_value = self.now
            result = scheduled_forecast(self.start, {"participants": [runner()]}, "MONTE")
            self.assertEqual(result["status"], "ABSTAIN")
            self.assertEqual(result["generated_at"], self.now.isoformat())
            late = scheduled_forecast({"heureDepart": self.ms}, {"participants": [runner()]}, "MONTE")
            self.assertEqual(late, {"status": "TOO_LATE"})

    def test_results_excluded_from_capture(self):
        for fields in ({"ordreArrivee": 3}, {"incident": "TOMBE"}, {"commentaireApresCourse": "texte"}):
            result = scheduled_forecast(self.start, {"participants": [runner(**fields)]}, "MONTE")
            self.assertEqual(result, {"status": "RESULT_PRESENT"})

    def test_archived_context_excludes_same_day_results(self):
        from app.pmu_quality import provenance_record
        from scripts.sport_archive import build_index, before

        def snap(kind, payload):
            proof = provenance_record(source_url="fixture", fetched_at="2026-12-25T15:00:00Z",
                                      http_status=200, content_type="application/json",
                                      raw_body=b"", payload=payload)
            return dict(race_date="2026-12-25", meeting=1, race=1, snapshot_type=kind,
                        provenance=proof, payload=payload)

        rows = [runner(), runner(idCheval="B", numPmu=2, driver="B")]
        race = dict(COURSE, ordreArrivee=[[1], [2]], arriveeDefinitive=True, discipline="MONTE")
        target = snap("participants", {"participants": rows})
        index = build_index([{"snapshots": [target, snap("result", race)]}])
        self.assertEqual(before(index, target), {})
        target["race_date"] = "2026-12-26"
        target["provenance"]["fetched_at"] = "2026-12-26T08:00:00Z"
        analysis = add_context(analyze_sport(rows, "MONTE"), rows, COURSE, before(index, target))
        data = analysis["rows"][0]["context"]
        self.assertEqual(data["track"]["starts"], 1)
        self.assertEqual(data["distance_m"]["starts"], 1)
        self.assertEqual(data["trainer"]["starts"], 2)
        self.assertEqual(data["rider"]["starts"], 1)
