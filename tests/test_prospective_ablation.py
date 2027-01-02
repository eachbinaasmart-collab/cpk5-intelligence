import unittest
from copy import deepcopy
from app.prospective_ablation import compare_frozen_modules
from app.shadow_calibration import prior_fit
from test_shadow_population import example
from test_sporting_pipeline import START

class Ablation(unittest.TestCase):
    def test_common_verified_sample_and_coverage(self):
        train=[example(i,trusted=True,training=True) for i in range(30)]
        for row in train:row['f']['modules']['N']=deepcopy(row['f']['modules']['M'])
        fits={name:prior_fit(train,discipline='ATTELE',model=name,model_version='v1',cutoff=START,target_race_id='future') for name in ('M','N')}
        for fit in fits.values():fit['protocol']='FIXED_CHRONOLOGICAL_BLOCK'
        valid=[]
        for i in range(1,61):
            a=example(i,trusted=True,fit=fits['M'])
            b=example(i,trusted=True,fit=fits['N'])
            a['f']['modules']['N']=b['f']['modules']['M'];valid.append(a)
        ids=[r['f']['race_id'] for r in valid]+['missed']
        kwargs=dict(scheduled_ids=ids,discipline='ATTELE',cutoff=START,versions={'M':'v1','N':'v1'})
        report=compare_frozen_modules(train+valid,**kwargs)
        self.assertTrue(report['sample_milestone'])
        self.assertEqual(report['common_verified_scored'],60)
        self.assertEqual(report['modules']['M']['coverage'],60/61)
        valid[-1]['f']['modules']['N']['p5_calibrated']=None
        report=compare_frozen_modules(train+valid,**kwargs)
        self.assertFalse(report['sample_milestone'])
        self.assertEqual(report['common_verified_scored'],59)
        self.assertEqual(report['modules']['N']['scheduled_status_counts']['ABSTENTION_OR_UNCALIBRATED'],1)
