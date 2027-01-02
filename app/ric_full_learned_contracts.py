"""Proposed #39 learned-artifact and preflight contracts.

Research-only, no fit, simulation, authentication, activation or I/O.
A schema-valid declaration is not proof of learning or D1 authenticity.
Actual races ALWAYS abstain until Dot approves an independent verifier.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import date, datetime, timezone
from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.extension_contracts import (
    Contract, Digest, FactorMatrixV1, Identifier, PositiveNumber, Provenance,
    RaceId, Version, parse_wire,
)
from app.ric_full_challenger import matrix_digest

Family = Literal["PLAT", "HAIES", "STEEPLE_CHASE", "ATTELE_VOLTE", "ATTELE_AUTOSTART"]
Commit = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
NonNegative = Annotated[int, Field(ge=0)]
Finite = Annotated[float, Field(allow_inf_nan=False)]
NonEmpty = Annotated[str, Field(min_length=1, max_length=256)]


def _sha(value):
    if isinstance(value, Contract):
        value = value.model_dump(mode="json")
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def _aware(*values):
    if any(v.utcoffset() is None for v in values):
        raise ValueError("NAIVE_TIME")


def _before(source: Provenance, cutoff: datetime):
    return (source.kind == "D1_VERIFIED_PRE_RACE"
            and source.available_at <= source.captured_at <= cutoff)


class ContextScope(Contract):
    """Exact stratum; no automatic extrapolation, bins or transfer."""
    family: Family
    start: Literal["NOT_APPLICABLE", "VOLTE", "AUTOSTART"]
    track: Identifier
    layout: NonEmpty
    surface: Literal["GAZON", "PSF", "CENDREE", "OTHER"]
    surface_detail: NonEmpty | None
    distance_m: PositiveNumber
    handicap: Literal["NONE", "WEIGHT_KG", "DISTANCE_M"]
    class_key: NonEmpty
    eligibility_key: NonEmpty
    going_status: Literal["OBSERVED", "NOT_APPLICABLE"]
    going_code: NonEmpty | None
    going_scale: NonEmpty | None

    @model_validator(mode="after")
    def context(self):
        expected = {"ATTELE_VOLTE":"VOLTE", "ATTELE_AUTOSTART":"AUTOSTART"}.get(
            self.family, "NOT_APPLICABLE")
        if self.start != expected:
            raise ValueError("START_FAMILY_MISMATCH")
        if (self.surface == "OTHER") != (self.surface_detail is not None):
            raise ValueError("OTHER_SURFACE_MUST_BE_IDENTIFIED")
        trot = self.family.startswith("ATTELE")
        if (trot and self.handicap == "WEIGHT_KG") or (not trot and self.handicap == "DISTANCE_M"):
            raise ValueError("HANDICAP_FAMILY_MISMATCH")
        if self.going_status == "OBSERVED":
            if self.going_code is None or self.going_scale is None:
                raise ValueError("GOING_CODE_AND_SCALE_REQUIRED")
        elif self.going_code is not None or self.going_scale is not None or self.surface == "GAZON":
            raise ValueError("GOING_NOT_APPLICABLE_CONFLICT")
        return self

    @property
    def sha256(self):
        return _sha(self)


# Sports-only versioned semantics. #32/#35 must explicitly supply these
# units/encodings; no aliasing, e.g. raw PMU places are not P5 history.
# Fields not yet in #44/#48 remain unavailable, never fabricated.
COMMON = {
    "age":("NUMBER","year"), "distance_m":("NUMBER","m"),
    "runner_distance_m":("NUMBER","m"), "normalized_class":("NUMBER","index"),
    "course_fit":("NUMBER","index"), "opposition_strength":("NUMBER","index"),
    "incident_history":("NUMBER","probability"), "pace":("NUMBER","m/s"),
    "surface":("CATEGORY","category"), "going":("CATEGORY","official_scale_code"),
    "weather_temp_c":("NUMBER","degC"), "rain_mm":("NUMBER","mm"),
    "wind_mps":("NUMBER","m/s"), "trainer":("CATEGORY","id"),
}
GALOP = {"weight_kg":("NUMBER","kg"), "jockey":("CATEGORY","id")}
OBSTACLE = {"obstacle_count":("NUMBER","count"), "obstacle_profile":("CATEGORY","category")}
TROT = {"shoeing":("CATEGORY","category"), "driver":("CATEGORY","id"),
        "gains_carriere_raw":("NUMBER","pmu_raw_unit")}
FAMILY_FACTORS = {
    "PLAT":{**COMMON,**GALOP,"stall":("NUMBER","slot")},
    "HAIES":{**COMMON,**GALOP,**OBSTACLE},
    "STEEPLE_CHASE":{**COMMON,**GALOP,**OBSTACLE},
    "ATTELE_VOLTE":{**COMMON,**TROT,"recul_m":("NUMBER","m")},
    "ATTELE_AUTOSTART":{**COMMON,**TROT,"position":("NUMBER","slot"),
                         "autostart_line":("NUMBER","line")},
}


class FactorRef(Contract):
    name: Identifier
    version: Version
    unit: Identifier | Literal["m/s"]

    @property
    def key(self):
        return self.name, self.version


CONTEXT_UNITS = {
    "family":"category", "start":"category", "track":"id", "layout":"category",
    "surface":"category", "surface_detail":"category", "distance_m":"m",
    "handicap":"category", "class_key":"category", "eligibility_key":"category",
    "going_status":"category", "going_code":"official_scale_code", "going_scale":"official_scale",
}


class ContextFact(Contract):
    field: Identifier
    value_sha256: Digest
    unit: Identifier
    quality: Literal["VERIFIED_DECLARATION", "NOT_APPLICABLE"]
    source: Provenance


class RosterMember(Contract):
    number: PositiveNumber
    horse_id: NonEmpty
    source: Provenance


class CellProof(Contract):
    number: PositiveNumber
    horse_id: NonEmpty
    factor: FactorRef
    value_sha256: Digest
    source: Provenance
    quality: Literal["VERIFIED_DECLARATION"]


class Analogue(Contract):
    race_id: RaceId
    horse_id: NonEmpty
    context_sha256: Digest
    event_at: datetime
    available_at: datetime
    source_sha256: Digest
    counterexample: bool

    @model_validator(mode="after")
    def time(self):
        _aware(self.event_at,self.available_at)
        if (self.event_at>self.available_at or
                self.event_at.date()!=date.fromisoformat(self.race_id.split("/")[0])):
            raise ValueError("ANALOGUE_EVENT_CHRONOLOGY")
        return self


class AnalogueSet(Contract):
    horse_id: NonEmpty
    rule_sha256: Digest
    rule_fixed_at: datetime
    outcomes_consulted_at: datetime
    selected: tuple[Analogue, ...]
    excluded_count: NonNegative

    @model_validator(mode="after")
    def cohort(self):
        _aware(self.rule_fixed_at,self.outcomes_consulted_at)
        if self.rule_fixed_at >= self.outcomes_consulted_at:
            raise ValueError("ANALOGUE_RULE_NOT_PREREGISTERED")
        if len(self.selected)>10 or len({a.race_id for a in self.selected})!=len(self.selected):
            raise ValueError("ANALOGUE_COUNT_OR_DUPLICATE")
        if any(a.horse_id!=self.horse_id or a.available_at>self.outcomes_consulted_at
               for a in self.selected):
            raise ValueError("ANALOGUE_IDENTITY_OR_TIME")
        return self


class TargetBindingV1(Contract):
    """Proposed private D1 handoff; hashes/labels alone are not verification."""
    schema_version: Literal["cpk5.ric-full.target-binding.v1"] = "cpk5.ric-full.target-binding.v1"
    race_id: RaceId
    population: Literal["QUINTE_VERIFIED", "ORDINARY_AUXILIARY", "UNKNOWN"]
    cutoff: datetime
    scheduled_start: datetime
    matrix_sha256: Digest
    registry_sha256: Digest
    artifact_content_sha256: Digest
    training_receipt_manifest_sha256: Digest
    calibration_artifact_sha256: Digest
    base_engine_sha: Commit
    context: ContextScope
    context_facts: tuple[ContextFact, ...]
    designation_source: Provenance
    roster: tuple[RosterMember, ...]
    cells: tuple[CellProof, ...]
    analogues: tuple[AnalogueSet, ...]
    pre_race_snapshot_sha256s: tuple[Digest, ...]
    receipt_sha256: Digest
    server_committed_at: datetime

    @model_validator(mode="after")
    def binding(self):
        _aware(self.cutoff,self.scheduled_start,self.server_committed_at)
        if not self.server_committed_at<=self.cutoff<self.scheduled_start:
            raise ValueError("TARGET_RECEIPT_TIME")
        # Race day is the official-local calendar day. No UTC cross-midnight
        # convention inferred; the supplied scheduled timestamp retains offset.
        if self.scheduled_start.date()!=date.fromisoformat(self.race_id.split("/")[0]):
            raise ValueError("TARGET_RACE_DATE_MISMATCH")
        if (not self.roster or len({r.number for r in self.roster})!=len(self.roster)
                or len({r.horse_id for r in self.roster})!=len(self.roster)):
            raise ValueError("TARGET_ROSTER_DUPLICATE")
        expected=self.context.model_dump(mode="json")
        facts={f.field:f for f in self.context_facts}
        if len(facts)!=len(self.context_facts) or set(facts)!=set(expected):
            raise ValueError("CONTEXT_FACTS_INCOMPLETE")
        if any(f.value_sha256!=_sha(expected[k]) for k,f in facts.items()):
            raise ValueError("CONTEXT_FACT_VALUE_MISMATCH")
        if any(f.unit!=CONTEXT_UNITS[k] or f.quality!=(
               "NOT_APPLICABLE" if expected[k] is None else "VERIFIED_DECLARATION") for k,f in facts.items()):
            raise ValueError("CONTEXT_FACT_UNIT_QUALITY_MISMATCH")
        if len(self.pre_race_snapshot_sha256s)<2 or len(set(self.pre_race_snapshot_sha256s))!=len(self.pre_race_snapshot_sha256s):
            raise ValueError("TARGET_SNAPSHOTS_INCOMPLETE")
        roster={r.number:r.horse_id for r in self.roster}
        if (len({(c.number,c.factor.key) for c in self.cells})!=len(self.cells)
                or any(roster.get(c.number)!=c.horse_id for c in self.cells)):
            raise ValueError("CELL_IDENTITY_MISMATCH")
        if (len({a.horse_id for a in self.analogues})!=len(self.analogues)
                or not {a.horse_id for a in self.analogues}<=set(roster.values())):
            raise ValueError("ANALOGUE_ROSTER_MISMATCH")
        sources=[self.designation_source,*(r.source for r in self.roster),
                 *(f.source for f in self.context_facts),*(c.source for c in self.cells)]
        if any(not _before(s,self.cutoff) or s.captured_at>self.server_committed_at for s in sources):
            raise ValueError("TARGET_UNVERIFIED_OR_LATE_SOURCE")
        if any(s.payload_sha256 not in self.pre_race_snapshot_sha256s for s in sources):
            raise ValueError("SOURCE_NOT_BOUND_TO_RECEIPT")
        return self

    @property
    def sha256(self):
        return _sha(self)


class SupportPolicy(Contract):
    policy_sha256: Digest
    declared_at: datetime
    min_training_races: PositiveNumber
    min_training_starts: PositiveNumber
    min_distinct_horses: PositiveNumber
    min_target_calibration_races: PositiveNumber

    @model_validator(mode="after")
    def time(self):
        _aware(self.declared_at)
        return self


class Support(Contract):
    context_sha256: Digest
    cohort_manifest_sha256: Digest
    quinte_races: NonNegative
    ordinary_races: NonNegative
    starts: PositiveNumber
    distinct_horses: PositiveNumber

    @property
    def races(self):
        return self.quinte_races+self.ordinary_races

    @model_validator(mode="after")
    def counts(self):
        if not self.races or self.starts<self.races or self.distinct_horses>self.starts:
            raise ValueError("IMPOSSIBLE_SUPPORT")
        return self


class TrainingEvidence(Contract):
    method: Identifier
    method_version: Version
    d1_dataset_sha256: Digest
    receipt_manifest_sha256: Digest
    cohort: Support
    latest_label_event_at: datetime
    latest_label_available_at: datetime
    training_cutoff: datetime
    fitted_at: datetime

    @model_validator(mode="after")
    def chronology(self):
        _aware(self.latest_label_event_at,self.latest_label_available_at,
               self.training_cutoff,self.fitted_at)
        if not (self.latest_label_event_at<=self.latest_label_available_at
                <=self.training_cutoff<=self.fitted_at):
            raise ValueError("TRAINING_CHRONOLOGY")
        return self


class CalibrationEvidence(Contract):
    """Declared, independent target-only calibration; not #40 certification."""
    population: Literal["QUINTE_VERIFIED"]
    context_sha256: Digest
    manifest_sha256: Digest
    artifact_sha256: Digest
    race_count: PositiveNumber
    first_event_at: datetime
    last_event_at: datetime
    last_label_available_at: datetime
    calibrated_at: datetime

    @model_validator(mode="after")
    def chronology(self):
        _aware(self.first_event_at,self.last_event_at,self.last_label_available_at,self.calibrated_at)
        if not self.first_event_at<=self.last_event_at<=self.last_label_available_at<=self.calibrated_at:
            raise ValueError("CALIBRATION_CHRONOLOGY")
        return self


