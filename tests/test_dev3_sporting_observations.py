"""Synthetic fixtures only. No network, credentials, real horses or archives."""
import hashlib
import os
from pathlib import Path
import tempfile
from app import dev3_private_mobile as private
import json
import io
from contextlib import redirect_stdout
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch

from app import pmu_client
from app.dev3_sporting_observations import (
    FACTOR_TYPES, FACTOR_NAMES, V1_BATCH_NAMES, ObservationError, aggregate_report, collect_coverage,
    collect_public_observation, normalize_observation, project_mobile, retrospective_batch_v1, main,
)

DAY = "2030-01-02"
START = datetime(2030, 1, 2, 14, tzinfo=timezone.utc)
CAPTURE = "2030-01-02T12:00:00+00:00"
NOW = datetime.fromisoformat(CAPTURE)
DAY_MS = int(datetime(2030,1,1,23,tzinfo=timezone.utc).timestamp()*1000)
ROOT = "programme/02012030"


def snap(payload, path, when=CAPTURE):
    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":")).encode()).hexdigest()
    return {"payload": payload, "provenance": {
        "source": "PMU_TURFINFO", "source_url": f"{pmu_client.BASE_URL}/{path}?specialisation=INTERNET",
        "http_status": 200, "content_type": "application/json", "payload_sha256": digest,
        "fetched_at": when}}


def fixture():
    p = {"programme": {"date": DAY_MS, "timezoneOffset": 3600000,
        "reunions": [{"numOfficiel": 1, "dateReunion": DAY_MS, "timezoneOffset": 3600000, "hippodrome": {"code": "FICTIF"},
        "courses": [{"numOrdre": 3, "numReunion": 1, "timezoneOffset": 3600000, "libelle": "Course synthétique", "statut": "PROGRAMMEE",
                     "heureDepart": int(START.timestamp()*1000), "nombreDeclaresPartants": 3,
                     "discipline": "ATTELE", "specialite": "TROT_ATTELE", "distance": 2100,
                     "distanceUnit": "METRE", "parcours": "FICTIF",
                     "conditions": "Test synthétique", "typeDepart": "AUTOSTART",
                     "paris": [{"typePari": "E_QUINTE_PLUS"}]}]}]}}
    r = {"participants": [
        {"numPmu": 1, "idCheval": "synthetic-1", "nom": "Fictif un", "statut": "PARTANT",
         "age": 5, "placeCorde": 1, "nombreVictoires": 0, "musique": "1a", "driver": "Fictif",
         "dernierRapportDirect": {"rapport": 9.99}, "gain_secret": "DO_NOT_COPY"},
        {"numPmu": 2, "idCheval": "synthetic-2", "nom": "Fictif deux", "statut": "PARTANT",
         "age": 6, "placeCorde": 2},
        {"numPmu": 3, "idCheval": "synthetic-3", "nom": "Fictif trois", "statut": "NON_PARTANT"}]}
    return p, r


