"""P0.1: attach a pilot enrollment to a genuine pinned SHADOW pre-window cycle.

Private only. No independent forecast writes, no synthetic cycle, no promotion.
Run in an authorized credential-bearing context with a clean pinned engine.
"""
import argparse
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zoneinfo import ZoneInfo

PIN = "a309b99153aec76bd9dd88c131232d0857ee527f"
SCHEMA = "CPK5_QUINTE_ENROLLMENT_V1"
WINDOW = timedelta(minutes=30)
HEX = re.compile(r"[0-9a-f]{64}")
PLAN = {"protocol": "issue-40-2-30-60", "phase": "PILOT",
        "inclusion_rule": "ALL_OFFICIAL_QUINTE_PLUS_CHRONOLOGICAL_NO_RESULT_FILTER",
        "engine_revision": PIN, "candidate_module": "RIC_FULL",
        "candidate_version": "RIC31_FULL_UNVALIDATED", "candidate_variant": "raw",
        "music_version": "cpk5-music-baseline-v1", "uniform_version": "uniform-conditional-v1"}


def require(ok):
    if not ok:
        raise ValueError("ENROLLMENT_INTEGRITY_REJECTED")


def utc(s):
    require(isinstance(s, str))
    if re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", s):
        return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)
    value = datetime.fromisoformat(s)
    require(value.utcoffset() is not None)
    return value.astimezone(timezone.utc)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def official_inventory(payload, day, designation, pre_start):
    """Recompute complete explicit Quinté+ inventory from the archived programme."""
    rows = []
    seen = set()
    for meeting in payload.get("programme", payload)["reunions"]:
        for course in meeting["courses"]:
            m, n = meeting["numOfficiel"], course["numOrdre"]
            require(type(m) is int and type(n) is int and 1 <= m <= 99 and 1 <= n <= 99)
            require((m,n) not in seen)
            seen.add((m,n))
            if designation(course) != "QUINTE_PLUS":
                continue
            ms = course.get("heureDepart")
            require(type(ms) is int and 1_000_000_000_000 <= ms <= 4_102_444_800_000)
            start = datetime.fromtimestamp(ms/1000, timezone.utc)
            require(start.astimezone(ZoneInfo("Europe/Paris")).date().isoformat() == day)
            require(course.get("statut") in pre_start)
            rows.append({"race_id":f"{day}/R{m}/C{n}", "meeting":m, "race":n,
                         "scheduled_start":start.isoformat(), "discipline":course.get("discipline"),
                         "status":"ELIGIBLE_TO_ATTEMPT"})
    require(bool(rows))
    return rows


