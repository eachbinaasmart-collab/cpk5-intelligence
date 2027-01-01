import copy
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from scripts.shadow_health_receipt import receipt

class HealthReceiptTests(unittest.TestCase):
    def setUp(self):
        self.identity={"race_date":"2027-01-01","meeting":1,"race":6}
        self.f={"race_id":"2027-01-01/R1/C6","status":"FROZEN_SHADOW_RESEARCH",
                "scheduled_start":"2027-01-01T14:15:00+00:00","frozen_at":"2027-01-01T13:53:00+00:00",
                "private_research_only":True,"market_policy":"EXCLUDED","selection":None,"public_status":"ABSTENTION",
                "modules":{k:{"version":"test","p5":None if k=="RIC_FULL" else {"1":.4},"p5_calibrated":None}
                           for k in ("UNIFORM","MUSIC","RIC_REDUCED","RIC_FULL")}}
        self.f["modules"]["RIC_FULL"]["reason"]="SPORTING_MODEL_UNVALIDATED"
        self.s={"race_id":self.f["race_id"],"status":"SETTLED_SHADOW_RESEARCH","public_status":"ABSTENTION",
                "available_at":"2027-01-01T15:34:00+00:00","official":{"late_nonstarters":[]}}
        self.row={**self.identity,"scheduled_start":self.f["scheduled_start"],"created_at":"2027-01-01 13:53:01",
                  "settlement_created_at":"2027-01-01 15:34:01"}
        self._encode()
        self.fp={**self.identity,"forecast_sha256":self.row["forecast_sha256"],
                 "created_at":self.row["created_at"],"scheduled_start":self.row["scheduled_start"]}
        self.sp={**self.identity,"forecast_sha256":self.row["forecast_sha256"],
                 "settlement_sha256":self.row["settlement_sha256"],"created_at":self.row["settlement_created_at"]}
    def _encode(self):
        def add(kind,body):
            raw=json.dumps(body,sort_keys=True)+"\n"
            self.row[kind+"_json"]=raw
            self.row[kind+"_sha256"]=hashlib.sha256(raw.encode()).hexdigest()
        add("forecast",self.f);self.s["forecast_sha256"]=self.row["forecast_sha256"];add("settlement",self.s)
    def _checked(self,raw,digest):
        if hashlib.sha256(raw.encode()).hexdigest()!=digest:raise ValueError("hash")
        return json.loads(raw)
    def _utc(self,value,db_clock=False):
        d=datetime.fromisoformat(value)
        return d.replace(tzinfo=timezone.utc) if d.tzinfo is None and db_clock else d
    def _verify(self,f,s,digest,reader):
        for i,kind in enumerate(("programme","participants","participants","result")):
            reader.read(SimpleNamespace(snapshot_id=f"PRIVATE-{i}",snapshot_type=kind))
        return s
    def invoke(self,verify=None):
        journal=SimpleNamespace(read_race=lambda _:self.row)
        reader=SimpleNamespace(read=lambda ref:object(),
            read_forecast_commitment=lambda **_:self.fp,read_settlement_commitment=lambda **_:self.sp)
        return receipt(self.identity,journal=journal,reader=reader,checked_document=self._checked,
                       verify_pair=verify or self._verify,utc_time=self._utc)
    def test_receipt_is_sanitized_and_distinguishes_abstention(self):
        r=self.invoke()
        self.assertEqual(r["restored"],4)
        self.assertEqual(r["modules"]["RIC_FULL"]["decision"],"ABSTENTION")
        self.assertEqual(r["server_forecast_created_at_utc"],"2027-01-01T13:53:01+00:00")
        self.assertNotIn("PRIVATE-",json.dumps(r));self.assertNotIn('"p5"',json.dumps(r))
        self.assertEqual(r["sporting_validation"],"NOT_ESTABLISHED")
    def test_missing_or_duplicate_snapshot_must_fail(self):
        def incomplete(f,s,digest,reader):return s
        with self.assertRaises(ValueError):self.invoke(incomplete)
        def duplicate(f,s,digest,reader):
            for k in ("programme","participants","participants","result"):
                reader.read(SimpleNamespace(snapshot_id="same",snapshot_type=k))
            return s
        with self.assertRaises(ValueError):self.invoke(duplicate)
    def test_tampered_documents_or_server_commitment_rejected(self):
        self.row["settlement_json"]+=" "
        with self.assertRaises(ValueError):self.invoke()
        self._encode()
        self.fp["created_at"]="2027-01-01 13:53:02"
        with self.assertRaises(ValueError):self.invoke()
        self.fp["created_at"]=self.row["created_at"]
        self.sp["settlement_sha256"]="0"*64
        with self.assertRaises(ValueError):self.invoke()
    def test_workflow_only_trusted_main_and_reader_token(self):
        workflow=(Path(__file__).resolve().parents[1]/".github/workflows/shadow-health-receipt.yml").read_text()
        self.assertIn("github.ref == 'refs/heads/main'",workflow)
        self.assertIn("a309b99153aec76bd9dd88c131232d0857ee527f",workflow)
        self.assertNotIn("secrets.CPK5_ARCHIVE_TOKEN",workflow)
        self.assertNotIn("upload-artifact",workflow)
