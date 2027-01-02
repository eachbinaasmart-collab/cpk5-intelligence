"""Offline guards only, no authenticated connections."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock
from urllib.request import Request

from scripts import quinte_readonly as q

ROOT = Path(__file__).resolve().parents[1]
ENV = dict(GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REF="refs/heads/main",
           GITHUB_REPOSITORY="eachbinaasmart-collab/cpk5-intelligence",
           RACE_DATE="2030-01-01", MEETING="1", RACE="4")


class ReadOnly(unittest.TestCase):
    def test_dispatch(self):
        self.assertEqual(q.target(ENV), ("2030-01-01", 1, 4))
        for key, value in (("GITHUB_EVENT_NAME", "push"), ("GITHUB_REF", "refs/heads/topic"),
                           ("GITHUB_REPOSITORY", "fork/repo"), ("RACE_DATE", "2030-02-29"),
                           ("MEETING", "1\n"), ("RACE", "0"), ("RACE", "100")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                q.target(dict(ENV, **{key: value}))

    def test_transport(self):
        opener = Mock()
        read = q.get_only(opener)
        url = "https://example.invalid"
        for req in (Request(url, method="POST"), Request(url, method="GET", data=b"x")):
            self.assertRaises(ValueError, read, req, timeout=1)
        opener.assert_not_called()
        read(Request(url), timeout=1)
        opener.assert_called_once()

    def test_binding(self):
        enrollment, verify = Mock(), Mock()
        enrollment.find_existing.return_value = None
        self.assertRaises(ValueError, q.review, enrollment, verify, 1, 4)
        verify.assert_not_called()
        enrollment.find_existing.return_value = dict(status="PASS", cycle_sha256="a"*64)
        for revision, credit in ((q.PROOF, 0), (q.ENGINE, 1)):
            verify.return_value = dict(replay_revision=revision, pilot_settled_credit=credit)
            self.assertRaises(ValueError, q.review, enrollment, verify, 1, 4)
        verify.return_value = dict(replay_revision=q.ENGINE, pilot_settled_credit=0)
        q.review(enrollment, verify, 1, 4)
        verify.assert_called_with(enrollment, "a"*64, 1, 4)

    def test_silent_failure(self):
        result = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "scripts/quinte_readonly.py")],
                                env=dict(ENV, RACE="invalid-private-input"), capture_output=True)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1, b"", b""))

    def test_workflow(self):
        workflows = ROOT / ".github/workflows"
        text = (workflows / "quinte-proof-readonly.yml").read_text()
        self.assertIn("on:\n  workflow_dispatch:", text)
        self.assertIn("github.ref == 'refs/heads/main'", text)
        self.assertEqual(text.count("secrets."), 2)
        self.assertEqual(text.count("persist-credentials: false"), 3)
        for item in (q.PROOF, q.ENGINE, "contents: read", "secrets.CPK5_ARCHIVE_READ_TOKEN",
                     "secrets.CPK5_ARCHIVE_URL", ">/dev/null 2>&1", "cancel-in-progress: false"):
            self.assertIn(item, text)
        for item in ("push:", "pull_request:", "schedule:", "upload-artifact", "write:",
                     "CPK5_ARCHIVE_TOKEN", "cpk5-shadow-private-cycle", "workflow_run:"):
            self.assertNotIn(item, text)
        self.assertNotIn("cpk5-quinte-proof-readonly", (workflows / "shadow-private-cycle.yml").read_text())
