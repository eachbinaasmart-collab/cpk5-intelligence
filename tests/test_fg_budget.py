"""Regression tests for collection budgets; no network or paid services."""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app.fg_auto_reconcile import INDEX, MAX_DOCS, BulletinReader, PDFBudgetDeferred, reconcile_batch
from app.fg_reconcile_queue import connect, tick
from test_fg_auto_reconcile import DATE, make_xml, pmu_input, snapshot, sources


class BudgetTests(unittest.TestCase):
    def test_four_distinct_bulletins_resume_next_tick_without_failure(self):
        days = [DATE + timedelta(days=i) for i in range(4)]
        urls = {day: f"https://www.france-galop.com/sites/default/files/25plat{i+20}.pdf"
                for i, day in enumerate(days)}
        today = date(2026, 1, 10)
        fetched = []

        def fetch(url, *, limit):
            if url == INDEX:
                return b"synthetic index"
            fetched.append(url)
            return url.encode()

        def extract(body):
            day = next(d for d, u in urls.items() if u.encode() == body)
            return make_xml().replace(b"18</word>", f"{day.day}</word>".encode(), 1)

        def reader():
            return BulletinReader(fetch=fetch, extract=extract)

        def participants(d, m, c):
            ps, _ = sources()
            path = date.fromisoformat(d).strftime("%d%m%Y")
            return snapshot(ps, f"https://online.turfinfo.api.pmu.fr/rest/client/61/programme/{path}/R{m}/C{c}/participants")

        def outcome(d, m, c):
            _, rs = sources()
            day = date.fromisoformat(d)
            rs["heureDepart"] = int(datetime(day.year, day.month, day.day, 12, 55,
                                              tzinfo=timezone.utc).timestamp()*1000)
            path = day.strftime("%d%m%Y")
            return snapshot(rs, f"https://online.turfinfo.api.pmu.fr/rest/client/61/programme/{path}/R{m}/C{c}")

        def reconcile(day, targets, **kwargs):
            return reconcile_batch(day, targets, participants_reader=participants,
                                   result_reader=outcome, **kwargs)

        with tempfile.TemporaryDirectory() as td, patch(
            "app.fg_auto_reconcile.bulletin_candidates",
            side_effect=lambda html, day: [("2025-12-31", urls[day])]
        ):
            path = Path(td)/"fg.sqlite"
            with connect(path) as db:
                db.execute("INSERT INTO fg_meta VALUES ('last_auto_date',?)",
                           ((today-timedelta(days=21)).isoformat(),))
                for day in days:
                    db.execute("INSERT INTO fg_dates(day,status,next_try) VALUES (?,'DISCOVERED',?)",
                               (day.isoformat(),today.isoformat()))
                    db.execute("INSERT INTO fg_races(day,meeting,race,status,attempts,next_try) VALUES (?,1,1,'PENDING',?,?)",
                               (day.isoformat(),3 if day==days[-1] else 0,today.isoformat()))
            self.assertEqual(MAX_DOCS,3)
            first = tick(path,today=today,reconcile=reconcile,reader=reader())
            self.assertEqual(first["totals"],{"RECONCILED":3,"DEFERRED_BUDGET":1})
            self.assertEqual(fetched,[urls[d] for d in days[:3]])
            with connect(path) as db:
                pending = db.execute("SELECT * FROM fg_races WHERE status='DEFERRED_BUDGET'").fetchone()
                self.assertEqual((pending["day"],pending["attempts"],pending["next_try"]),
                                 (days[-1].isoformat(),3,today.isoformat()))
                self.assertIn("PDF_LIMIT",pending["report"])
            second = tick(path,today=today,reconcile=reconcile,reader=reader())
            self.assertEqual(second["totals"],{"RECONCILED":4})
            self.assertEqual(fetched,[urls[d] for d in days])
            self.assertEqual(len(second["attempts"]),1)

    def test_cached_match_examined_even_after_budget_block(self):
        urls = [f"fixture-{i}" for i in range(4)]
        reader = BulletinReader(fetch=lambda u,**kw: b"index" if u==INDEX else u.encode(),
                                extract=lambda b: make_xml())
        with patch("app.fg_auto_reconcile.bulletin_candidates") as candidates:
            for url in urls[:3]:
                candidates.return_value=[("2025-12-31",url)]
                self.assertTrue(reader.reconcile(pmu_input())["full_rank_labels_eligible"])
            candidates.return_value=[("2025-12-31",urls[3]),("2025-12-31",urls[0])]
            self.assertTrue(reader.reconcile(pmu_input())["full_rank_labels_eligible"])
            self.assertEqual(len(reader.attempted),3)
            candidates.return_value=[("2025-12-31",urls[3])]
            with self.assertRaises(PDFBudgetDeferred):
                reader.reconcile(pmu_input())

    def test_known_failed_document_is_not_budget_deferred(self):
        reader=BulletinReader(fetch=lambda u,**kw: b"index" if u==INDEX else u.encode(),
                              extract=lambda b: make_xml(wrong_draw=True))
        with patch("app.fg_auto_reconcile.bulletin_candidates") as candidates:
            for i in range(3):
                candidates.return_value=[("2025-12-31",f"fixture-{i}")]
                with self.assertRaises(ValueError):
                    reader.reconcile(pmu_input())
            # All relevant candidates have been checked: real conflict.
            with self.assertRaises(ValueError):
                reader.reconcile(pmu_input())