class Estimate(Contract):
    estimate: Finite
    lower: Finite
    upper: Finite
    interval_level: Annotated[float, Field(gt=0,lt=1,allow_inf_nan=False)]
    uncertainty_method: Literal["BOOTSTRAP", "CONFIDENCE", "POSTERIOR"]
    support: Support

    @model_validator(mode="after")
    def interval(self):
        if not self.lower<=self.estimate<=self.upper:
            raise ValueError("INVALID_PARAMETER_INTERVAL")
        return self


class Transformation(Contract):
    name: Identifier
    version: Version
    factor: FactorRef
    kind: Literal["IDENTITY_NUMERIC", "STANDARDIZE", "LOG1P_STANDARDIZE", "CATEGORY_INDICATOR"]
    support: Support
    center: Estimate | None
    scale: Estimate | None
    category: NonEmpty | None
    output_unit: Identifier | Literal["m/s"]
    numeric_min: Finite | None
    numeric_max: Finite | None
    supported_categories: tuple[NonEmpty,...]

    @property
    def key(self):
        return self.name,self.version

    @model_validator(mode="after")
    def transform(self):
        if self.kind=="CATEGORY_INDICATOR":
            if (not self.supported_categories or len(set(self.supported_categories))!=len(self.supported_categories)
                    or self.category not in self.supported_categories
                    or self.numeric_min is not None or self.numeric_max is not None):
                raise ValueError("CATEGORY_SUPPORT_REQUIRED")
        elif (self.numeric_min is None or self.numeric_max is None or self.numeric_min>self.numeric_max
              or self.supported_categories):
            raise ValueError("NUMERIC_SUPPORT_RANGE_REQUIRED")
        if self.kind in ("STANDARDIZE","LOG1P_STANDARDIZE"):
            if (self.center is None or self.scale is None or self.scale.lower<=0
                    or self.category is not None or self.output_unit!="dimensionless"):
                raise ValueError("INVALID_LEARNED_STANDARDIZATION")
            if self.kind=="LOG1P_STANDARDIZE" and self.numeric_min<0:
                raise ValueError("LOG1P_OUT_OF_DOMAIN")
        elif self.kind=="CATEGORY_INDICATOR":
            if (self.category is None or self.center is not None or self.scale is not None
                    or self.output_unit!="dimensionless"):
                raise ValueError("INVALID_CATEGORY_ENCODER")
        elif (self.center is not None or self.scale is not None or self.category is not None
              or self.output_unit!=self.factor.unit):
            raise ValueError("INVALID_IDENTITY_TRANSFORM")
        return self


