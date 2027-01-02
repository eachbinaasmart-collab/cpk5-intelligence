"""Private V1 contracts for extension modules. No I/O, model fit or submission.

This is a research boundary, not the production API or a D1 authenticator.
Callers must authenticate sources and commitments before using these contracts.
"""
from __future__ import annotations

import math
import json
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


Identifier = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]*$")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
RaceId = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}/R[1-9]\d*/C[1-9]\d*$")]
PositiveNumber = Annotated[int, Field(gt=0)]
Version = Annotated[int, Field(gt=0)]


def _aware(*times: datetime) -> None:
    if any(t.utcoffset() is None for t in times):
        raise ValueError("Timezone-aware timestamps required")


class Provenance(Contract):
    provider: Identifier
    provider_version: Version
    kind: Literal["D1_VERIFIED_PRE_RACE", "OFFICIAL_PUBLIC_RETROSPECTIVE", "SYNTHETIC_TEST"]
    reference: Annotated[str, Field(min_length=1, max_length=256)]
    payload_sha256: Digest
    available_at: datetime
    captured_at: datetime

    @model_validator(mode="after")
    def chronology(self):
        _aware(self.available_at, self.captured_at)
        if self.available_at > self.captured_at:
            raise ValueError("Availability cannot follow capture")
        return self


class FactorSpec(Contract):
    name: Identifier
    version: Version
    value_type: Literal["NUMBER", "CATEGORY", "BOOLEAN"]
    # Sports-only registry. The registration policy must still review semantics.
    domain: Literal["SPORTING"] = "SPORTING"

    @property
    def key(self):
        return (self.name, self.version)


class FactorCell(Contract):
    number: PositiveNumber
    factor: Identifier
    factor_version: Version
    status: Literal["OBSERVED", "MISSING"]
    value: bool | int | float | str | None = None
    source: Provenance | None = None
    missing_reason: Literal["NOT_PROVIDED", "SOURCE_UNAVAILABLE", "NOT_APPLICABLE",
                            "UNVERIFIED", "POST_CUTOFF", "INVALID_FORMAT"] | None = None

    @property
    def key(self):
        return (self.factor, self.factor_version)

    @model_validator(mode="after")
    def consistent(self):
        if self.status == "OBSERVED":
            if self.value is None or self.source is None or self.missing_reason is not None:
                raise ValueError("Observed factor requires value and provenance")
            if type(self.value) is float and not math.isfinite(self.value):
                raise ValueError("Non-finite sporting value")
            if isinstance(self.value, str) and not self.value.strip():
                raise ValueError("Empty category")
        elif self.value is not None or self.missing_reason is None or self.source is not None:
            raise ValueError("Missing factor must have reason, no value or used source")
        return self


class SourceBatchV1(Contract):
    race_id: RaceId
    schema_version: Literal["cpk5.source-batch.v1"] = "cpk5.source-batch.v1"
    provider: Identifier
    provider_version: Version
    cells: tuple[FactorCell, ...]

    @model_validator(mode="after")
    def consistent(self):
        for cell in self.cells:
            if cell.source and (cell.source.provider, cell.source.provider_version) != (
                self.provider, self.provider_version
            ):
                raise ValueError("Source provenance disagrees with adapter")
        return self


class FactorMatrixV1(Contract):
    schema_version: Literal["cpk5.factor-matrix.v1"] = "cpk5.factor-matrix.v1"
    mode: Literal["RESEARCH"] = "RESEARCH"
    race_id: RaceId
    as_of: datetime
    scheduled_start: datetime
    population: Literal["QUINTE_PLUS", "ORDINARY"]
    roster: tuple[PositiveNumber, ...]
    specs: tuple[FactorSpec, ...]
    cells: tuple[FactorCell, ...]

    @model_validator(mode="after")
    def invariants(self):
        date.fromisoformat(self.race_id.split("/",1)[0])
        _aware(self.as_of, self.scheduled_start)
        if self.as_of >= self.scheduled_start:
            raise ValueError("Pre-race cutoff must precede scheduled start")
        if not self.roster or len(set(self.roster)) != len(self.roster):
            raise ValueError("Invalid roster")
        specs = {s.key: s for s in self.specs}
        if not specs or len(specs) != len(self.specs):
            raise ValueError("Duplicate or empty factor definition")
        expected = {(n, k) for n in self.roster for k in specs}
        seen = set()
        for cell in self.cells:
            identity = (cell.number, cell.key)
            if identity not in expected or identity in seen:
                raise ValueError("Duplicate or unregistered factor cell")
            seen.add(identity)
            if cell.status == "OBSERVED":
                assert cell.source is not None
                if max(cell.source.captured_at, cell.source.available_at) > self.as_of:
                    raise ValueError("Post-cutoff evidence cannot be used")
                # bool is not a number here, despite bool being an int subclass.
                types = {"NUMBER": (int, float), "CATEGORY": (str,), "BOOLEAN": (bool,)}
                if type(cell.value) not in types[specs[cell.key].value_type]:
                    raise ValueError("Factor value type mismatch")
        if seen != expected:
            raise ValueError("Incomplete factor matrix: explicit missing cells required")
        return self


