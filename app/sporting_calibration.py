"""Apprentissage hors API, à partir de snapshots pré-course archivés et revus.

Le stockage et la vérification d'authenticité PMU restent à brancher. Les
références ne constituent pas, à elles seules, une preuve d'authenticité.
Aucun état persistant de production n'est modifié par ce module.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import datetime

from app.sporting_engine import (GAMMA_INITIAL, TEMPERATURE, MODEL_VERSION,
                                 SportingRace, score_runners, snapshot_digest)
from app.sporting_math import (Runner, bayes_update, gaussian_grid_prior,
                               predict_mixture, optimize_ef, brier)

GRID = tuple(i / 50 for i in range(71))


@dataclass(frozen=True)
class FrozenRace:
    race_id: str
    snapshot_sha256: str
    snapshot_reference: str
    archive_review_reference: str
    captured_at: datetime
    scheduled_start: datetime
    runners: tuple[Runner, ...]
    model_version: str = MODEL_VERSION


@dataclass(frozen=True)
class Calibration:
    posterior: tuple[float, ...]
    processed: tuple[str, ...] = ()
    last_result_at: datetime | None = None
    model_version: str = MODEL_VERSION


def initial_state() -> Calibration:
    return Calibration(tuple(gaussian_grid_prior(GRID, GAMMA_INITIAL, .25)))


def freeze_for_offline_review(race: SportingRace, archive_review_reference: str) -> FrozenRace:
    """Appel réservé à une revue d'archives PMU indépendantes du résultat.

    archive_review_reference identifie la vérification humaine/externe
    réalisée; elle n'est PAS vérifiée par ce module.
    """
    if (race.source != "PMU" or race.snapshot_kind != "PRE_RACE_DECLARED"
            or not archive_review_reference.strip()):
        raise ValueError("Archive PMU pré-course revue obligatoire; rétrospective interdite.")
    if any(r.reconstructed_music for r in race.runners):
        raise ValueError("Reconstruction exclue de l'apprentissage initial.")
    rows, runners = score_runners(race)
    if len(rows) != len(runners):
        raise ValueError("Snapshot sportif incomplet.")
    return FrozenRace(race.race_id, snapshot_digest(race), race.snapshot_reference,
                      archive_review_reference, race.captured_at, race.scheduled_start, tuple(runners))


def predict_frozen(state: Calibration, race: FrozenRace) -> dict:
    if state.model_version != race.model_version or race.model_version != MODEL_VERSION:
        raise ValueError("Versions de modèle incompatibles.")
    if race.race_id in state.processed or (
            state.last_result_at is not None and state.last_result_at >= race.captured_at):
        raise ValueError("Fuite temporelle possible: état non antérieur au snapshot.")
    if len(state.posterior) != len(GRID) or any(
            not math.isfinite(p) or p < 0 for p in state.posterior
    ) or abs(sum(state.posterior) - 1) > 1e-8:
        raise ValueError("État de calibration invalide.")
    if race.captured_at.utcoffset() is None or race.scheduled_start.utcoffset() is None or race.captured_at >= race.scheduled_start:
        raise ValueError("Horodatage pré-course invalide.")
    if not race.archive_review_reference.strip() or not race.snapshot_reference.strip():
        raise ValueError("Références d'archive et de revue obligatoires.")
    d = predict_mixture(race.runners, GRID, state.posterior, temperature=TEMPERATURE)
    d["free_top5"] = sorted(d["p5"], key=lambda n: (-d["p5"][n], n))[:5]
    d["selection_ef"] = optimize_ef(race.runners, d["p5"], 2 if any(r.handicap_m for r in race.runners) else 0)
    return d


def observe_official_result(state: Calibration, race: FrozenRace, actual_top5: list[int],
                            result_at: datetime, official_reference: str) -> tuple[Calibration, dict]:
    """Évalue AVANT de mettre le posterior à jour; résultats strictement chronologiques.

    Ne pas appeler pour ex æquo non résolus, non-partants post-snapshot, ou
    arrivée non définitive. Rapprochement avec PMU à implémenter en amont.
    """
    if (result_at.utcoffset() is None or result_at <= race.scheduled_start
            or not official_reference.strip() or len(actual_top5) != 5):
        raise ValueError("Arrivée officielle et horodatage post-course requis.")
    prediction = predict_frozen(state, race)
    score = brier(prediction["p5"], actual_top5)
    updated = bayes_update(race.runners, GRID, state.posterior, actual_top5,
                           temperature=TEMPERATURE)
    metrics = {
        "race_id": race.race_id, "snapshot_sha256": race.snapshot_sha256,
        "result_reference": official_reference, "actual_top5": list(actual_top5),
        "brier_before_update": score,
        "uniform_brier": brier({r.number: 5/len(race.runners) for r in race.runners}, actual_top5),
        "free_hits": len(set(prediction["free_top5"]) & set(actual_top5)),
        "ef_hits": (len(set(prediction["selection_ef"]["priority"]) & set(actual_top5))
                    if prediction["selection_ef"]["status"] == "OK" else None),
        "prediction_before_update": prediction,
        "gamma_updated": updated["updated"],
        "gamma_prior_mean": sum(g*p for g,p in zip(GRID,state.posterior)),
        "gamma_posterior_mean": sum(g*p for g,p in zip(GRID,updated["posterior"])),
    }
    return replace(state, posterior=tuple(updated["posterior"]),
                   processed=state.processed + (race.race_id,),
                   last_result_at=result_at), metrics