class TransformRef(Contract):
    name: Identifier
    version: Version

    @property
    def key(self):
        return self.name,self.version


class LearnedTerm(Contract):
    name: Identifier
    transforms: Annotated[tuple[TransformRef,...],Field(min_length=1,max_length=3)]
    coefficient: Estimate


class LearnedScenario(Contract):
    name: Identifier
    mechanism: Literal["PACE", "START", "PLACEMENT", "OBSTACLES", "FINISH", "GROUPED_ARRIVAL"]
    definition_sha256: Digest
    phase_evidence_manifest_sha256: Digest
    evidence_kind: Literal["OFFICIAL_MEASURED_EVENTS"]
    weight: Estimate
    noise_sd: Estimate
    incident_intercept: Estimate
    score_terms: tuple[LearnedTerm,...]
    incident_terms: tuple[LearnedTerm,...]

    @model_validator(mode="after")
    def parameters(self):
        if (not 0<=self.weight.lower<=self.weight.estimate<=self.weight.upper<=1
                or self.weight.estimate<=0 or self.noise_sd.lower<=0 or not self.score_terms):
            raise ValueError("INVALID_SCENARIO_PARAMETERS")
        return self


class LearnedRegistryV1(Contract):
    """No synthetic registry conversion or executable coefficient fallback."""
    schema_version: Literal["cpk5.ric-full.learned-registry.v1"]="cpk5.ric-full.learned-registry.v1"
    artifact_id: Identifier
    version: Version
    base_engine_sha: Commit
    artifact_content_sha256: Digest
    score_link: Literal["GAUSSIAN_LATENT"]
    incident_link: Literal["LOGIT"]
    scope: ContextScope
    support_policy: SupportPolicy
    training: TrainingEvidence
    calibration: CalibrationEvidence
    published_at: datetime
    transformations: tuple[Transformation,...]
    scenarios: tuple[LearnedScenario,...]

    @model_validator(mode="after")
    def registry(self):
        _aware(self.published_at)
        if not (self.support_policy.declared_at<self.training.training_cutoff
                <=self.training.fitted_at<self.calibration.first_event_at
                <=self.calibration.calibrated_at<=self.published_at):
            raise ValueError("REGISTRY_CHRONOLOGY")
        if self.training.cohort.cohort_manifest_sha256==self.calibration.manifest_sha256:
            raise ValueError("TRAIN_CALIBRATION_MANIFEST_REUSED")
        if self.calibration.context_sha256!=self.scope.sha256:
            raise ValueError("CALIBRATION_CONTEXT_MISMATCH")
        if self.calibration.race_count<self.support_policy.min_target_calibration_races:
            raise ValueError("INSUFFICIENT_TARGET_CALIBRATION_SUPPORT")
        transforms={t.key:t for t in self.transformations}
        if not transforms or len(transforms)!=len(self.transformations):
            raise ValueError("TRANSFORM_DUPLICATE_OR_EMPTY")
        signatures={(t.factor.key,t.kind,t.category) for t in self.transformations}
        if len(signatures)!=len(transforms):
            raise ValueError("REDUNDANT_TRANSFORM")
        allowed=FAMILY_FACTORS[self.scope.family]
        supports=[self.training.cohort]
        for t in self.transformations:
            spec=allowed.get(t.factor.name)
            if (t.factor.version!=1 or spec is None or t.factor.unit!=spec[1]
                    or (t.kind=="CATEGORY_INDICATOR")!=(spec[0]=="CATEGORY")):
                raise ValueError("FACTOR_NOT_REGISTERED_FOR_CONTEXT_OR_UNIT")
            if t.kind=="LOG1P_STANDARDIZE" and t.factor.name!="gains_carriere_raw":
                raise ValueError("LOG1P_TRANSFORM_NOT_REGISTERED")
            if t.factor.name=="going" and self.scope.going_status!="OBSERVED":
                raise ValueError("GOING_NOT_APPLICABLE_TO_TRANSFORM")
            supports.append(t.support)
            supports.extend(e.support for e in (t.center,t.scale) if e is not None)
        if (not self.scenarios or len({s.name for s in self.scenarios})!=len(self.scenarios)
                or not math.isclose(sum(s.weight.estimate for s in self.scenarios),1,abs_tol=1e-12,rel_tol=0)):
            raise ValueError("SCENARIO_REGISTRY_OR_WEIGHTS")
        for s in self.scenarios:
            if s.mechanism=="OBSTACLES" and self.scope.family not in ("HAIES","STEEPLE_CHASE"):
                raise ValueError("SCENARIO_CONTEXT_MISMATCH")
            supports.extend(e.support for e in (s.weight,s.noise_sd,s.incident_intercept))
            for terms in (s.score_terms,s.incident_terms):
                names=set()
                products=set()
                for term in terms:
                    keys=tuple(t.key for t in term.transforms)
                    if (term.name in names or any(k not in transforms for k in keys)
                            or len(set(keys))!=len(keys)
                            or len({transforms[k].factor.key for k in keys})!=len(keys)
                            or frozenset(keys) in products):
                        raise ValueError("DUPLICATE_OR_UNBOUND_TERM")
                    shared = {"rain_mm", "surface", "going", "distance_m", "wind_mps",
                              "weather_temp_c", "obstacle_count", "obstacle_profile"}
                    if terms is s.score_terms and all(transforms[k].factor.name in shared for k in keys):
                        raise ValueError("SHARED_SCORE_TERM")
                    names.add(term.name)
                    products.add(frozenset(keys))
                    supports.append(term.coefficient.support)
        train=self.training.cohort
        for support in supports:
            if support.context_sha256!=self.scope.sha256:
                raise ValueError("SUPPORT_CONTEXT_MISMATCH")
            if (support.quinte_races>train.quinte_races or support.ordinary_races>train.ordinary_races
                    or support.starts>train.starts or support.distinct_horses>train.distinct_horses
                    or support.races<self.support_policy.min_training_races
                    or support.starts<self.support_policy.min_training_starts
                    or support.distinct_horses<self.support_policy.min_distinct_horses):
                raise ValueError("INSUFFICIENT_OR_INCONSISTENT_SUPPORT")
        return self

    @property
    def sha256(self):
        return _sha(self)


