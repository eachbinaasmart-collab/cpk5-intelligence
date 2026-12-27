"""Relecture technique des musiques. Aucun résultat officiel utilisé comme entrée."""
import argparse
import json
from pathlib import Path

from app.sporting_engine import analyze_sport
from scripts.replay_history import replay


def run(report):
    # Vérifier les empreintes, les doublons de course et la structure de l'archive.
    verified = replay(report)
    categories = {}
    for date, checks in (("race_date", "checks"), ("historical_date", "historical_checks")):
        for check in report.get(checks, []):
            key = (report[date], check["meeting"], check["race"])
            if key in categories:
                raise ValueError(f"Catégorie ambiguë pour {key}")
            categories[key] = check["category"]
    results = []
    for snapshot in report["snapshots"]:
        if snapshot["snapshot_type"] != "participants":
            continue
        key = (snapshot["race_date"], snapshot["meeting"], snapshot["race"])
        if key not in categories:
            raise ValueError(f"Catégorie absente pour {key}")
        analysis = analyze_sport(snapshot["payload"]["participants"], categories[key])
        results.append({"date": key[0], "meeting": key[1], "race": key[2],
                        "fetched_at": snapshot["provenance"].get("fetched_at"), **analysis})
    return {"mode": "RETROSPECTIVE_ONLY", "validation": False,
            "coverage": verified["totals"], "races": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    report = json.loads(parser.parse_args().report.read_text(encoding="utf-8"))
    print(json.dumps(run(report), ensure_ascii=False, indent=2))
