
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.pmu_routes import router as pmu_router
from app.sporting_v2_routes import router as sporting_v2_router
from app.ric_routes import router as ric_router


app = FastAPI(title="CPK5 Intelligence", version="1.0.0")
app.include_router(pmu_router)
app.include_router(sporting_v2_router)
app.include_router(ric_router)

DB_PATH = os.getenv("CPK5_DB_PATH", "/tmp/cpk5.sqlite3")
ROOT = Path(__file__).resolve().parent.parent


class Runner(BaseModel):
    number: int = Field(gt=0, strict=True)
    name: str = Field(min_length=1, pattern=r"\S")
    odds: float | None = Field(default=None, gt=1, allow_inf_nan=False)
    class_fit: float = Field(ge=0, le=100, allow_inf_nan=False)
    form: float = Field(ge=0, le=100, allow_inf_nan=False)
    consistency: float = Field(ge=0, le=100, allow_inf_nan=False)
    distance_fit: float = Field(ge=0, le=100, allow_inf_nan=False)
    jockey_top5: float = Field(ge=0, le=100, allow_inf_nan=False)
    trainer_top5: float = Field(ge=0, le=100, allow_inf_nan=False)
    reliability: float = Field(ge=0, le=100, allow_inf_nan=False)
    group1: float = Field(ge=0, le=100, allow_inf_nan=False)


class RaceInput(BaseModel):
    race_name: str = "Course sans nom"
    country: str = "FR"
    discipline: str = "plat"
    seed: int = Field(default=42, ge=0, le=4294967295)
    simulations: int = Field(default=20000, ge=1000, le=200000)
    runners: list[Runner] = Field(min_length=2, max_length=100)


def init_db():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS analyses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                race_name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload TEXT NOT NULL
            )
        """)


def sport_score(r):
    return (
        0.20 * r.class_fit
        + 0.20 * r.form
        + 0.15 * r.consistency
        + 0.12 * r.distance_fit
        + 0.10 * r.jockey_top5
        + 0.08 * r.trainer_top5
        + 0.10 * r.reliability
        + 0.05 * r.group1
    )


def top5_probabilities(weights, simulations, rng):
    weights = np.asarray(weights, dtype=float)
    weights = np.maximum(weights, 1e-9)
    counts = np.zeros(len(weights), dtype=np.int64)

    # Simulation Plackett-Luce par course complète.
    for start in range(0, simulations, 2000):
        batch = min(2000, simulations - start)
        u = np.clip(rng.random((batch, len(weights))), 1e-12, 1)
        keys = -np.log(u) / weights
        order = np.argsort(keys, axis=1)
        top = order[:, :min(5, len(weights))]
        counts += np.bincount(top.ravel(), minlength=len(weights))

    # Sous Plackett-Luce, des poids identiques sont échangeables.
    probabilities = counts / simulations * 100
    for weight in np.unique(weights):
        mask = weights == weight
        probabilities[mask] = probabilities[mask].mean()
    return probabilities


def reading(cpk):
    if cpk is None:
        return "Marché indisponible"
    if cpk >= 1.50:
        return "GROSSE VALUE"
    if cpk >= 1.20:
        return "VALUE"
    if cpk >= 1.05:
        return "Légère value"
    if cpk >= 0.90:
        return "Marché proche"
    return "Marché cher"


@app.on_event("startup")
def startup():
    init_db()


@app.get("/")
def home():
    return FileResponse(ROOT / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "CPK5 Intelligence", "version": "1.0.0"}


@app.post("/api/analyze")
def analyze(race: RaceInput):
    runners = sorted(race.runners, key=lambda runner: runner.number)
    features = set(Runner.model_fields) - {"number", "name", "odds"}
    missing = {r.number: sorted(features - r.model_fields_set) for r in runners}
    complete = not any(missing.values())
    numbers = [r.number for r in runners]
    if len(numbers) != len(set(numbers)):
        raise HTTPException(422, "Les numéros des partants doivent être uniques.")

    scores = np.array([sport_score(r) for r in runners])

    # Transformation des scores sportifs en poids positifs.
    model_weights = np.exp((scores - scores.max()) / 18.0)

    rng = np.random.default_rng(race.seed)
    p5_model = top5_probabilities(model_weights, race.simulations, rng)

    all_odds = all(r.odds is not None for r in runners)
    if all_odds:
        implied = np.array([1.0 / r.odds for r in runners])
        market_weights = implied / implied.sum()
        p5_market = top5_probabilities(
            market_weights, race.simulations, np.random.default_rng(race.seed)
        )
        market_method = (
            "Proxy marché calculé à partir des cotes gagnantes "
            "normalisées et d'une simulation Plackett-Luce."
        )
    else:
        p5_market = [None] * len(runners)
        market_method = (
            "P5 marché indisponible : renseigner les cotes "
            "gagnantes de tous les partants."
        )

    results = []
    for i, runner in enumerate(runners):
        market = None if p5_market[i] is None else float(p5_market[i])
        model = float(p5_model[i])
        cpk = None if not complete or market is None or market <= 0 else model / market

        results.append({
            "number": runner.number,
            "name": runner.name,
            "sport_score": round(float(scores[i]), 2),
            "p5_model": round(model, 2),
            "p5_market": None if market is None else round(market, 2),
            "cpk5": None if cpk is None else round(cpk, 3),
            "missing_features": missing[runner.number],
            "reading": reading(cpk) if complete else "Notes sportives incomplètes",
        })

    results.sort(key=lambda x: x["p5_model"], reverse=True)

    caveats = [
        "Les pondérations sportives sont provisoires et non calibrées.",
        "La P5 marché est un proxy issu des cotes gagnantes, pas une cote officielle de placé.",
        "Toutes les notes doivent être explicitement renseignées.",
        "API historique expérimentale, pas RIC_FULL validé.",
        "Les simulations ne garantissent aucun résultat de course."
    ]

    if not complete:
        caveats.append("Simulation indicative. CPK5 suspendu pour la course car certaines notes sont imputées.")
    output = {
        "status": "EXPERIMENTAL_LEGACY_MANUAL",
        "ric_full_status": "ABSTENTION_UNVALIDATED",
        "seed": race.seed,
        "sport_complete": complete,
        "model_version": "v1-experimental-2",
        "race_name": race.race_name,
        "country": race.country,
        "discipline": race.discipline,
        "runners_count": len(runners),
        "simulations": race.simulations,
        "method": "Score sportif pondéré + simulation Monte-Carlo Plackett-Luce.",
        "market_method": market_method,
        "results": results,
        "caveats": caveats,
    }

    created_at = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(DB_PATH) as con:
        cursor = con.execute(
            "INSERT INTO analyses (race_name, created_at, payload) VALUES (?, ?, ?)",
            (race.race_name, created_at, json.dumps(output, ensure_ascii=False))
        )
        analysis_id = cursor.lastrowid

    output["analysis_id"] = analysis_id
    return output


@app.get("/api/history")
def history():
    init_db()
    with sqlite3.connect(DB_PATH) as con:
        rows = con.execute(
            "SELECT id, race_name, created_at FROM analyses ORDER BY id DESC LIMIT 50"
        ).fetchall()

    return {
        "items": [
            {"id": row[0], "race_name": row[1], "created_at": row[2]}
            for row in rows
        ]
    }
