import copy
import hashlib
import json
import unittest
from scripts.audit_chronology_development import audit
from app.qualitative_chronology import VERSION

class DevelopmentAuditTests(unittest.TestCase):
    def setUp(self):
        self.payload={"participants":[
            {"numPmu":11,"nom":"ALPHA","statut":"PARTANT","commentaireApresCourse":{"source":"DATAHIPPIQUE","texte":"A bien terminé"}},
            {"numPmu":16,"nom":"BETA","statut":"PARTANT","commentaireApresCourse":{"source":"DATAHIPPIQUE","texte":"A progressé à l'abri d'ALPHA"}}]}
        self.raw=json.dumps(self.payload).encode()
        self.manifest={"schema":"cpk5-chronology-development-audit-v2",
            "status":"DEVELOPMENT_ONLY_NOT_INDEPENDENT_NOT_PRECISION","race_id":"2027-01-01/R1/C6",
            "payload_sha256":hashlib.sha256(self.raw).hexdigest(),"comments":2,
            "summary":{VERSION:{"comments_with_events":2,"events":2}},
            "records":[dict(horse_number=r["numPmu"],horse_name=r["nom"],participant_status=r["statut"],
                       source="DATAHIPPIQUE",text_sha256=hashlib.sha256(r["commentaireApresCourse"]["texte"].encode()).hexdigest(),
                       event_counts={VERSION:1}) for r in self.payload["participants"]]}
    def test_exact_file_and_participant_status(self):
        self.assertEqual(audit(self.raw,self.manifest)["summary"][VERSION]["events"],2)
        p=copy.deepcopy(self.payload);p["participants"][0]["statut"]="NON_PARTANT"
        raw=json.dumps(p).encode()
        with self.assertRaisesRegex(ValueError,"Empreinte"):
            audit(raw,self.manifest)
        # Even if source fingerprint were incorrectly renewed, status is pinned.
        m=dict(self.manifest,payload_sha256=hashlib.sha256(raw).hexdigest())
        with self.assertRaisesRegex(ValueError,"Identité"):
            audit(raw,m)
        with self.assertRaisesRegex(ValueError,"Empreinte"):
            audit(self.raw+b" ",self.manifest)
    def test_summary_and_individual_counts_fail_closed(self):
        m=copy.deepcopy(self.manifest);m["records"][0]["event_counts"][VERSION]=0
        with self.assertRaisesRegex(ValueError,"Bilan individuel"):
            audit(self.raw,m)
        m=copy.deepcopy(self.manifest);m["summary"][VERSION]["events"]=1
        with self.assertRaisesRegex(ValueError,"Bilan agrégé"):
            audit(self.raw,m)