def build_factor_matrix(*, race_id: str, as_of: datetime, scheduled_start: datetime,
                        population: str, roster: tuple[int, ...],
                        specs: tuple[FactorSpec, ...],
                        batches: tuple[SourceBatchV1, ...]) -> FactorMatrixV1:
    """Compose adapters without changing the core for new registered factors.

    Input batches must be trusted adapter outputs, not arbitrary external JSON.
    Never select silently between competing observations. Unknown rows/cells
    are rejected; omitted known cells become explicitly missing, never zero.
    """
    cells = {}
    for batch in batches:
        if batch.race_id != race_id:
            raise ValueError("Source batch targets another race")
        for cell in batch.cells:
            key = (cell.number, cell.key)
            if key in cells:
                raise ValueError("Multiple adapter observations for a cell")
            cells[key] = cell
    for number in roster:
        for spec in specs:
            key = (number, spec.key)
            if key not in cells:
                cells[key] = FactorCell(number=number, factor=spec.name,
                                        factor_version=spec.version, status="MISSING",
                                        missing_reason="NOT_PROVIDED")
    ordered = tuple(cells[k] for k in sorted(cells))
    return FactorMatrixV1(race_id=race_id, as_of=as_of, scheduled_start=scheduled_start,
                          population=population, roster=roster, specs=specs, cells=ordered)


class ResearchSelectionV1(Contract):
    schema_version: Literal["cpk5.research-selection.v1"] = "cpk5.research-selection.v1"
    race_id: RaceId
    population: Literal["QUINTE_PLUS"] = "QUINTE_PLUS"
    status: Literal["RESEARCH_CANDIDATE", "ABSTAIN"]
    forecast_sha256: Digest
    model_version: Identifier
    roster: tuple[PositiveNumber, ...]
    numbers: tuple[PositiveNumber, ...]

    @model_validator(mode="after")
    def validate_selection(self):
        date.fromisoformat(self.race_id.split("/",1)[0])
        if not self.roster or len(set(self.roster)) != len(self.roster):
            raise ValueError("Invalid roster")
        if self.status == "ABSTAIN":
            if self.numbers:
                raise ValueError("An abstention cannot contain selection")
        elif not 1 <= len(self.numbers) <= 5:
            raise ValueError("At most five distinct research candidates")
        if len(set(self.numbers)) != len(self.numbers) or not set(self.numbers) <= set(self.roster):
            raise ValueError("Invalid candidate numbers")
        return self


class ManualPreviewV1(Contract):
    """Local research preview. No submission, account, amount or payment fields."""
    schema_version: Literal["cpk5.manual-preview.v1"] = "cpk5.manual-preview.v1"
    status: Literal["MANUAL_REVIEW_REQUIRED"] = "MANUAL_REVIEW_REQUIRED"
    submission_supported: Literal[False] = False
    selection: ResearchSelectionV1

    @model_validator(mode="after")
    def not_abstention(self):
        if self.selection.status != "RESEARCH_CANDIDATE":
            raise ValueError("Cannot prepare a preview from an abstention")
        return self


def prepare_manual_preview(selection: ResearchSelectionV1) -> ManualPreviewV1:
    """Pure, non-networking formatting boundary, no financial action."""
    return ManualPreviewV1(selection=selection)


def parse_wire(payload: str, *, expected: str) -> Contract:
    """Explicit version dispatch for future API/Android consumers.

    A missing or unknown version never becomes a V1 payload implicitly.
    No automatic downgrade or semantic migration is provided.
    """
    known = {
        "cpk5.source-batch.v1": SourceBatchV1,
        "cpk5.factor-matrix.v1": FactorMatrixV1,
        "cpk5.research-selection.v1": ResearchSelectionV1,
        "cpk5.manual-preview.v1": ManualPreviewV1,
    }

    def unique(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError("Duplicate JSON key")
            out[k] = v
        return out

    raw = json.loads(payload, object_pairs_hook=unique)
    if not isinstance(raw, dict) or expected not in known or raw.get("schema_version") != expected:
        raise ValueError("Missing, incompatible or unknown contract version")
    return known[expected].model_validate_json(payload)
