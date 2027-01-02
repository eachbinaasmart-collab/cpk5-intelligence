import copy
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import unittest
import xml.etree.ElementTree as ET

from app.fg_auto_reconcile import (INDEX, BulletinReader, bulletin_candidates,
        checked_url, discover_races, parse_bulletin, parse_pmu, pages_from_xml, match_name,
        reconcile_batch)

DATE=date(2025,12,18)
URL="https://www.france-galop.com/sites/default/files/2026-01/25plat26.pdf"
INDEX_HTML=f'<a href="{URL}">N°26 - 31 décembre,</a>'
PATH="https://online.turfinfo.api.pmu.fr/rest/client/61/programme/18122025"
SAMPLE=[
 (5,"Dobba","Dobba USA",9),(13,"Talentuoso","Talentuoso USA",8),
 (14,"Wootton Melody","Wootton Melody",4),(7,"Ciao Pa'","Ciao Pa’",13),
 (1,"Soledad","Soledad",16),(3,"Major Oak","Major Oak",1),
 (11,"Half Half","Half Half",7),(12,"O Sole Mio","O Sole Mio",14),
 (8,"Mclean House","Mclean House",6),(10,"Alparslan","Alparslan",3),
 (6,"Apogeo","Apogeo",2),(16,"Reve de Vallarsa","Rêve De Vallarsa",5),
 (15,"Bacchilide","Bacchilide (GB)",15),(9,"Goluptious","Goluptious",11),
 (2,"Inside Matters","Inside Matters",10),(4,"Grand Scoop","Grand Scoop GB",12),
]


def snapshot(payload,path):
    return {"payload":payload,"provenance":{"source":"PMU_TURFINFO","source_url":path,
        "fetched_at":"2025-12-31T15:00:00+00:00","http_status":200,
        "payload_sha256":sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()}}


def sources():
    ps={"participants":[{"numPmu":n,"idCheval":f"fixture-{n}","nom":name,
                         "statut":"PARTANT","placeCorde":draw,"ordreArrivee":i}
                        for i,(n,name,_,draw) in enumerate(SAMPLE,1)]}
    rs={"arriveeDefinitive":True,"isArriveeDefinitive":True,"statut":"FIN_COURSE",
        "numReunion":1,"numOrdre":1,"discipline":"PLAT","specialite":"PLAT",
        "heureDepart":int(datetime(2025,12,18,12,55,tzinfo=timezone.utc).timestamp()*1000),
        "timezoneOffset":3600000,"hippodrome":{"libelleCourt":"DEAUVILLE"},
        "libelle":"PRIX DE LA SUISSE NORMANDE","distance":1300,"distanceUnit":"METRE",
        "nombreDeclaresPartants":16,"ordreArrivee":[[n] for n,_,_,_ in SAMPLE]}
    return ps,rs


def pmu_input(ps=None,rs=None):
    a,b=sources()
    return parse_pmu(DATE,1,1,snapshot(a if ps is None else ps,PATH+"/R1/C1/participants"),
                         snapshot(b if rs is None else rs,PATH+"/R1/C1"))


def make_xml(*, wrong_draw=False, wrong_rank=False, bad_count=False,
             wrong_date=False, missing_marker=False, right=False, unconfirmed=False):
    # Synthetic geometry using verified factual identifiers, not a copy of
    # the bulletin. The real PDF is validated separately by a bounded CLI run.
    doc=ET.Element("doc");pg=ET.SubElement(doc,"page",width="595",height="842")
    dx=264 if right else 0
    def line(text,x1,x2,y, *, shift=True):
        dx1=dx if shift else 0
        l=ET.SubElement(pg,"line",xMin=str(x1+dx1),xMax=str(x2+dx1),yMin=str(y))
        for word in text.split(): ET.SubElement(l,"word").text=word
    line("17 décembre 2025" if wrong_date else "18 décembre 2025",350,550,32,shift=False)
    line("DEAUVILLE",130,200,80)
    line("PRIX DE LA SUISSE NORMANDE",90,200,120)
    line("Parcours n° Z0 : Plat, Dist. 1 300 m env.",65,220,145)
    for i,(n,name,fg,draw) in enumerate(SAMPLE,1):
        y=180+(i-1)*30
        line(f"4541 2 {fg} , h, 5 ans",55,250,y)
        if not (missing_marker and i==16):
            line(str(2 if wrong_rank and i==1 else i) if i<=10 else "–",282,289,y+2)
        line(f"(n° corde {1 if wrong_draw and i==1 else draw})",83,210,y+10)
    line(f"{15 if bad_count else 16} partants ; 16 part def. – Total des entrées :",62,289,680)
    return ET.tostring(doc)


def run_xml(**kw):
    return parse_bulletin(pages_from_xml(make_xml(**kw)),pmu_input(),URL)


