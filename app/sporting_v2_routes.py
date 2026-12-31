from fastapi import APIRouter
from app.sporting_engine import SportingRace, analyze_sporting

router = APIRouter(prefix="/api/v2/sporting", tags=["Sporting V2 experimental"])

@router.post("/analyze")
def analyze(race: SportingRace):
    return analyze_sporting(race)
