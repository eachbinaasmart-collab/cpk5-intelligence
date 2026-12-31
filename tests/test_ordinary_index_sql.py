import sqlite3
import unittest
from pathlib import Path
from app.pmu_archive_reader import canonical_json

class OrdinaryIndexSql(unittest.TestCase):
    def test_backfill_and_future_trigger_and_idempotence(self):
        db=sqlite3.connect(':memory:')
        root=Path(__file__).resolve().parents[1]/'cloudflare/d1/migrations'
        db.executescript((root/'0001_initial.sql').read_text())
        def put(ident,status):
            payload={'programme':{'reunions':[{'numOfficiel':1,'courses':[{'numOrdre':6,
                     'discipline':'ATTELE','statut':status}]}]}}
            db.execute("INSERT INTO pmu_snapshots(snapshot_id,snapshot_type,race_date,fetched_at,source_url,http_status,content_type,raw_bytes,raw_sha256,payload_sha256,payload_json) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (ident,'programme','2027-01-01',ident,'url',200,'json',1,ident,ident,canonical_json(payload)))
        put('old','PROGRAMMEE')
        put('final','ARRIVEE_DEFINITIVE_COMPLETE')
        migration=(root/'0003_ordinary_programme_index.sql').read_text()
        db.executescript(migration)
        put('new','PROGRAMMEE')
        db.executescript(migration)
        rows=db.execute('SELECT meeting,race,snapshot_id,seq FROM ordinary_programme_refs ORDER BY seq').fetchall()
        self.assertEqual([(m,n,i) for m,n,i,_ in rows],[(1,6,'old'),(1,6,'new')])
        self.assertEqual(db.execute('SELECT snapshot_id FROM ordinary_programme_refs WHERE seq>?',(rows[0][3],)).fetchall(),[('new',)])

    def test_index_reader_cursor(self):
        from unittest.mock import patch
        from app.pmu_archive_reader import ArchiveReader
        reader=ArchiveReader("https://archive.example","test")
        def row(i):
            return dict(seq=i,indexed_meeting=1,indexed_race=6,snapshot_id="p-"+str(i),
                race_date="2027-01-01",snapshot_type="programme",meeting=None,race=None,
                fetched_at="2027-01-01T12:00:00+00:00",payload_sha256="a"*64)
        with patch.object(reader,"_get_body",side_effect=[
            dict(results=[row(i) for i in range(1,101)],pagination="ordinary_seq_v1",next_after=100),
            dict(results=[row(101)],pagination="ordinary_seq_v1",next_after=None)]) as get:
            self.assertEqual(len(reader.list_ordinary_programmes("2027-01-01")),101)
            self.assertEqual(get.call_args_list[1].args[0]["after"],100)
