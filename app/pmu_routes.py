"""Routes PMU en lecture seule avec variantes de réponse traçables."""
from fastapi import APIRouter, HTTPException, Path as ApiPath

from app.pmu_client import (
    PMUError,
    get_participants,
    get_participants_snapshot,
    get_course_result,
    get_course_result_snapshot,
    get_programme,
    get_programme_snapshot,
)

router = APIRouter(prefix="/api/pmu", tags=["PMU"])


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ValueError):
        return HTTPException(status_code=422, detail=str(exc))
    return HTTPException(status_code=502, detail=str(exc))


@router.get("/programme/{race_date}")
def programme(race_date: str = ApiPath(pattern=r"^\d{4}-\d{2}-\d{2}$")):
    try:
        data = get_programme(race_date)
        return {"source": "PMU Turfinfo", "race_date": race_date, "raw": data}
    except (ValueError, PMUError) as exc:
        raise _http_error(exc) from exc


@router.get("/participants/{race_date}/R{meeting}/C{race}")
def participants(
    race_date: str = ApiPath(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    meeting: int = ApiPath(ge=1, le=99),
    race: int = ApiPath(ge=1, le=99),
):
    try:
        data = get_participants(race_date, meeting, race)
        return {"source": "PMU Turfinfo", "race_date": race_date,
                "meeting": meeting, "race": race, "raw": data}
    except (ValueError, PMUError) as exc:
        raise _http_error(exc) from exc


@router.get("/snapshot/programme/{race_date}")
def programme_snapshot(race_date: str = ApiPath(pattern=r"^\d{4}-\d{2}-\d{2}$")):
    try:
        return {"source": "PMU Turfinfo", "race_date": race_date,
                **get_programme_snapshot(race_date)}
    except (ValueError, PMUError) as exc:
        raise _http_error(exc) from exc


@router.get("/result/{race_date}/R{meeting}/C{race}")
def course_result(
    race_date: str = ApiPath(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    meeting: int = ApiPath(ge=1, le=99),
    race: int = ApiPath(ge=1, le=99),
):
    try:
        data = get_course_result(race_date, meeting, race)
        return {"source": "PMU Turfinfo", "race_date": race_date,
                "meeting": meeting, "race": race, "raw": data}
    except (ValueError, PMUError) as exc:
        raise _http_error(exc) from exc


@router.get("/snapshot/result/{race_date}/R{meeting}/C{race}")
def course_result_snapshot(
    race_date: str = ApiPath(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    meeting: int = ApiPath(ge=1, le=99),
    race: int = ApiPath(ge=1, le=99),
):
    try:
        return {"source": "PMU Turfinfo", "race_date": race_date,
                "meeting": meeting, "race": race,
                **get_course_result_snapshot(race_date, meeting, race)}
    except (ValueError, PMUError) as exc:
        raise _http_error(exc) from exc


@router.get("/snapshot/participants/{race_date}/R{meeting}/C{race}")
def participants_snapshot(
    race_date: str = ApiPath(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    meeting: int = ApiPath(ge=1, le=99),
    race: int = ApiPath(ge=1, le=99),
):
    try:
        return {"source": "PMU Turfinfo", "race_date": race_date,
                "meeting": meeting, "race": race,
                **get_participants_snapshot(race_date, meeting, race)}
    except (ValueError, PMUError) as exc:
        raise _http_error(exc) from exc
