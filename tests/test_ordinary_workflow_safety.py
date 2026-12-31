"""Ordinary collection and SHADOW use the same independently CI-validated commit."""
import re,unittest
from pathlib import Path
import yaml

class OrdinaryWorkflowTests(unittest.TestCase):
    def test_pinned_workflows_do_not_expose_credentials_or_artifacts(self):
        root=Path(__file__).resolve().parents[1]/'.github/workflows'
        ordinary=(root/'ordinary-private-cycle.yml').read_text()
        shadow=(root/'shadow-private-cycle.yml').read_text()
        data=yaml.load(ordinary,Loader=yaml.BaseLoader)
        self.assertEqual(data['permissions'],{'contents':'read'})
        self.assertEqual(set(data['on']),{'schedule','workflow_dispatch'})
        job=data['jobs']['collect']
        self.assertEqual(job['if'],"github.ref == 'refs/heads/main'")
        steps=job['steps']
        ref=steps[0]['with']['ref']
        self.assertRegex(ref,r'^[a-f0-9]{40}$')
        self.assertIn(ref,shadow)
        self.assertEqual(steps[0]['with']['persist-credentials'],'false')
        self.assertIn(ref,steps[1]['run'])
        self.assertTrue(all('secrets.' not in str(s) for s in steps[:-1]))
        self.assertEqual(steps[-1]['run'],'python -m scripts.ordinary_scheduled')
        self.assertNotIn('upload-artifact',ordinary)
        self.assertNotIn('actions/cache',ordinary)

if __name__=='__main__':unittest.main()
