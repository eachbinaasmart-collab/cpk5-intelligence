"""Synthetic responses only; no real races or credentials."""
import hashlib
import json
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from fastapi.testclient import TestClient
from mobile_api import project, create_app, ConsultationError, context_kind, LIMIT
from app import pmu_client

DAY = "2030-01-02"
NOW = datetime(2030, 1, 2, 12, tzinfo=timezone.utc)
START = NOW + timedelta(hours=2)
ROOT = "programme/02012030"
TOKEN = "synthetic-test-only-" + "x"*32

def snap(payload,path,when=NOW):
    return {"payload":payload,"provenance":{"source":"PMU_TURFINFO",
            "source_url":f"{pmu_client.BASE_URL}/{path}?specialisation=INTERNET",
            "http_status":200,"content_type":"application/json",
            "payload_sha256":hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest(),
            "fetched_at":when.isoformat()}}

def fixture():
    c={"numOrdre":3,"libelle":"Course fictive","statut":"PROGRAMMEE","heureDepart":int(START.timestamp()*1000),
       "nombreDeclaresPartants":3,"discipline":"ATTELE","specialite":"TROT_ATTELE","distance":2100,
       "distanceUnit":"METRE","parcours":"FICTIF","conditions":"Conditions fictives","typeDepart":"AUTOSTART",
       "paris":[{"typePari":"E_QUINTE_PLUS"}]}
    midnight=int(datetime(2030,1,1,23,tzinfo=timezone.utc).timestamp()*1000)
    p={"programme":{"date":midnight,"reunions":[{"numOfficiel":1,"dateReunion":midnight,"hippodrome":{"code":"FICTIF"},"courses":[c]}]}}
    r={"participants":[{"numPmu":1,"idCheval":"f1","nom":"Exemple A","statut":"PARTANT","age":5,"musique":"1a",
                        "placeCorde":1,"nombreVictoires":0,"dernierRapportDirect":{"rapport":9.5}},
                       {"numPmu":2,"idCheval":"f2","nom":"Exemple B","statut":"PARTANT","placeCorde":2},
                       {"numPmu":3,"idCheval":"f3","nom":"Exemple C","statut":"NON_PARTANT"}]}
    return p,r,c

def build(p=None,r=None,when=NOW,other=NOW):
    fp,fr,_=fixture()
    return project(DAY,snap(p if p is not None else fp,ROOT,when),
                   snap(r if r is not None else fr,ROOT+"/R1/C3/participants",other),now=NOW)

