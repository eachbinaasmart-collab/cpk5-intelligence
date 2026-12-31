"""P0-3: audit workflows never upload private files or pass writer credentials."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest
from unittest.mock import patch

from scripts import shadow_d1_readonly_check, shadow_cycle

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/pmu-live-audit.yml"


class AuditPrivacyTests(unittest.TestCase):
    def test_workflows_use_no_artifact_or_writer_secret(self):
        live = WORKFLOW.read_text()
        restore = (ROOT / ".github/workflows/shadow-d1-readonly-check.yml").read_text()
        for source in (live, restore):
            self.assertNotIn("actions/upload-artifact", source)
            self.assertNotIn("secrets.CPK5_ARCHIVE_TOKEN", source)
            self.assertIn("persist-credentials: false", source)
        self.assertNotIn("  push:", live)
        self.assertIn("secrets.CPK5_ARCHIVE_READ_TOKEN", restore)

    def test_live_workflow_redacts_logs_and_removes_private_files(self):
        # Execute the exact workflow shell block with a synthetic offline audit.
        script = textwrap.dedent(WORKFLOW.read_text().split("        run: |\n", 1)[1].split("\n      #", 1)[0])
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"scripts").mkdir()
            (root/"tmp").mkdir()
            (root/"scripts/pmu_live_audit.py").write_text("""
import argparse, json, os, sys
from pathlib import Path
p=argparse.ArgumentParser(); p.add_argument("--output"); p.add_argument("--date")
a=p.parse_args()
assert not any(os.getenv(k) for k in ("CPK5_ARCHIVE_URL","CPK5_ARCHIVE_TOKEN","CPK5_ARCHIVE_READ_TOKEN"))
print("PRIVATE-LOG")
print("PRIVATE-ERR",file=sys.stderr)
Path(a.output).write_text(json.dumps({"status":"WARN","checks":[{"private":"PRIVATE-RAW"}],"historical_checks":[],"snapshots":["PRIVATE-RAW"]}))
""")
            env=dict(os.environ,RACE_DATE="2026-12-30",TMPDIR=str(root/"tmp"),
                     CPK5_ARCHIVE_URL="PRIVATE-URL",CPK5_ARCHIVE_TOKEN="PRIVATE-WRITER",
                     CPK5_ARCHIVE_READ_TOKEN="PRIVATE-READER")
            run=subprocess.run(["bash","-c",script],cwd=root,env=env,capture_output=True,text=True)
            self.assertEqual(run.returncode,0,run.stderr)
            self.assertEqual(json.loads(run.stdout),{"mode":"PMU_READONLY_AUDIT","status":"WARN","checks":1,"historical_checks":0})
            self.assertNotIn("PRIVATE-",run.stdout+run.stderr)
            self.assertEqual(list((root/"tmp").iterdir()),[])

    def test_read_only_audit_has_no_writer_fallback(self):
        with patch.dict(os.environ,{"CPK5_ARCHIVE_URL":"https://example.test","CPK5_ARCHIVE_TOKEN":"writer"},clear=True), patch(
                "sys.argv",["audit","--date","2026-12-30"]), patch(
                "scripts.shadow_d1_readonly_check.ArchiveReader") as reader:
            with self.assertRaises(SystemExit):
                shadow_d1_readonly_check.main()
            reader.assert_not_called()
        with patch.dict(os.environ,{"CPK5_ARCHIVE_URL":"https://example.test","CPK5_ARCHIVE_TOKEN":"writer"},clear=True), patch(
                "sys.argv",["cycle","--report-only"]), patch("scripts.shadow_cycle.ArchiveReader") as reader:
            with self.assertRaises(SystemExit):
                shadow_cycle.main()
            reader.assert_not_called()
