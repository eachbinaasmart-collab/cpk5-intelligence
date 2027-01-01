"""Evaluate private raw comments against a separate hash-bound manifest.

Run: python -m scripts.evaluate_chronology --manifest path --texts path
The texts file is a JSON object mapping annotation IDs to exact strings.
Only aggregate metrics are printed; do not upload private inputs or artifacts.
"""
import argparse
import json
from pathlib import Path
from app.chronology_evaluation import bind_manifest,evaluate_annotations,evaluate_partition
from app.qualitative_chronology import VERSION,LEGACY_VERSION,V2_VERSION,V3_VERSION,V4_VERSION

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest",required=True,type=Path)
    p.add_argument("--texts",required=True,type=Path)
    p.add_argument("--version",choices=(LEGACY_VERSION,V2_VERSION,V3_VERSION,V4_VERSION,VERSION),default=VERSION)
    p.add_argument("--split-plan",type=Path)
    p.add_argument("--partition",choices=("training","validation"))
    p.add_argument("--reference-manifest",type=Path,help="Private independently approved reference; digest must match the repository trust registry.")
    args=p.parse_args()
    if bool(args.split_plan)!=bool(args.partition):
        p.error("Le plan et la population doivent être fournis ensemble.")
    if bool(args.reference_manifest)!=(args.partition=="validation"):
        p.error("Une référence indépendante est obligatoire et réservée à la validation.")
    manifest=json.loads(args.manifest.read_text())
    texts=json.loads(args.texts.read_text())
    rows=bind_manifest(manifest,texts)
    if args.partition:
        plan=json.loads(args.split_plan.read_text())
        reference=json.loads(args.reference_manifest.read_text()) if args.reference_manifest else None
        result=evaluate_partition(plan,rows,split=args.partition,version=args.version,reference_manifest=reference)
    else:
        result={"validation_status":"PROVISIONAL_UNVERIFIED",**evaluate_annotations(rows,version=args.version)}
    print(json.dumps({"declared_annotation_status":manifest.get("status","UNSPECIFIED"),**result},sort_keys=True))

if __name__=="__main__":
    main()
