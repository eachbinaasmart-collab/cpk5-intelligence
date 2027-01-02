"""Independent audit regressions: fictitious fixtures, not sporting evidence."""
import unittest
from test_ric_full_learned_contracts import fixture, learnt, scope, pre, _sha, matrix_digest

class PhysicalDomainAudit(unittest.TestCase):
    def changed(self, family, factor, value, number=1):
        m,t,r=fixture(learnt(scope(family)))
        c=tuple(x.model_copy(update={"value":value}) if x.number==number and x.factor==factor else x for x in m.cells)
        m=m.model_copy(update={"cells":c})
        p=tuple(x.model_copy(update={"value_sha256":_sha(value)}) if x.number==number and x.factor.name==factor else x for x in t.cells)
        t=t.model_copy(update={"matrix_sha256":matrix_digest(m),"cells":p})
        return pre(m,t,r)
    def test_invalid_rehashed_physical_values(self):
        for family,factor,value in [
            ("PLAT","weight_kg",-3),("PLAT","stall",0),("PLAT","stall",1.5),
            ("PLAT","runner_distance_m",-1),("PLAT","age",0),
            ("ATTELE_VOLTE","recul_m",-25),("ATTELE_VOLTE","gains_carriere_raw",-10),
            ("ATTELE_AUTOSTART","position",0),("ATTELE_AUTOSTART","autostart_line",1.5),
        ]:
            with self.subTest(family=family,factor=factor,value=value):
                result=self.changed(family,factor,value)
                self.assertIn("FACTOR_PHYSICAL_DOMAIN_INVALID",result.reasons)
                self.assertIn(f"{factor}:PHYSICAL_DOMAIN_INVALID",dict(result.missing_by_runner)[1])
                self.assertEqual(result.status,"ABSTAIN")
    def test_zero_recul_is_not_missing(self):
        result=self.changed("ATTELE_VOLTE","recul_m",0)
        self.assertNotIn("FACTOR_PHYSICAL_DOMAIN_INVALID",result.reasons)
        self.assertEqual(result.status,"ABSTAIN")

if __name__=="__main__":
    unittest.main()
