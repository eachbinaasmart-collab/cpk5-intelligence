"""Schema and public-fixture checks (not a sporting validation or Android runtime test)."""
import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'app/src/main/assets'
SCHEMA = json.loads((ROOT / 'contract/race-v1.schema.json').read_text())
Draft202012Validator.check_schema(SCHEMA)
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())


def fixture(name):
    return json.loads((ASSETS / f'demo-{name}.json').read_text())


class ContractTests(unittest.TestCase):
    def reject(self, doc):
        self.assertFalse(VALIDATOR.is_valid(doc), doc)

    def test_fixtures(self):
        for name in ('ranked', 'abstain'):
            with self.subTest(name=name):
                doc = fixture(name)
                VALIDATOR.validate(doc)
                self.assertEqual(doc['mode'], 'DEMO')
                self.assertFalse(doc['provenance_verified'])
                self.assertTrue(doc['race_id'].startswith('fixture-'))
                self.assertEqual(doc['expected_runners'], len(doc['runners']))
                self.assertEqual(len({row['number'] for row in doc['runners']}), doc['expected_runners'])
                self.assertTrue(all(row['p5'] is None for row in doc['runners']))

    def test_abstention_rejects_candidates(self):
        doc = fixture('abstain')
        doc['candidates'] = [1]
        self.reject(doc)

    def test_abstention_rejects_rank(self):
        doc = fixture('abstain')
        doc['runners'][0]['rank'] = 1
        self.reject(doc)

    def test_demo_rejects_p5(self):
        doc = fixture('ranked')
        doc['runners'][0]['p5'] = 0.5
        self.reject(doc)

    def test_demo_rejects_claim_of_provenance(self):
        doc = fixture('ranked')
        doc['provenance_verified'] = True
        self.reject(doc)

    def test_research_rejects_ranking(self):
        doc = fixture('ranked')
        doc['mode'] = 'RESEARCH'
        self.reject(doc)

    def test_validated_requires_verified_frozen_p5(self):
        doc = fixture('ranked')
        doc['mode'] = 'VALIDATED'
        self.reject(doc)
        doc['provenance_verified'] = True
        doc['frozen_at'] = '2000-01-01T10:00:00Z'
        self.reject(doc)

    def test_max_five(self):
        doc = fixture('ranked')
        doc['candidates'] = [1,2,3,4,5,6]
        self.reject(doc)

    def test_duplicate_candidates(self):
        doc = fixture('ranked')
        doc['candidates'] = [1,1]
        self.reject(doc)

    def test_schema_version_mismatch(self):
        doc = fixture('ranked')
        doc['schema_version'] = '2'
        self.reject(doc)

    def test_no_network_or_backup_permissions(self):
        manifest = (ROOT / 'app/src/main/AndroidManifest.xml').read_text()
        self.assertNotIn('<uses-permission', manifest)
        self.assertIn('android:allowBackup="false"', manifest)
        self.assertIn('android:usesCleartextTraffic="false"', manifest)

    def test_wrong_types(self):
        doc = fixture('ranked')
        doc['provenance_verified'] = 'false'
        self.reject(doc)


if __name__ == '__main__':
    unittest.main()
