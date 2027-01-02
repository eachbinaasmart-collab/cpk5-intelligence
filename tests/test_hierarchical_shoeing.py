import unittest
from dataclasses import replace
from datetime import timedelta
from app.sporting_foundation import Context
from app.sporting_effects import DeclaredRace
from app.sporting_hierarchical import fit_hierarchical_shoeing
from app.ric_history import HistoricalRace
from test_sporting_pipeline import START

class HierarchicalTests(unittest.TestCase):
    def test_pooling_preserves_start_mode_and_target_support(self):
        target=Context('VIN','GRANDE PISTE','VOLTE',2700,'COURSE_C','MIXTE','4')
        horses=[str(i) for i in range(6)]
        races=[]
        for i in range(36):
            event=START-timedelta(days=i+2)
            ctx=target if i<8 else replace(target,grade='COURSE_D')
            finish=tuple((h,) for h in horses if h!=horses[i%6])
            h=HistoricalRace(str(i),event,event+timedelta(hours=1),2700,finish,(horses[i%6],),('test',))
            runners={k:{'age':4,'gains_carriere_raw':1000+j*100,'shoeing':'FERRE' if (i+j)%2 else 'DEFERRE_ANTERIEURS',
                        'position':None} for j,k in enumerate(horses)}
            races.append(DeclaredRace(h,ctx,(None,49000),event-timedelta(hours=1),'test',None,runners,{},'ORDINARY'))
        args=dict(target_context=target,target_gain_band=(None,49000),as_of=START)
        out=fit_hierarchical_shoeing(races,**args)
        self.assertEqual(out['eligible_races'],36);self.assertEqual(out['target_races'],8)
        self.assertEqual(out['status'],'EXPERIMENTAL_ASSOCIATIONS_ONLY')
        self.assertIsNone(out['public_p5'])
        self.assertEqual(out['deviation_penalty_multiplier'],16.)
        blocked=fit_hierarchical_shoeing([replace(r,context=replace(r.context,start='AUTOSTART')) for r in races],**args)
        self.assertEqual(blocked['eligible_races'],0)
        blocked=fit_hierarchical_shoeing(races[4:],**args)
        self.assertEqual(blocked['status'],'ABSTENTION_INSUFFICIENT_DATA')
        self.assertEqual(blocked['target_races'],4)

if __name__=='__main__':unittest.main()
