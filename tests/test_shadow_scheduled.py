import unittest
from datetime import datetime, timezone
from unittest.mock import Mock
from scripts.shadow_scheduled import run, needs_catchup

class SchedulerTests(unittest.TestCase):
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
