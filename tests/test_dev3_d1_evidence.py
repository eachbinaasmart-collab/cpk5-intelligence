"""Synthetic bridge tests; real D1 is never accessed by CI."""
import hashlib
import json
import unittest
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import urlsplit, parse_qs

from app.dev3_d1_evidence import (EvidenceError, _bindings, _refs, ordinary_day_coverage,
    restore_manifest, build_descriptive)

UTC=timezone.utc
CUTOFF=datetime(2027,1,2,12,tzinfo=UTC)
FIELDS=("snapshot_id","race_date","snapshot_type","meeting","race","fetched_at","payload_sha256")


@dataclass(frozen=True)
class StubRef:
    snapshot_id:str
    race_date:str
    snapshot_type:str
    meeting:int|None
    race:int|None
    fetched_at:str
    payload_sha256:str


def ref(kind, n=1, suffix="x"):
    return dict(snapshot_id=kind+suffix, race_date="2027-01-01", snapshot_type=kind,
                meeting=None if kind=="programme" else 1,
                race=None if kind=="programme" else n,
                fetched_at="2027-01-01T12:00:00+00:00",payload_sha256="a"*64)


class BridgeContractTests(unittest.TestCase):
    def test_manifest_requires_four_distinct_exact_refs(self):
        b=SimpleNamespace(SnapshotRef=StubRef)
        q=[ref("programme"),ref("participants",suffix="pre"),ref("participants",suffix="post"),ref("result")]
        self.assertEqual(len(_refs("2027-01-01/R1/C1",q,target=False,b=b)),4)
        for bad,reason in ((q[:3],"INCOMPLETE_ARCHIVES"),([q[0],q[1],q[1],q[3]],"DUPLICATE_ARCHIVES"),
                           ([q[0],q[1],q[2],ref("result",2)],"REF_IDENTITY_MISMATCH")):
            with self.subTest(reason=reason),self.assertRaisesRegex(EvidenceError,reason):
                _refs("2027-01-01/R1/C1",bad,target=False,b=b)

    def test_receipt_denominator_retains_missing_and_population(self):
        def row(race,pop="ORDINARY",late=False,refs=("a","b","c","d")):
            return SimpleNamespace(quinte_status=pop,source_hashes=("1"*64,)*4,
                history=SimpleNamespace(race_id="2027-01-01/R1/C"+str(ord(race)-96),snapshot_refs=refs,event_at=CUTOFF-timedelta(days=1),
                    available_at=CUTOFF if late else CUTOFF-timedelta(hours=2)))
        b=SimpleNamespace(PMUArchiveError=RuntimeError,restore_training=lambda *a,**kw:
            ([row("a"),row("b"),row("c","QUINTE_PLUS"),row("d",late=True),row("e",refs=("a","b","c"))],
             {"inventory_complete":True,"status":"COMPLETE"}))
        o=ordinary_day_coverage(object(),"2027-01-01",expected_count=15,as_of=CUTOFF,b=b)
        self.assertEqual(o["restored_4_of_4"],2)
        self.assertEqual(o["not_reproduced"],13)
        self.assertEqual(o["excluded"],{"UNVERIFIED_ORDINARY":1,"HISTORY_POST_CUTOFF_OR_OLD":1,"FOUR_PROOF_INVALID":1})
        self.assertIsNone(o["public_p5"])


try:
    B=_bindings()
except EvidenceError:
    B=None


class Response:
    status=200
    def __init__(self, rows):self.raw=json.dumps({"results":rows}).encode()
    def read(self, n):return self.raw[:n]
    def __enter__(self):return self
    def __exit__(self,*args):return False


