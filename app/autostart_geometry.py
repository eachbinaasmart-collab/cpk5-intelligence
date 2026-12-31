"""Reviewed, date-bounded geometry records. No universal width or roster inference."""
from dataclasses import dataclass
from datetime import date,datetime
from urllib.parse import urlsplit
import json
from pathlib import Path
from app.sporting_effects import Geometry

OFFICIAL_HOSTS={"letrot.com","www.letrot.com","pro.letrot.com","doc.letrot.com"}

@dataclass(frozen=True)
class GeometryRecord:
    track:str
    layout:str
    distance:int
    valid_from:date
    valid_through:date
    front_width:int
    rear_width:int
    source_url:str
    source_locator:str
    available_at:datetime
    race_id:str|None=None

    def __post_init__(self):
        url=urlsplit(self.source_url)
        if (url.scheme!="https" or url.netloc not in OFFICIAL_HOSTS or not self.source_locator.strip()
                or not self.track or not self.layout or type(self.distance) is not int or self.distance<=0
                or type(self.front_width) is not int or not 1<=self.front_width<=30
                or type(self.rear_width) is not int or not 0<=self.rear_width<=self.front_width
                or self.valid_from>self.valid_through or self.available_at.utcoffset() is None):
            raise ValueError("Géométrie officielle non documentée.")
        if self.race_id is not None and not self.race_id.strip():
            raise ValueError("Identité d'exception invalide.")


class GeometryRegistry:
    def __init__(self,records=()):
        self.records=tuple(records)

    def resolve(self,context,race_id,declared_at):
        if context.start!="AUTOSTART" or declared_at.utcoffset() is None:
            return None
        day=date.fromisoformat(race_id.split("/")[0])
        candidates=[r for r in self.records
                    if (r.track,r.layout,r.distance)==(context.track,context.layout,context.distance)
                    and r.valid_from<=day<=r.valid_through and r.available_at<=declared_at
                    and r.race_id in (None,race_id)]
        specific=[r for r in candidates if r.race_id==race_id]
        candidates=specific or candidates
        if not candidates or len({(r.front_width,r.rear_width) for r in candidates})!=1:
            return None
        r=min(candidates,key=lambda x:(x.available_at,x.source_url,x.source_locator))
        return Geometry(r.front_width,r.source_url+" "+r.source_locator,r.available_at,r.rear_width)


def load_geometry_registry(path=None):
    """Versioned reviewed evidence; ship no active width without proof."""
    path=Path(path) if path is not None else Path(__file__).resolve().parents[1]/"data/research/autostart_geometry.json"
    if path.stat().st_size>1_000_000:
        raise ValueError("Registre de géométrie trop volumineux.")
    data=json.loads(path.read_text())
    if data.get("version")!="cpk5-autostart-geometry-v1" or not isinstance(data.get("records"),list):
        raise ValueError("Registre de géométrie incompatible.")
    records=[]
    for value in data["records"]:
        r=dict(value)
        for field in ("valid_from","valid_through"):
            r[field]=date.fromisoformat(r[field])
        r["available_at"]=datetime.fromisoformat(r["available_at"])
        records.append(GeometryRecord(**r))
    return GeometryRegistry(records)
