import json
import unittest
from io import BytesIO
from unittest.mock import Mock, patch
from urllib.error import URLError

from app import pmu_client
from app.pmu_client import PMUError, _date_token, get_participants, get_programme


class PMUClientTests(unittest.TestCase):
    def test_date_token(self):
        self.assertEqual(_date_token("2026-12-25"), "25122026")

    def test_invalid_date_format(self):
        for value in ("25-12-2026", "2026-1-5", "2026-02-30", ""):
            with self.subTest(value=value), self.assertRaises(ValueError):
                _date_token(value)

    @patch("app.pmu_client.urlopen")
    def test_programme_builds_expected_request_and_parses_json(self, mocked_urlopen):
        response = Mock()
        response.status = 200
        response.read.return_value = json.dumps({"programme": []}).encode("utf-8")
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        mocked_urlopen.return_value = response

        result = get_programme("2026-12-25")

        self.assertEqual(result, {"programme": []})
        request = mocked_urlopen.call_args.args[0]
        self.assertIn("/programme/25122026?", request.full_url)
        self.assertIn("specialisation=INTERNET", request.full_url)
        self.assertEqual(request.get_header("User-agent"), pmu_client.USER_AGENT)
        self.assertEqual(mocked_urlopen.call_args.kwargs["timeout"], 20)

    @patch("app.pmu_client.urlopen")
    def test_participants_path(self, mocked_urlopen):
        response = Mock()
        response.status = 200
        response.read.return_value = b'{"participants":[]}'
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        mocked_urlopen.return_value = response

        self.assertEqual(
            get_participants("2026-12-25", 1, 5),
            {"participants": []},
        )
        self.assertIn("/R1/C5/participants?", mocked_urlopen.call_args.args[0].full_url)

    def test_invalid_meeting_or_race(self):
        for meeting, race in ((0, 1), (100, 1), (1, 0), (1, 100)):
            with self.subTest(meeting=meeting, race=race), self.assertRaises(ValueError):
                get_participants("2026-12-25", meeting, race)

    @patch("app.pmu_client.urlopen", side_effect=URLError("offline"))
    def test_network_error_is_normalized(self, _mocked_urlopen):
        with self.assertRaises(PMUError):
            get_programme("2026-12-25")

    @patch("app.pmu_client.urlopen")
    def test_oversized_response_is_rejected(self, mocked_urlopen):
        response = Mock()
        response.status = 200
        response.read.return_value = b"x" * 8_000_001
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        mocked_urlopen.return_value = response

        with self.assertRaisesRegex(PMUError, "8 Mo"):
            get_programme("2026-12-25")

    @patch("app.pmu_client.urlopen")
    def test_invalid_json_is_rejected(self, mocked_urlopen):
        response = Mock()
        response.status = 200
        response.read.return_value = b"not-json"
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        mocked_urlopen.return_value = response

        with self.assertRaisesRegex(PMUError, "non JSON"):
            get_programme("2026-12-25")


if __name__ == "__main__":
    unittest.main()
