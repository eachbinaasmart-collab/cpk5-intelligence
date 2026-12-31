import unittest
from datetime import timedelta
from app.sporting_research import research_modules
from test_sporting_pipeline import fixtures,START

class ResearchTests(unittest.TestCase):
    def test_no_neutral_imputation_or_public_p5(self):
        programme,pre,*_=fixtures()
        out=research_modules(programme,pre,[],as_of=START-timedelta(minutes=10))
        self.assertIsNone(out['public_p5'])
        self.assertIsNone(out['selection'])
        self.assertEqual(out['rhythm']['status'],'ABSTENTION_NO_MEASURED_PACE')
        self.assertEqual(out['iag']['status'],'ABSTENTION_NO_VALIDATED_TIMED_GAPS')
        self.assertEqual(out['ferrure_hierarchical']['status'],'ABSTENTION_UNKNOWN_TARGET_CONTEXT')
        with self.assertRaises(ValueError):research_modules(programme,pre,[],as_of=START)
if __name__=='__main__':unittest.main()
