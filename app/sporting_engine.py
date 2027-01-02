"""Moteur V2 expérimental, trot attelé, indépendant des marchés.

Les notes qualitatives et preuves sont des entrées déclarées, pas des
statistiques calculées par le PMU. Aucun champ de marché n'est accepté.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.sporting_math import Runner, pl_distribution, optimize_ef

MODEL_VERSION = "cpk5-sporting-v2-experimental.1"
TEMPERATURE = 18.0
GAMMA_INITIAL = (0.20 * 12 / 0.97) / TEMPERATURE
MIN_RUNS = 5
FORM_WEIGHTS = (5, 4, 3, 2, 1)
INCIDENTS = frozenset("DAG")
RANK_POINTS = {1: 100, 2: 90, 3: 80, 4: 70, 5: 60, 6: 40, 7: 30, 8: 20, 9: 10}
TOKEN = re.compile(r"\((?:\d{2}|\d{4})\)|(?:\d{1,2}|[DAG])[am]", re.I)


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(StrictInput):
    """Référence à une donnée pré-course; l'API ne vérifie pas son authenticité."""
    reference: str = Field(min_length=1, max_length=500, pattern=r"\S")
    observed_at: datetime

    @model_validator(mode="after")
    def timezone_required(self):
        if self.observed_at.utcoffset() is None:
            raise ValueError("Horodatage avec fuseau obligatoire.")
        return self


class Assessment(Evidence):
    score: float = Field(ge=0, le=100, allow_inf_nan=False)
    explanation: str = Field(min_length=1, max_length=1000, pattern=r"\S")


class SportingRunner(StrictInput):
    number: int = Field(gt=0, strict=True)
    name: str = Field(min_length=1, max_length=200, pattern=r"\S")
    handicap_m: Literal[0, 25, 50] | None = None
    music: str | None = Field(default=None, max_length=300)
    class_assessment: Assessment | None = None
    course_fit: Assessment | None = None
    shoeing_assessment: Assessment | None = None
    # Meilleures performances historiques et reprise documentée, hors cote.
    prior_significant: Evidence | None = None
    recovery: Evidence | None = None
    availability: Literal["confirmed_ready", "long_layoff_no_prep", "unknown"] = "unknown"
    availability_evidence: Evidence | None = None
    # Musique reconstruite, strictement antérieure, revue séparément.
    reconstructed_music: str | None = Field(default=None, max_length=300)
    reconstruction_evidence: Evidence | None = None

    @model_validator(mode="after")
    def evidence_pairs(self):
        if (self.availability != "unknown") != (self.availability_evidence is not None):
            raise ValueError("Disponibilité et preuve doivent être fournies ensemble.")
        if bool(self.reconstructed_music) != (self.reconstruction_evidence is not None):
            raise ValueError("Reconstruction et preuve doivent être fournies ensemble.")
        return self


class SportingRace(StrictInput):
    race_id: str = Field(min_length=1, max_length=100, pattern=r"\S")
    discipline: Literal["ATTELE"]
    source: Literal["PMU", "USER_SUPPLIED"]
    snapshot_kind: Literal["PRE_RACE_DECLARED", "RETROSPECTIVE"]
    snapshot_reference: str = Field(min_length=1, max_length=500, pattern=r"\S")
    captured_at: datetime
    scheduled_start: datetime
    runners: list[SportingRunner] = Field(min_length=5, max_length=22)

    @model_validator(mode="after")
    def validate_snapshot(self):
        if self.captured_at.utcoffset() is None or self.scheduled_start.utcoffset() is None:
            raise ValueError("Horodatages avec fuseau obligatoires.")
        if self.snapshot_kind == "PRE_RACE_DECLARED" and self.captured_at >= self.scheduled_start:
            raise ValueError("Snapshot pré-course capturé après ou au départ.")
        if len({r.number for r in self.runners}) != len(self.runners):
            raise ValueError("Numéros en double.")
        for r in self.runners:
            for x in (r.class_assessment, r.course_fit, r.shoeing_assessment, r.prior_significant,
                      r.recovery, r.availability_evidence, r.reconstruction_evidence):
                if x and (x.observed_at >= self.scheduled_start or x.observed_at > self.captured_at):
                    raise ValueError(f"Preuve du n°{r.number} postérieure au snapshot/départ.")
        if all(r.handicap_m is not None for r in self.runners) and not any(r.handicap_m == 0 for r in self.runners):
            raise ValueError("Le premier échelon doit être spécifié relativement à 0 m.")
        return self


def music_diagnostic(music: object) -> dict:
    """Explain abstention without changing the threshold or inferring results."""
    if music is None or (isinstance(music, str) and not music.strip()):
        return {"status": "ABSENT", "attele_runs": None, "required": MIN_RUNS}
    if not isinstance(music, str):
        return {"status": "INVALID_FORMAT", "attele_runs": None, "required": MIN_RUNS}
    compact = re.sub(r"\s+", "", music)
    tokens = TOKEN.findall(compact)
    if "".join(tokens).lower() != compact.lower():
        return {"status": "INVALID_FORMAT", "attele_runs": None, "required": MIN_RUNS}
    runs = [t[:-1].upper() for t in tokens if t[-1].lower() == "a"]
    return {"status": "SUFFICIENT" if len(runs) >= MIN_RUNS else "INSUFFICIENT_ATTELE",
            "attele_runs": len(runs), "required": MIN_RUNS}


