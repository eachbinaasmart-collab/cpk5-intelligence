import copy,json,unittest
from scripts.quinte_aggregate import aggregate_verified_pair,uniform_reference

class ScoreTests(unittest.TestCase):
    def setUp(self):
        n=18
        p={str(i):(1.0 if i<=5 else 0.0) for i in range(1,n+1)}
        self.f={"race_id":"SYNTHETIC","status":"FROZEN_SHADOW_RESEARCH",
                "roster":[[i,"PRIVATE-"+str(i),"PARTANT"] for i in range(1,n+1)],
                "modules":{"UNIFORM":{"p5":{str(i):5/n for i in range(1,n+1)}},
                           "MUSIC":{"p5":p},"RIC_REDUCED":{"p5":p,"joint_candidate":{"numbers":[1,2,3,4,6]}},
                           "RIC_FULL":{"p5":None}}}
        self.s={"race_id":"SYNTHETIC","status":"SETTLED_SHADOW_RESEARCH","quinte_status":"QUINTE_PLUS",
                "official":{"actual_top5":[1,2,3,4,5]}}
    def test_uniform_math(self):
        r=uniform_reference(18)
        self.assertAlmostEqual(sum(r["hits_distribution"].values()),1)
        self.assertAlmostEqual(sum(int(k)*v for k,v in r["hits_distribution"].items()),25/18)
        self.assertAlmostEqual(uniform_reference(5)["hits_distribution"]["5"],1)
    def test_perfect_raw_and_no_selections_leaked(self):
        r=aggregate_verified_pair(self.f,self.s)
        self.assertEqual(r["modules"]["MUSIC"]["raw"]["hits"],5)
        self.assertEqual(r["modules"]["MUSIC"]["raw"]["brier_p5"],0)
        self.assertEqual(r["modules"]["RIC_REDUCED"]["joint_hits"],4)
        self.assertIsNone(r["modules"]["UNIFORM"]["raw"])
        self.assertIsNone(r["modules"]["RIC_FULL"]["raw"])
        for private in ("PRIVATE-",'"numbers"','"p5"','"actual_top5"'):self.assertNotIn(private,json.dumps(r))
    def test_exclusions(self):
        for o,status in (({"actual_top5":None},"EXCLUDED_NON_UNIQUE_OR_INCOMPLETE_TOP5"),
                         ({"actual_top5":[1,2,3,4,5],"late_nonstarters":[18]},"EXCLUDED_ROSTER_CHANGED")):
            s=dict(self.s,official=o)
            self.assertEqual(aggregate_verified_pair(self.f,s)["status"],status)
        with self.assertRaises(ValueError):aggregate_verified_pair(self.f,dict(self.s,quinte_status="ORDINARY"))
    def test_reject_invalid_frozen_vector(self):
        f=copy.deepcopy(self.f);f["modules"]["MUSIC"]["p5"].pop("18")
        with self.assertRaises(ValueError):aggregate_verified_pair(f,self.s)
        f=copy.deepcopy(self.f);f["modules"]["MUSIC"]["p5"]["1"]=0.5
        with self.assertRaises(ValueError):aggregate_verified_pair(f,self.s)
    def test_calibrated_separate(self):
        f=copy.deepcopy(self.f)
        f["modules"]["MUSIC"]["p5_calibrated"]={str(i):5/18 for i in range(1,19)}
        r=aggregate_verified_pair(f,self.s)["modules"]["MUSIC"]
        self.assertEqual(r["raw"]["brier_p5"],0)
        self.assertAlmostEqual(r["experimental_calibrated"]["brier_p5"],5/18*(1-5/18))
if __name__=="__main__": unittest.main()