class MobileApiTests(unittest.TestCase):
    def test_schema_and_shared_fixture_exact(self):
        from jsonschema import Draft202012Validator, FormatChecker
        root=Path(__file__).resolve().parents[1]
        dto=build()
        for name in ("race-v1.schema.json","consultation-v1.schema.json"):
            schema=json.loads((root/"contract"/name).read_text())
            Draft202012Validator.check_schema(schema)
            Draft202012Validator(schema,format_checker=FormatChecker()).validate(dto)
        shared=json.loads((root/"app/src/test/resources/consultation-synthetic.json").read_text())
        self.assertEqual(dto,shared)

    def test_complete(self):
        d=build();f=d["sporting_facts_v1"]
        self.assertEqual(d["status"],"ABSTAIN")
        self.assertEqual(f["population"],"QUINTE_PLUS")
        self.assertEqual((d["expected_runners"],f["declared_count"],len(f["excluded"])),(2,3,1))
        self.assertEqual(len(f["coverage"]),31)
        self.assertEqual(f["discipline_context"],"ATTELE_AUTOSTART")
        self.assertEqual(f["runners"][0]["factors"]["wins"]["value"],0)
        self.assertIsNone(f["runners"][0]["factors"]["career_gains"]["value"])
        self.assertNotIn("dernierRapportDirect",json.dumps(d))
        self.assertEqual(d["candidates"],[])
    def test_day_shift(self):
        p,r,c=fixture();c["heureDepart"]+=86400000
        with self.assertRaisesRegex(ConsultationError,"PROGRAMME_DATE_MISMATCH"): build(p,r)
    def test_programme_date_shift(self):
        p,r,c=fixture();p["programme"]["date"]+=86400000
        with self.assertRaisesRegex(ConsultationError,"PROGRAMME_DATE_MISMATCH"): build(p,r)
    def test_weather_declared_forecast(self):
        p,r,c=fixture()
        p["programme"]["reunions"][0]["meteo"]={"nebulositeLibelleLong":"Fictif", "datePrevision":int(NOW.timestamp()*1000)}
        f=build(p,r)["sporting_facts_v1"]
        self.assertEqual(f["coverage"]["weather"]["observed"],2)
        self.assertTrue(f["runners"][0]["factors"]["weather"]["value"].startswith("Prévision PMU"))
    def test_wrong_population(self):
        p,r,c=fixture();c["paris"]=[{"typePari":"E_SUPER_PICK5"}]
        with self.assertRaisesRegex(ConsultationError,"QUINTE_ABSENT"): build(p,r)
    def test_missing_runner(self):
        p,r,c=fixture();r["participants"].pop()
        with self.assertRaisesRegex(ConsultationError,"HANDOFF_REJECTED"): build(p,r)
    def test_duplicate_runner(self):
        p,r,c=fixture();r["participants"][1]["numPmu"]=1
        with self.assertRaisesRegex(ConsultationError,"HANDOFF_REJECTED"): build(p,r)
    def test_old_or_future(self):
        for t in [NOW-timedelta(minutes=6),NOW+timedelta(seconds=1)]:
            with self.assertRaisesRegex(ConsultationError,"CAPTURE_EXPIRED_OR_FUTURE"):build(when=t)
    def test_skew(self):
        with self.assertRaisesRegex(ConsultationError,"CAPTURE_SKEW"):build(when=NOW-timedelta(seconds=121))
    def test_five_disciplines(self):
        for discipline,speciality,mode,expected in [
          ("PLAT","PLAT",None,"PLAT"),("HAIES","HAIES",None,"HAIES"),
          ("STEEPLE_CHASE","STEEPLE_CHASE",None,"STEEPLE_CHASE"),
          ("ATTELE","TROT_ATTELE","VOLTE","ATTELE_VOLTE"),
          ("ATTELE","TROT_ATTELE","AUTOSTART","ATTELE_AUTOSTART"),
          ("ATTELE","TROT_ATTELE",None,"ATTELE_DEPART_INCONNU")]:
            with self.subTest(expected=expected):
                p,r,c=fixture();c.update(discipline=discipline,specialite=speciality,typeDepart=mode)
                self.assertEqual(build(p,r)["sporting_facts_v1"]["discipline_context"],expected)
    def test_auth_and_no_cache(self):
        client=TestClient(create_app(TOKEN,lambda day:build()))
        self.assertEqual(client.get("/api/mobile/v1/quinte",params={"date":DAY}).status_code,401)
        response=client.get("/api/mobile/v1/quinte",params={"date":DAY},headers={"Authorization":"Bearer "+TOKEN})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers["Cache-Control"],"no-store")
        self.assertEqual(response.json()["status"],"ABSTAIN")
        self.assertEqual(client.post("/api/mobile/v1/quinte",params={"date":DAY}).status_code,405)
    def test_no_unconfigured_service(self):
        client=TestClient(create_app("short",lambda _:build()))
        self.assertEqual(client.get("/api/mobile/v1/quinte",params={"date":DAY}).status_code,503)
    def test_unavailable_no_details(self):
        def fail(_):raise ValueError("never show private details")
        client=TestClient(create_app(TOKEN,fail))
        response=client.get("/api/mobile/v1/quinte",params={"date":DAY},headers={"Authorization":"Bearer "+TOKEN})
        self.assertEqual(response.status_code,503)
        self.assertNotIn("private details",response.text)
    def test_payload_limit(self):
        client=TestClient(create_app(TOKEN,lambda _:{"big":"a"*(LIMIT+1)}))
        self.assertEqual(client.get("/api/mobile/v1/quinte",params={"date":DAY},headers={"Authorization":"Bearer "+TOKEN}).status_code,422)