class SportingObservationTest(unittest.TestCase):
    def build(self, p=None, r=None, when=CAPTURE, **kw):
        fp, fr = fixture()
        return normalize_observation(DAY, 1, 3, snap(fp if p is None else p, ROOT, when),
                                     snap(fr if r is None else r, ROOT+"/R1/C3/participants", when), **kw)

    def test_complete_matrix_and_explicit_absence(self):
        o = self.build()
        self.assertEqual(o["population"], "QUINTE_PLUS")
        self.assertEqual(o["phase"], "OFFICIAL_PUBLIC_CURRENT_UNAUTHENTICATED")
        self.assertFalse(o["model_eligible"])
        self.assertFalse(o["authenticated"])
        self.assertEqual(len(o["roster"]), 3)
        self.assertEqual(o["excluded"], [{"number": 3, "reason": "NON_PARTANT"}])
        for r in o["roster"]:
            self.assertEqual(set(r["factors"]), set(FACTOR_NAMES))
        one, two = o["roster"][:2]
        self.assertEqual(one["factors"]["wins"]["value"], 0)
        self.assertEqual(two["factors"]["wins"]["missing_reason"], "NOT_PROVIDED")
        self.assertIsNone(two["factors"]["wins"]["value"])
        self.assertEqual(one["factors"]["driver"]["source"]["available_at"], CAPTURE)
        self.assertEqual(o["coverage"]["wins"], {"observed": 1, "denominator": 2,
                                                 "missing": {"NOT_PROVIDED": 1}})
        self.assertIsNone(one["factors"]["confrontations"]["value"])

    def test_market_and_unknown_keys_not_copied(self):
        o = self.build()
        for value in [o, project_mobile(o, now=NOW), aggregate_report(o)]:
            encoded = json.dumps(value)
            for x in ("dernierRapportDirect", "rapport", "9.99", "DO_NOT_COPY", "gain_secret"):
                self.assertNotIn(x, encoded)
        aggregate = json.dumps(aggregate_report(o))
        self.assertNotIn("Fictif un", aggregate)
        self.assertNotIn("synthetic-1", aggregate)
        self.assertNotIn("payload_sha256", aggregate)

    def test_mobile_abstains_and_only_active_roster(self):
        dto = project_mobile(self.build(), now=NOW)
        self.assertEqual(dto["schema_version"], "1")
        self.assertEqual(dto["mode"], "RESEARCH")
        self.assertEqual(dto["status"], "ABSTAIN")
        self.assertIsNone(dto["frozen_at"])
        self.assertFalse(dto["provenance_verified"])
        self.assertEqual(dto["candidates"], [])
        self.assertEqual(dto["expected_runners"], 2)
        self.assertEqual([r["number"] for r in dto["runners"]], [1, 2])
        self.assertTrue(all(r["rank"] is None and r["p5"] is None for r in dto["runners"]))
        self.assertIn("confrontations", dto["runners"][0]["missing_factors"])

    def test_reject_mixed_snapshot_identity_and_hash(self):
        p, r = fixture()
        s = snap(r, ROOT+"/R1/C4/participants")
        with self.assertRaisesRegex(ObservationError, "SOURCE_MISMATCH"):
            normalize_observation(DAY, 1, 3, snap(p, ROOT), s)
        s = snap(r, ROOT+"/R1/C3/participants")
        s["payload"]["participants"][0]["age"] = 99
        with self.assertRaisesRegex(ObservationError, "PAYLOAD_DIGEST_MISMATCH"):
            normalize_observation(DAY, 1, 3, snap(p, ROOT), s)

    def test_reject_late_snapshot_including_roster(self):
        with self.assertRaisesRegex(ObservationError, "POST_CUTOFF"):
            self.build(as_of=datetime(2030, 1, 2, 11, tzinfo=timezone.utc))
        with self.assertRaisesRegex(ObservationError, "INVALID_CUTOFF"):
            self.build(as_of=datetime(2030, 1, 2, 13))

    def test_reject_count_duplicates_unknown_status(self):
        p, r = fixture()
        r["participants"].pop()
        with self.assertRaisesRegex(ObservationError, "DECLARED_COUNT_MISMATCH"):
            self.build(p, r)
        for field, value in [("numPmu", 1), ("idCheval", "synthetic-1"), ("statut", "UNKNOWN")]:
            p, r = fixture()
            r["participants"][1][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ObservationError, "INVALID_OR_DUPLICATE"):
                self.build(p, r)

    def test_unknown_units_conflicting_departure_no_guess(self):
        p, r = fixture()
        course = p["programme"]["reunions"][0]["courses"][0]
        course.pop("distanceUnit")
        course["modeDepart"] = "VOLTE"
        o = self.build(p, r)
        f = o["roster"][0]["factors"]
        self.assertEqual(f["distance_m"]["missing_reason"], "UNIT_UNVERIFIED")
        self.assertEqual(f["start_mode"]["missing_reason"], "CONFLICTING_SOURCE")
        self.assertEqual(f["position"]["missing_reason"], "START_UNKNOWN")
        course["typeDepart"] = "VOLTE"
        self.assertEqual(self.build(p, r)["roster"][0]["factors"]["position"]["missing_reason"], "NOT_APPLICABLE")

    def test_duplicate_position_invalidates_active_slots(self):
        p, r = fixture()
        r["participants"][1]["placeCorde"] = 1
        o = self.build(p, r)
        self.assertEqual(o["coverage"]["position"]["observed"], 0)
        self.assertEqual(o["coverage"]["position"]["missing"], {"CONFLICTING_SOURCE": 2})

    def test_historical_capture_never_backdated_or_authenticated(self):
        o = self.build(when="2030-01-03T12:00:00+00:00")
        self.assertEqual(o["phase"], "OFFICIAL_PUBLIC_RETROSPECTIVE")
        self.assertEqual(o["roster"][0]["factors"]["music"]["source"]["available_at"],
                         "2030-01-03T12:00:00+00:00")
        batch = retrospective_batch_v1(o)
        self.assertEqual(batch["schema_version"], "cpk5.source-batch.v1")
        self.assertEqual(len(batch["cells"]), 2*len(V1_BATCH_NAMES))
        self.assertNotIn("confrontations", {c["factor"] for c in batch["cells"]})
        self.assertTrue(all(c["source"] is None or c["source"]["kind"] == "OFFICIAL_PUBLIC_RETROSPECTIVE"
                            for c in batch["cells"]))
        self.assertFalse(o["model_eligible"])
        with self.assertRaisesRegex(ObservationError, "RETROSPECTIVE_ONLY"):
            retrospective_batch_v1(self.build())

    def test_post_result_fields_prevent_current_classification(self):
        p, r = fixture()
        r["participants"][0]["place"] = 1
        o = self.build(p, r)
        self.assertEqual(o["phase"], "OFFICIAL_PUBLIC_RETROSPECTIVE")
        self.assertNotIn('"place": 1', json.dumps(o))
        p, r = fixture()
        p["programme"]["reunions"][0]["courses"][0]["statut"] = "UNKNOWN"
        self.assertEqual(self.build(p, r)["phase"], "OFFICIAL_PUBLIC_PHASE_UNKNOWN")

    def test_population_not_inferred_from_super_pick5(self):
        p, r = fixture()
        p["programme"]["reunions"][0]["courses"][0]["paris"] = [{"typePari": "E_SUPER_PICK5"}]
        self.assertEqual(self.build(p, r)["population"], "UNKNOWN")
        p["programme"]["reunions"][0]["courses"][0]["hasEParis"]=True
        ordinary=self.build(p,r)
        self.assertEqual(ordinary["population"],"ORDINARY")
        with self.assertRaisesRegex(ObservationError,"TARGET_NOT_VERIFIED_QUINTE_PLUS"):
            project_mobile(ordinary,now=NOW)

    def test_read_only_transport_reused_and_batch_rejection(self):
        p, r = fixture()
        with patch.object(pmu_client, "get_programme_snapshot", return_value=snap(p, ROOT)) as a, \
             patch.object(pmu_client, "get_participants_snapshot",
                          return_value=snap(r, ROOT+"/R1/C3/participants")) as b:
            self.assertEqual(collect_public_observation(DAY, 1, 3)["population"], "QUINTE_PLUS")
            a.assert_called_once_with(DAY)
            b.assert_called_once_with(DAY, 1, 3)
        with patch.object(pmu_client, "get_programme_snapshot", side_effect=pmu_client.PMUError("private")):
            result = collect_coverage([(DAY, 1, 3)])
            self.assertEqual(result, {"reports": [], "attempted": 1, "accepted": 0,
                                      "rejected": {"SOURCE_UNAVAILABLE": 1},
                                      "excluded_races":[{"race_id": DAY+"/R1/C3", "reason": "SOURCE_UNAVAILABLE"}]})
        with self.assertRaisesRegex(ObservationError, "INVALID_BATCH"):
            collect_coverage([(DAY, 1, 3), (DAY, 1, 3)])


    def test_gain_raw_zero_missing_invalid_and_no_conversion(self):
        p,r=fixture()
        r["participants"][0]["gainsParticipant"]={"gainsCarriere":0}
        r["participants"][1]["gainsParticipant"]={"gainsCarriere": "100"}
        o=self.build(p,r)
        fs=o["roster"][0]["factors"]
        self.assertEqual(fs["gains_carriere_raw"]["value"],0)
        self.assertIsNone(fs["gains_carriere_raw"]["unit"])
        self.assertEqual(fs["gains_carriere_eur"]["missing_reason"],"UNIT_UNVERIFIED")
        self.assertEqual(o["roster"][1]["factors"]["gains_carriere_raw"]["missing_reason"],"INVALID_FORMAT")
        self.assertEqual(o["roster"][2]["factors"]["gains_carriere_raw"]["missing_reason"],"NOT_PROVIDED")

    def test_gains_exact_public_display_scope_and_unit(self):
        p,r=fixture()
        rows=[]
        for i,q in enumerate(r["participants"]):
            q["gainsParticipant"]={"gainsCarriere":i*100}
            rows.append({"number":q["numPmu"],"name":q["nom"],"euro":i})
        display={"race_id":DAY+"/R1/C3","source_url":"https://www.pmu.fr/turf/02012030/r1/c3/",
                 "captured_at":CAPTURE,"rows":rows}
        o=self.build(p,r,gain_display=display)
        self.assertEqual(o["roster_check"],"PUBLIC_DISPLAY_ROSTER_MATCHED")
        self.assertEqual(o["coverage"]["gains_carriere_eur"]["observed"],2)
        self.assertEqual(o["roster"][0]["factors"]["gains_carriere_eur"]["value"],0)
        self.assertEqual(o["roster"][1]["factors"]["gains_carriere_raw"]["unit"],"EUR_CENT")
        self.assertFalse(o["model_eligible"])
        display["rows"][1]["euro"]=2
        with self.assertRaisesRegex(ObservationError,"GAIN_DISPLAY_UNIT_UNVERIFIED"):
            self.build(p,r,gain_display=display)
        display["rows"][1]["name"]="Autre"
        with self.assertRaisesRegex(ObservationError,"GAIN_DISPLAY_ROSTER_DIVERGENT"):
            self.build(p,r,gain_display=display)

    def test_calendar_rejects_wrong_day_and_accepts_local_midnight(self):
        p,r=fixture()
        c=p["programme"]["reunions"][0]["courses"][0]
        c["heureDepart"]+=86400000
        with self.assertRaisesRegex(ObservationError,"COURSE_DATE_MISMATCH"):
            self.build(p,r)
        c["heureDepart"]=DAY_MS # Jan 1 UTC, but Jan 2 source-local midnight.
        o=self.build(p,r,when="2030-01-01T22:55:00+00:00")
        self.assertEqual(o["phase"],"OFFICIAL_PUBLIC_CURRENT_UNAUTHENTICATED")
        c["heureDepart"]+=86400000
        c["isDepartAJPlusUn"]=True
        self.assertEqual(self.build(p,r)["phase"],"OFFICIAL_PUBLIC_CURRENT_UNAUTHENTICATED")
        p["programme"]["date"]+=86400000
        with self.assertRaisesRegex(ObservationError,"PROGRAMME_DATE_MISMATCH"):
            self.build(p,r)

    def test_roster_and_snapshot_time_rejections(self):
        p,r=fixture()
        c=p["programme"]["reunions"][0]["courses"][0]
        c["participants"]=[{"numPmu":q["numPmu"],"idCheval":q["idCheval"]} for q in r["participants"]]
        self.assertEqual(self.build(p,r)["roster_check"],"EMBEDDED_ROSTER_MATCHED")
        c["participants"][1]["idCheval"]="autre"
        with self.assertRaisesRegex(ObservationError,"EMBEDDED_ROSTER_DIVERGENT"):
            self.build(p,r)
        p,r=fixture()
        r["numReunion"]=2
        with self.assertRaisesRegex(ObservationError,"PARTICIPANTS_IDENTITY_MISMATCH"):
            self.build(p,r)
        p,r=fixture()
        with self.assertRaisesRegex(ObservationError,"SNAPSHOT_SKEW"):
            normalize_observation(DAY,1,3,snap(p,ROOT),snap(r,ROOT+"/R1/C3/participants","2030-01-02T12:06:00+00:00"))

    def test_mobile_only_quinte_and_fresh_current_or_explicit_history(self):
        p,r=fixture()
        c=p["programme"]["reunions"][0]["courses"][0]
        c["paris"]=[{"typePari":"E_SUPER_PICK5"}]
        with self.assertRaisesRegex(ObservationError,"TARGET_NOT_VERIFIED_QUINTE_PLUS"):
            project_mobile(self.build(p,r),now=NOW)
        with self.assertRaisesRegex(ObservationError,"STALE_CURRENT_OBSERVATION"):
            project_mobile(self.build(),now=NOW+timedelta(minutes=16))
        h=self.build(when="2030-01-03T12:00:00+00:00")
        when=datetime(2030,1,3,12,tzinfo=timezone.utc)
        with self.assertRaisesRegex(ObservationError,"TARGET_PHASE_NOT_CURRENT"):
            project_mobile(h,now=when)
        dto=project_mobile(h,now=when,allow_history=True)
        self.assertTrue(dto["sporting_facts_v1"]["is_history"])
        self.assertEqual(len(dto["sporting_facts_v1"]["non_partants"]),1)

    def test_public_discipline_contexts_are_separate(self):
        p,r=fixture()
        c=p["programme"]["reunions"][0]["courses"][0]
        for discipline,speciality,expected in (("ATTELE","TROT_ATTELE","ATTELE_AUTOSTART"),
            ("PLAT","PLAT","PLAT"),("HAIE","OBSTACLE","HAIE"),("STEEPLECHASE","OBSTACLE","STEEPLECHASE")):
            c["discipline"],c["specialite"]=discipline,speciality
            self.assertEqual(self.build(p,r)["roster"][0]["factors"]["sporting_family"]["value"],expected)
        c["discipline"],c["specialite"],c["typeDepart"]="ATTELE","TROT_ATTELE","VOLTE"
        self.assertEqual(self.build(p,r)["roster"][0]["factors"]["sporting_family"]["value"],"ATTELE_VOLTE")

    def test_explicit_surface_conflict_and_ground_time(self):
        p,r=fixture()
        c=p["programme"]["reunions"][0]["courses"][0]
        c.update(typePiste="GAZON",parcours="PISTE EN SABLE FIBRE",penetrometre={"intitule":"PSF"})
        f=self.build(p,r)["roster"][0]["factors"]
        self.assertEqual(f["surface"]["missing_reason"],"CONFLICTING_SOURCE")
        c.update(typePiste="HERBE",parcours="GAZON",penetrometre={"intitule":"Très lourd","heureMesure":"2030-01-02T11:00"})
        f=self.build(p,r)["roster"][0]["factors"]
        self.assertEqual(f["surface"]["value"],"GAZON")
        self.assertEqual(f["ground"]["value"],"Très lourd")
        self.assertEqual(f["ground"]["measured_at"],"2030-01-02T10:00:00+00:00")
        c["penetrometre"]["heureMesure"]="2030-01-02T14:00"
        self.assertEqual(self.build(p,r)["roster"][0]["factors"]["ground"]["missing_reason"],"MEASUREMENT_AFTER_CAPTURE")

    def test_coverage_v2_applicability(self):
        for mode, expected in (
            ("VOLTE", ("NOT_APPLICABLE", 0, 3, 0, 0, 0, None)),
            (None, ("UNKNOWN", 0, 0, 3, 0, 0, None)),
            ("AUTOSTART", ("PARTIAL", 3, 0, 0, 2, 1, 2/3)),
        ):
            with self.subTest(mode=mode):
                p, r = fixture()
                r["participants"][2]["statut"] = "PARTANT"
                p["programme"]["reunions"][0]["courses"][0]["typeDepart"] = mode
                report = aggregate_report(self.build(p, r))
                dto = report["coverage_v2"]
                self.assertEqual(dto["schema_version"], "cpk5.sporting-coverage.v2")
                fields = dto["factors"]
                self.assertEqual(fields["distance_m"]["scope"], "RACE")
                self.assertEqual(fields["distance_m"]["observed"], 1)
                self.assertEqual(report["coverage"]["distance_m"]["denominator"], 3)
                position = fields["position"]
                self.assertEqual(tuple(position[k] for k in (
                    "status", "applicable", "not_applicable", "unknown",
                    "observed", "missing", "rate")), expected)

    def test_forecast_validity_is_not_issue_time(self):
        p, r = fixture()
        future = int((NOW + timedelta(hours=1)).timestamp()*1000)
        meteo = {"datePrevision":future, "nebulositeLibelleLong":"Clair", "temperature":15}
        p["programme"]["reunions"][0]["meteo"] = meteo

        def weather():
            return self.build(p, r)["roster"][0]["factors"]

        fields = weather()
        stamp = fields["weather_forecast_at"]
        self.assertEqual(stamp["raw_date_prevision_ms"], future)
        self.assertIsNone(stamp["issued_at"])
        self.assertIsNone(stamp["valid_at"])
        self.assertEqual(fields["weather_description"]["missing_reason"], "FORECAST_TIME_UNVERIFIED")
        meteo.update(dateValidite=future, dateEmission=future-7200000)
        fields = weather()
        stamp = fields["weather_forecast_at"]
        self.assertLess(stamp["issued_at"], stamp["available_at"])
        self.assertLess(stamp["available_at"], stamp["valid_at"])
        self.assertEqual(fields["weather_description"]["value"], "Clair")
        meteo["dateEmission"] = future
        fields = weather()
        self.assertEqual(fields["weather_forecast_at"]["missing_reason"], "ISSUED_AFTER_CAPTURE")
        self.assertIsNone(fields["weather_description"]["value"])
        self.assertIsNone(fields["weather_description"]["raw_weather"]["temperature"]["value"])

    def test_mobile_versioned_coverage(self):
        for mode, expected in (
            ("VOLTE", ("NOT_APPLICABLE", 0, 3, 0, 0, 0, None)),
            (None, ("UNKNOWN", 0, 0, 3, 0, 0, None)),
            ("AUTOSTART", ("PARTIAL", 3, 0, 0, 2, 1, 2/3)),
        ):
            with self.subTest(mode=mode):
                p, r = fixture()
                r["participants"][2]["statut"] = "PARTANT"
                p["programme"]["reunions"][0]["courses"][0]["typeDepart"] = mode
                obs = self.build(p, r)
                legacy = project_mobile(obs, now=NOW)
                self.assertNotIn("sporting_facts_v2", legacy)
                mobile = project_mobile(obs, now=NOW, facts_version=2)
                facts = mobile.pop("sporting_facts_v2")
                self.assertEqual(mobile, legacy)
                self.assertEqual(facts["schema_version"], "cpk5.sporting-facts.v2")
                fields = facts["coverage_v2"]["factors"]
                self.assertEqual(fields["distance_m"]["observed"], 1)
                position = fields["position"]
                self.assertEqual(tuple(position[k] for k in (
                    "status", "applicable", "not_applicable", "unknown",
                    "observed", "missing", "rate")), expected)
                self.assertEqual(sum(position["missing_reasons"].values()), expected[5])

    def test_mobile_no_silent_fallback(self):
        obs = self.build()
        del obs["coverage_v2"]
        self.assertEqual(project_mobile(obs, now=NOW)["schema_version"], "1")
        for version in (2, 3, True):
            with self.assertRaises(ObservationError):
                project_mobile(obs, now=NOW, facts_version=version)

    def test_faq_context_is_read_only_and_conservative(self):
        from app.dev3_sporting_observations import faq_context_v1
        p, r = fixture()
        r["participants"][0]["handicapDistance"] = 2100
        first, _, excluded = self.build(p, r)["roster"]
        c = p["programme"]["reunions"][0]["courses"][0]
        c.update(typeDepart="VOLTE", distance=2700)
        second = self.build(p, r)["roster"][0]
        before = json.dumps(first)
        result = faq_context_v1(first, second)
        self.assertFalse(result["strict_match"])
        self.assertFalse(result["model_eligible"])
        for key in ("sporting_family", "start_mode", "distance_m"):
            self.assertEqual(result["axes"][key], "DIFFERENT")
        same = faq_context_v1(first, first)
        self.assertFalse(same["strict_match"])
        self.assertEqual(same["axes"]["handicap_distance_raw"], "UNIT_UNVERIFIED")
        self.assertEqual(same["axes"]["handicap_weight_raw"], "NOT_APPLICABLE")
        for key in ("weather_description", "surface", "ground"):
            self.assertEqual(same["axes"][key], "UNKNOWN")
        self.assertEqual(before, json.dumps(first))
        with self.assertRaises(ObservationError):
            faq_context_v1(first, excluded)

    def test_cli_outputs_only_aggregate(self):
        p, r = fixture()
        with patch.object(pmu_client, "get_programme_snapshot", return_value=snap(p, ROOT)), \
             patch.object(pmu_client, "get_participants_snapshot",
                          return_value=snap(r, ROOT+"/R1/C3/participants")):
            out = io.StringIO()
            with redirect_stdout(out):
                code = main(["--race", DAY+"/R1/C3"])
            report = json.loads(out.getvalue())
            self.assertEqual(code, 0)
            self.assertEqual(report["accepted"], 1)
            self.assertEqual(report["reports"][0]["race_id"], DAY+"/R1/C3")
            fields = report["reports"][0]["coverage_v2"]["factors"]
            self.assertEqual(fields["position"]["applicable"], 2)
            self.assertEqual(fields["position"]["rate"], 1)
            self.assertNotIn("Fictif un", out.getvalue())
            self.assertNotIn("payload_sha256", out.getvalue())