def music_features(music: str | None) -> dict | None:
    """Musique attestée: les courses montées n'entrent pas dans l'échantillon attelé."""
    if music_diagnostic(music)["status"] != "SUFFICIENT":
        return None
    tokens = TOKEN.findall(re.sub(r"\s+", "", music))
    runs = [t[:-1].upper() for t in tokens if t[-1].lower() == "a"]
    def points(t):
        return RANK_POINTS.get(int(t), 0) if t.isdigit() else 0
    recent = runs[:5]
    top5 = sum(t.isdigit() and 1 <= int(t) <= 5 for t in runs) / len(runs)
    reliability = sum(t not in INCIDENTS for t in runs) / len(runs)
    form = sum(w * points(t) for w, t in zip(FORM_WEIGHTS, recent)) / sum(FORM_WEIGHTS)
    # Repli récent vs historique (seuil exploratoire); exige 2 courses plus anciennes.
    recent_decline = len(runs) >= 5 and (
        sum(points(t) for t in runs[:3]) / 3 + 15
        <= sum(points(t) for t in runs[3:]) / len(runs[3:])
    )
    return dict(starts=len(runs), top5_rate=top5, reliability=reliability,
                form=form, recent_decline=recent_decline)


def snapshot_digest(race: SportingRace) -> str:
    data = race.model_dump(mode="json")
    data["runners"] = sorted(data["runners"], key=lambda r: r["number"])
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def score_runners(race: SportingRace):
    """Ne compare pas des chevaux notés sur des sous-ensembles différents."""
    rows, math_runners = [], []
    for r in sorted(race.runners, key=lambda r: r.number):
        m = music_features(r.music)
        missing = []
        if m is None:
            missing.append("musique_attelé_insuffisante_ou_invalide")
        for field in ("handicap_m", "class_assessment", "course_fit", "shoeing_assessment"):
            if getattr(r, field) is None:
                missing.append(field)
        reconstructed = music_features(r.reconstructed_music) if r.reconstructed_music else None
        if r.reconstructed_music and reconstructed is None:
            missing.append("reconstruction_insuffisante_ou_invalide")
        form = m["form"] if m else None
        if m and reconstructed:
            form = .5 * (form + reconstructed["form"])
        E = bool(m and r.prior_significant and r.recovery and m["recent_decline"]
                 and m["reliability"] >= .5 and r.availability != "long_layoff_no_prep")
        F = bool(m and m["top5_rate"] >= .5 and m["reliability"] >= .75
                 and r.availability == "confirmed_ready")
        score = None
        if not missing:
            # 97 points de pondération (entourage indisponible): ramenés à 100.
            # N'utilise pas les gains bruts comme bonus automatique.
            score = (.32*r.class_assessment.score + .20*form
                     + .10*(100*m["top5_rate"]) + .20*r.course_fit.score
                     + .10*(100*m["reliability"]) + .05*r.shoeing_assessment.score) / .97
            math_runners.append(Runner(r.number, score, r.handicap_m, E, F))
        rows.append(dict(number=r.number, name=r.name, handicap_m=r.handicap_m,
                         features=m, form_used=form, source_form="mixed_50_50" if reconstructed else "raw",
                         score=score, E=E, F=F, availability=r.availability, missing=missing,
                         p5_model=None, p5_market=None, CPK5=None))
    return rows, math_runners


def analyze_sporting(race: SportingRace) -> dict:
    rows, runners = score_runners(race)
    result = dict(model_version=MODEL_VERSION, race_id=race.race_id,
                  snapshot_kind=race.snapshot_kind, source=race.source,
                  snapshot_sha256=snapshot_digest(race), provenance_verified=False,
                  gamma=GAMMA_INITIAL, temperature=TEMPERATURE,
                  market_policy="EXCLUDED", status="EXPERIMENTAL", runners=rows)
    if len(runners) != len(rows):
        return dict(result, status="ABSTENTION", reason="Données sportives incomparables ou manquantes.",
                    free_top5=None, selection_ef={"status": "ABSTENTION"})
    d = pl_distribution(runners, GAMMA_INITIAL, temperature=TEMPERATURE)
    p5 = d["p5"]
    for row in rows:
        row["p5_model"] = p5[row["number"]]
    free = sorted(p5, key=lambda n: (-p5[n], n))[:5]
    min_front = 2 if any(r.handicap_m > 0 for r in runners) else 0
    return dict(result, free_top5=free, expected_front=d["expected_front"],
                front_count_distribution=d["front_count"],
                selection_ef=optimize_ef(runners, p5, min_front),
                experimental_min_front=min_front)
