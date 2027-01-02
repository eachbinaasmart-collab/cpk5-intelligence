import hashlib
import contextlib
import io
import os
import sys
import json
import re
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock, patch

from app.drive_archive import (pack, inspect_archive, restore_archive, digest_file, ArchiveIntegrityError,
                               export_d1_snapshots, archived_d1_snapshot, FORMAT)
from app.google_drive_storage import (DriveClient, DriveError, OAuthRefresh, SCOPE, FOLDER, API, UPLOAD, TOKEN_URL)
from scripts import drive_storage, sporting_pipeline
from app.pmu_archive_reader import canonical_json
from app.sporting_ledger import SportingLedger
from test_sporting_pipeline import fixtures, START


def raw_capture(path, snapshots):
    entries=[]
    for s in snapshots:
        r=s.ref
        entries.append({"snapshot_type":r.snapshot_type,"race_date":r.race_date,"meeting":r.meeting,"race":r.race,
                        "payload":s.payload,"provenance":{"source":"PMU_TURFINFO","source_url":s.source_url,
                        "fetched_at":r.fetched_at,"http_status":200,"raw_sha256":s.raw_sha256,
                        "payload_sha256":r.payload_sha256}})
    path.write_text(canonical_json({"snapshots":entries}))
    return path


class FakeTransport:
    """In-memory Drive REST fake: no network, no actual credentials."""
    def __init__(self):
        self.items={}
        self.data={}
        self.counter=0
        self.calls=[]
        self.email="test@example.test"
        self.limit=15_000_000_000
        self.usage=1_000_000_000
        self.uploads=0
        self.sessions={}
        self.bad_download=False
        self.bad_session=False
        self.incomplete_search=False
    def new_item(self,metadata):
        self.counter+=1
        item={**metadata,"id":f"file{self.counter}","ownedByMe":True,"shared":False,
              "trashed":False,"parents":metadata.get("parents",["my-root"])}
        self.items[item["id"]]=item
        return item
    def response(self,data,status=200):
        return status,{},json.dumps(data).encode()
    def request(self,method,url,*,headers=None,body=None,limit=None,sink=None):
        assert headers["Authorization"]=="Bearer fake"
        self.calls.append((method,url))
        parsed=urlsplit(url); q=parse_qs(parsed.query)
        if parsed.path=="/drive/v3/about":
            return self.response({"user":{"emailAddress":self.email},
                                  "storageQuota":{"limit":str(self.limit),"usage":str(self.usage)}})
        if method=="GET" and parsed.path=="/drive/v3/files":
            query=q["q"][0]
            found=list(self.items.values())
            parent=re.search(r"'([\w-]+)' in parents",query)
            if parent:
                found=[x for x in found if parent.group(1) in x["parents"]]
            cond=re.search(r"key='([^']+)' and value='([^']+)'",query)
            if cond:
                found=[x for x in found if x.get("appProperties",{}).get(cond.group(1))==cond.group(2)]
            if f"mimeType = '{FOLDER}'" in query:
                found=[x for x in found if x["mimeType"]==FOLDER]
            return self.response({"files":found,"incompleteSearch":self.incomplete_search})
        if method=="POST" and parsed.path=="/drive/v3/files":
            return self.response(self.new_item(json.loads(body)),201)
        if method=="POST" and parsed.path=="/upload/drive/v3/files":
            self.uploads+=1
            location="https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&upload_id=session"
            if self.bad_session:
                location="https://malicious.example/upload/drive/v3/files?upload_id=session"
            self.sessions["session"]={"metadata":json.loads(body),"data":bytearray()}
            return 200,{"location":location},b""
        if method=="PUT" and parsed.path=="/upload/drive/v3/files":
            session=self.sessions["session"]
            start,stop,total=map(int,re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)",headers["Content-Range"]).groups())
            assert start==len(session["data"]) and stop-start+1==len(body)
            session["data"].extend(body)
            if len(session["data"])<total:
                return 308,{"range":f"bytes=0-{stop}"},b""
            raw=bytes(session["data"])
            item=self.new_item(session["metadata"])
            item.update(size=str(len(raw)),sha256Checksum=hashlib.sha256(raw).hexdigest())
            self.data[item["id"]]=raw
            return self.response(item,201)
        if method=="GET" and parsed.path.startswith("/drive/v3/files/"):
            id=parsed.path.split("/")[-1]
            item=self.items[id]
            if q.get("alt")==["media"]:
                raw=self.data[id]
                sink.write(b"x"*len(raw) if self.bad_download else raw)
                return 200,{},b""
            return self.response(item)
        raise AssertionError((method,parsed.path))


class DriveStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir=Path(self.tmp.name)
        self.transport=FakeTransport()
        oauth=Mock()
        oauth.token.return_value="fake"
        self.client=DriveClient(oauth,"test@example.test",transport=self.transport)

    def capture(self):
        p=raw_capture(self.dir/"capture.json",fixtures()[:4])
        result=pack(p,self.dir/"outbox","raw")
        return p,result

    def test_archive_deterministic_and_restore_no_overwrite(self):
        source,bundle=self.capture()
        again=pack(source,self.dir/"outbox","raw")
        self.assertEqual(bundle["sha256"],again["sha256"])
        info=inspect_archive(bundle["file"])
        self.assertEqual(info["manifest"]["metadata"]["snapshot_count"],4)
        dest=self.dir/"restored.json"
        restore_archive(bundle["file"],dest,expected_sha=bundle["sha256"])
        self.assertEqual(source.read_bytes(),dest.read_bytes())
        with self.assertRaises(FileExistsError):
            restore_archive(bundle["file"],dest)
        with self.assertRaises(ArchiveIntegrityError):
            restore_archive(bundle["file"],self.dir/"bad.json",expected_sha="0"*64)

    def test_bad_capture_and_path_traversal_rejected(self):
        p,bundle=self.capture()
        data=json.loads(p.read_text())
        data["snapshots"][0]["payload"]["altered"]=True
        p.write_text(json.dumps(data))
        with self.assertRaises(ArchiveIntegrityError):
            pack(p,self.dir/"outbox","raw")
        bad=self.dir/"bad.zip"
        with zipfile.ZipFile(bad,"w") as z:
            z.writestr("manifest.json",canonical_json(bundle["manifest"]))
            z.writestr("../capture.json","wrong")
        with self.assertRaises(ArchiveIntegrityError):
            inspect_archive(bad)

    def test_sqlite_online_backup_and_restore_with_wal(self):
        path=self.dir/"ledger.sqlite3"
        programme,pre,_,_,review=fixtures()
        now=START.replace(minute=50)-__import__("datetime").timedelta(hours=1)
        ledger=SportingLedger(path,clock=lambda:now)
        db=sqlite3.connect(path); self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=WAL")
        ledger.forecast(programme,pre,review)
        bundle=pack(path,self.dir/"outbox","sqlite")
        self.assertEqual(bundle["manifest"]["metadata"]["row_counts"]["forecasts"],1)
        restored=self.dir/"restored.sqlite3"
        restore_archive(bundle["file"],restored,expected_sha=bundle["sha256"])
        self.assertEqual(SportingLedger(restored).report()["forecast_races"],1)
        self.assertTrue(path.exists())

    def test_verified_d1_receipt_preserves_clock(self):
        snapshots=fixtures()[:4]
        reader=Mock()
        reader.read.side_effect=lambda ref:next(s for s in snapshots if s.ref==ref)
        dest=self.dir/"d1-export.json"
        export_d1_snapshots(reader,[vars(s.ref) for s in snapshots],dest)
        bundle=pack(dest,self.dir/"outbox","raw")
        self.assertTrue(bundle["manifest"]["metadata"]["d1_receipts_present_and_consistent"])
        restored=self.dir/"d1-restored.json"
        restore_archive(bundle["file"],restored,expected_sha=bundle["sha256"])
        pre=snapshots[1]
        self.assertEqual(archived_d1_snapshot(restored,pre.ref.snapshot_id),pre)
        data=json.loads(dest.read_text())
        data["snapshots"][1]["d1_receipt"]["reference"]["payload_sha256"]="f"*64
        dest.write_text(json.dumps(data))
        with self.assertRaises(ArchiveIntegrityError):
            pack(dest,self.dir/"outbox","raw")

    def test_init_private_folders_and_idempotence(self):
        a=self.client.init()
        self.assertEqual(len(a["folders"]),8)
        self.assertEqual(len(self.transport.items),9)
        b=self.client.init()
        self.assertEqual(a["root_id"],b["root_id"])
        self.assertEqual(len(self.transport.items),9)
        self.transport.items[a["root_id"]]["shared"]=True
        with self.assertRaises(DriveError):
            self.client.init()

    def test_upload_dedup_full_readback_and_restore(self):
        raw,bundle=self.capture()
        root=self.client.init()["root_id"]
        receipt=self.client.upload(root,bundle["file"])
        self.assertEqual(receipt["status"],"UPLOADED_VERIFIED")
        self.assertEqual(self.transport.uploads,1)
        second=self.client.upload(root,bundle["file"])
        self.assertEqual(second["status"],"ALREADY_PRESENT_VERIFIED")
        self.assertEqual(self.transport.uploads,1)
        archives=self.client.list_archives(root,"raw")
        self.assertEqual(archives[0]["sha256"],bundle["sha256"])
        dest=self.dir/"remote-restored.json"
        self.client.restore(root,"raw",receipt["file_id"],receipt["sha256"],dest)
        self.assertEqual(raw.read_bytes(),dest.read_bytes())
        self.transport.bad_download=True
        with self.assertRaises(DriveError):
            self.client.upload(root,bundle["file"])

    def test_quota_and_wrong_account_fail_before_upload(self):
        _,bundle=self.capture()
        self.transport.email="wrong@example.test"
        with self.assertRaises(DriveError):
            self.client.init()
        self.transport.email="test@example.test"
        root=self.client.init()["root_id"]
        self.transport.usage=self.transport.limit-1
        with self.assertRaises(DriveError):
            self.client.upload(root,bundle["file"])
        self.assertEqual(self.transport.uploads,0)

    def test_unexpected_session_does_not_send_bearer(self):
        _,bundle=self.capture()
        root=self.client.init()["root_id"]
        self.transport.bad_session=True
        with self.assertRaises(DriveError):
            self.client.upload(root,bundle["file"])
        self.assertFalse(any("malicious.example" in u for _,u in self.transport.calls))

    def test_oauth_refresh_scope_and_cache(self):
        fake=Mock()
        fake.request.return_value=(200,{},json.dumps({"access_token":"fake-token","expires_in":3600,
                           "scope":SCOPE,"token_type":"Bearer"}).encode())
        oauth=OAuthRefresh("id","secret","refresh",transport=fake,clock=lambda:0)
        self.assertEqual(oauth.token(),"fake-token")
        self.assertEqual(oauth.token(),"fake-token")
        self.assertEqual(fake.request.call_count,1)
        self.assertEqual(fake.request.call_args.args,("POST",TOKEN_URL))
        fake.request.return_value=(200,{},json.dumps({"access_token":"x","expires_in":3600,
                              "scope":"https://www.googleapis.com/auth/drive"}).encode())
        with self.assertRaises(DriveError):
            OAuthRefresh("id","secret","refresh",transport=fake).token()

    def test_remote_wrong_category_and_shared_blocked(self):
        _,bundle=self.capture()
        root=self.client.init()["root_id"]
        receipt=self.client.upload(root,bundle["file"])
        with self.assertRaises(DriveError):
            self.client.restore(root,"sqlite",receipt["file_id"],receipt["sha256"],self.dir/"bad")
        self.transport.items[receipt["file_id"]]["shared"]=True
        with self.assertRaises(DriveError):
            self.client.upload(root,bundle["file"])

    def test_multi_chunk_resumable_protocol(self):
        path=self.dir/"chunked.zip"
        path.write_bytes(b"a"*600_000)
        metadata={"name":"test.zip","mimeType":"application/zip","parents":["fake-folder"],"appProperties":{}}
        with patch("app.google_drive_storage.UPLOAD_CHUNK",256*1024):
            item=self.client._send_archive(path,metadata,path.stat().st_size)
        self.assertEqual(self.transport.data[item["id"]],path.read_bytes())
        self.assertEqual(len([m for m,u in self.transport.calls if m=="PUT"]),3)

    def test_sync_cursor_skips_verified_local_receipt(self):
        _,bundle=self.capture()
        root=self.client.init()["root_id"]
        argv=["drive_storage","sync","--outbox",str(self.dir/"outbox"),"--apply","--max-files","1"]
        with patch.object(sys,"argv",argv),patch.dict(os.environ,{"CPK5_DRIVE_ROOT_ID":root}),patch.object(
                drive_storage.DriveClient,"from_env",return_value=self.client):
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(drive_storage.main(),0)
            self.assertEqual(json.loads(buf.getvalue())["confirmed"][0]["status"],"UPLOADED_VERIFIED")
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(drive_storage.main(),0)
            result=json.loads(buf.getvalue())
            self.assertEqual(result["previously_verified_local_receipts"],1)
            self.assertEqual(result["status"],"NO_PENDING_UPLOADS_NO_REMOTE_VERIFICATION")
            self.assertEqual(self.transport.uploads,1)

    def test_restored_export_replay_no_google_or_d1(self):
        snapshots=fixtures()[:4]
        reader=Mock()
        reader.read.side_effect=lambda ref:next(s for s in snapshots if s.ref==ref)
        dest=self.dir/"d1-export.json"
        export_d1_snapshots(reader,[vars(s.ref) for s in snapshots],dest)
        bundle=pack(dest,self.dir/"outbox","raw")
        restored=self.dir/"d1-restored.json"
        restore_archive(bundle["file"],restored,expected_sha=bundle["sha256"])
        manifest=[{k:{"capture_file":str(restored),"capture_sha256":bundle["manifest"]["entry"]["sha256"],
                       "snapshot_id":s.ref.snapshot_id} for k,s in zip(("programme","pre","after","result"),snapshots)}]
        m=self.dir/"replay.json";m.write_text(json.dumps(manifest))
        with patch.object(sys,"argv",["sporting_pipeline","replay-archive","--manifest",str(m)]),patch.object(
             sporting_pipeline,"ArchiveReader",side_effect=AssertionError("No live D1 access")),contextlib.redirect_stdout(io.StringIO()) as buf:
            sporting_pipeline.main()
        report=json.loads(buf.getvalue())
        self.assertEqual(report["evaluated_races"],1)
        self.assertEqual(report["mode"],"HISTORICAL_REPLAY_ONLY")
