import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

from scripts import drive_provision_github as p
from scripts.drive_onboard import KEYS


class ProvisionTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.cred=Path(t.name)/"cred.json"
        self.receipt=Path(t.name)/"receipt.json"
        self.values={k:"test-secret-"+str(i) for i,k in enumerate(KEYS)}
        self.cred.write_text(json.dumps({**self.values,"CPK5_DRIVE_OWNER_EMAIL":"owner@example.test"}))
        self.cred.chmod(0o600)
        self.receipt.write_text(json.dumps({"oauth":"VERIFIED","status":{"account_verified":True},
                                          "write_test":{"restoration_verified":True,"root_id":"root-test"}}))

    def test_dry_run_does_not_call_gh(self):
        run=Mock()
        result=p.provision(self.cred,self.receipt,run=run)
        self.assertFalse(result["activated"])
        run.assert_not_called()
        for secret in self.values.values():
            self.assertNotIn(secret,json.dumps(result))

    def test_only_scoped_stdin_secrets_no_activation(self):
        transferred={}
        def run(args,*,value=None):
            if args[0]=="secret" and args[1]=="set":
                self.assertIn(p.ENVIRONMENT,args)
                self.assertNotIn(value,args)
                transferred[args[2]]=value
                return ""
            if args[-1].endswith("/secrets?per_page=100"):
                return json.dumps({"total_count":len(transferred),"secrets":[{"name":k} for k in transferred]})
            if args[-1].endswith("/actions/variables/"+p.GATE):
                return '{"value":"false"}'
            if args[-1].endswith("/deployment-branch-policies"):
                return '{"total_count":1,"branch_policies":[{"name":"main","type":"branch"}]}'
            return '{"deployment_branch_policy":{"custom_branch_policies":true,"protected_branches":false}}'
        client=Mock()
        with patch.object(p,"make_client",return_value=client):
            result=p.provision(self.cred,self.receipt,apply=True,run=run)
        self.assertEqual(set(transferred),set(KEYS)|{"CPK5_DRIVE_OWNER_EMAIL","CPK5_DRIVE_ROOT_ID"})
        self.assertEqual(set(result["confirmed_names"]),set(transferred))
        self.assertFalse(result["activated"])
        client.status.assert_called_once()
        client._category_folder.assert_called_once_with("root-test","raw")

    def test_unrestricted_environment_refuses_transfer(self):
        run=Mock(return_value='{"deployment_branch_policy":null}')
        with patch.object(p,"make_client") as client:
            with self.assertRaises(p.ProvisionError):
                p.provision(self.cred,self.receipt,apply=True,run=run)
        self.assertEqual(run.call_count,1)
        client.assert_not_called()

    def test_existing_credentials_not_overwritten(self):
        with patch.object(p,"check_destination",return_value={KEYS[0]}),patch.object(p,"make_client") as client:
            with self.assertRaises(p.ProvisionError):
                p.provision(self.cred,self.receipt,apply=True)
        client.assert_not_called()
