"""Automatic, bounded France Galop -> PMU result reconciliation (research).

Read-only. No betting data, no live model writes. Exact identity and explicit
evidence only; unsupported layouts and ambiguous cases are quarantined.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone, timedelta
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unicodedata
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
import xml.etree.ElementTree as ET

from app.pmu_client import (get_participants_snapshot, get_course_result_snapshot,
                            get_programme_snapshot, PMUError)
from app.ric_reviewed_result import ReviewedRace, reconcile_reviewed_result
from scripts.pmu_live_audit import extract_meetings

INDEX = "https://www.france-galop.com/fr/content/bulletins-officiels-valeurs"
MAX_PDF = 20_000_000
MAX_XML = 80_000_000
MAX_DOCS = 3
MAX_RACES = 8
MONTHS = ("JANVIER FEVRIER MARS AVRIL MAI JUIN JUILLET AOUT SEPTEMBRE OCTOBRE NOVEMBRE DECEMBRE").split()
COUNTRIES = {"FR", "GB", "IRE", "USA", "GER", "DE", "ITY", "IRELAND", "BEL", "SPA", "IRE", "AUS", "JPN"}
PMU_CAUSES = {"TOMBE": "FALL", "ARRETE": "PULLED_UP",
              "DISQUALIFIE": "DISQUALIFIED_RACE_DAY"}
FG_CAUSES = {"TBE": "FALL", "TOMBE": "FALL", "ARR": "PULLED_UP",
             "ARRETE": "PULLED_UP"}
BLANKS = {"–", "—", "-", "0"}


def norm(s):
    if not isinstance(s, str):
        return ""
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", unicodedata.normalize("NFKD", s.replace("œ","oe").replace("Œ","OE").replace("’","'").replace("‘","'").replace("–","-").replace("—","-"))
                           .encode("ascii", "ignore").decode().upper()).split())


def name_key(s):
    # Apostrophes and hyphens are merely typography, not fuzzy matching.
    return norm(s)


def checked_url(url):
    p = urlsplit(url)
    if (p.scheme != "https" or p.netloc not in {"www.france-galop.com", "france-galop.com"}
            or p.query or p.fragment):
        raise ValueError("URL France Galop non autorisée.")
    path = "/" + p.path.lstrip("/")
    if path != urlsplit(INDEX).path and not re.fullmatch(
            r"/sites/default/files/(?:\d{4}-\d{2}/)?\d{2}plat\d{2}(?:[_-][a-zA-Z0-9]+)*\.pdf", path, re.I):
        raise ValueError("Lien hors périmètre des bulletins plat.")
    return urlunsplit(("https",p.netloc,path,"",""))


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req,fp,code,msg,headers,checked_url(newurl))


def fetch_fg(url, *, limit):
    url = checked_url(url)
    with build_opener(SafeRedirect()).open(Request(url,headers={
            "User-Agent":"CPK5-Research/1.0 (bounded public bulletin reader)"}),timeout=20) as r:
        if r.status != 200:
            raise ValueError("Source France Galop indisponible.")
        checked_url(r.geturl())
        body=r.read(limit+1)
        if not body or len(body)>limit:
            raise ValueError("Taille de source invalide.")
        return body


class Links(HTMLParser):
    def __init__(self):
        super().__init__(); self.href=None; self.label=[]; self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=="a":
            self.href=dict(attrs).get("href"); self.label=[]
    def handle_data(self,data):
        if self.href: self.label.append(data)
    def handle_endtag(self,tag):
        if tag=="a" and self.href:
            self.links.append((self.href," ".join(self.label))); self.href=None


def bulletin_candidates(html, target):
    """Choose at most three subsequent ordinary issues, not all PDFs."""
    p=Links();p.feed(html)
    rows={}
    for href,label in p.links:
        try: url=checked_url(urljoin(INDEX,href))
        except ValueError: continue
        if not url.endswith(".pdf"): continue
        m=re.search(r"/(\d{2})plat(\d{2})(?:[_-][a-zA-Z0-9]+)*\.pdf$",url,re.I)
        # Only regular numbered issues with a publication date visible.
        d=re.fullmatch(r"N\s*(\d+)\s+(\d{1,2})\s+("+"|".join(MONTHS)+r")",norm(label))
        if not m or not d or int(d[1])!=int(m[2]): continue
        try: pub=date(2000+int(m[1]),MONTHS.index(d[3])+1,int(d[2]))
        except ValueError: continue
        if not 0 <= (pub-target).days <= 45: continue
        # Same-day issue may predate the race; try later ones first.
        key=(pub,int(m[2]))
        if key in rows and rows[key]!=url:
            # Do not choose contradictory versions of the same issue.
            raise ValueError("Versions concurrentes du bulletin.")
        rows[key]=url
    return [(p.isoformat(),u) for (p,_),u in sorted(rows.items(),
              key=lambda kv:(kv[0][0]==target,kv[0]))][:MAX_DOCS]


@dataclass(frozen=True)
class Line:
    text: str
    x1: float
    x2: float
    y: float


def pdf_xml(body):
    if len(body)>MAX_PDF or not body.startswith(b"%PDF-"):
        raise ValueError("PDF France Galop invalide.")
    exe=shutil.which("pdftotext")
    if not exe:
        raise ValueError("Poppler pdftotext absent (dépendance gratuite).")
    with tempfile.TemporaryDirectory(prefix="cpk5-fg-") as td:
        src=Path(td)/"bulletin.pdf"; dest=Path(td)/"bulletin.xml"
        src.write_bytes(body)
        try:
            subprocess.run([exe,"-bbox-layout",str(src),str(dest)],check=True,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=35)
        except (subprocess.SubprocessError,OSError) as exc:
            raise ValueError("PDF non extractible par Poppler.") from exc
        if dest.stat().st_size>MAX_XML:
            raise ValueError("Extraction PDF trop volumineuse.")
        return dest.read_bytes()


def pages_from_xml(raw):
    if len(raw)>MAX_XML:
        raise ValueError("Extraction PDF trop volumineuse.")
    try: root=ET.fromstring(raw)
    except ET.ParseError as e: raise ValueError("Structure PDF inattendue.") from e
    pages=[]
    for p in root.findall(".//{*}page"):
        width=float(p.attrib["width"]); lines=[]
        if not 400<=width<=900: raise ValueError("Format de page non couvert.")
        for l in p.findall(".//{*}line"):
            t=" ".join(w.text or "" for w in l.findall("{*}word")).strip()
            if t:
                lines.append(Line(t,float(l.attrib["xMin"]),float(l.attrib["xMax"]),float(l.attrib["yMin"])))
        pages.append((width,lines))
    if not pages or len(pages)>250:
        raise ValueError("Nombre de pages inattendu.")
    return pages


def _strict_int(v,low=1,high=60):
    return type(v) is int and low<=v<=high


def _canonical_hash(payload):
    return sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def _source_payload(snapshot):
    payload=snapshot["payload"]; prov=snapshot["provenance"]
    if (_canonical_hash(payload)!=prov.get("payload_sha256")
            or prov.get("http_status")!=200 or prov.get("source")!="PMU_TURFINFO"
            or urlsplit(prov.get("source_url","")).netloc!="online.turfinfo.api.pmu.fr"):
        raise ValueError("Intégrité du snapshot PMU invalide.")
    return payload,prov


def parse_pmu(race_date, meeting, race, participant_snapshot, result_snapshot):
    p,pp=_source_payload(participant_snapshot)
    r,rp=_source_payload(result_snapshot)
    expected=f"/rest/client/61/programme/{race_date.strftime('%d%m%Y')}/R{meeting}/C{race}"
    if urlsplit(pp["source_url"]).path!=expected+"/participants" or urlsplit(rp["source_url"]).path!=expected:
        raise ValueError("Référence PMU course/participants différente.")
    flags=[r[k] for k in ("arriveeDefinitive","isArriveeDefinitive") if k in r]
    if (not flags or not all(v is True for v in flags)
            or r.get("statut") not in {"FIN_COURSE","ARRIVEE_DEFINITIVE_COMPLETE"}
            or r.get("discipline")!="PLAT" or r.get("specialite")!="PLAT"
            or (r.get("numReunion"),r.get("numOrdre"))!=(meeting,race)):
        raise ValueError("Identité, discipline ou arrivée PMU non définitive.")
    ms=r.get("heureDepart"); offset=r.get("timezoneOffset")
    if not _strict_int(ms,1_000_000_000_000,4_102_444_800_000) or not _strict_int(offset,-86_399_999,86_399_999) or offset%60_000:
        raise ValueError("Date/offset PMU invalide.")
    start=datetime.fromtimestamp(ms/1000,timezone.utc)
    if start.astimezone(timezone(timedelta(milliseconds=offset))).date()!=race_date:
        raise ValueError("Date PMU différente.")
    for prov in (pp,rp):
        stamp=datetime.fromisoformat(prov["fetched_at"].replace("Z","+00:00"))
        if stamp.tzinfo is None or stamp<=start:
            raise ValueError("Instant post-course non vérifié.")
    track=norm((r.get("hippodrome") or {}).get("libelleCourt"))
    title=norm(r.get("libelle"))
    distance=r.get("distance"); declared=r.get("nombreDeclaresPartants")
    roster=p.get("participants")
    if (not track or not title or not _strict_int(distance,500,6000)
            or r.get("distanceUnit")!="METRE" or not _strict_int(declared)
            or not isinstance(roster,list) or len(roster)!=declared):
        raise ValueError("Identité ou roster PMU incomplet.")
    rows={}; ids=set(); draws=set(); starter_nums=set(); np=set()
    for x in roster:
        n=x.get("numPmu"); ident=x.get("idCheval"); name=name_key(x.get("nom")); draw=x.get("placeCorde")
        status=x.get("statut")
        if not _strict_int(n) or n in rows or not isinstance(ident,str) or not ident or ident in ids or not name or status not in {"PARTANT","NON_PARTANT"}:
            raise ValueError("Identité PMU ambiguë.")
        if status=="PARTANT":
            if not _strict_int(draw) or draw in draws: raise ValueError("Corde PMU manquante ou dupliquée.")
            draws.add(draw); starter_nums.add(n)
        else: np.add(n)
        ids.add(ident); rows[n]={"number":n,"name":name,"draw":draw,"raw":x}
    if not starter_nums:
        raise ValueError("Aucun partant PMU.")
    groups=r.get("ordreArrivee")
    if not isinstance(groups,list) or any(not isinstance(g,list) or len(g)!=1 or not _strict_int(g[0]) for g in groups):
        raise ValueError("Classement PMU incomplet, ex æquo ou format non couvert.")
    ranks={g[0]:i for i,g in enumerate(groups,1)}
    if len(ranks)!=len(groups) or not set(ranks)<=starter_nums:
        raise ValueError("Classement PMU contradictoire.")
    incidents={}
    raw_incidents=r.get("incidents",[])
    if not isinstance(raw_incidents,list):
        raise ValueError("Incidents PMU invalides.")
    for item in raw_incidents:
        cause=item.get("type")
        nums=item.get("numeroParticipants")
        if cause not in PMU_CAUSES and cause!="NON_PARTANT":
            raise ValueError("Motif PMU non couvert.")
        if not isinstance(nums,list) or not nums:
            raise ValueError("Numéros d'incident absents.")
        for n in nums:
            if not _strict_int(n) or n in ranks or n in incidents or n not in rows:
                raise ValueError("Incident PMU contradictoire.")
            incidents[n]=cause
    if set(ranks)|{n for n,c in incidents.items() if c!="NON_PARTANT"} != starter_nums:
        raise ValueError("Partant non classé sans preuve explicite PMU.")
    if {n for n,c in incidents.items() if c=="NON_PARTANT"} != np:
        raise ValueError("Non-partants PMU non réconciliés.")
    obs=[]
    for n,v in sorted(rows.items()):
        x=v["raw"]; ar=x.get("ordreArrivee"); inc=x.get("incident")
        if n in ranks:
            if type(ar) is not int or ar!=ranks[n] or inc not in (None,""):
                raise ValueError("Rang PMU fiches/résultat divergent.")
            o={"number":n,"status":"RANKED","rank":ar}
        elif n in np:
            if ar not in (None,0) or inc not in (None,"","NON_PARTANT"):
                raise ValueError("Non-partant PMU contradictoire.")
            o={"number":n,"status":"NONSTARTER"}
        else:
            if ar not in (None,0) or inc!=incidents[n]:
                raise ValueError("Incident PMU fiches/résultat divergent.")
            o={"number":n,"status":"INCIDENT","incident":PMU_CAUSES[incidents[n]]}
        obs.append(o)
    return {"race_id":f"{race_date.isoformat()}/{track}/R{meeting}C{race}","date":race_date,
            "title":title,"track":track,"distance":distance,"declared":declared,
            "starters":len(starter_nums),"rows":{n:{k:v[k] for k in ("number","name","draw")} for n,v in rows.items() if n in starter_nums},
            "observations":obs,"source_ref":rp["source_url"],"provenance":[pp,rp]}


def match_name(raw, expected):
    key=name_key(re.sub(r"^\s*(?:\d+\s+)*","",raw))
    return key==expected or (key.rsplit(" ",1)[-1] in COUNTRIES and key.rsplit(" ",1)[0]==expected)


def _parse_region(lines, header, count, pmu, col):
    region=[l for l in lines if header.y<l.y<count.y and
            (l.x2<=col[1]+1 and l.x1>=col[0]-1)]
    distance=re.compile(r"\bDIST\s+"+r"\s*".join(str(pmu["distance"]))+r"\s+M\b")
    if not any(distance.search(norm(l.text)) for l in region):
        raise ValueError("Distance France Galop non concordante.")
    m=re.match(r"^(\d+)\s+partants?\b.*?\b(\d+)\s+part\s+def\b",norm(count.text),re.I)
    if not m or int(m[1])!=pmu["starters"] or int(m[2])!=pmu["declared"]:
        raise ValueError("Effectifs France Galop/PMU différents.")
    # Rank column right edge follows the justified starter-count line.
    # Each factual rank or explicit dash must occupy this column.
    markers=sorted([l for l in region if abs(l.x2-count.x2)<=3.5 and
                    (re.fullmatch(r"\d{1,2}",l.text.strip()) or l.text.strip() in BLANKS or norm(l.text) in FG_CAUSES)],key=lambda l:l.y)
    if len(markers)!=pmu["starters"]:
        raise ValueError("Colonne des rangs incomplète ou format PDF non couvert.")
    obs=[]; seen=set()
    for i,mk in enumerate(markers):
        upper=markers[i+1].y-3 if i+1<len(markers) else count.y
        block=sorted([l for l in region if l.x2<count.x2-8 and mk.y-5<=l.y<upper],key=lambda l:(l.y,l.x1))
        heads=[l.text.split(",",1)[0] for l in block if "," in l.text and abs(l.y-mk.y)<=5]
        matches=[n for n,v in pmu["rows"].items() if any(match_name(h,v["name"]) for h in heads)]
        if len(matches)!=1: raise ValueError("Nom du concurrent France Galop non apparié exactement.")
        n=matches[0]
        draws=re.findall(r"\bCORDE\s+(\d{1,2})\b",norm(" ".join(l.text for l in block)))
        if draws!=[str(pmu["rows"][n]["draw"])] or n in seen:
            raise ValueError("Corde France Galop/PMU divergente ou cheval dupliqué.")
        seen.add(n); token=mk.text.strip()
        if token in BLANKS: row={"number":n,"status":"UNKNOWN"}
        elif _strict_int(int(token) if token.isdigit() else None):
            row={"number":n,"status":"RANKED","rank":int(token)}
        elif norm(token) in FG_CAUSES:
            row={"number":n,"status":"INCIDENT","incident":FG_CAUSES[norm(token)]}
        else: raise ValueError("Code France Galop non couvert.")
        obs.append(row)
    if seen!=set(pmu["rows"]): raise ValueError("Roster France Galop incomplet.")
    # Non-starters absent from the official bulletin's starters are unknown,
    # not inferred from a gap. PMU supplies explicit nonstarter evidence.
    obs.extend({"number":r["number"],"status":"UNKNOWN"} for r in pmu["observations"] if r["status"]=="NONSTARTER")
    return obs


def parse_bulletin(pages, pmu, url):
    target_date=f'{pmu["date"].day} {MONTHS[pmu["date"].month-1]} {pmu["date"].year}'
    matches=[]; failures=[]; track_seen=False
    for page_no,(width,lines) in enumerate(pages,1):
        # Running header contains the date; do not match a race in another day.
        if not any(target_date in norm(l.text) for l in lines if l.y<70):
            track_seen=False;continue
        for h in sorted([l for l in lines if norm(l.text)==pmu["title"]],key=lambda l:(l.x1>=width/2,l.y)):
            side=0 if h.x1<width/2 else 1; col=(0,width/2) if side==0 else (width/2,width)
            if not track_seen and not any(norm(l.text)==pmu["track"] and
                  (l.x1<col[1] and l.x2>col[0]) and l.y<h.y for l in lines):
                failures.append("Hippodrome France Galop non établi.");continue
            counts=sorted([l for l in lines if l.y>h.y and l.x1>=col[0] and l.x2<=col[1]+1
                           and re.match(r"^\d+\s+partants?\b",l.text.strip(),re.I)],key=lambda l:l.y)
            if not counts: failures.append("Fin de table France Galop non trouvée sur la page.");continue
            try: obs=_parse_region(lines,h,counts[0],pmu,col)
            except ValueError as exc: failures.append(str(exc));continue
            matches.append((page_no,obs))
        if any(norm(l.text)==pmu["track"] for l in lines):
            track_seen=True
    if len(matches)!=1:
        if len(matches)>1: raise ValueError("Plusieurs résultats France Galop concordants.")
        if failures: raise ValueError("Bulletin non réconcilié : "+failures[0])
        return None
    pg,obs=matches[0]
    # A sporting deficit must have positive evidence in both sources, not
    # simply be an administrative change or a blank in the bulletin.
    fj={x["number"]:x for x in obs}
    for r in pmu["observations"]:
        if r["status"]=="INCIDENT" and fj[r["number"]].get("incident")!=r["incident"]:
            raise ValueError("Incident non confirmé par le bulletin.")
    source={"race_id":pmu["race_id"],"source_ref":url+f"#page={pg}",
            "actual_starters":pmu["starters"],"observations":obs}
    other={"race_id":pmu["race_id"],"source_ref":pmu["source_ref"],
           "actual_starters":pmu["starters"],"observations":pmu["observations"]}
    result=reconcile_reviewed_result(ReviewedRace.model_validate({"sources":[source,other]}))
    result.update(trust_boundary="AUTOMATIC_PUBLIC_PDF_PMU_RECONCILIATION",
                  pmu_provenance=pmu["provenance"],bulletin_page=pg,
                  bulletin_unknown_ranks=sum(o["status"]=="UNKNOWN" and o["number"] in pmu["rows"] for o in obs),
                  bulletin_absent_nonstarters=sum(o["status"]=="UNKNOWN" and o["number"] not in pmu["rows"] for o in obs),
                  horse_identity_rule="EXACT_NORMALIZED_NAME_AND_DRAW")
    return result


class PDFBudgetDeferred(RuntimeError):
    """At least one unexamined candidate requires a fresh PDF budget."""


class BulletinReader:
    """Per-run cache and budget, no bulk fetch or external paid service."""
    def __init__(self,fetch=fetch_fg,extract=pdf_xml):
        self.fetch=fetch;self.extract=extract;self.index=None;self.docs={};self.attempted=set()

    def reconcile(self,pmu):
        if self.index is None:
            self.index=self.fetch(INDEX,limit=2_000_000).decode("utf-8")
        candidates=bulletin_candidates(self.index,pmu["date"])
        if not candidates: raise ValueError("Bulletin non publié ou absent de l'index.")
        errors=[]
        budget_blocked=False
        for pub,url in candidates:
            try:
                if url not in self.docs:
                    if url in self.attempted: raise ValueError("Document déjà indisponible dans ce lot.")
                    if len(self.attempted)>=MAX_DOCS:
                        budget_blocked=True
                        continue  # A later candidate may already be cached.
                    self.attempted.add(url)
                    body=self.fetch(url,limit=MAX_PDF)
                    self.docs[url]=(pages_from_xml(self.extract(body)),sha256(body).hexdigest(),
                                    datetime.now(timezone.utc).isoformat())
                pages,digest,stamp=self.docs[url]
                result=parse_bulletin(pages,pmu,url)
            except (ValueError,OSError,KeyError,TypeError) as exc:
                errors.append(str(exc));continue
            if result is not None:
                result.update(bulletin_sha256=digest,bulletin_fetched_at=stamp,
                              bulletin_publication_date=pub,source_attempts=len(self.attempted))
                return result
        if budget_blocked:
            raise PDFBudgetDeferred("Budget PDF du lot atteint; bulletin restant à examiner au prochain passage.")
        raise ValueError("Aucun bulletin concordant parmi les candidats examinés. "+("; ".join(errors)[:500] if errors else "Titre/date non trouvés."))


def discover_races(race_date,reader=get_programme_snapshot):
    payload,provenance=_source_payload(reader(race_date.isoformat()))
    if urlsplit(provenance["source_url"]).path!=f"/rest/client/61/programme/{race_date.strftime('%d%m%Y')}" :
        raise ValueError("Programme PMU d’une autre date.")
    found=[]
    for m in extract_meetings(payload):
        if (m.get("pays") or {}).get("code")!="FRA":
            continue  # France Galop bulletins do not cover foreign PMU races.
        for c in m.get("courses",[]):
            if c.get("discipline")=="PLAT" and c.get("specialite")=="PLAT":
                a,b=m.get("numOfficiel"),c.get("numOrdre")
                if not _strict_int(a,1,99) or not _strict_int(b,1,99):
                    raise ValueError("Identifiant programme PMU invalide.")
                found.append((a,b))
    if len(set(found))!=len(found): raise ValueError("Courses programme dupliquées.")
    return sorted(found)


def reconcile_batch(race_date, targets=None, *, max_races=MAX_RACES,
                    bulletin_reader=None,participants_reader=get_participants_snapshot,
                    result_reader=get_course_result_snapshot,programme_reader=get_programme_snapshot):
    if not _strict_int(max_races,1,MAX_RACES): raise ValueError("Budget de courses invalide.")
    targets=discover_races(race_date,programme_reader) if targets is None else targets
    if len(set(targets))!=len(targets) or any(not _strict_int(m,1,99) or not _strict_int(c,1,99) for m,c in targets):
        raise ValueError("Identifiants de course invalides.")
    reader=bulletin_reader or BulletinReader()
    rows=[]
    for i,(m,c) in enumerate(targets):
        base={"date":race_date.isoformat(),"meeting":m,"race":c}
        if i>=max_races:
            rows.append({**base,"status":"DEFERRED_BUDGET","reason_code":"RACE_LIMIT"});continue
        try:
            args=(race_date.isoformat(),m,c)
            pmu=parse_pmu(race_date,m,c,participants_reader(*args),result_reader(*args))
            report=reader.reconcile(pmu)
            status="RECONCILED" if report["full_rank_labels_eligible"] else "QUARANTINED"
            rows.append({**base,"status":status,"result":report})
        except PDFBudgetDeferred as e:
            rows.append({**base,"status":"DEFERRED_BUDGET","reason_code":"PDF_LIMIT","reason":str(e)})
        except (PMUError,ValueError,OSError,KeyError,TypeError) as e:
            rows.append({**base,"status":"QUARANTINED","reason":str(e)[:800]})
    return {"date":race_date.isoformat(),"mode":"RESEARCH_POST_RACE_ONLY","races":rows,
            "reconciled":sum(x["status"]=="RECONCILED" for x in rows),
            "pending":sum(x["status"]!="RECONCILED" for x in rows),
            "deferred":sum(x["status"]=="DEFERRED_BUDGET" for x in rows),
            "quarantined":sum(x["status"]=="QUARANTINED" for x in rows),
            "paid_services":False,"promotion":"NONE"}
