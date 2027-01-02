"""Private FAQ-13 research contract for Bourgogne Q5. No mobile or model wiring.

Upstream must attest official sources, active Quinté+ target roster and stable
identity. A missed threshold describes this route alone, never all routes.
Season is the regulation's edition label, not derived from a calendar date.
"""
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Receipt:
    season: int
    race_id: str
    round_code: str
    source_ref: str
    available_at: datetime
    attested: bool = False


@dataclass(frozen=True)
class RouteFact:
    status: str
    reason: str
    provenance: tuple[Receipt, ...] = ()
    horse_id: str | None = None
    official_rank: int | None = None
    rule_threshold: int | None = None
    slot: int | None = None
    roster_revision: str | None = None
    event_at: datetime | None = None
    target_start: datetime | None = None
    as_of: datetime | None = None
    schema_version: str = "cpk5.qualified_route.v1"


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def qualified_route(*, target, rule, result, horse_id, result_horse_id,
                    official_rank, rule_threshold, event_at, target_start,
                    as_of, slot, roster_revision):
    """Evaluate one official final placing against one race-specific rule."""
    proofs = (target, rule, result)
    for p in proofs:
        if (not isinstance(p, Receipt) or p.attested is not True
                or not all(map(_text, (p.source_ref, p.race_id, p.round_code)))
                or type(p.season) is not int or p.season <= 0):
            return RouteFact("UNKNOWN", "UNVERIFIED_SOURCE")
    if (target.round_code != "Q5" or result.round_code not in ("Q1", "Q2", "Q3", "Q4")
            or target.race_id == result.race_id):
        return RouteFact("UNKNOWN", "INELIGIBLE_ROUTE")
    if (not target.season == rule.season == result.season
            or rule.race_id != result.race_id or rule.round_code != result.round_code):
        return RouteFact("UNKNOWN", "RULE_SCOPE_MISMATCH")
    if not _text(horse_id) or horse_id != result_horse_id or not _text(roster_revision):
        return RouteFact("UNKNOWN", "IDENTITY_UNVERIFIED")
    if slot is not None and (type(slot) is not int or not 1 <= slot <= 18):
        return RouteFact("UNKNOWN", "INVALID_DECLARED_SLOT")
    times = (as_of, target_start, event_at, *(p.available_at for p in proofs))
    if not all(isinstance(t, datetime) and t.utcoffset() is not None for t in times):
        return RouteFact("UNKNOWN", "TIME_UNVERIFIED")
    if not (rule.available_at <= event_at < result.available_at <= as_of < target_start
            and target.available_at <= as_of):
        return RouteFact("UNKNOWN", "INVALID_CHRONOLOGY")
    # Consistency check only. Never fill in an absent regulation.
    expected = (3 if target.season <= 2023 else 4) if rule.round_code in ("Q1", "Q2") else 1
    if type(rule_threshold) is not int or rule_threshold != expected:
        return RouteFact("UNKNOWN", "RULE_UNVERIFIED")
    if type(official_rank) is not int or official_rank < 1:
        return RouteFact("UNKNOWN", "RANK_UNVERIFIED")
    status = "QUALIFIED_VIA_ROUTE" if official_rank <= rule_threshold else "OUTSIDE_ROUTE_THRESHOLD"
    return RouteFact(status, "OFFICIAL_RANK", proofs, horse_id, official_rank,
                     rule_threshold, slot, roster_revision, event_at, target_start, as_of)