class LearnedPreflight(Contract):
    schema_version: Literal["cpk5.ric-full.learned-preflight.v1"]="cpk5.ric-full.learned-preflight.v1"
    status: Literal["ABSTAIN"]="ABSTAIN"
    reasons: tuple[str,...]
    roster: tuple[PositiveNumber,...]
    missing_by_runner: tuple[tuple[PositiveNumber,tuple[str,...]],...]
    registry_sha256: Digest | None
    certified: Literal[False]=False


def _physical_domain_valid(name, value):
    """Reject impossible numeric input independently of learned support."""
    if type(value) not in (int, float):
        return False
    try:
        if not math.isfinite(value):
            return False
    except OverflowError:
        return False
    if name in {"age", "distance_m", "runner_distance_m", "weight_kg", "pace"}:
        return value > 0
    if name in {"recul_m", "rain_mm", "wind_mps", "gains_carriere_raw"}:
        return value >= 0
    if name == "incident_history":
        return 0 <= value <= 1
    if name in {"position", "stall", "autostart_line", "obstacle_count"}:
        return value >= 1 and value == int(value)
    # Temperature can be negative; indices need their own versioned semantics.
    return True


def preflight_learned(matrix: FactorMatrixV1, *, target: TargetBindingV1 | None,
                      registry: LearnedRegistryV1 | None,
                      expected_base_engine_sha: str | None) -> LearnedPreflight:
    """Validate structure, dependencies and context. Never predicts or authenticates."""
    matrix=parse_wire(matrix.model_dump_json(),expected="cpk5.factor-matrix.v1")
    roster=tuple(sorted(matrix.roster))
    reasons={"AUTHENTICATION_NOT_CONNECTED","LEARNED_EXECUTION_DISABLED"}
    missing={n:set() for n in roster}
    cells={(c.number,c.key):c for c in matrix.cells}
    if matrix.population!="QUINTE_PLUS":
        reasons.add("POPULATION_NOT_TARGET")
    if len(roster)<5:
        reasons.add("INSUFFICIENT_ROSTER")
    if target is None:
        reasons.add("NO_VERIFIED_TARGET_BINDING")
    else:
        target=TargetBindingV1.model_validate_json(target.model_dump_json())
        if target.population!="QUINTE_VERIFIED":
            reasons.add("POPULATION_NOT_TARGET")
        if ((target.race_id,target.cutoff,target.scheduled_start,target.matrix_sha256)
                !=(matrix.race_id,matrix.as_of,matrix.scheduled_start,matrix_digest(matrix))
                or tuple(sorted(r.number for r in target.roster))!=roster):
            reasons.add("TARGET_MATRIX_OR_ROSTER_MISMATCH")
        # Reject shared context values contradictory to the committed context.
        shared={"family":target.context.family,"track":target.context.track,
                "layout":target.context.layout,"surface":target.context.surface,
                "distance_m":target.context.distance_m}
        if target.context.start!="NOT_APPLICABLE":
            shared["start_mode"]=target.context.start
        if target.context.going_status=="OBSERVED":
            shared["going"]=target.context.going_code
        for c in matrix.cells:
            if c.status=="OBSERVED" and c.factor in shared and c.value!=shared[c.factor]:
                reasons.add("TARGET_CONTEXT_CELL_CONTRADICTION")
    if registry is None:
        reasons.add("NO_VERIFIED_EFFECT_REGISTRY")
    else:
        registry=LearnedRegistryV1.model_validate_json(registry.model_dump_json())
        if expected_base_engine_sha is None or registry.base_engine_sha!=expected_base_engine_sha:
            reasons.add("BASE_ENGINE_MISMATCH_OR_UNKNOWN")
        if registry.published_at>matrix.as_of:
            reasons.add("REGISTRY_AFTER_CUTOFF")
        if target is None or target.context!=registry.scope:
            reasons.add("NO_EXACT_CONTEXT_SUPPORT")
        if target is not None and (
                target.registry_sha256!=registry.sha256
                or target.artifact_content_sha256!=registry.artifact_content_sha256
                or target.base_engine_sha!=registry.base_engine_sha
                or target.training_receipt_manifest_sha256!=registry.training.receipt_manifest_sha256
                or target.calibration_artifact_sha256!=registry.calibration.artifact_sha256):
            reasons.add("TARGET_REGISTRY_ARTIFACT_BINDING_MISMATCH")
        proofs={(c.number,c.factor.key):c for c in target.cells} if target else {}
        ids={r.number:r.horse_id for r in target.roster} if target else {}
        analogues={a.horse_id:a for a in target.analogues} if target else {}
        # Necessary sporting foundations, not learned effects. Unknown does
        # not become zero or a proxy drawn from another context.
        essentials={"normalized_class","course_fit","pace","runner_distance_m"}
        family=registry.scope.family
        essentials.update({"PLAT":{"weight_kg","stall"},
                           "HAIES":{"weight_kg","obstacle_profile"},
                           "STEEPLE_CHASE":{"weight_kg","obstacle_profile"},
                           "ATTELE_VOLTE":{"shoeing","recul_m","gains_carriere_raw"},
                           "ATTELE_AUTOSTART":{"shoeing","position","autostart_line","gains_carriere_raw"}}[family])
        required={t.factor.key:t.factor for t in registry.transformations}
        for name in essentials:
            required.setdefault((name,1),FactorRef(name=name,version=1,unit=FAMILY_FACTORS[family][name][1]))
        for n in roster:
            for key,ref in required.items():
                c=cells.get((n,key))
                proof=proofs.get((n,key))
                if c is None or c.status!="OBSERVED":
                    missing[n].add(f"{ref.name}:MISSING")
                    reasons.add("REQUIRED_FACTOR_MISSING")
                    continue
                observed_type=FAMILY_FACTORS[family][ref.name][0]
                correct_type=(type(c.value) in (int,float) if observed_type=="NUMBER" else
                              isinstance(c.value,str))
                if (not correct_type or proof is None or proof.factor!=ref or proof.source!=c.source
                        or proof.value_sha256!=_sha(c.value) or not _before(c.source,matrix.as_of)):
                    missing[n].add(f"{ref.name}:UNVERIFIED")
                    reasons.add("FACTOR_VALUE_UNIT_OR_PROOF_MISMATCH")
                    continue
                if observed_type == "NUMBER" and not _physical_domain_valid(ref.name, c.value):
                    missing[n].add(f"{ref.name}:PHYSICAL_DOMAIN_INVALID")
                    reasons.add("FACTOR_PHYSICAL_DOMAIN_INVALID")
                    continue
                for t in registry.transformations:
                    if t.factor.key!=key:
                        continue
                    out_of_support=(c.value not in t.supported_categories
                                    if t.kind=="CATEGORY_INDICATOR" else
                                    not t.numeric_min<=c.value<=t.numeric_max)
                    if out_of_support:
                        missing[n].add(f"{ref.name}:OUT_OF_LEARNED_SUPPORT")
                        reasons.add("FACTOR_OUT_OF_LEARNED_SUPPORT")
            # A regularity proxy is not adaptation. Need actual prior exact
            # comparables, with identities and counterexamples kept separately.
            a=analogues.get(ids.get(n))
            if (a is None or not a.selected or a.outcomes_consulted_at>matrix.as_of
                    or any(x.context_sha256!=registry.scope.sha256
                           or x.available_at>=matrix.as_of or x.event_at>=matrix.as_of
                           or date.fromisoformat(x.race_id.split("/")[0])>=matrix.scheduled_start.date()
                           for x in a.selected)):
                missing[n].add("course_fit:NO_VERIFIED_COMPARABLE")
                reasons.add("NO_EXACT_PRIOR_COMPARABLES")
    for c in matrix.cells:
        if c.status=="MISSING":
            missing[c.number].add(f"{c.factor}:{c.missing_reason}")
    return LearnedPreflight(reasons=tuple(sorted(reasons)),roster=roster,
                            missing_by_runner=tuple((n,tuple(sorted(missing[n]))) for n in roster),
                            registry_sha256=registry.sha256 if registry else None)


