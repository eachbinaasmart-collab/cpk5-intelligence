import json
import unittest
from unittest.mock import Mock
from urllib.error import URLError

from app.pmu_archive import PMUArchiveError, archive_snapshot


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
                "payload_sha256": "b" * 64,
            },
            "payload": {"arriveeDefinitive": True},
        }
        result = archive_snapshot(snapshot, archive_url="https://cpk5.example.workers.dev/", token="secret", opener=opener)
        self.assertTrue(result["inserted"])
        request = opener.call_args.args[0]
        self.assertEqual(request.full_url, "https://cpk5.example.workers.dev/v1/snapshots")
        self.assertEqual(request.get_header("Authorization"), "Bearer secret")
        self.assertNotIn("secret", request.data.decode("utf-8"))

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
