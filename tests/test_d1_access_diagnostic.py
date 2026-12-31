import io
import unittest
from urllib.error import HTTPError
from scripts.shadow_d1_readonly_check import diagnose_access, EXPECTED_ORIGIN
from app.pmu_archive import ARCHIVE_USER_AGENT, verify_snapshot_reads
from app.pmu_archive_reader import ArchiveReader

TOKEN = "a" * 64
DATE = "2026-12-26"


class Response(io.BytesIO):
    def __init__(self, status, body, headers=None):
        super().__init__(body)
        self.status = status
        self.headers = headers or {}


def fake_opener(responses, calls):
    def open_request(request, *, timeout):
        calls.append((request.full_url, request.get_method(), request.get_header("Authorization"), request.get_header("User-agent")))
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item
    return open_request


def health():
    return Response(200, b'{"status":"ok","service":"cpk5-pmu-archive"}')


def unauthorized():
    return Response(401, b'{"error":"unauthorized"}')


class AccessDiagnosticTests(unittest.TestCase):
    def test_success_includes_only_read_only_safe_categories(self):
        calls = []
        opener = fake_opener([health(), unauthorized(), Response(200, b'{"results":[{"private":"hidden"}],"count":1}')], calls)
        report = diagnose_access(EXPECTED_ORIGIN, TOKEN, DATE, opener=opener)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual([c[1:3] for c in calls], [("GET", None), ("GET", None), ("GET", "Bearer " + TOKEN)])
        self.assertTrue(all(c[3] == ARCHIVE_USER_AGENT for c in calls))
        self.assertNotIn(TOKEN, str(report))
        self.assertNotIn("hidden", str(report))

    def test_archive_clients_use_same_identifying_user_agent(self):
        calls = []
        reader = ArchiveReader(EXPECTED_ORIGIN, TOKEN, opener=fake_opener([
            Response(200, b'{"results":[]}'),
            Response(200, b'{"forecast_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","race_date":"2026-12-26","meeting":1,"race":5,"scheduled_start":"2026-12-26T12:00:00+00:00","created_at":"2026-12-26 11:00:00"}')], calls))
        reader._get_body({"date": DATE})
        reader.read_forecast_commitment(race_date=DATE, meeting=1, race=5)
        verify_snapshot_reads([{"race_date": DATE, "snapshot_type": "programme",
                                "provenance": {"payload_sha256": "a" * 64}}],
                              archive_url=EXPECTED_ORIGIN, token=TOKEN,
                              opener=fake_opener([Response(200, b'{"results":[]}')], calls))
        self.assertEqual(len(calls), 3)
        self.assertTrue(all(c[1] == "GET" and c[3] == ARCHIVE_USER_AGENT for c in calls))

    def test_403_before_worker_stops_before_credentials(self):
        calls = []
        blocked = HTTPError(EXPECTED_ORIGIN, 403, "Forbidden", {"Server":"cloudflare"}, io.BytesIO(b"error code: 1020"))
        report = diagnose_access(EXPECTED_ORIGIN, TOKEN, DATE,
                                 opener=fake_opener([blocked, unauthorized()], calls))
        self.assertEqual(report["reason"], "PUBLIC_HEALTH_NOT_CONFIRMED")
        self.assertEqual(report["health"]["cloudflare_error_code"], 1020)
        self.assertTrue(all(c[2] is None for c in calls))

    def test_authenticated_403_challenge(self):
        calls = []
        report = diagnose_access(EXPECTED_ORIGIN, TOKEN, DATE, opener=fake_opener([
            health(), unauthorized(), Response(403, b"private challenge", {"cf-mitigated":"challenge"})], calls))
        self.assertEqual(report["reason"], "AUTHENTICATED_GET_REFUSED")
        self.assertEqual(report["authenticated"]["kind"], "CLOUDFLARE_CHALLENGE")
        self.assertNotIn("private challenge", str(report))

    def test_wrong_origin_or_malformed_secret_never_connect(self):
        calls = []
        opener = fake_opener([], calls)
        self.assertEqual(diagnose_access("https://example.invalid", TOKEN, DATE, opener=opener)["reason"], "UNEXPECTED_ARCHIVE_ORIGIN")
        self.assertEqual(diagnose_access(EXPECTED_ORIGIN, TOKEN + "\n", DATE, opener=opener)["reason"], "INVALID_TOKEN_FORMAT")
        self.assertEqual(calls, [])

    def test_unexpected_http_200_is_not_authenticated_success(self):
        report = diagnose_access(EXPECTED_ORIGIN, TOKEN, DATE, opener=fake_opener([
            health(), unauthorized(), Response(200, b"<html>unexpected</html>")], []))
        self.assertEqual(report["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
