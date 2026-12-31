"""Bounded immutable verification reads and fixed cohort regression."""
import hashlib,json,tempfile,unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock
from app.integrity_scope import IntegrityScope
from app.pmu_archive import PMUArchiveError
from app.shadow_calibration import initial_training_manifest
from app.sporting_foundation import course_context
from test_sporting_pipeline import START


class IntegrityScopeTests(unittest.TestCase):
    def test_in_process_cache_cannot_be_mutated_and_budget_fails_closed(self):
        r=Mock();r.read.return_value={'x':[1]}
        s=IntegrityScope(r,max_reads=1)
        s.read('a')['x'].append(2)
        self.assertEqual(s.read('a'),{'x':[1]})
        self.assertEqual(r.read.call_count,1)
        with self.assertRaises(PMUArchiveError):s.read('b')
        self.assertEqual(IntegrityScope(r).read('a'),{'x':[1]})
        self.assertEqual(r.read.call_count,2)
    def test_initial_cohort_90_rows_reads_only_first_30_candidates(self):
        with tempfile.TemporaryDirectory() as d:
            manifest=[];index=[]
            for i in range(90):
                at=START-timedelta(days=100-i)
                day=at.date().isoformat();ident=f'{day}/R1/C1'
                f={'race_id':ident,'discipline':'ATTELE','scheduled_start':at.isoformat(),
                   'modules':{'MUSIC':{'version':'v','p5':{'1':.5}}}}
                s={'official':{'actual_top5':[1,2,3,4,5]}}
                fp=Path(d)/f'f{i}';sp=Path(d)/f's{i}'
                for path,value in ((fp,f),(sp,s)):path.write_text(json.dumps(value))
                fh=hashlib.sha256(fp.read_bytes()).hexdigest();sh=hashlib.sha256(sp.read_bytes()).hexdigest()
                manifest.append(dict(forecast=str(fp),settlement=str(sp),forecast_sha256=fh,settlement_sha256=sh))
                index.append(dict(race_date=day,meeting=1,race=1,forecast_sha256=fh,settlement_sha256=sh,
                                  settlement_created_at=(at+timedelta(hours=1)).isoformat()))
            kwargs=dict(discipline='ATTELE',modules={'MUSIC':{'version':'v','p5':{'1':.5}}},observed=START)
            self.assertEqual(initial_training_manifest(manifest[::-1],index,**kwargs),manifest[:30])
            with self.assertRaises(ValueError):initial_training_manifest(manifest[1:],index,**kwargs)
    def test_explicit_meeting_track_not_a_guess(self):
        self.assertEqual(course_context({},meeting={'hippodrome':{'code':'VIN'}}).track,'VIN')
        self.assertIsNone(course_context({'hippodrome':{'codeHippodrome':'OTHER'}},meeting={'hippodrome':{'code':'VIN'}}).track)

if __name__=='__main__':unittest.main()
