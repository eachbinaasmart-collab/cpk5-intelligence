"""Synthetic regression fixtures: no real sporting claims."""
import unittest
from copy import deepcopy
from datetime import timedelta
from dataclasses import replace
from app.ordinary_archive import collect,restore_training,candidates
from app.shadow_coverage import coverage_report
from test_sporting_pipeline import fixtures,START,snapshot

DAY='2026-02-01'

class FakeArchive:
    def __init__(self):
        self.rows={}
        self.writes=0
    def list_day_for_archive(self,day,**kwargs):
        return list(self.rows)
    def read(self,ref):
        return self.rows[ref]
    def write(self,kind,day,m,n,raw):
        self.writes+=1
        at=raw['at']
        s,_=snapshot(kind,raw['payload'],at,id_suffix=str(self.writes),race=n or 1)
        self.rows[s.ref]=s
        return s

class OrdinaryTests(unittest.TestCase):
    def inputs(self):
        p,a,b,r,_=fixtures()
        raw=deepcopy(p.payload)
        c=raw['programme']['reunions'][0]['courses'][0]
        c.update(hasEParis=True,paris=[{'typePari':'E_SIMPLE_GAGNANT'}])
        return raw,a.payload,b.payload,r.payload
    def test_four_snapshots_across_restarts_and_exclude_quinte(self):
        raw,a,b,r=self.inputs();db=FakeArchive()
        now=START-timedelta(minutes=10)
        def run():
            return collect(DAY,programme_reader=lambda *_:{'at':now,'payload':raw},
                           participants_reader=lambda *_:{'at':now,'payload':a if now<START else b},
                           result_reader=lambda *_:{'at':now,'payload':r},archive=db.write,
                           reader=db,clock=lambda:now)
        first=run();self.assertEqual(first['entries'][0]['status'],'PRE_VERIFIED')
        self.assertEqual(db.writes,2)
        self.assertEqual(run()['entries'][0]['status'],'PRE_ALREADY_VERIFIED')
        now=START+timedelta(minutes=20)
        raw=deepcopy(raw);raw['programme']['reunions'][0]['courses'][0]['statut']='ARRIVEE_DEFINITIVE_COMPLETE'
        self.assertEqual(run()['entries'][0]['status'],'FOUR_VERIFIED')
        self.assertEqual(db.writes,4)
        self.assertEqual(run()['entries'][0]['status'],'FOUR_VERIFIED_ALREADY')
        self.assertEqual(db.writes,4)
        out,report=restore_training(DAY,reader=db)
        self.assertEqual(report['restored'],1)
        self.assertEqual(out[0].quinte_status,'ORDINARY')
        raw['programme']['reunions'][0]['courses'][0]['paris']=[{'typePari':'E_QUINTE_PLUS'}]
        self.assertEqual(candidates(raw),{})
    def test_missing_or_late_pre_refused(self):
        raw,a,b,r=self.inputs();db=FakeArchive()
        now=START+timedelta(minutes=20)
        result=collect(DAY,programme_reader=lambda *_:{'at':now,'payload':raw},
            participants_reader=lambda *_:{'at':now,'payload':b},result_reader=lambda *_:{'at':now,'payload':r},
            archive=db.write,reader=db,clock=lambda:now)
        self.assertEqual(result['entries'][0]['status'],'NO_VERIFIED_PRE')
        self.assertEqual(db.writes,0)
    def test_coverage_counts_missed_without_settlements(self):
        raw,*_=self.inputs();db=FakeArchive()
        raw['programme']['reunions'][0]['courses'][0]['paris']=[{'typePari':'E_QUINTE_PLUS'}]
        db.write('programme',DAY,None,None,{'at':START-timedelta(hours=1),'payload':raw})
        class Journal:
            def listing(self): return []
        out=coverage_report(db,Journal(),DAY,DAY)
        self.assertEqual(out['scheduled_observed'],1)
        self.assertEqual(out['counts'],{'NO_FROZEN_FORECAST':1})
        self.assertEqual(out['settled_coverage'],0)
        self.assertTrue(out['archive_inventory_complete'])

if __name__=='__main__':unittest.main()
