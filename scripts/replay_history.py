"""Rejouer hors ligne un rapport d'audit PMU sans accès réseau."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from app.pmu_quality import audit_participants


def replay(report):
    totals = Counter()
    races = []
    seen = set()
    for snapshot in report["snapshots"]:
        payload = snapshot["payload"]
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        if hashlib.sha256(encoded).hexdigest() != snapshot["provenance"]["payload_sha256"]:
            raise ValueError("Empreinte de contenu inattendue")
        if snapshot["snapshot_type"] != "participants":
            continue
        key = (snapshot["race_date"], snapshot["meeting"], snapshot["race"])
        if key in seen:
            raise ValueError(f"Plusieurs collectes pour {key}, sélectionner une seule version.")
        seen.add(key)
        quality = audit_participants(payload)
        totals.update(quality["history_starters"])
        totals["non_partants"] += quality["non_partants_count"]
        totals["partants"] += quality["partants_count"]
        races.append({"date": key[0], "meeting": key[1], "race": key[2], "quality": quality})
    if not races:
        raise ValueError("Aucune fiche de participants dans le rapport")
    return {"totals": dict(totals), "races": races}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    result = replay(json.loads(parser.parse_args().report.read_text(encoding="utf-8")))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(int(any(row["quality"]["status"] == "FAIL" for row in result["races"])))
