from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
WORKFLOW=ROOT/".github/workflows/quinte-pilot-enrollment.yml"

class EnrollmentWorkflowGuardTests(unittest.TestCase):
    def test_only_manual_trusted_main_and_shared_concurrency(self):
        content=WORKFLOW.read_text()
        self.assertIn("workflow_dispatch:",content)
        self.assertNotIn("pull_request:",content)
        self.assertNotIn("pull_request_target:",content)
        self.assertNotIn("schedule:",content)
        self.assertNotIn("push:",content)
        self.assertIn("github.ref == 'refs/heads/main'",content)
        self.assertIn("github.event_name == 'workflow_dispatch'",content)
        self.assertIn("group: cpk5-shadow-private-cycle",content)
        self.assertIn("cancel-in-progress: false",content)
    def test_pin_secrets_and_no_artifact(self):
        content=WORKFLOW.read_text()
        for sha in ("a0e3fd7256acdaef7bd856db22343f43a7c4a148","a309b99153aec76bd9dd88c131232d0857ee527f"):
            self.assertEqual(content.count(sha),2)
        self.assertEqual(content.count("persist-credentials: false"),2)
        self.assertIn("contents: read",content)
        self.assertNotIn("upload-artifact",content)
        first=content.index("pip install")
        for name in ("CPK5_ARCHIVE_URL","CPK5_ARCHIVE_TOKEN","CPK5_ARCHIVE_READ_TOKEN"):
            self.assertEqual(content.count("secrets."+name),1)
            self.assertGreater(content.index("secrets."+name),first)
        self.assertIn('--date "$RACE_DATE"',content)
        self.assertNotIn("secrets.",content[:first])

if __name__=="__main__":unittest.main()
