import unittest
from datetime import datetime, timezone
from unittest.mock import Mock
from scripts.shadow_scheduled import run, needs_catchup, error_summary, config_error, environment_config
from scripts.shadow_d1_readonly_check import EXPECTED_ORIGIN
from app.shadow_journal import ShadowJournal, JournalHTTPError
from urllib.error import HTTPError
import json

class SchedulerTests(unittest.TestCase):
    def test_diagnostic_does_not_emit_raw_exception_or_secrets(self):
        def fail(request, *, timeout):
            raise HTTPError(request.full_url,401,"SECRET_TEST_VALUE",{},None)
        journal=ShadowJournal(EXPECTED_ORIGIN,"reader",opener=fail)
        try:
            journal.listing()
        except JournalHTTPError as exc:
            result=error_summary(exc)
        else:
            self.fail("expected refusal")
        self.assertEqual(result["http_status"],401)
        self.assertEqual(result["route"],"/v1/shadow-journal")
        self.assertNotIn("SECRET_TEST_VALUE",json.dumps(result))
        self.assertNotIn(EXPECTED_ORIGIN,json.dumps(result))
        self.assertEqual(config_error(EXPECTED_ORIGIN,"writer\n","reader"),"INVALID_WRITER_TOKEN_FORMAT")
        self.assertIsNone(config_error(EXPECTED_ORIGIN,"writer","reader"))
        self.assertIsNone(config_error(*environment_config({
            "CPK5_ARCHIVE_URL":EXPECTED_ORIGIN+" ",
            "CPK5_ARCHIVE_TOKEN":"writer\n",
            "CPK5_ARCHIVE_READ_TOKEN":" reader " })))
        self.assertEqual(config_error(EXPECTED_ORIGIN,"","reader"),"MISSING_WRITER_TOKEN")
        self.assertEqual(config_error(EXPECTED_ORIGIN,"wri ter","reader"),"INVALID_WRITER_TOKEN_FORMAT")

    def test_paris_day_and_catchup_prioritize_current_date(self):
        journal=Mock()
        journal.latest_cycle.return_value=None
        calls=[]
        def fake(day,root,**kw):
            calls.append(day)
            return {"race_date":day,"programme_status":"VERIFIED","inventory":{"courses":[]},
                    "attempts":0,"entries":[]}
        result=run(now=datetime(2026,12,30,23,30,tzinfo=timezone.utc),journal=journal,
                   run_cycle=fake,url="https://example.invalid",writer="write",reader="read")
        self.assertEqual(calls,["2026-12-31","2026-12-30"])
        self.assertEqual(len(result),2)
        self.assertTrue(needs_catchup(None))
        self.assertFalse(needs_catchup({"programme_status":"VERIFIED","inventory":{"courses":[{"status":"NOT_PRE_START"}]}}))
        self.assertTrue(needs_catchup({"programme_status":"VERIFIED","inventory":{"courses":[{"status":"ELIGIBLE_TO_ATTEMPT"}]}}))

if __name__=="__main__":
    unittest.main()
