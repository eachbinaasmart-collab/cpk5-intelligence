from dataclasses import replace
from datetime import datetime, timezone
import unittest

from app.dev3_qualified_route import Receipt, qualified_route


def case(year=2024, code="Q2"):
    def at(day):
        return datetime(year, 12, day, tzinfo=timezone.utc)
    return dict(target=Receipt(year, "target", "Q5", "fixture-roster", at(20), True),
                rule=Receipt(year, "prior", code, "fixture-rule", at(1), True),
                result=Receipt(year, "prior", code, "fixture-final", at(10), True),
                horse_id="synthetic", result_horse_id="synthetic", official_rank=4,
                rule_threshold=4, event_at=at(9), target_start=at(25), as_of=at(21),
                slot=16, roster_revision="r2")


class RouteTests(unittest.TestCase):
    def test_season_boundary_and_provenance(self):
        old = qualified_route(**dict(case(2023), rule_threshold=3))
        self.assertEqual(old.status, "OUTSIDE_ROUTE_THRESHOLD")
        fact = qualified_route(**case())
        self.assertEqual(fact.status, "QUALIFIED_VIA_ROUTE")
        self.assertEqual((fact.slot, fact.roster_revision), (16, "r2"))
        self.assertEqual(fact.provenance[2], case()["result"])
        self.assertEqual(qualified_route(**dict(case(), slot=None)).status, fact.status)

    def test_unverified_or_mismatched(self):
        d = case()
        for change in (dict(rule=None), dict(rule_threshold=None), dict(rule_threshold=3),
                       dict(result_horse_id="other"), dict(roster_revision=None),
                       dict(rule=replace(d["rule"], season=2023)),
                       dict(result=replace(d["result"], attested=False)),
                       dict(result=replace(d["result"], available_at=d["target_start"])),
                       dict(event_at=None), dict(as_of=d["as_of"].replace(tzinfo=None)),
                       dict(official_rank=True), dict(target_start=d["as_of"])):
            with self.subTest(change=change):
                fact = qualified_route(**dict(d, **change))
                self.assertEqual(fact.status, "UNKNOWN")
                self.assertFalse(fact.provenance)

    def test_future_and_self_excluded(self):
        d = case()
        for inputs in (case(code="Q5"), dict(d, event_at=d["target_start"]),
                       dict(d, result=replace(d["result"], race_id="target"))):
            self.assertEqual(qualified_route(**inputs).status, "UNKNOWN")

    def test_winner_only(self):
        for code in ("Q3", "Q4"):
            d = dict(case(code=code), rule_threshold=1)
            self.assertEqual(qualified_route(**d).status, "OUTSIDE_ROUTE_THRESHOLD")
            self.assertEqual(qualified_route(**dict(d, official_rank=1)).status, "QUALIFIED_VIA_ROUTE")
