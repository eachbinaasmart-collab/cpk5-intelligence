import json
import unittest
from datetime import datetime
from unittest.mock import Mock, patch
from urllib.error import URLError

from app import pmu_client
from app.pmu_client import (
    PMUError, _date_token, get_participants, get_programme, get_course_result,
    get_participants_snapshot, get_programme_snapshot, get_course_result_snapshot,
)


def response_for(raw, content_type="application/json; charset=utf-8"):
    response = Mock()
    response.status = 200
    response.headers = {"Content-Type": content_type}
    response.read.return_value = raw
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    return response


class PMUClientTests(unittest.TestCase):
    def test_date_token(self):
        self.assertEqual(_date_token("2026-12-25"), "25122026")

    def test_invalid_date_format(self):
        for value in ("25-12-2026", "2026-1-5", "2026-02-30", ""):
            with self.subTest(value=value), self.assertRaises(ValueError):
                _date_token(value)

    @patch("app.pmu_client.urlopen")
    def test_programme_request_and_payload_compatibility(self, mocked):
        mocked.return_value = response_for(b'{"programme":[]}')
        self.assertEqual(get_programme("2026-12-25"), {"programme": []})
        request = mocked.call_args.args[0]
        self.assertIn("/programme/25122026?", request.full_url)
        self.assertIn("specialisation=INTERNET", request.full_url)
        self.assertEqual(request.get_header("User-agent"), pmu_client.USER_AGENT)
        self.assertEqual(mocked.call_args.kwargs["timeout"], 20)

    @patch("app.pmu_client.urlopen")
    def test_participants_path(self, mocked):
        mocked.return_value = response_for(b'{"participants":[]}')
        self.assertEqual(get_participants("2026-12-25", 1, 5), {"participants": []})
        self.assertIn("/R1/C5/participants?", mocked.call_args.args[0].full_url)

    @patch("app.pmu_client.urlopen")
    def test_course_result_path(self, mocked):
        payload = {"arriveeDefinitive": True, "ordreArrivee": [[3], [1]]}
        mocked.return_value = response_for(json.dumps(payload).encode())
        self.assertEqual(get_course_result("2026-12-25", 1, 5), payload)
        self.assertIn("/R1/C5?", mocked.call_args.args[0].full_url)
        self.assertNotIn("/participants", mocked.call_args.args[0].full_url)

    @patch("app.pmu_client.urlopen")
    def test_course_result_snapshot(self, mocked):
        mocked.return_value = response_for(b'{"arriveeDefinitive":true}')
        result = get_course_result_snapshot("2026-12-25", 1, 5)
        self.assertTrue(result["payload"]["arriveeDefinitive"])
        self.assertIn("/R1/C5?", result["provenance"]["source_url"])

    def test_invalid_meeting_or_race(self):
        for meeting, race in ((0, 1), (100, 1), (1, 0), (1, 100)):
            with self.subTest(meeting=meeting, race=race), self.assertRaises(ValueError):
                get_participants("2026-12-25", meeting, race)

    @patch("app.pmu_client.urlopen", side_effect=URLError("offline"))
    def test_network_error(self, _mocked):
        with self.assertRaises(PMUError):
            get_programme("2026-12-25")

    @patch("app.pmu_client.urlopen")
    def test_oversized_response(self, mocked):
        mocked.return_value = response_for(b"x" * 8_000_001)
        with self.assertRaisesRegex(PMUError, "8 Mo"):
            get_programme("2026-12-25")

    @patch("app.pmu_client.urlopen")
    def test_invalid_json(self, mocked):
        mocked.return_value = response_for(b"not-json")
        with self.assertRaisesRegex(PMUError, "non JSON"):
            get_programme("2026-12-25")

    @patch("app.pmu_client.urlopen")
    def test_snapshot_contains_hash_and_http_metadata(self, mocked):
        raw = b'{"programme":[]}'
        mocked.return_value = response_for(raw)
        result = get_programme_snapshot("2026-12-25")
        self.assertEqual(result["payload"], {"programme": []})
        provenance = result["provenance"]
        import hashlib
        self.assertEqual(provenance["raw_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(provenance["raw_bytes"], len(raw))
        self.assertEqual(provenance["http_status"], 200)
        self.assertEqual(provenance["content_type"], "application/json; charset=utf-8")
        self.assertTrue(provenance["source_url"].startswith(pmu_client.BASE_URL))
        self.assertIsNotNone(datetime.fromisoformat(provenance["fetched_at"]))
        self.assertEqual(provenance["source"], "PMU_TURFINFO")

    @patch("app.pmu_client.urlopen")
    def test_participant_snapshot(self, mocked):
        mocked.return_value = response_for(b'{"participants":[]}')
        result = get_participants_snapshot("2026-12-25", 1, 5)
        self.assertEqual(result["payload"], {"participants": []})
        self.assertIn("/R1/C5/participants?", result["provenance"]["source_url"])


if __name__ == "__main__":
    unittest.main()
