import json
import hashlib
import unittest
from unittest.mock import Mock
from urllib.error import URLError

from app.pmu_archive import PMUArchiveError, archive_snapshot, verify_snapshot_reads


class PMUArchiveTests(unittest.TestCase):
    def test_archive_posts_authenticated_snapshot(self):
        response = Mock()
        response.status = 201
        response.read.return_value = b'{"status":"stored","inserted":true,"snapshot_id":"abc"}'
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        opener = Mock(return_value=response)
        snapshot = {
            "snapshot_type": "result",
            "race_date": "2026-12-25",
            "meeting": 1,
            "race": 1,
            "provenance": {
                "source_url": "https://online.turfinfo.api.pmu.fr/rest/client/61/programme/25122026/R1/C1",
                "fetched_at": "2026-12-26T00:00:00+00:00",
                "http_status": 200,
                "content_type": "application/json",
                "raw_sha256": "a" * 64,
                "payload_sha256": hashlib.sha256(b'{"arriveeDefinitive":true}').hexdigest(),
            },
            "payload": {"arriveeDefinitive": True},
        }
        result = archive_snapshot(snapshot, archive_url="https://cpk5.example.workers.dev/", token="secret", opener=opener)
        self.assertTrue(result["inserted"])
        request = opener.call_args.args[0]
        self.assertEqual(request.full_url, "https://cpk5.example.workers.dev/v1/snapshots")
        self.assertEqual(request.get_header("Authorization"), "Bearer secret")
        self.assertNotIn("secret", request.data.decode("utf-8"))
        self.assertEqual(json.loads(request.data)["payload_canonical_json"], '{"arriveeDefinitive":true}')

    def test_readback_uses_authenticated_get_and_verifies_payload_fingerprint(self):
        response = Mock()
        response.status = 200
        response.read.return_value = json.dumps({
            "results": [{
                "snapshot_type": "result",
                "race_date": "2026-12-25",
                "meeting": 1,
                "race": 1,
                "payload_sha256": "b" * 64,
            }],
            "count": 1,
        }).encode()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        opener = Mock(return_value=response)
        snapshot = {
            "snapshot_type": "result",
            "race_date": "2026-12-25",
            "meeting": 1,
            "race": 1,
            "provenance": {"payload_sha256": "b" * 64},
        }
        result = verify_snapshot_reads(
            [snapshot], archive_url="https://cpk5.example.workers.dev",
            token="secret", opener=opener,
        )
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["verified"], 1)
        request = opener.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertIn("date=2026-12-25", request.full_url)
        self.assertEqual(request.get_header("Authorization"), "Bearer secret")
        self.assertNotIn("secret", request.full_url)

    def test_readback_warns_when_expected_snapshot_is_missing(self):
        response = Mock()
        response.status = 200
        response.read.return_value = b'{"results":[],"count":0}'
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        result = verify_snapshot_reads(
            [{
                "snapshot_type": "participants",
                "race_date": "2026-12-25",
                "meeting": 1,
                "race": 2,
                "provenance": {"payload_sha256": "c" * 64},
            }],
            archive_url="https://cpk5.example.workers.dev",
            token="secret",
            opener=Mock(return_value=response),
        )
        self.assertEqual(result["status"], "WARN")
        self.assertEqual(result["verified"], 0)
        self.assertEqual(len(result["missing"]), 1)

    def test_archive_rejects_wrong_hash_before_network(self):
        opener = Mock()
        with self.assertRaises(PMUArchiveError):
            archive_snapshot({"payload": {"ratio": 2.0}, "provenance": {"payload_sha256": "a" * 64}},
                             archive_url="https://cpk5.example.workers.dev", token="secret", opener=opener)
        opener.assert_not_called()

    def test_archive_rejects_unexpected_response(self):
        response = Mock()
        response.status = 200
        response.read.return_value = b'{"status":"error"}'
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        with self.assertRaises(PMUArchiveError):
            archive_snapshot({}, archive_url="https://cpk5.example.workers.dev", token="secret", opener=Mock(return_value=response))

    def test_archive_network_error(self):
        with self.assertRaises(PMUArchiveError):
            archive_snapshot({}, archive_url="https://cpk5.example.workers.dev", token="secret", opener=Mock(side_effect=URLError("offline")))


if __name__ == "__main__":
    unittest.main()
