"""RIC_FULL research foundation (#39). Pure computation; no I/O or activation.

V1 deliberately only simulates explicitly bound SYNTHETIC_TEST matrices.
A source-kind label is not authentication; real matrices always abstain.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Literal

from app.extension_contracts import FactorMatrixV1, parse_wire

VERSION = "cpk5.ric-full.foundation.v2"
SYNTHETIC_DATE = date(1900, 1, 1)
Key = tuple[str, int]
# Explicit sports-only semantic registration, not a generic numeric passthrough.
# New factors require review and registration (and a versioned upstream spec).
NUMERIC_FACTORS = frozenset({
    ("age", 1), ("starts", 1), ("wins", 1), ("places", 1),
    ("distance_m", 1), ("position", 1),
    ("normalized_class", 1), ("course_fit", 1), ("opposition_strength", 1),
    ("incident_history", 1), ("pace", 1),
})


def _digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _utc(value: datetime):
    return value.astimezone(timezone.utc).isoformat()


def matrix_digest(matrix: FactorMatrixV1):
    """Order-independent commitment (not a D1 server receipt)."""
    d = matrix.model_dump(mode="json")
    d["as_of"] = _utc(matrix.as_of)
    d["scheduled_start"] = _utc(matrix.scheduled_start)
    d["roster"].sort()
    d["specs"].sort(key=lambda x: (x["name"], x["version"]))
    d["cells"].sort(key=lambda x: (x["number"], x["factor"], x["factor_version"]))
    for cell in d["cells"]:
        if cell["source"]:
            for f in ("available_at", "captured_at"):
                cell["source"][f] = _utc(datetime.fromisoformat(cell["source"][f]))
    return _digest(d)


@dataclass(frozen=True)
class Term:
    name: str
    factors: tuple[Key, ...]
    coefficient: float

    def validate(self):
        if (not self.name or not self.factors or len(self.factors) > 2
                or len(set(self.factors)) != len(self.factors)
                or not set(self.factors) <= NUMERIC_FACTORS
                or not _finite(self.coefficient)):
            raise ValueError("INVALID_OR_UNREGISTERED_TERM")


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


@dataclass(frozen=True)
class Scenario:
    name: str
    weight: float
    score_terms: tuple[Term, ...]
    noise_sd: float
    incident_intercept: float
    incident_terms: tuple[Term, ...]


@dataclass(frozen=True)
class SyntheticRegistry:
    """Explicit test parameters, not fitted coefficients or a learned artifact.

    Each term is a main effect or a two-factor interaction; incident terms
    operate on log odds separately. Scenario draws are shared by runners.
    """
    version: str
    scenarios: tuple[Scenario, ...]
    seed: int
    draws: int
    kind: Literal["SYNTHETIC_TEST"] = "SYNTHETIC_TEST"

    def validate(self):
        if (self.kind != "SYNTHETIC_TEST" or not self.version
                or type(self.draws) is not int or not 1 <= self.draws <= 100_000
                or type(self.seed) is not int or not self.scenarios
                or len({s.name for s in self.scenarios}) != len(self.scenarios)):
            raise ValueError("INVALID_SYNTHETIC_REGISTRY")
        for s in self.scenarios:
            if (not s.name or not _finite(s.weight) or s.weight <= 0
                    or not _finite(s.noise_sd) or s.noise_sd <= 0
                    or not _finite(s.incident_intercept) or not s.score_terms):
                raise ValueError("INVALID_SCENARIO")
            for terms in (s.score_terms, s.incident_terms):
                if len({t.name for t in terms}) != len(terms):
                    raise ValueError("DUPLICATE_TERM")
                for term in terms:
                    term.validate()
                # A×B and B×A, or one factor under two names, are identical.
                if len({frozenset(t.factors) for t in terms}) != len(terms):
                    raise ValueError("DUPLICATE_TERM_FACTORS")
        if not math.isclose(sum(s.weight for s in self.scenarios), 1.0, abs_tol=1e-12, rel_tol=0):
            raise ValueError("INVALID_SCENARIO_WEIGHTS")

    @property
    def required(self):
        return frozenset(k for s in self.scenarios
                         for t in (*s.score_terms, *s.incident_terms) for k in t.factors)

    @property
    def sha256(self):
        from dataclasses import asdict
        return _digest(asdict(self))


@dataclass(frozen=True)
class SyntheticBinding:
    """Test-only identity agreement; not an authentication capability."""
    race_id: str
    cutoff: datetime
    roster: tuple[int, ...]
    matrix_sha256: str


@dataclass(frozen=True)
class Contribution:
    scenario: str
    channel: Literal["SCORE", "INCIDENT_LOGIT"]
    term: str
    factors: tuple[Key, ...]
    value: float


@dataclass(frozen=True)
class RunnerResult:
    number: int
    rank: int | None
    p5: float | None
    incident_probability: float | None
    conditional_mean_finish: float | None
    mc_interval_95: tuple[float, float] | None
    scenario_p5: tuple[tuple[str, float | None], ...]
    contributions: tuple[Contribution, ...]
    missing: tuple[str, ...]


@dataclass(frozen=True)
class Report:
    version: str
    status: Literal["ABSTAIN", "SYNTHETIC_TEST_ONLY"]
    race_id: str
    cutoff: str
    matrix_sha256: str
    registry_sha256: str | None
    reasons: tuple[str, ...]
    runners: tuple[RunnerResult, ...]
    simulations: int
    certified: Literal[False] = False

    @property
    def report_sha256(self):
        from dataclasses import asdict
        return _digest(asdict(self))


def _logistic(x):
    if x >= 0:
        return 1 / (1 + math.exp(-x))
    y = math.exp(x)
    return y / (1 + y)


def _wilson(n, draws):
    # 95% Monte Carlo sampling interval, NOT uncertainty of fitted parameters.
    z = 1.959963984540054
    p = n / draws
    d = 1 + z*z/draws
    m = (p + z*z/(2*draws))/d
    w = z * math.sqrt(p*(1-p)/draws + z*z/(4*draws*draws))/d
    return max(0., m-w), min(1., m+w)


def evaluate(matrix: FactorMatrixV1, *, registry: SyntheticRegistry | None = None,
             binding: SyntheticBinding | None = None) -> Report:
    """Return all runners even on abstention. No selection, ticket or networking."""
    # Re-parse via the actual #43 contract; catches model_construct bypass.
    matrix = parse_wire(matrix.model_dump_json(), expected="cpk5.factor-matrix.v1")
    roster = tuple(sorted(matrix.roster))
    digest = matrix_digest(matrix)
    cells = {(c.number, c.key): c for c in matrix.cells}
    reasons = set()
    missing = {n: [] for n in roster}
    for c in matrix.cells:
        if c.status == "MISSING":
            missing[c.number].append(f"{c.factor}@{c.factor_version}:{c.missing_reason}")
        elif c.source.kind != "SYNTHETIC_TEST":
            reasons.add("REAL_EVIDENCE_AUTHENTICATION_NOT_CONNECTED")
        elif c.source.provider != "FIXTURE":
            reasons.add("SYNTHETIC_PROVIDER_NOT_RESERVED")
    # Reserve a fictitious date for simulation fixtures. No contemporary
    # race is eligible even if a caller relabels its observations.
    if date.fromisoformat(matrix.race_id.split("/")[0]) != SYNTHETIC_DATE:
        reasons.add("NOT_RESERVED_SYNTHETIC_RACE")
    # UTC window applies to every time involved, including observed sources.
    # A reserved ID and matching digest cannot disguise contemporary dates.
    fixture_times = [matrix.as_of, matrix.scheduled_start]
    for cell in matrix.cells:
        if cell.source:
            fixture_times.extend((cell.source.available_at, cell.source.captured_at))
    if any(t.astimezone(timezone.utc).date() != SYNTHETIC_DATE for t in fixture_times):
        reasons.add("SYNTHETIC_TIMESTAMP_OUTSIDE_RESERVED_DAY")
    if matrix.population != "QUINTE_PLUS":
        reasons.add("POPULATION_NOT_TARGET")
    if len(roster) < 5:
        reasons.add("INSUFFICIENT_ROSTER")
    if registry is None:
        reasons.add("NO_VERIFIED_EFFECT_REGISTRY")
    else:
        registry.validate()
        for n in roster:
            for key in sorted(registry.required):
                cell = cells.get((n, key))
                if cell is None or cell.status != "OBSERVED":
                    reasons.add("REQUIRED_FACTOR_MISSING")
                    if cell is None:
                        missing[n].append(f"{key[0]}@{key[1]}:UNREGISTERED")
                elif not _finite(cell.value):
                    reasons.add("REQUIRED_FACTOR_NOT_NUMERIC")
    if (binding is None or binding.race_id != matrix.race_id
            or binding.cutoff != matrix.as_of or binding.roster != roster
            or binding.matrix_sha256 != digest):
        reasons.add("NO_MATCHING_SYNTHETIC_BINDING")
    if reasons:
        return Report(VERSION, "ABSTAIN", matrix.race_id, _utc(matrix.as_of), digest,
                      None, tuple(sorted(reasons)), tuple(
                          RunnerResult(n, None, None, None, None, None, (), (),
                                       tuple(sorted(missing[n]))) for n in roster), 0)
    assert registry is not None
    # Even a synthetic binding never authorizes a non-synthetic source.
    prepared = {}
    contributions = {n: [] for n in roster}
    for s in registry.scenarios:
        for n in roster:
            def terms(ts, channel):
                vals = []
                for t in ts:
                    v = t.coefficient * math.prod(cells[n, key].value for key in t.factors)
                    if not _finite(v):
                        raise ValueError("NONFINITE_CONTRIBUTION")
                    vals.append(v)
                    contributions[n].append(Contribution(s.name, channel, t.name, t.factors, v))
                return math.fsum(vals)
            score = terms(s.score_terms, "SCORE")
            delta = s.incident_intercept + terms(s.incident_terms, "INCIDENT_LOGIT")
            if not _finite(score) or not _finite(delta):
                raise ValueError("NONFINITE_SCORE")
            prepared[s.name, n] = score, _logistic(delta)
    rng = random.Random(registry.seed)
    p5 = dict.fromkeys(roster, 0)
    incident = dict.fromkeys(roster, 0)
    rank_sum = dict.fromkeys(roster, 0)
    finish_count = dict.fromkeys(roster, 0)
    scenario_draws = dict.fromkeys((s.name for s in registry.scenarios), 0)
    scenario_hits = {(s.name, n): 0 for s in registry.scenarios for n in roster}
    for _ in range(registry.draws):
        s = rng.choices(registry.scenarios, weights=[x.weight for x in registry.scenarios], k=1)[0]
        scenario_draws[s.name] += 1
        finishers = []
        for n in roster:
            score, q = prepared[s.name, n]
            if rng.random() < q:
                incident[n] += 1
            else:
                performance = rng.gauss(score, s.noise_sd)
                if not _finite(performance):
                    raise ValueError("NONFINITE_SIMULATION")
                finishers.append((performance, rng.random(), n))
        # No artificial top-five slots if fewer than five finishers.
        for rank, (_, _, n) in enumerate(sorted(finishers, reverse=True), 1):
            rank_sum[n] += rank
            finish_count[n] += 1
            if rank <= 5:
                p5[n] += 1
                scenario_hits[s.name, n] += 1
    # Display all runners. Equal positive P5 shares rank; zero P5 has no
    # supported rank. Runner number is display order only, never a prediction.
    order = sorted(roster, key=lambda n: (-p5[n], n))
    ranks = {n: (1 + sum(p5[k] > p5[n] for k in roster) if p5[n] > 0 else None)
             for n in roster}
    runners = tuple(RunnerResult(
        n, ranks[n], p5[n]/registry.draws, incident[n]/registry.draws,
        rank_sum[n]/finish_count[n] if finish_count[n] else None,
        _wilson(p5[n], registry.draws),
        tuple((s.name, scenario_hits[s.name, n]/scenario_draws[s.name]
               if scenario_draws[s.name] else None) for s in registry.scenarios),
        tuple(contributions[n]), tuple(sorted(missing[n])))
        for n in order)
    return Report(VERSION, "SYNTHETIC_TEST_ONLY", matrix.race_id, _utc(matrix.as_of),
                  digest, registry.sha256, (), runners, registry.draws)


@dataclass(frozen=True)
class SyntheticBaseline:
    name: Literal["MUSIC", "RIC_REDUCED"]
    race_id: str
    cutoff: str
    matrix_sha256: str
    probabilities: tuple[tuple[int, float], ...]
    # Separate predicted full order, not inferred from P5.
    finish_order: tuple[int, ...]


def compare_synthetic(report: Report, *, official_fixture_order: tuple[int, ...],
                      baselines: tuple[SyntheticBaseline, ...]):
    """Paired test-only scoring; real outcomes must use the #40 ledger.

    Brier/hits and pairwise finish-order inversions are distinct metrics.
    Only full fixture arrivals (no incident, tie or late scratch) accepted here.
    """
    if (report.status != "SYNTHETIC_TEST_ONLY" or report.version != VERSION
            or report.certified is not False or report.simulations <= 0
            or not report.race_id.startswith(f"{SYNTHETIC_DATE.isoformat()}/")
            or datetime.fromisoformat(report.cutoff).utcoffset() is None
            or datetime.fromisoformat(report.cutoff).astimezone(timezone.utc).date()!=SYNTHETIC_DATE):
        raise ValueError("NO_SYNTHETIC_FORECAST")
    roster = {r.number for r in report.runners}
    if len(roster)<5 or len(roster)!=len(report.runners):
        raise ValueError("INVALID_FORECAST_ROSTER")
    if (len(official_fixture_order) != len(roster)
            or set(official_fixture_order) != roster):
        raise ValueError("OUTCOME_ROSTER_MISMATCH")
    if {b.name for b in baselines} != {"MUSIC", "RIC_REDUCED"} or len(baselines) != 2:
        raise ValueError("BOTH_BASELINES_REQUIRED")
    truth = set(official_fixture_order[:5])
    def metrics(probs, order, *, conditional_coverage):
        if (set(probs) != roster or any(not _finite(p) or not 0 <= p <= 1 for p in probs.values())
                or sum(probs.values()) > 5 + 1e-9
                or (order is not None and (set(order) != roster or len(order) != len(roster)))):
            raise ValueError("INVALID_BASELINE")
        positive = sorted((n for n in roster if probs[n] > 0), key=lambda n: -probs[n])
        top5_reason = ("FEWER_THAN_FIVE_POSITIVE_P5" if len(positive) < 5 else
                       "TIED_TOP5_BOUNDARY" if len(positive) > 5 and
                       probs[positive[4]] == probs[positive[5]] else None)
        hits = len(truth & set(positive[:5])) if top5_reason is None else None
        pairs = None
        if order is not None:
            idx = {n: i for i, n in enumerate(order)}
            pairs = sum(idx[a] > idx[b] for i, a in enumerate(official_fixture_order)
                        for b in official_fixture_order[i+1:])
        return {"hits": hits, "brier": sum((probs[n] - (n in truth))**2 for n in roster)/len(roster),
                "top5_status": "EVALUABLE" if top5_reason is None else "NOT_EVALUABLE",
                "top5_reason": top5_reason, "positive_p5_count": len(positive),
                "finish_order_status": "EVALUABLE" if order is not None else "NOT_EVALUABLE",
                "finish_order_inversions": pairs,
                "defined_finish_positions": conditional_coverage,
                "roster_count": len(roster)}
    conditional = [r for r in report.runners if r.conditional_mean_finish is not None]
    means = [r.conditional_mean_finish for r in conditional]
    order = (tuple(r.number for r in sorted(conditional, key=lambda r: r.conditional_mean_finish))
             if len(conditional) == len(roster) and len(set(means)) == len(roster)
             and all(_finite(x) and 1 <= x <= len(roster) for x in means) else None)
    full = metrics({r.number:r.p5 for r in report.runners}, order,
                   conditional_coverage=len(conditional))
    full["finish_order_reason"] = (None if order is not None else
        "UNDEFINED_CONDITIONAL_FINISH" if len(conditional) < len(roster) else
        "TIED_OR_INVALID_CONDITIONAL_FINISH")
    result = {"RIC_FULL": full}
    # Uniform has no defensible predicted order or unique selection.
    p = 5 / len(roster)
    result["UNIFORM"] = {"expected_hits": 25 / len(roster), "brier": p*(1-p),
                         "finish_order_inversions": None}
    for b in baselines:
        if ((b.race_id, b.cutoff, b.matrix_sha256) !=
                (report.race_id, report.cutoff, report.matrix_sha256)
                or len(b.probabilities) != len(roster)):
            raise ValueError("BASELINE_NOT_PAIRED")
        result[b.name] = metrics(dict(b.probabilities), b.finish_order,
                                 conditional_coverage=len(b.finish_order))
    return result


@dataclass(frozen=True)
class PublicAbstention:
    """Private consultation-only handoff from #32/#35; never a frozen forecast."""
    race_id: str
    phase: str
    population: str
    reasons: tuple[str, ...]
    runners: tuple[RunnerResult, ...]
    status: Literal["ABSTAIN"] = "ABSTAIN"
    certified: Literal[False] = False