def descriptive_gap_profile(offsets: tuple[float,...]) -> tuple[float,...]:
    """#50 counterexample: preserve the entire consecutive-gap profile.

    No threshold, IAG class, scenario probability, or learned coefficient.
    Source/units are the caller's responsibility; tests use fictitious vectors.
    """
    if len(offsets)<2 or any(not math.isfinite(x) for x in offsets):
        raise ValueError("INVALID_OFFSETS")
    if any(a>b for a,b in zip(offsets,offsets[1:])):
        raise ValueError("UNORDERED_OFFSETS")
    return tuple(b-a for a,b in zip(offsets,offsets[1:]))


def parse_learned_wire(payload: str, *, expected: str):
    """Explicit version dispatch and duplicate-key rejection, no migration."""
    known={"cpk5.ric-full.target-binding.v1":TargetBindingV1,
           "cpk5.ric-full.learned-registry.v1":LearnedRegistryV1,
           "cpk5.ric-full.learned-preflight.v1":LearnedPreflight}
    def unique(pairs):
        result={}
        for k,v in pairs:
            if k in result:
                raise ValueError("DUPLICATE_JSON_KEY")
            result[k]=v
        return result
    data=json.loads(payload,object_pairs_hook=unique)
    if not isinstance(data,dict) or expected not in known or data.get("schema_version")!=expected:
        raise ValueError("LEARNED_CONTRACT_VERSION_MISMATCH")
    return known[expected].model_validate_json(payload)
