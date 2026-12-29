"""Stateless archive recovery tests: synthetic D1 and in-memory Drive."""
import json
import unittest
from datetime import timedelta
from unittest.mock import Mock, patch

from app.google_drive_storage import DriveClient, DriveError
from app.pmu_archive_reader import ArchiveReader, PMUArchiveError
from scripts.drive_archive_day import archive_day
from test_sporting_pipeline import snapshot, START
from test_drive_storage import FakeTransport

DAY="2026-02-01"


class ArchiveDayTests(unittest.TestCase):
    def setUp(self):
        self.transport=FakeTransport()
        oauth=Mock()
        oauth.token.return_value="fake"
        self.client=DriveClient(oauth,self.transport.email,transport=self.transport)
        self.root=self.client.init()["root_id"]
        self.snaps=[snapshot("participants",{"participants":[],"n":i},START+timedelta(minutes=i))[0] for i in range(5)]
        self.reader=Mock()
        self.reader.list_day_for_archive.return_value=[s.ref for s in self.snaps]
        self.reader.read.side_effect=lambda ref:next(s for s in self.snaps if s.ref==ref)

    def test_restarts_without_local_files_and_resumes_budget(self):
        a=archive_day(DAY,self.reader,self.client,self.root,max_new=2)
        self.assertEqual((a["status"],a["uploaded"],a["deferred"]),("DEFERRED_BUDGET",2,3))
        b=archive_day(DAY,self.reader,self.client,self.root,max_new=2)
        self.assertEqual((b["metadata_verified"],b["uploaded"],b["deferred"]),(2,2,1))
        c=archive_day(DAY,self.reader,self.client,self.root,max_new=2)
        self.assertEqual((c["status"],c["metadata_verified"],c["uploaded"]),("COMPLETE",4,1))
        d=archive_day(DAY,self.reader,self.client,self.root,max_new=2)
        self.assertEqual((d["metadata_verified"],d["uploaded"]),(5,0))
        self.assertEqual(self.reader.read.call_count,5)
        self.assertEqual(self.transport.uploads,5)
        a=archive_day(DAY,self.reader,self.client,self.root,max_new=2,reverify=True)
        self.assertEqual((a["full_readback_verified"],a["uploaded"]),(5,0))

    def test_budget_resume_after_interrupted_upload(self):
        original=self.client.upload
        calls=0
        def interrupt(*args,**kw):
            nonlocal calls
            calls+=1
            result=original(*args,**kw)
            if calls==2:
                raise DriveError("simulated interruption after upload")
            return result
        with patch.object(self.client,"upload",side_effect=interrupt):
            with self.assertRaises(DriveError):
                archive_day(DAY,self.reader,self.client,self.root)
        report=archive_day(DAY,self.reader,self.client,self.root)
        self.assertEqual((report["metadata_verified"],report["uploaded"]),(2,3))
        self.assertEqual(self.transport.uploads,5)

    def test_hash_conflict_does_not_overwrite(self):
        archive_day(DAY,self.reader,self.client,self.root,max_new=1)
        item=next(i for i in self.transport.items.values() if "cpk5_d1_ref" in i.get("appProperties",{}))
        item["appProperties"]["cpk5_d1_ref"]="a"*64
        r=archive_day(DAY,self.reader,self.client,self.root,max_new=10)
        self.assertEqual((r["status"],r["conflicts"],r["uploaded"]),("REVIEW_REQUIRED",1,4))
        self.assertEqual(self.transport.uploads,5)

    def test_missing_remote_checksum_requires_restore(self):
        archive_day(DAY,self.reader,self.client,self.root,max_new=1)
        item=next(i for i in self.transport.items.values() if "cpk5_d1_id" in i.get("appProperties",{}))
        item.pop("sha256Checksum")
        r=archive_day(DAY,self.reader,self.client,self.root,max_new=1)
        self.assertEqual((r["metadata_verified"],r["full_readback_verified"],r["uploaded"]),(0,2,1))

    def test_deferred_incomplete_inventory_never_writes(self):
        self.reader.list_day_for_archive.side_effect=PMUArchiveError("DEFERRED_BUDGET")
        with self.assertRaises(PMUArchiveError):
            archive_day(DAY,self.reader,self.client,self.root)
        self.assertEqual(self.transport.uploads,0)


class MetadataPagingTests(unittest.TestCase):
    def setUp(self):
        self.reader=ArchiveReader("https://example.test", "fake")
        sample=snapshot("participants",{"participants":[]},START)[0].ref
        self.rows=[{**vars(sample),"snapshot_id":f"uuid-{i:03d}"} for i in range(125)]

    def test_checked_keyset_and_legacy_fallback(self):
        def get(params):
            if params["type"]!="participants":
                return {"results":[]}
            after=params.get("after_id","")
            rows=[r for r in self.rows if r["snapshot_id"]>after][:100]
            return {"results":rows,"pagination":"snapshot_id_asc_v1",
                    "next_after_id":rows[-1]["snapshot_id"] if len(rows)==100 else None}
        with patch.object(self.reader,"_get_body",side_effect=get):
            result=self.reader.list_day_for_archive(DAY)
            self.assertEqual([r.snapshot_id for r in result],[r["snapshot_id"] for r in self.rows])
            with self.assertRaisesRegex(PMUArchiveError,"DEFERRED_BUDGET"):
                self.reader.list_day_for_archive(DAY,max_pages=3)
        with patch.object(self.reader,"_get_body",side_effect=lambda params:{"results":self.rows[:100] if params["type"]=="participants" else []}):
            with self.assertRaisesRegex(PMUArchiveError,"PAGINATION_REQUIRED"):
                self.reader.list_day_for_archive(DAY)

    def test_legacy_short_inventory_accepted(self):
        with patch.object(self.reader,"_get_body",side_effect=lambda params:{"results":self.rows[:4] if params["type"]=="participants" else []}):
            self.assertEqual(len(self.reader.list_day_for_archive(DAY)),4)