class Enrollment:
    """Wrap the genuine cycle's save hook; reader and journal are pinned transports."""
    def __init__(self, journal, reader, ref_type, designation, pre_start, day, clock):
        self.journal, self.reader, self.ref_type = journal, reader, ref_type
        self.designation, self.pre_start = designation, pre_start
        self.day, self.clock = date.fromisoformat(day).isoformat(), clock
        self.proof = None

    def __getattr__(self, name):
        return getattr(self.journal, name)

    def latest_cycle(self, day):
        # The pinned cycle normally reuses a previous programme archive when
        # the inventory is unchanged outside the freeze window. Enrollment
        # binds the exact fresh capture, not merely the same race inventory.
        # main() has already checked find_existing() before invoking the
        # cycle. Leave every durable record and other date untouched.
        if day == self.day:
            return None
        return self.journal.latest_cycle(day)

    def manifest(self, report, *, writing=False):
        require(report.get("mode") == "SHADOW_RESEARCH_CYCLE" and report.get("race_date") == self.day
                and report.get("programme_status") == "VERIFIED" and report.get("market_policy") == "EXCLUDED"
                and report.get("attempts") == 0)
        inv = report["inventory"]
        ref = report["inventory_archive_ref"]
        require(ref.get("verified") is True and ref.get("race_date") == self.day
                and ref.get("snapshot_type") == "programme")
        keys = ("snapshot_id","race_date","snapshot_type","meeting","race","fetched_at","payload_sha256")
        archive_ref = self.ref_type(**{k:ref[k] for k in keys})
        archived = self.reader.read(archive_ref)
        require(asdict(archived.ref) == asdict(archive_ref))
        source = inv["source_ref"]
        require(all(source.get(k)==ref[k] for k in ("race_date","snapshot_type","fetched_at","payload_sha256")))
        rows = official_inventory(archived.payload,self.day,self.designation,self.pre_start)
        observed = utc(inv["observed_at"])
        require(archived.fetched_at <= observed and archived.created_at <= self.clock())
        require(inv.get("courses") == rows and report.get("inventory_signature") == digest(canonical(rows)))
        starts = [utc(c["scheduled_start"]) for c in rows]
        require(observed < min(starts)-WINDOW)
        if writing:
            require(self.clock() < min(starts)-WINDOW)
        # All current-day Quinté+ have exactly one waiting entry. A real
        # pre-window cycle may also report old receipt issues; no new forecast.
        ids = {c["race_id"] for c in rows}
        entries = [e for e in report["entries"] if e.get("race_id") in ids]
        require(len(entries)==len(ids) and {e["race_id"] for e in entries}==ids
                and all(e.get("status")=="WAITING_WINDOW" for e in entries))
        return {"schema":SCHEMA, **PLAN, "programme_ref":asdict(archive_ref),
                "inventory_sha256":report["inventory_signature"],
                "races":[{"race_id":c["race_id"],"scheduled_start_utc":c["scheduled_start"],
                          "declared_population":"QUINTE_PLUS"} for c in sorted(rows,key=lambda c:(c["scheduled_start"],c["race_id"]))]}

    def get_exact(self, sha):
        require(isinstance(sha,str) and HEX.fullmatch(sha))
        row = self.journal._request("/v1/shadow-cycles",params={"race_date":self.day,"cycle_sha256":sha})
        require(row.get("race_date")==self.day and row.get("cycle_sha256")==sha)
        raw=row["cycle_json"]
        require(digest(raw)==sha)
        report=json.loads(raw)
        require(canonical(report)+"\n"==raw)
        return row,report

    def verify_exact(self, sha):
        row,report=self.get_exact(sha)
        manifest=self.manifest(report)
        require(report.get("enrollment_v1")==manifest)
        # D1's independent UTC clock, not a locally declared registration time.
        created=utc(row["created_at"])
        observed=utc(report["inventory"]["observed_at"])
        # Server resolution is seconds; equality in the observed second is
        # accepted, but the independent clock MUST strictly precede the window.
        require(observed.replace(microsecond=0)<=created<min(utc(r["scheduled_start_utc"])
                for r in manifest["races"])-WINDOW)
        archive=self.reader.read(self.ref_type(**manifest["programme_ref"]))
        require(archive.created_at<=created and archive.fetched_at.replace(microsecond=0)<=created)
        return {"mode":"CPK5_QUINTE_ENROLLMENT_RECEIPT_V1","status":"PASS",
                "race_date":self.day,"phase":"PILOT","cycle_sha256":sha,
                "manifest_sha256":digest(canonical(manifest)),
                "programme_sha256":manifest["programme_ref"]["payload_sha256"],
                "server_created_at_utc":created.isoformat(),
                "registered_count":len(manifest["races"]),
                "engine_revision":PIN,"sporting_validation":"NOT_ESTABLISHED",
                "pilot_settled_credit":0}

    def find_existing(self):
        after=None
        found=[]
        for _ in range(12):
            args={"race_date":self.day,"limit":100}
            if after is not None: args["after"]=after
            page=self.journal._request("/v1/shadow-cycles",params=args)
            rows=page["results"]
            require(isinstance(rows,list) and len(rows)<=100)
            previous=after
            for entry in rows:
                sha=entry.get("cycle_sha256")
                require(entry.get("race_date")==self.day and isinstance(sha,str) and HEX.fullmatch(sha)
                        and (previous is None or sha>previous))
                previous=sha
                row,report=self.get_exact(sha)
                require(row.get("created_at")==entry.get("created_at"))
                if "enrollment_v1" in report:
                    found.append(sha)
            after=page.get("next_after")
            require(after==(previous if len(rows)==100 else None))
            if after is None:
                require(len(found)<=1)
                return self.verify_exact(found[0]) if found else None
        raise ValueError("ENROLLMENT_INVENTORY_BUDGET_EXCEEDED")

    def save_cycle(self, day, report):
        require(day==self.day and self.proof is None and "enrollment_v1" not in report)
        existing=self.find_existing()
        if existing is not None:
            require(digest(canonical(self.manifest(report,writing=True)))==existing["manifest_sha256"])
            self.proof=existing
            return existing
        body={**report,"enrollment_v1":self.manifest(report,writing=True)}
        sha=digest(canonical(body)+"\n")
        try:
            self.journal.save_cycle(day,body)
        except Exception:
            # A lost POST reply is not a reason to create another document.
            # Only exact authenticated GET may recover the original write.
            self.get_exact(sha)
        self.proof=self.verify_exact(sha)
        require(self.find_existing()==self.proof)
        return self.proof


