"""Guardrails for the privileged Cloudflare deployment workflow."""
import unittest
from pathlib import Path

import yaml


class CloudflareDeploymentSafetyTests(unittest.TestCase):
    def test_scope_and_validation(self):
        path = Path(__file__).resolve().parents[1] / ".github/workflows/deploy-cloudflare.yml"
        data = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
        trigger = data["on"]["workflow_run"]
        self.assertEqual(trigger["workflows"], ["CPK5 validation"])
        self.assertEqual(trigger["branches"], ["main"])
        self.assertEqual(trigger["types"], ["completed"])
        self.assertEqual(data["permissions"], {"contents": "read"})
        job = data["jobs"]["deploy"]
        for guard in ("conclusion == 'success'", "event == 'push'",
                      "head_branch == 'main'", "head_repository.full_name == github.repository",
                      "github.ref == 'refs/heads/main'"):
            self.assertIn(guard, job["if"])
        steps = job["steps"]
        self.assertIn("workflow_run.head_sha", steps[0]["with"]["ref"])
        self.assertEqual(steps[0]["with"]["persist-credentials"], "false")
        self.assertIn("git ls-remote", steps[1]["run"])
        self.assertIn("$EXPECTED_SHA", steps[1]["run"])
        self.assertIn("$current_main", steps[1]["run"])
        first_secret = next(i for i, step in enumerate(steps) if "CLOUDFLARE_API_TOKEN" in step.get("env", {}))
        self.assertGreater(first_secret, 1)
        self.assertTrue(any("npm test" in step.get("run", "") for step in steps[:first_secret]))


if __name__ == "__main__":
    unittest.main()
