from fastapi import APIRouter
from app.ric_engine import RICRace,simulate_ric

router=APIRouter(prefix="/api/v3/ric",tags=["RIC experimental"])

@router.post("/simulate")
def simulate(race:RICRace):
    return simulate_ric(race)
