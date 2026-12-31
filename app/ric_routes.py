from fastapi import APIRouter
from app.ric_engine import RICRace,simulate_ric,RIC31Request,simulate_ric31

router=APIRouter(prefix="/api/v3/ric",tags=["RIC experimental"])

@router.post("/simulate")
def simulate(race:RICRace):
    return simulate_ric(race)


@router.post("/simulate-31")
def simulate_31(request:RIC31Request):
    return simulate_ric31(request)
