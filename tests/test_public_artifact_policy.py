import unittest
from pathlib import Path


class PublicArtifactPolicyTests(unittest.TestCase):
    def test_pmu_workflow_does_not_upload_audit_report(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github/workflows/pmu-live-audit.yml").read_text()
        self.assertNotIn("actions/upload-artifact", workflow)
        self.assertIn("Raw audit reports must never be uploaded", workflow)


if __name__ == "__main__":
    unittest.main()