@unittest.skipUnless(os.name == "posix", "POSIX private file permissions")
class PrivateMobileTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "capture.json"
        self.args = ["--race", DAY+"/R1/C3", "--private-output", str(self.path),
                     "--expect-title", "Course synthétique"]

    def export(self, p, r, now=NOW, error=None):
        out = io.StringIO()
        with patch.object(private, "_now", return_value=now), redirect_stdout(out), \
             patch.object(pmu_client, "get_programme_snapshot",
                          return_value=snap(p, ROOT), side_effect=error), \
             patch.object(pmu_client, "get_participants_snapshot",
                          return_value=snap(r, ROOT+"/R1/C3/participants")):
            code = private.main(self.args)
        self.assertNotIn("Fictif", out.getvalue())
        self.assertNotIn("SECRET", out.getvalue())
        return code, out.getvalue().strip()

    def test_private_projection_and_no_overwrite(self):
        p, r = fixture()
        r["participants"][0]["gainsParticipant"] = {"gainsCarriere":1200}
        self.assertEqual(self.export(p, r), (0, "PRIVATE_MOBILE_V2_SAVED"))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        raw = self.path.read_text(encoding="utf-8")
        self.assertNotIn("dernierRapport", raw)
        self.assertNotIn("DO_NOT_COPY", raw)
        dto = json.loads(raw)
        self.assertEqual(dto["race_id"], DAY+"/R1/C3")
        self.assertEqual(dto["status"], "ABSTAIN")
        self.assertEqual(dto["candidates"], [])
        self.assertTrue(all(x["p5"] is None and x["rank"] is None for x in dto["runners"]))
        self.assertEqual(dto["sporting_facts_v2"]["coverage_v2"]["factors"]["position"]["applicable"], 2)
        fields = dto["sporting_facts_v1"]["runners"][0]["factors"]
        self.assertIsNone(fields["gains_carriere_raw"]["unit"])
        self.assertIsNone(fields["gains_carriere_eur"]["value"])
        self.assertEqual(self.export(p, r), (1, "OUTPUT_EXISTS"))
        self.assertEqual(raw, self.path.read_text(encoding="utf-8"))

    def test_reject_mismatch_ordinary_and_roster(self):
        for change in ({"numOrdre":4}, {"nombreDeclaresPartants":4},
                       {"libelle":"Autre"}, {"paris":[{"typePari":"E_SIMPLE_GAGNANT"}]},
                       {"participants":[{"numPmu":8}]}):
            p, r = fixture()
            p["programme"]["reunions"][0]["courses"][0].update(change)
            self.assertEqual(self.export(p, r)[0], 1)
        p, r = fixture()
        p["programme"]["date"] += 86400000
        self.assertEqual(self.export(p, r)[0], 1)
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_source_time_and_destination_refusals(self):
        p, r = fixture()
        for now, reason in ((NOW+timedelta(days=1), "NOT_TODAY"),
                            (NOW+timedelta(minutes=16), "STALE_CURRENT_OBSERVATION"),
                            (START, "STALE_CURRENT_OBSERVATION")):
            self.assertEqual(self.export(p, r, now), (1, reason))
        self.assertEqual(self.export(p, r, error=pmu_client.PMUError("SECRET")),
                         (1, "SOURCE_UNAVAILABLE"))
        self.path.parent.chmod(0o755)
        self.assertEqual(self.export(p, r), (1, "PRIVATE_DIRECTORY_REQUIRED"))
        self.assertEqual(list(self.path.parent.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
