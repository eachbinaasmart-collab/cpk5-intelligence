"""Research-only fit gates. Inputs are private, already scoped by the evidence reader.
No reader or authenticated label estimator is connected to production.
"""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal, Mapping, Protocol

import math

import numpy as np

from app.extension_contracts import Provenance
from app.ric_full_learned_contracts import SupportPolicy, _before

RANK_RTOL_V1 = 1e-10


@dataclass(frozen=True)
class Money:
    amount: Decimal
    unit: str
    source: Provenance

    def cents(self, cutoff):
        if (self.unit not in ("EUR", "CENT") or not _before(self.source, cutoff)
                or not self.amount.is_finite() or self.amount < 0):
            raise ValueError("MONEY_PROOF_OR_UNIT")
        numerator, denominator = self.amount.as_integer_ratio()
        cents, remainder = divmod(numerator * (100 if self.unit == "EUR" else 1), denominator)
        if remainder:
            raise ValueError("FRACTIONAL_CENT")
        return cents


@dataclass(frozen=True)
class Earnings:
    cents: int
    margin_cents: int | None
    parents: tuple[Provenance, ...]
    formula: str = "earnings_cent_v1"

    @property
    def score_inputs(self):
        return {"earnings_cent_v1": self.cents}


def derive_earnings(values: tuple[Money, ...], cap: Money | None, cutoff: datetime, *, capped: bool):
    """One signal only. None means explicitly uncapped. Never infer PMU raw units."""
    if type(capped) is not bool or capped != (cap is not None):
        raise ValueError("CAP_UNKNOWN_OR_INCONSISTENT")
    amounts = {v.cents(cutoff) for v in values}
    if len(amounts) != 1:
        raise ValueError("MISSING_OR_CONFLICTING_ALIASES")
    cents = amounts.pop()
    margin = None if cap is None else cap.cents(cutoff) - cents
    return Earnings(cents, margin, tuple(v.source for v in values) + ((cap.source,) if cap else ()))


@dataclass(frozen=True)
class Race:
    key: str
    context: str
    event: datetime
    label_available: datetime
    population: str
    # Predeclared transformed score terms by horse, after lineage verification.
    rows: Mapping[str, Mapping[str, float]]
    # Independently resolved pre-race roster, never inferred from feature rows.
    roster: tuple[str, ...]


class EvidenceReader(Protocol):
    """Dev1/Dev3 boundary. Resolve canonical identities and verify receipts,
    feature parents, cutoff, official finish and exclusion list before returning.
    Unknown, excluded and holdout keys must raise LookupError before reading rows.
    """
    def eligible(self, key: str) -> Race: ...


def score_rank(races: tuple[Race, ...], terms: tuple[str, ...]):
    """Within-race contrasts against first runner span all pairwise differences."""
    if not terms or len(set(terms)) != len(terms) or not races:
        raise ValueError("EMPTY_OR_DUPLICATE_DESIGN")
    blocks = []
    for race in races:
        rows = list(race.rows.values())
        if len(rows) < 2 or any(type(row.get(k)) not in (int, float) for row in rows for k in terms):
            raise ValueError("UNKNOWN_SCORE_INPUT")
        x = np.asarray([[row[k] for k in terms] for row in rows], dtype=float)
        blocks.append(x[1:] - x[0])
    design = np.vstack(blocks)
    if not np.isfinite(design).all():
        raise ValueError("NONFINITE_CONTRAST")
    scale = np.max(np.abs(design), axis=0)
    constant = tuple(k for k, s in zip(terms, scale) if s == 0)
    singular = np.linalg.svd(design / np.where(scale == 0, 1, scale), compute_uv=False)
    return int(np.sum(singular > singular[0] * RANK_RTOL_V1)), constant


@dataclass(frozen=True)
class FitAudit:
    reason: str
    support: tuple[int, int, int, int] | None = None
    rank: int | None = None
    constant: tuple[str, ...] = ()
    uncertainty: None = None
    exclusions: tuple[tuple[str, int, str, str | None], ...] = ()
    status: Literal["ABSTAIN"] = "ABSTAIN"


