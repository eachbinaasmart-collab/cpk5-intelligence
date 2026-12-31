import unittest
from datetime import timedelta
from dataclasses import replace
from app.autostart_geometry import GeometryRegistry,GeometryRecord
from app.sporting_foundation import Context
from test_sporting_pipeline import START

class GeometryTests(unittest.TestCase):
    def test_scope_availability_capacity_and_exceptions(self):
        context=Context('VIN','GRANDE PISTE','AUTOSTART',2100,'COURSE_A','MIXTE','5')
        pre=START-timedelta(minutes=10)
        base=GeometryRecord('VIN','GRANDE PISTE',2100,START.date(),START.date(),9,7,
                           'https://pro.letrot.com/example.pdf','p. 3 (fixture)',pre-timedelta(minutes=1))
        race_id='2026-02-01/R1/C1'
        self.assertEqual(GeometryRegistry([base]).resolve(context,race_id,pre).capacity,16)
        special=replace(base,front_width=8,rear_width=8,race_id=race_id)
        self.assertEqual(GeometryRegistry([base,special]).resolve(context,race_id,pre).front_width,8)
        self.assertIsNone(GeometryRegistry([base,replace(base,front_width=8)]).resolve(context,race_id,pre))
        self.assertIsNone(GeometryRegistry([replace(base,available_at=START)]).resolve(context,race_id,pre))
        self.assertIsNone(GeometryRegistry([base]).resolve(replace(context,distance=2150),race_id,pre))
        self.assertIsNone(GeometryRegistry([base]).resolve(context,'2026-02-02/R1/C1',pre))
