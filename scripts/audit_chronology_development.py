"""Replay the fixed development-only PMU corpus from a private local JSON.

Never print commentary or treat this coverage audit as validation.
"""
import argparse
import hashlib
import json
from pathlib import Path
from app.qualitative_chronology import extract_chronology

MANIFEST=Path(__file__).resolve().parents[1]/"data/research/chronology_development_cordeau_v5.json"

def audit(payload_bytes,manifest):
    if manifest.get("schema")!="cpk5-chronology-development-audit-v2" or manifest["status"]!="DEVELOPMENT_ONLY_NOT_INDEPENDENT_NOT_PRECISION":
        raise ValueError("Corpus non autorisé pour cet audit.")
    if not isinstance(payload_bytes,bytes) or hashlib.sha256(payload_bytes).hexdigest()!=manifest["payload_sha256"]:
        raise ValueError("Empreinte du fichier PMU source divergente.")
    payload=json.loads(payload_bytes)
    records={r["horse_number"]:r for r in manifest["records"]}
    if len(records)!=len(manifest["records"]) or len(records)!=manifest["comments"]:
        raise ValueError("Manifeste de cohorte divergent.")
    participants=payload["participants"]
    rows={r["numPmu"]:r for r in participants}
    if len(rows)!=len(participants) or set(rows)!=set(records):
        raise ValueError("Cohorte divergente.")
    names=[r["nom"] for r in participants if r["statut"]=="PARTANT"]
    report={v:{"comments_with_events":0,"events":0} for v in manifest["summary"]}
    for n,expected in records.items():
        row=rows[n];comment=row["commentaireApresCourse"];text=comment["texte"]
        if (row["nom"]!=expected["horse_name"] or row["statut"]!=expected["participant_status"] or comment["source"]!=expected["source"]
                or hashlib.sha256(text.encode()).hexdigest()!=expected["text_sha256"]):
            raise ValueError("Identité ou commentaire divergent.")
        for v,counts in report.items():
            events=extract_chronology(text,horse_name=row["nom"],source=comment["source"],
                                      roster_names=names,version=v)["events"]
            if len(events)!=expected["event_counts"][v]:
                raise ValueError("Bilan individuel divergent du développement figé.")
            counts["comments_with_events"]+=bool(events);counts["events"]+=len(events)
    if report!=manifest["summary"]:
        raise ValueError("Bilan agrégé divergent du développement figé.")
    return {"status":manifest["status"],"race_id":manifest["race_id"],"comments":len(rows),"summary":report}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload",type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(audit(args.payload.read_bytes(),json.loads(MANIFEST.read_text())),sort_keys=True))

if __name__=="__main__":main()
