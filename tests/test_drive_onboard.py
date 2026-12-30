"""Local OAuth onboarding: fake Google transport and fake consent only."""
import json
import os
from pathlib import Path
import tempfile
import sys
from types import ModuleType
import unittest
from unittest.mock import Mock, patch

from app.google_drive_storage import DriveClient, DriveError, SCOPE
from scripts import drive_onboard
from test_drive_storage import FakeTransport

FAKE = {k: "fake-" + str(i) for i, k in enumerate(drive_onboard.KEYS)}
OWNER = "test@example.test"


class OnboardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "credentials.json"
        self.transport = FakeTransport()
        oauth = Mock()
        oauth.token.return_value = "fake"
        self.client = DriveClient(oauth, OWNER, transport=self.transport)

    def test_read_only_owner_verification_and_reuse(self):
        with patch.object(drive_onboard, "authorize", return_value=FAKE) as consent, \
             patch.object(drive_onboard, "make_client", return_value=self.client):
            first = drive_onboard.onboard(credentials=self.path, owner=OWNER, client_config="fake")
            again = drive_onboard.onboard(credentials=self.path, owner=OWNER)
        self.assertEqual(first, again)
        self.assertEqual(first["oauth"], "VERIFIED")
        self.assertEqual(first["write_test"], "NOT_REQUESTED")
        self.assertEqual(consent.call_count, 1)
        self.assertEqual(self.transport.items, {})
        self.assertNotIn("fake-0", json.dumps(first))
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_end_to_end_upload_restore_and_idempotence(self):
        with patch.object(drive_onboard, "authorize", return_value=FAKE), \
             patch.object(drive_onboard, "make_client", return_value=self.client):
            first = drive_onboard.onboard(credentials=self.path, owner=OWNER, client_config="fake", apply_test=True)
            again = drive_onboard.onboard(credentials=self.path, owner=OWNER, apply_test=True)
        self.assertTrue(first["write_test"]["restoration_verified"])
        self.assertEqual(first["write_test"]["archive"]["status"], "UPLOADED_VERIFIED")
        self.assertEqual(again["write_test"]["archive"]["status"], "ALREADY_PRESENT_VERIFIED")
        self.assertEqual(self.transport.uploads, 1)

    def test_wrong_account_does_not_persist_or_write(self):
        self.transport.email = "wrong@example.test"
        with patch.object(drive_onboard, "authorize", return_value=FAKE), \
             patch.object(drive_onboard, "make_client", return_value=self.client):
            with self.assertRaises(DriveError):
                drive_onboard.onboard(credentials=self.path, owner=OWNER, client_config="fake", apply_test=True)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.transport.items, {})

    def test_git_path_and_nonprivate_file_rejected(self):
        (self.path.parent / ".git").mkdir()
        with self.assertRaises(DriveError):
            drive_onboard.private_path(self.path)
        (self.path.parent / ".git").rmdir()
        if os.name == "posix":
            self.path.write_text(json.dumps(FAKE))
            self.path.chmod(0o644)
            with self.assertRaises(DriveError):
                drive_onboard.load_credentials(self.path)

    def test_missing_credentials_cannot_trigger_network(self):
        with patch.object(drive_onboard, "make_client") as client:
            with self.assertRaises(DriveError):
                drive_onboard.onboard(credentials=self.path, owner=OWNER)
        client.assert_not_called()

    def test_desktop_config_and_pkce_flags(self):
        config = self.path.parent / "client.json"
        data = {"installed": {"auth_uri": "https://accounts.google.com/o/oauth2/auth",
                              "token_uri": "https://oauth2.googleapis.com/token"}}
        config.write_text(json.dumps(data))
        module = ModuleType("google_auth_oauthlib.flow")
        module.InstalledAppFlow = Mock()
        flow = module.InstalledAppFlow.from_client_config.return_value
        flow.run_local_server.return_value = Mock(client_id=FAKE[drive_onboard.KEYS[0]],
                                                   client_secret=FAKE[drive_onboard.KEYS[1]],
                                                   refresh_token=FAKE[drive_onboard.KEYS[2]])
        with patch.dict(sys.modules, {"google_auth_oauthlib.flow": module}):
            self.assertEqual(drive_onboard.authorize(config), FAKE)
            module.InstalledAppFlow.from_client_config.assert_called_once_with(
                data, [SCOPE], autogenerate_code_verifier=True)
            self.assertEqual(flow.run_local_server.call_args.kwargs["host"], "127.0.0.1")
            self.assertEqual(flow.run_local_server.call_args.kwargs["access_type"], "offline")
            data["installed"]["token_uri"] = "https://invalid.example/token"
            config.write_text(json.dumps(data))
            with self.assertRaises(DriveError):
                drive_onboard.authorize(config)
            self.assertEqual(flow.run_local_server.call_count, 1)

    def test_storage_write_failure_preserves_verified_credentials(self):
        with patch.object(drive_onboard, "authorize", return_value=FAKE) as consent, \
             patch.object(drive_onboard, "make_client", return_value=self.client), \
             patch.object(drive_onboard, "test_storage", side_effect=DriveError("test failure")):
            with self.assertRaises(DriveError):
                drive_onboard.onboard(credentials=self.path, owner=OWNER, client_config="fake", apply_test=True)
            drive_onboard.onboard(credentials=self.path, owner=OWNER)
        self.assertEqual(consent.call_count, 1)
