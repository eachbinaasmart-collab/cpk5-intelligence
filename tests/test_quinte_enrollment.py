import copy
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest

from scripts.quinte_enrollment import Enrollment, canonical, digest, PIN

DAY="2027-01-02"
NOW=datetime(2027,1,2,9,tzinfo=timezone.utc)
START=NOW+timedelta(hours=4)
@dataclass(frozen=True)
class Ref:
    snapshot_id:str; race_date:str; snapshot_type:str; meeting:object; race:object
    fetched_at:str; payload_sha256:str

class Journal:
    def __init__(self):
        self.rows={};self.writes=0;self.lost=False;self.created=NOW.isoformat()
    def _request(self,path,*,params):
        assert path=="/v1/shadow-cycles"
        if "cycle_sha256" in params: return self.rows[params["cycle_sha256"]].copy()
        return {"results":[{k:r[k] for k in ("race_date","cycle_sha256","created_at")}
                           for _,r in sorted(self.rows.items())],"next_after":None}
    def save_cycle(self,day,body):
        self.writes+=1
        raw=canonical(body)+"\n";sha=digest(raw)
        self.rows[sha]={"race_date":day,"cycle_sha256":sha,"cycle_json":raw,"created_at":self.created}
        if self.lost: raise OSError("lost response")
        return self.rows[sha]

class EnrollmentTests(unittest.TestCase):
    def setUp(self):
        self.now=NOW
        self.j=Journal()
        self.ref=Ref("synthetic",DAY,"programme",None,None,(NOW-timedelta(minutes=1)).isoformat(),"a"*64)
        self.payload={"programme":{"reunions":[{"numOfficiel":1,"courses":[
            {"numOrdre":4,"heureDepart":int(START.timestamp()*1000),"discipline":"ATTELE",
             "statut":"PROGRAMMEE","paris":[{"typePari":"E_QUINTE_PLUS"}]},
            {"numOrdre":5,"heureDepart":int((START+timedelta(hours=1)).timestamp()*1000),
             "statut":"PROGRAMMEE","paris":[{"typePari":"E_SIMPLE_GAGNANT"}]}]}]}}
        self.archive=SimpleNamespace(ref=self.ref,fetched_at=NOW-timedelta(minutes=1),
            created_at=NOW-timedelta(seconds=30),payload=self.payload)
        self.reader=SimpleNamespace(read=lambda ref:self.archive)
        # Fixture designation, not PMU evidence; live runner imports pinned classifier.
        self.designation=lambda c:"QUINTE_PLUS" if "E_QUINTE_PLUS" in {b["typePari"] for b in c["paris"]} else "ORDINARY"
        self.enroll=self.wrapper()
        row={"race_id":DAY+"/R1/C4","meeting":1,"race":4,"scheduled_start":START.isoformat(),
             "discipline":"ATTELE","status":"ELIGIBLE_TO_ATTEMPT"}
        self.report={"mode":"SHADOW_RESEARCH_CYCLE","race_date":DAY,"programme_status":"VERIFIED",
            "market_policy":"EXCLUDED","attempts":0,"inventory":{"observed_at":NOW.isoformat(),
              "source_ref":vars(self.ref).copy(),"courses":[row]},
            "inventory_archive_ref":{**vars(self.ref),"verified":True},
            "inventory_signature":digest(canonical([row])),
            "entries":[{"race_id":row["race_id"],"status":"WAITING_WINDOW"}]}
    def wrapper(self):
        return Enrollment(self.j,self.reader,Ref,self.designation,{"PROGRAMMEE"},DAY,lambda:self.now)
    def test_exact_read_and_lost_response_idempotence(self):
        self.j.lost=True
        p=self.enroll.save_cycle(DAY,self.report)
        self.assertEqual(p["status"],"PASS")
        self.assertEqual(p["registered_count"],1)
        self.assertEqual(p["pilot_settled_credit"],0)
        self.assertEqual(p["engine_revision"],PIN)
        self.assertEqual(self.wrapper().save_cycle(DAY,self.report),p)
        self.assertEqual(self.j.writes,1)
        self.now=START+timedelta(hours=1)
        self.assertEqual(self.wrapper().find_existing(),p)
    def test_server_after_window_fails(self):
        self.j.created=(START-timedelta(minutes=30)).isoformat()
        with self.assertRaises(ValueError): self.enroll.save_cycle(DAY,self.report)
    def test_forged_inventory_missing_course_and_wrong_id(self):
        for mode in ("false_status","wrong_id","omitted"):
            with self.subTest(mode=mode):
                r=copy.deepcopy(self.report)
                if mode=="false_status": self.payload["programme"]["reunions"][0]["courses"][0]["paris"]=[{"typePari":"E_SIMPLE_GAGNANT"}]
                elif mode=="wrong_id": r["inventory"]["courses"][0]["race_id"]=DAY+"/R1/C9"
                else: r["inventory"]["courses"]=[]
                r["inventory_signature"]=digest(canonical(r["inventory"]["courses"]))
                with self.assertRaises(ValueError): self.enroll.save_cycle(DAY,r)
        self.assertEqual(self.j.writes,0)
    def test_archive_unavailable_and_wrong_ref(self):
        self.reader.read=lambda ref:(_ for _ in ()).throw(KeyError("missing"))
        with self.assertRaises(KeyError): self.enroll.save_cycle(DAY,self.report)
        self.assertEqual(self.j.writes,0)
    def test_phase_forgery_and_hash_forgery(self):
        p=self.enroll.save_cycle(DAY,self.report)
        sha=p["cycle_sha256"]; row=self.j.rows.pop(sha)
        doc=__import__("json").loads(row["cycle_json"]);doc["enrollment_v1"]["phase"]="VALIDATION"
        raw=canonical(doc)+"\n"; wrong=digest(raw)
        self.j.rows[wrong]={**row,"cycle_json":raw,"cycle_sha256":wrong}
        with self.assertRaises(ValueError): self.wrapper().find_existing()
        self.j.rows[wrong]["cycle_json"]+=" "
        with self.assertRaises(ValueError): self.wrapper().find_existing()
    def test_pre_window_and_waiting_entry_required(self):
        r=copy.deepcopy(self.report);r["entries"][0]["status"]="FROZEN_SHADOW"
        with self.assertRaises(ValueError): self.enroll.save_cycle(DAY,r)
        self.now=START-timedelta(minutes=30)
        with self.assertRaises(ValueError): self.enroll.save_cycle(DAY,self.report)
        self.assertEqual(self.j.writes,0)
    def test_duplicate_manifests_refused(self):
        p=self.enroll.save_cycle(DAY,self.report)
        row=self.j.rows[p["cycle_sha256"]]
        doc=__import__("json").loads(row["cycle_json"]);doc["extra"]="different"
        raw=canonical(doc)+"\n";sha=digest(raw)
        self.j.rows[sha]={**row,"cycle_sha256":sha,"cycle_json":raw}
        with self.assertRaises(ValueError): self.wrapper().find_existing()

if __name__=="__main__": unittest.main()
