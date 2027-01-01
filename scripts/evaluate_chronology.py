"""Evaluate private raw comments against a separate hash-bound manifest.

Run: python -m scripts.evaluate_chronology --manifest path --texts path
The texts file is a JSON object mapping annotation IDs to exact strings.
Only aggregate metrics are printed; do not upload private inputs or artifacts.
"""
import argparse
import json
from pathlib import Path
from app.chronology_evaluation import bind_manifest,evaluate_annotations
from app.qualitative_chronology import VERSION,LEGACY_VERSION

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest",required=True,type=Path)
    p.add_argument("--texts",required=True,type=Path)
    p.add_argument("--version",choices=(LEGACY_VERSION,VERSION),default=VERSION)
    args=p.parse_args()
    manifest=json.loads(args.manifest.read_text())
    texts=json.loads(args.texts.read_text())
    rows=bind_manifest(manifest,texts)
    print(json.dumps({"annotation_status":manifest.get("status","UNSPECIFIED"),
                      **evaluate_annotations(rows,version=args.version)},sort_keys=True))

if __name__=="__main__":
    main()