def evaluate_public_observation(observation: dict) -> PublicAbstention:
    """Accept the exact v1 public observation shape without claiming D1 proof.

    No observed factor values, names, IDs or sources are copied into the result.
    Current public observations are not converted to a pre-race #43 matrix.
    """
    phases = {"OFFICIAL_PUBLIC_CURRENT_UNAUTHENTICATED",
              "OFFICIAL_PUBLIC_RETROSPECTIVE", "OFFICIAL_PUBLIC_PHASE_UNKNOWN"}
    if (not isinstance(observation, dict)
            or observation.get("schema_version") != "cpk5.sporting-observation.v1"
            or observation.get("authenticated") is not False
            or observation.get("model_eligible") is not False
            or observation.get("phase") not in phases):
        raise ValueError("INVALID_PUBLIC_OBSERVATION")
    race_id = observation.get("race_id")
    if not isinstance(race_id, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}/R[1-9]\d*/C[1-9]\d*", race_id):
        raise ValueError("INVALID_RACE_ID")
    date.fromisoformat(race_id.split("/")[0])
    for field in ("observed_at", "scheduled_start"):
        raw = observation.get(field)
        if not isinstance(raw, str) or datetime.fromisoformat(raw).utcoffset() is None:
            raise ValueError("INVALID_OBSERVATION_TIME")
    rows = observation.get("roster")
    if not isinstance(rows, list) or not rows:
        raise ValueError("INVALID_PUBLIC_ROSTER")
    numbers, identities, runners = set(), set(), []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("INVALID_PUBLIC_ROSTER")
        n, identity, status = row.get("number"), row.get("horse_id"), row.get("status")
        if (type(n) is not int or n <= 0 or n in numbers or not isinstance(identity, str)
                or not identity or identity in identities or status not in ("PARTANT","NON_PARTANT")):
            raise ValueError("INVALID_PUBLIC_ROSTER")
        numbers.add(n)
        identities.add(identity)
        if status == "NON_PARTANT":
            continue
        missing = []
        factors = row.get("factors")
        if not isinstance(factors, dict) or not factors:
            raise ValueError("INVALID_PUBLIC_FACTORS")
        for k, v in factors.items():
            if (not isinstance(k, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,128}", k)
                    or not isinstance(v, dict) or v.get("status") not in ("OBSERVED","MISSING")):
                raise ValueError("INVALID_PUBLIC_FACTORS")
            if v["status"] == "MISSING":
                # Only known diagnostic reason codes, never source text or values.
                reason = v.get("missing_reason")
                known = {"NOT_PROVIDED", "INVALID_FORMAT", "CONFLICTING_SOURCE",
                         "UNIT_UNVERIFIED", "NOT_APPLICABLE", "START_UNKNOWN",
                         "HISTORICAL_EVIDENCE_NOT_JOINED", "UNVERIFIED"}
                missing.append(f"{k}:{reason if isinstance(reason, str) and reason in known else 'UNVERIFIED'}")
        runners.append(RunnerResult(n,None,None,None,None,None,(),(),tuple(sorted(missing))))
    if not runners:
        raise ValueError("NO_STARTERS")
    population = observation.get("population")
    if population not in ("QUINTE_PLUS", "ORDINARY", "UNKNOWN"):
        raise ValueError("INVALID_PUBLIC_POPULATION")
    reasons = ["REAL_EVIDENCE_AUTHENTICATION_NOT_CONNECTED", "NO_VERIFIED_EFFECT_REGISTRY"]
    if population != "QUINTE_PLUS":
        reasons.append("POPULATION_NOT_TARGET")
    return PublicAbstention(race_id, observation["phase"], population,
                            tuple(reasons),
                            tuple(sorted(runners, key=lambda r: r.number)))
