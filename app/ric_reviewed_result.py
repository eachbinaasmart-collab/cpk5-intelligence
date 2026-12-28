"""Conservative reconciliation of manually reviewed public result sources.

Separate rank, finish without rank, explicit sporting incident, non-starter,
and unknown. This offline research path does not alter the PMU journal or
authenticate provider data. Row identities must already be matched by review.
"""
from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.ric_label_holdout import Number
from app.ric_risk import Strict

Status = Literal["RANKED", "UNPLACED", "FINISHED_UNRANKED", "UNKNOWN",
                 "INCIDENT", "NONSTARTER"]
Incident = Literal["FALL", "PULLED_UP", "UNSEATED", "DISQUALIFIED_RACE_DAY",
                   "OTHER_CONFIRMED_SPORTING"]


class Observation(Strict):
    number: Number
    status: Status
    rank: Number | None = None
    incident: Incident | None = None

    @model_validator(mode="after")
    def check_evidence(self):
        if (self.status == "RANKED") != (self.rank is not None):
            raise ValueError("Rank must be explicit; 0 or missing is not an incident.")
        if (self.status == "INCIDENT") != (self.incident is not None):
            raise ValueError("An incident needs an explicit sporting cause.")
        return self


class ReviewedSource(Strict):
    race_id: str = Field(min_length=1)
    source_ref: str = Field(min_length=10)
    actual_starters: Number
    observations: list[Observation] = Field(min_length=1, max_length=60)

    @model_validator(mode="after")
    def check_rows(self):
        if len({r.number for r in self.observations}) != len(self.observations):
            raise ValueError("Duplicate source number.")
        if self.actual_starters > len(self.observations):
            raise ValueError("Starter count exceeds reviewed roster.")
        if not self.source_ref.strip():
            raise ValueError("Missing provenance.")
        return self


class ReviewedRace(Strict):
    sources: list[ReviewedSource] = Field(min_length=2, max_length=5)

    @model_validator(mode="after")
    def check_sources(self):
        a = self.sources[0]
        # Each source is normalized by a human reviewer to the SAME
        # program-number roster; this includes NP placeholders if needed.
        ids = {r.number for r in a.observations}
        if (len({s.source_ref for s in self.sources}) != len(self.sources)
                or any(s.race_id != a.race_id or s.actual_starters != a.actual_starters
                       or {r.number for r in s.observations} != ids for s in self.sources)):
            raise ValueError("Sources must be distinct and cover the same race and roster.")
        return self


def reconcile_reviewed_result(race: ReviewedRace):
    a = race.sources[0]
    mappings = [{r.number:r for r in s.observations} for s in race.sources]
    merged = []
    for n in sorted(mappings[0]):
        rows = [m[n] for m in mappings]
        ranks = {r.rank for r in rows if r.rank is not None}
        incidents = {r.incident for r in rows if r.incident is not None}
        statuses = {r.status for r in rows}
        finish = bool(statuses & {"RANKED", "UNPLACED", "FINISHED_UNRANKED"})
        explicit_np = "NONSTARTER" in statuses
        if (len(ranks)>1 or len(incidents)>1 or sum((finish,bool(incidents),explicit_np))>1):
            raise ValueError(f"Contradictory evidence for runner {n}.")
        if ranks:
            status,rank,incident = "RANKED",next(iter(ranks)),None
        elif incidents:
            status,rank,incident = "INCIDENT",None,next(iter(incidents))
        elif explicit_np:
            status,rank,incident = "NONSTARTER",None,None
        elif finish:
            status,rank,incident = ("UNPLACED" if "UNPLACED" in statuses else "FINISHED_UNRANKED"),None,None
        else:
            status,rank,incident = "UNKNOWN",None,None
        merged.append({"number":n,"status":status,"rank":rank,"incident":incident,
                       "sources":[{"source_ref":s.source_ref,"status":r.status,"rank":r.rank}
                                  for s,r in zip(race.sources,rows)]})
    counts = {s:sum(r["status"]==s for r in merged) for s in
              ("RANKED","UNPLACED","FINISHED_UNRANKED","INCIDENT","NONSTARTER","UNKNOWN")}
    finished = counts["RANKED"]+counts["UNPLACED"]+counts["FINISHED_UNRANKED"]
    known_starts = finished+counts["INCIDENT"]
    if not known_starts <= a.actual_starters <= known_starts+counts["UNKNOWN"]:
        raise ValueError("Actual starter count conflicts with resolved statuses.")
    ranks = sorted(r["rank"] for r in merged if r["rank"] is not None)
    # The strict research label format does not support ties yet.
    if len(set(ranks)) != len(ranks) or any(r > a.actual_starters for r in ranks):
        raise ValueError("Tied or impossible ranking; review separately.")
    q_ready = counts["UNKNOWN"]==0 and known_starts==a.actual_starters
    if q_ready and any(r > finished for r in ranks):
        raise ValueError("Rank exceeds number of finishers.")
    p5_ready = q_ready and ranks == list(range(1,finished+1))
    return {"race_id":a.race_id,"actual_starters":a.actual_starters,
            "status_counts":counts,"q_labels_eligible":q_ready,"full_rank_labels_eligible":p5_ready,
            "confirmed_nonclassified":counts["INCIDENT"],
            "nonclassified":counts["INCIDENT"] if q_ready else None,
            "observed_q_rate":counts["INCIDENT"]/a.actual_starters if q_ready else None,
            "labels":[{"number":r["number"],"rank":r["rank"]} for r in merged
                      if r["status"]!="NONSTARTER"] if p5_ready else None,
            "rows":merged,
            "trust_boundary":"MANUALLY_REVIEWED_PUBLIC_RESULTS_NOT_AUTHENTICATED",
            "promotion":"NONE"}
