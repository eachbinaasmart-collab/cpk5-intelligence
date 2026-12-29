from datetime import date,timedelta
from pathlib import Path
import tempfile
import unittest

from app.fg_reconcile_queue import tick,connect


class QueueTests(unittest.TestCase):
    def test_tick_automatically_discovers_and_retries_only_pending(self):
        today=date(2026,1,10); t0=today-timedelta(days=21)
        seen=[]; calls=[]
        def discover(day):
            seen.append(day)
            return [(1,1),(1,2)] if day==t0 else []
        def reconcile(day,targets,**kw):
            calls.append((day,targets))
            return {"races":[{"date":day.isoformat(),"meeting":m,"race":c,
                "status":"RECONCILED" if c==1 or len(calls)>1 else "QUARANTINED",
                "result":{"full_rank_labels_eligible":c==1 or len(calls)>1}} for m,c in targets]}
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/"fg.sqlite"
            a=tick(db,today=today,discover=discover,reconcile=reconcile)
            self.assertEqual(a["totals"],{"QUARANTINED":1,"RECONCILED":1})
            tick(db,today=today,discover=discover,reconcile=reconcile)
            self.assertEqual(len(calls),1)
            b=tick(db,today=today+timedelta(days=1),discover=discover,reconcile=reconcile)
            self.assertEqual(b["totals"],{"RECONCILED":2})
            self.assertEqual(calls[1],(t0,[(1,2)]))
            self.assertIn(t0+timedelta(days=1),seen)

    def test_discovery_failure_and_daily_budget(self):
        today=date(2026,1,10)
        attempts=[]
        def discover(day):
            attempts.append(day)
            if len(attempts)==1:raise ValueError("programme unavailable")
            return [(1,i) for i in range(1,13)]
        def reconcile(day,targets,**kw):
            self.assertLessEqual(len(targets),8)
            return {"races":[{"date":day.isoformat(),"meeting":m,"race":c,"status":"RECONCILED",
                 "result":{"full_rank_labels_eligible":True}} for m,c in targets]}
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/"fg.sqlite"
            a=tick(db,today=today,discover=discover,reconcile=reconcile)
            self.assertEqual(a["dates_pending"],1)
            b=tick(db,today=today+timedelta(days=1),discover=discover,reconcile=reconcile)
            self.assertEqual(len(b["attempts"]),8)
            self.assertGreater(b["totals"]["PENDING"],0)

    def test_deferred_race_has_priority_over_new_pending(self):
        today=date(2026,1,10)
        day=today-timedelta(days=21)
        calls=[]
        def reconcile(d,targets,**kw):
            calls.extend(targets)
            return {"races":[{"date":d.isoformat(),"meeting":m,"race":c,
                "status":"RECONCILED","result":{"full_rank_labels_eligible":True}} for m,c in targets]}
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"fg.sqlite"
            with connect(path) as db:
                db.execute("INSERT INTO fg_meta VALUES ('last_auto_date',?)",(day.isoformat(),))
                db.execute("INSERT INTO fg_dates(day,status,next_try) VALUES (?,'DISCOVERED',?)",
                           (day.isoformat(),today.isoformat()))
                for c in range(1,10):
                    db.execute("INSERT INTO fg_races(day,meeting,race,status,attempts,next_try) VALUES (?,1,?,?,?,?)",
                               (day.isoformat(),c,"DEFERRED_BUDGET" if c==9 else "PENDING",
                                3 if c==9 else 0,today.isoformat()))
            tick(path,today=today,reconcile=reconcile)
            self.assertEqual(calls[0],(1,9))
            self.assertEqual(len(calls),8)
