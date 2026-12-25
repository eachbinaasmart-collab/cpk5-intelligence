"""Routes PMU en lecture seule. Aucun scraping SOREC et aucune écriture de pari."""
from fastapi import APIRouter, HTTPException, Path as ApiPath

from app.pmu_client import PMUError, get_participants, get_programme

router = APIRouter(prefix="/api/pmu", tags=["PMU"])


@router.get("/programme/{race_date}")
def programme(race_date: str = ApiPath(pattern=r"^\d{4}-\d{2}-\d{2}$")):
    try:
        data = get_programme(race_date)
        return {"source": "PMU Turfinfo", "race_date": race_date, "raw": data}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PMUError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/participants/{race_date}/R{meeting}/C{race}")
def participants(
    race_date: str = ApiPath(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    meeting: int = ApiPath(ge=1, le=99),
    race: int = ApiPath(ge=1, le=99),
):
    try:
        data = get_participants(race_date, meeting, race)
        return {
            "source": "PMU Turfinfo",
            "race_date": race_date,
            "meeting": meeting,
            "race": race,
            "raw": data,
        }
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PMUError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
