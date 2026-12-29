import hashlib
import json
import unittest
from unittest.mock import Mock

from app.pmu_archive_reader import canonical_json, sha_json
from app.shadow_archive import archive_and_verify
from app.pmu_archive import PMUArchiveError


def response(status, body):
    r = Mock()
    r.status = status
    r.read.return_value = json.dumps(body).encode()
    r.__enter__ = Mock(return_value=r)
    r.__exit__ = Mock(return_value=False)
    return r


class ShadowArchiveTests(unittest.TestCase):
    def snapshot(self):
        payload = {"programme": {"reunions": []}}
        raw = canonical_json(payload).encode()
        return {
            "snapshot_type": "programme",
            "race_date": "2026-12-29",
            "meeting": None,
            "race": None,
            "provenance": {
                "source_url": "https://online.turfinfo.api.pmu.fr/rest/client/61/programme/29122026",
                "fetched_at": "2026-12-29T08:00:00+00:00",
                "http_status": 200,
                "content_type": "application/json",
                "raw_sha256": hashlib.sha256(raw).hexdigest(),
                "payload_sha256": sha_json(payload),
            },
            "payload": payload,
        }

    def test_post_is_not_enough_exact_d1_readback_required(self):
        s = self.snapshot()
        row = {
            "snapshot_id": "d1-123",
            "race_date": s["race_date"],
            "snapshot_type": s["snapshot_type"],
            "meeting": None,
            "race": None,
            "fetched_at": s["provenance"]["fetched_at"],
            "payload_sha256": s["provenance"]["payload_sha256"],
            "created_at": "2026-12-29 08:00:01",
            "source_url": s["provenance"]["source_url"],
            "raw_sha256": s["provenance"]["raw_sha256"],
            "http_status": 200,
            "payload_json": canonical_json(s["payload"]),
        }
        post = Mock(return_value=response(201, {
            "status": "stored", "inserted": True, "snapshot_id": "d1-123"
        }))
        get = Mock(return_value=response(200, {"results": [row]}))
        receipt = archive_and_verify(s, archive_url="https://cpk5.example.workers.dev",
                                     token="secret", post_opener=post, get_opener=get)
        self.assertTrue(receipt["verified"])
        self.assertEqual(receipt["snapshot_id"], "d1-123")
        self.assertEqual(receipt["payload_sha256"], s["provenance"]["payload_sha256"])
        self.assertEqual(post.call_count, 1)
        self.assertEqual(get.call_count, 1)
        self.assertEqual(get.call_args.args[0].get_method(), "GET")

    def test_missing_readback_fails_closed(self):
        s = self.snapshot()
        post = Mock(return_value=response(201, {
            "status": "stored", "inserted": True, "snapshot_id": "d1-123"
        }))
        get = Mock(return_value=response(200, {"results": []}))
        with self.assertRaises(PMUArchiveError):
            archive_and_verify(s, archive_url="https://cpk5.example.workers.dev",
                               token="secret", post_opener=post, get_opener=get)

    def test_tampered_payload_fails_readback_verification(self):
        s = self.snapshot()
        row = {
            "snapshot_id": "d1-123", "race_date": s["race_date"],
            "snapshot_type": s["snapshot_type"], "meeting": None, "race": None,
            "fetched_at": s["provenance"]["fetched_at"],
            "payload_sha256": s["provenance"]["payload_sha256"],
            "created_at": "2026-12-29 08:00:01",
            "source_url": s["provenance"]["source_url"],
            "raw_sha256": s["provenance"]["raw_sha256"], "http_status": 200,
            "payload_json": canonical_json({"programme": {"reunions": ["tampered"]}}),
        }
        post = Mock(return_value=response(201, {
            "status": "stored", "inserted": True, "snapshot_id": "d1-123"
        }))
        get = Mock(return_value=response(200, {"results": [row]}))
        with self.assertRaises(ValueError):
            archive_and_verify(s, archive_url="https://cpk5.example.workers.dev",
                               token="secret", post_opener=post, get_opener=get)


if __name__ == "__main__":
    unittest.main()