def main():
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument("--engine-root",required=True)
    args.add_argument("--date",required=True)
    a=args.parse_args()
    try:
        day=date.fromisoformat(a.date).isoformat()
        require(day==datetime.now(ZoneInfo("Europe/Paris")).date().isoformat())
        config=tuple(os.environ.get(k,"").strip() for k in
                     ("CPK5_ARCHIVE_URL","CPK5_ARCHIVE_TOKEN","CPK5_ARCHIVE_READ_TOKEN"))
        if not all(config):
            print(json.dumps({"mode":"CPK5_QUINTE_ENROLLMENT_RECEIPT_V1","status":"BLOCKED",
                              "category":"MISSING_AUTHENTICATED_D1_CONFIGURATION"}))
            return 2
        root=Path(a.engine_root).resolve()
        def git(*args):
            return subprocess.check_output(["git","-C",str(root),*args],text=True).strip()
        require(git("rev-parse","HEAD")==PIN and not git("status","--porcelain","--untracked-files=all"))
        sys.path.insert(0,str(root))
        from scripts.shadow_scheduled import config_error
        from scripts.shadow_cycle import cycle
        from app.shadow_journal import ShadowJournal
        from app.pmu_archive_reader import ArchiveReader, SnapshotRef
        from app.quinte_cohort import programme_status, PRE_START
        from app.pmu_client import get_programme_snapshot
        url,writer,reader=config
        require(config_error(url,writer,reader) is None)
        clock=lambda:datetime.now(timezone.utc)
        wrapped=Enrollment(ShadowJournal(url,reader,write_token=writer),ArchiveReader(url,reader),
                           SnapshotRef,programme_status,PRE_START,day,clock)
        existing=wrapped.find_existing()
        if existing is None:
            def checked_programme(day):
                raw=get_programme_snapshot(day)
                rows=official_inventory(raw["payload"],day,programme_status,PRE_START)
                require(clock()<min(utc(r["scheduled_start"]) for r in rows)-WINDOW-timedelta(minutes=2))
                return raw
            # Preflight before invoking any real cycle. The callback checks again.
            checked_programme(day)
            with tempfile.TemporaryDirectory(prefix="cpk5-enrollment-private-") as tmp:
                cycle(day,tmp,clock=clock,programme_reader=checked_programme,
                      archive_required=True,archive_url=url,archive_token=writer,
                      archive_read_token=reader,durable_journal=wrapped)
            existing=wrapped.proof
        require(existing is not None)
        print(json.dumps(existing,sort_keys=True))
        return 0
    except Exception:
        # Never print arbitrary source content, private rows, URLs or secrets.
        print(json.dumps({"mode":"CPK5_QUINTE_ENROLLMENT_RECEIPT_V1","status":"BLOCKED",
                          "category":"EXECUTION_OR_INTEGRITY_REJECTED"}))
        return 1


if __name__=="__main__":
    raise SystemExit(main())