@unittest.skipIf(B is None,"run in isolated exact #26 checkout for real interface integration")
class PinnedInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.db=[]
        self.requests=[]
        def opener(request,*,timeout):
            self.requests.append(request.get_method())
            q=parse_qs(urlsplit(request.full_url).query)
            rows=[x for x in self.db if (x["race_date"],x["snapshot_type"])==(q["date"][0],q["type"][0])
                  and x["payload_sha256"]==q["payload_sha256"][0] and x["fetched_at"]==q["fetched_at"][0]]
            return Response(rows)
        self.reader=B.ArchiveReader("https://archive.example.test","synthetic-read-only",opener=opener)

    def snap(self,kind,payload,when,day,race,suffix):
        token=datetime.fromisoformat(day).strftime("%d%m%Y")
        url=f"https://online.turfinfo.api.pmu.fr/rest/client/61/programme/{token}"
        if kind!="programme":url+=f"/R1/C{race}"+("/participants" if kind=="participants" else "")
        encoded=json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(",",":"))
        r=dict(snapshot_id=f"{day}-{race}-{suffix}",race_date=day,snapshot_type=kind,
               meeting=None if kind=="programme" else 1,race=None if kind=="programme" else race,
               fetched_at=when.isoformat(),payload_sha256=hashlib.sha256(encoded.encode()).hexdigest())
        row={**r,"source_url":url,"created_at":when.strftime("%Y-%m-%d %H:%M:%S"),
             "http_status":200,"raw_sha256":"a"*64,"payload_json":encoded}
        self.db.append(row)
        return r,row

    def fixture(self,day,race=1,*,population="ORDINARY",discipline="ATTELE",mode="VOLTE",
                late_pre=False):
        start=datetime.fromisoformat(day).replace(hour=14,tzinfo=UTC)
        before=start+timedelta(seconds=1) if late_pre else start-timedelta(hours=1)
        after=start+timedelta(hours=1)
        calendar=int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp()*1000)
        sp={"ATTELE":"TROT_ATTELE","PLAT":"PLAT","HAIE":"OBSTACLE","STEEPLECHASE":"OBSTACLE"}[discipline]
        course={"numOrdre":race,"numReunion":1,"timezoneOffset":0,"libelle":"SYNTHETIC",
                "statut":"COURSE_NON_PARTIE","heureDepart":int(start.timestamp()*1000),
                "discipline":discipline,"specialite":sp,"distance":2700,"distanceUnit":"METRE",
                "parcours":"FICTIF","conditionSexe":"TOUS_CHEVAUX","conditions":"Course D. Pour 5 ans, n'ayant pas gagné 100.000.",
                "surface":"GAZON","etatTerrain":"BON","typeDepart":mode,"nombreDeclaresPartants":7,
                "hasEParis":True,"paris":[{"typePari":"E_SIMPLE_GAGNANT" if population=="ORDINARY" else "E_QUINTE_PLUS" if population=="QUINTE_PLUS" else "UNKNOWN"}]}
        pg={"programme":{"date":calendar,"timezoneOffset":0,"reunions":[{"numOfficiel":1,"dateReunion":calendar,
                "timezoneOffset":0,"hippodrome":{"code":"FICTIF"},"courses":[course]}]}}
        participants={"participants":[{"numPmu":i,"idCheval":f"synthetic-{i}","nom":f"Synthétique {i}",
                "statut":"NON_PARTANT" if i==7 else "PARTANT","age":5,"musique":"1a",
                "deferre":"FERRE","placeCorde":i,"driver":"Fictif","gainsParticipant":{"gainsCarriere":100*i}}
                for i in range(1,8)]}
        result={"numOrdre":race,"discipline":discipline,"heureDepart":int(start.timestamp()*1000),
                "statut":"ARRIVEE_DEFINITIVE_COMPLETE","arriveeDefinitive":True,
                "ordreArrivee":[[1],[2],[3],[4],[5]],"incidents":[{"type":"DISQUALIFIE","numeroParticipants":[6]},
                                                           {"type":"NON_PARTANT","numeroParticipants":[7]}]}
        refs=[self.snap("programme",pg,before,day,race,"pg")[0],
              self.snap("participants",participants,before,day,race,"pre")[0],
              self.snap("participants",participants,after,day,race,"post")[0],
              self.snap("result",result,after,day,race,"result")[0]]
        return {"race_id":f"{day}/R1/C{race}","refs":refs}

    def test_four_verified_same_family_confrontations_no_incident_as_rank(self):
        hist=self.fixture("2027-01-01")
        target=self.fixture("2027-01-02",population="QUINTE_PLUS")
        # target pre capture 13:00; evaluate at 13:30.
        out=build_descriptive(self.reader,{"race_id":target["race_id"],"refs":target["refs"][:2]},
                              [hist],as_of=CUTOFF+timedelta(minutes=90),b=B)
        self.assertEqual(out["ordinary_history_count"],1)
        self.assertEqual(out["family"],"ATTELE_VOLTE")
        self.assertEqual(len(out["pairs"]),10)
        self.assertTrue(all(6 not in (p["left"],p["right"]) for p in out["pairs"]))
        self.assertTrue(all(len(p["source_refs"])==4 for p in out["pairs"]))
        self.assertIsNotNone(out["attelage_evidence"])
        self.assertIsNone(out["public_p5"])
        self.assertTrue(all(x=="GET" for x in self.requests))

    def test_different_discipline_and_departure_excluded(self):
        hist=self.fixture("2027-01-01",discipline="PLAT")
        other=self.fixture("2026-12-31",mode="AUTOSTART")
        t=self.fixture("2027-01-02",population="QUINTE_PLUS")
        out=build_descriptive(self.reader,{"race_id":t["race_id"],"refs":t["refs"][:2]},
                              [hist,other],as_of=CUTOFF+timedelta(minutes=90),b=B)
        self.assertEqual(out["pairs"],[])
        self.assertEqual([x["reason"] for x in out["excluded"]],["DISCIPLINE_OR_START_MISMATCH"]*2)

    def test_receipt_failures_no_proof_promotion(self):
        h=self.fixture("2027-01-01")
        q=self.fixture("2026-12-31",population="QUINTE_PLUS")
        late=self.fixture("2026-12-30",late_pre=True)
        malformed={"race_id":"2026-12-29/R1/C1","refs":h["refs"][:3]}
        rows,exc=restore_manifest(self.reader,[h,q,late,malformed],as_of=CUTOFF,b=B)
        self.assertEqual(len(rows),1)
        self.assertEqual([x["reason"] for x in exc],["HISTORY_NOT_VERIFIED_ORDINARY","PRE_RACE_SOURCE_REJECTED","INCOMPLETE_ARCHIVES"])
        self.db[0]["source_url"]="https://example.test/not-pmu"
        rows,exc=restore_manifest(self.reader,[h],as_of=CUTOFF,b=B)
        self.assertEqual(rows,[])
        self.assertEqual(exc[0]["reason"],"D1_SOURCE_OR_HASH_REJECTED")

    def test_ordinary_target_refused_and_post_cutoff_exclusion(self):
        t=self.fixture("2027-01-02")
        with self.assertRaisesRegex(EvidenceError,"TARGET_NOT_VERIFIED_QUINTE_PLUS"):
            build_descriptive(self.reader,{"race_id":t["race_id"],"refs":t["refs"][:2]},[],
                              as_of=CUTOFF+timedelta(minutes=90),b=B)
        h=self.fixture("2027-01-01")
        rows,exc=restore_manifest(self.reader,[h],as_of=datetime(2027,1,1,14,30,tzinfo=UTC),b=B)
        self.assertEqual(rows,[])
        self.assertEqual(exc[0]["reason"],"HISTORY_POST_CUTOFF_OR_BAD_EVENT")


if __name__=="__main__":unittest.main()
