import unittest
from copy import deepcopy
from datetime import timedelta
from app.arrival_proximity import arrival_timing,calibrate_proximity,proximity_profile
from test_sporting_pipeline import fixtures,snapshot,START

class TimingTests(unittest.TestCase):
    def sample(self,tie=False,missing=False):
        p,a,b,r,_=fixtures()
        raw=deepcopy(r.payload)
        raw['ordreArrivee']=[[1],[3],[2],[5],[4],[6],[7]]
        raw['incidents']=[{'type':'NON_PARTANT','numeroParticipants':[8]}]
        final=deepcopy(b.payload)
        times={1:120000,3:120100,2:120200,5:120300,4:120400,6:120450,7:120600}
        if tie:
            raw['ordreArrivee']=[[1],[3],[2],[5],[4,6],[7]]
            times[6]=times[4]
        for row in final['participants']:
            if row['numPmu'] in times:row['tempsObtenu']=times[row['numPmu']]
        if missing: final['participants'][5].pop('tempsObtenu')
        b,_=snapshot('participants',final,b.fetched_at)
        r,_=snapshot('result',raw,r.fetched_at)
        return p,a,b,r
    def test_identical_mean_but_different_grouping(self):
        a=proximity_profile([0,100,200,300,400,500,600])
        b=proximity_profile([0,1,2,3,400,500,600])
        self.assertEqual(a["pairwise_proximity"]["50"],0)
        self.assertAlmostEqual(b["pairwise_proximity"]["50"],6/21)
        self.assertEqual(a["fifth_density"]["50"],0)
        self.assertEqual(b["fifth_density"]["50"],0)
        c=proximity_profile([0,100,200,390,400,410,600])
        self.assertEqual(c["fifth_density"]["50"],2)
        with self.assertRaises(ValueError):proximity_profile([0,1,2,3,4,5,None])
    def test_gap_and_iag(self):
        out=arrival_timing(*self.sample())
        self.assertEqual(out['gap_6_5_ms'],50)
        self.assertEqual(out['iag7_mean_gap_ms'],100)
        self.assertEqual(out['status'],'TIMING_DIAGNOSTIC_ONLY')
        self.assertEqual(len(out['snapshot_refs']),4)
    def test_ties_and_missing(self):
        out=arrival_timing(*self.sample(tie=True))
        self.assertTrue(out['top5_boundary_tie'])
        self.assertEqual(out['gap_6_5_ms'],0)
        self.assertIsNone(arrival_timing(*self.sample(missing=True))['iag7_mean_gap_ms'])
    def test_calibration_strict_cutoff(self):
        row=arrival_timing(*self.sample())
        cutoff=START+timedelta(days=40)
        rows=[dict(row,race_id=str(i),available_at=(START+timedelta(days=i)).isoformat(),
                   gap_6_5_ms=i) for i in range(1,31)]
        future=dict(row,race_id='future',available_at=cutoff.isoformat(),gap_6_5_ms=0)
        self.assertEqual(calibrate_proximity(rows[:-1],cutoff=cutoff,discipline='ATTELE')['status'],
                         'ABSTENTION_INSUFFICIENT_TIMED_HISTORY')
        out=calibrate_proximity(rows+[future],cutoff=cutoff,discipline='ATTELE')
        self.assertEqual(out['gap_6_5_threshold_ms'],8)
        self.assertNotIn('future',out['training_ids'])
