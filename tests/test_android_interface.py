import unittest
from pathlib import Path


class AndroidInterfaceSafetyTests(unittest.TestCase):
    def setUp(self):
        self.html = (Path(__file__).resolve().parents[1] / "index.html").read_text()

    def test_interface_no_longer_calls_legacy_v1_analysis(self):
        self.assertNotIn("/api/analyze", self.html)
        self.assertIn("/api/v2/sporting/analyze", self.html)

    def test_market_fields_and_imputation_are_absent_from_user_flow(self):
        for forbidden in ('odds:', "p5_market", "CPK5", "Notes imputées à 50"):
            self.assertNotIn(forbidden, self.html)

    def test_experimental_or_unverified_model_must_abstain(self):
        self.assertIn('out.status==="VALIDATED"&&out.provenance_verified===true', self.html)
        self.assertIn("ABSTENTION", self.html)
        self.assertIn("aucune P5 ni sélection n'est autorisée", self.html)

    def test_interface_does_not_display_experimental_p5(self):
        self.assertIn('validated&&r.p5_model!==null', self.html)
        self.assertIn('?"ABSTENTION"', self.html)


if __name__ == "__main__":
    unittest.main()