def _issues(race, terms):
    """Report causes once per race and term, without publishing runner IDs."""
    if (not isinstance(race.rows, Mapping) or not isinstance(race.roster, tuple)
            or len(race.roster) < 2
            or any(type(h) is not str or not h or h.strip() != h for h in race.roster)
            or len(set(race.roster)) != len(race.roster)
            or set(race.rows) != set(race.roster)):
        return {("ROSTER_MISMATCH", None)}
    issues = set()
    for row in race.rows.values():
        for term in terms:
            if not isinstance(row, Mapping) or term not in row or row[term] is None:
                issues.add(("MISSING_TERM", term))
                continue
            value = row[term]
            try:
                valid = type(value) in (float, int) and math.isfinite(value)
            except OverflowError:
                valid = False
            if not valid:
                issues.add(("INVALID_NUMERIC_TERM", term))
    return issues


def fit(reader: EvidenceReader | None, train: tuple[str, ...], calibration: tuple[str, ...],
        target: str, context: str, cutoff: datetime, as_of: datetime,
        policy: SupportPolicy, terms: tuple[str, ...]) -> FitAudit:
    """Stop before coefficient estimation until verified labels and calibration exist."""
    keys = train + calibration + (target,)
    if (not train or not calibration or len(set(keys)) != len(keys)
            or any(type(k) is not str or not k or k.strip() != k for k in keys)):
        return FitAudit("EMPTY_OR_OVERLAPPING_COHORTS")
    if reader is None:
        return FitAudit("NO_EVIDENCE_READER")
    try:
        races = tuple(reader.eligible(k) for k in train + calibration)
        if not context or any(r.key != k or r.context != context or r.event > r.label_available
               for k, r in zip(keys, races)):
            return FitAudit("IDENTITY_CONTEXT_OR_TIME")
        a, b = races[:len(train)], races[len(train):]
        if (not policy.declared_at < cutoff < as_of
                or any(r.population not in ("ORDINARY", "QUINTE_VERIFIED")
                       or r.label_available > cutoff for r in a)
                or any(r.population != "QUINTE_VERIFIED" or r.event <= cutoff
                       or r.label_available >= as_of for r in b)):
            return FitAudit("POPULATION_OR_CHRONOLOGY")
        if not terms or len(set(terms)) != len(terms) or any(
                type(t) is not str or not t.strip() for t in terms):
            return FitAudit("UNVERIFIED_DESIGN")
        # Keep predeclared cohorts intact. A rejected race blocks estimation
        # even if the remaining diagnostic support exceeds policy minima.
        exclusions = []
        eligible = []
        for phase, cohort in (("TRAIN", a), ("CALIBRATION", b)):
            accepted = []
            for index, race in enumerate(cohort):
                issues = _issues(race, terms)
                if issues:
                    exclusions.extend((phase, index, reason, term) for reason, term in sorted(issues))
                else:
                    accepted.append(race)
            eligible.append(tuple(accepted))
        a, b = eligible
        support = (len(a), sum(len(r.rows) for r in a), len({h for r in a for h in r.rows}), len(b))
        if exclusions:
            return FitAudit("UNVERIFIED_DESIGN", support, exclusions=tuple(exclusions))
        minimum = (policy.min_training_races, policy.min_training_starts,
                   policy.min_distinct_horses, policy.min_target_calibration_races)
        if any(n < m for n, m in zip(support, minimum)):
            return FitAudit("INSUFFICIENT_SUPPORT", support)
        rank, constant = score_rank(a, terms)
        reason = "RANK_DEFICIENT" if rank < len(terms) else "ESTIMATION_AND_CALIBRATION_UNAVAILABLE"
        return FitAudit(reason, support, rank, constant)
    except (LookupError, ValueError, TypeError, ArithmeticError, np.linalg.LinAlgError):
        return FitAudit("UNVERIFIED_DESIGN")


def predict(audit: FitAudit | None) -> FitAudit:
    """No model artifact can be issued by this version."""
    return FitAudit("NO_CALIBRATED_ARTIFACT", audit.support if audit else None)
