"""Historique daté pour la relecture hors ligne des rapports PMU."""
from collections import defaultdict
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from app.sporting_engine import DISCIPLINES
from app.sport_context import label, course_features
from scripts.pmu_live_audit import audit_official_result
from scripts.replay_history import replay

INCIDENTS = {"DISQUALIFIE_POUR_ALLURE_IRREGULIERE": "D", "TOMBE": "T", "ARRETE": "A"}


def _timestamp(snapshot):
    ts = datetime.fromisoformat(snapshot["provenance"]["fetched_at"])
    if ts.tzinfo is None:
        raise ValueError("Horodatage PMU sans fuseau")
    return ts


def _outcomes(result):
    codes = {}
    for place, group in enumerate(result.get("ordreArrivee") or [], 1):
        # Refuser les ex æquo tant que leur rang exact n'est pas validé.
        if not isinstance(group, list) or len(group) != 1 or type(group[0]) is not int:
            return {}
        codes[group[0]] = str(place) if place <= 9 else "0"
    for incident in result.get("incidents") or []:
        kind = incident.get("type")
        if kind == "NON_PARTANT":
            continue
        if kind not in INCIDENTS:
            return {}
        for number in incident["numeroParticipants"]:
            codes[number] = INCIDENTS[kind]
    return codes


def build_index(reports):
    """Une seule observation par cheval et par course, même sur plusieurs rapports."""
    index = defaultdict(list)
    seen = {}
    for report in reports:
        replay(report)  # intégrité des contenus et unicité des fiches participants
        pairs = defaultdict(dict)
        for snapshot in report["snapshots"]:
            kind = snapshot["snapshot_type"]
            if kind not in ("participants", "result"):
                continue
            key = (snapshot["race_date"], snapshot["meeting"], snapshot["race"])
            if kind in pairs[key]:
                raise ValueError(f"Double collecte de {kind} pour {key}")
            pairs[key][kind] = snapshot
        for key, pair in pairs.items():
            if len(pair) != 2:
                continue
            participants = pair["participants"]["payload"]
            result = pair["result"]["payload"]
            if audit_official_result(participants, result)["status"] != "PASS":
                continue
            if any(result.get(k) is False for k in ("arriveeDefinitive", "isArriveeDefinitive")):
                continue
            discipline = DISCIPLINES.get(result.get("discipline"))
            if not discipline or len(discipline) != 1:
                continue
            codes = _outcomes(result)
            starters = [r for r in participants["participants"] if r["statut"] == "PARTANT"]
            ids = [str(r.get("idCheval") or "").strip() for r in starters]
            if not all(ids) or len(set(ids)) != len(ids) or len(codes) != len(ids):
                continue
            if any(r.get("numPmu") not in codes for r in starters):
                continue
            known = max(_timestamp(s) for s in pair.values())
            day = date.fromisoformat(key[0])
            if known.astimezone(ZoneInfo("Europe/Paris")).date() < day:
                continue
            entries = {
                horse: dict(code=codes[r["numPmu"]], trainer=label(r.get("entraineur")),
                            rider=label(r.get("driver")), **course_features(result))
                for horse, r in zip(ids, starters)
            }
            if key in seen and seen[key] != (discipline, entries):
                raise ValueError(f"Résultats contradictoires pour {key}")
            if key not in seen:
                seen[key] = (discipline, entries)
                for horse, details in entries.items():
                    index[horse].append(dict(day=day, race_key=key, **details,
                                             discipline=discipline, known=known))
            else:
                for horse in entries:
                    for item in index[horse]:
                        if item["race_key"] == key:
                            item["known"] = min(item["known"], known)
    return index


def before(index, target):
    day = date.fromisoformat(target["race_date"])
    cutoff = min(_timestamp(target), datetime.combine(day, time.min, ZoneInfo("Europe/Paris")))
    available = {}
    for horse, runs in index.items():
        past = [r for r in runs if r["day"] < day and r["known"] < cutoff]
        if len({r["day"] for r in past}) != len(past):
            continue  # ordre de sorties le même jour ambigu
        if past:
            available[horse] = sorted(past, key=lambda r: r["day"], reverse=True)
    return available