class AutoFGTests(unittest.TestCase):
    def test_real_identifiers_synthetic_layout(self):
        r=run_xml()
        self.assertEqual((r["actual_starters"],r["nonclassified"],r["bulletin_unknown_ranks"]),(16,0,6))
        self.assertTrue(r["full_rank_labels_eligible"])
        actual=sorted(r["labels"],key=lambda x:x["rank"])
        self.assertEqual([x["number"] for x in actual],[n for n,_,_,_ in SAMPLE])
        self.assertEqual(run_xml(right=True)["nonclassified"],0)

    def test_typographical_apostrophe_is_not_fuzzy_matching(self):
        self.assertTrue(match_name("Nevada D’Aubrelle", "NEVADA D AUBRELLE"))
        self.assertFalse(match_name("Nevada D’Aubrelle", "NEVADA D AUBRELLES"))

    def test_wrong_draw_rank_count_or_marker_quarantined(self):
        for key in ("wrong_draw","wrong_rank","bad_count","missing_marker"):
            with self.subTest(key=key),self.assertRaises(ValueError):
                run_xml(**{key:True})
        self.assertIsNone(run_xml(wrong_date=True))

    def test_bulletin_index_does_not_download_arbitrary_urls(self):
        self.assertEqual(bulletin_candidates(INDEX_HTML,DATE),[("2025-12-31",URL)])
        self.assertEqual(bulletin_candidates(INDEX_HTML,date(2024,12,18)),[])
        with self.assertRaises(ValueError): checked_url("https://evil.example/25plat26.pdf")
        with self.assertRaises(ValueError): checked_url("https://www.france-galop.com.evil.example/sites/default/files/25plat26.pdf")
        extra=INDEX_HTML+'<a href="https://evil.example/25plat25.pdf">N°25 - 30 décembre</a>'
        self.assertEqual(bulletin_candidates(extra,DATE),[("2025-12-31",URL)])

    def test_nonfinal_or_inconsistent_pmu(self):
        for k,v in (("arriveeDefinitive",False),("discipline","HAIES"),("numOrdre",2),
                    ("ordreArrivee",[[5,13]]),("ordreArrivee",[[5]]),("nombreDeclaresPartants",15)):
            a,b=sources();b[k]=v
            with self.subTest(k=k),self.assertRaises(ValueError): pmu_input(a,b)
        a,b=sources();a["participants"][0]["ordreArrivee"]=2
        with self.assertRaises(ValueError): pmu_input(a,b)

    def test_verifies_payload_hash_and_source_identity(self):
        a,b=sources();p=snapshot(a,PATH+"/R1/C1/participants");r=snapshot(b,PATH+"/R1/C1")
        p["payload"]["participants"][0]["nom"]="OTHER"
        with self.assertRaisesRegex(ValueError,"Intégrité"): parse_pmu(DATE,1,1,p,r)
        p=snapshot(a,PATH+"/R1/C2/participants")
        with self.assertRaisesRegex(ValueError,"Référence"): parse_pmu(DATE,1,1,p,r)

    def test_missing_rank_not_inferred_from_absent_incident(self):
        a,b=sources();b["ordreArrivee"].pop();a["participants"][-1]["ordreArrivee"]=None
        with self.assertRaisesRegex(ValueError,"sans preuve"):pmu_input(a,b)

    def test_batch_retries_quarantine_and_budget(self):
        ps,rs=sources()
        def participants(d,m,c):return snapshot(ps,PATH+f"/R{m}/C{c}/participants")
        def outcome(d,m,c):return snapshot(rs,PATH+f"/R{m}/C{c}")
        calls=[]
        def fetch(u,*,limit):
            calls.append(u);return INDEX_HTML.encode() if u==INDEX else b"%PDF-example"
        reader=BulletinReader(fetch=fetch,extract=lambda body:make_xml())
        r=reconcile_batch(DATE,[(1,1),(1,2),(1,3)],max_races=2,bulletin_reader=reader,
                          participants_reader=participants,result_reader=outcome)
        self.assertEqual([x["status"] for x in r["races"]],["RECONCILED","QUARANTINED","DEFERRED_BUDGET"])
        self.assertEqual(calls,[INDEX,URL])
        self.assertEqual(r["pending"],2)
        # A source failure quarantines rather than fabricating labels.
        reader=BulletinReader(fetch=fetch,extract=lambda body:make_xml(wrong_draw=True))
        r=reconcile_batch(DATE,[(1,1)],bulletin_reader=reader,participants_reader=participants,result_reader=outcome)
        self.assertEqual(r["races"][0]["status"],"QUARANTINED")
        self.assertNotIn("result",r["races"][0])

    def test_automatic_programme_discovery(self):
        p={"programme":{"reunions":[{"numOfficiel":1,"pays":{"code":"FRA"},"courses":[
            {"numOrdre":1,"discipline":"PLAT","specialite":"PLAT"},
            {"numOrdre":2,"discipline":"ATTELE","specialite":"TROT_ATTELE"}]}]}}
        self.assertEqual(discover_races(DATE,reader=lambda day:snapshot(p,PATH)),[(1,1)])
