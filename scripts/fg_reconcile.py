"""Automatiser la réconciliation France Galop/PMU, sans écriture de production."""
import argparse
from datetime import date
import json
from pathlib import Path
import tempfile
import os

from app.fg_auto_reconcile import reconcile_batch, MAX_RACES


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--date")
    p.add_argument("--meeting",type=int)
    p.add_argument("--race",type=int)
    p.add_argument("--retry",help="Rapport précédent : ne reprendre que les non réconciliés")
    p.add_argument("--max-races",type=int,default=MAX_RACES)
    p.add_argument("--output",required=True)
    args=p.parse_args()
    try:
        if args.retry:
            if args.date or args.meeting is not None or args.race is not None:
                raise ValueError("Retry et sélection explicite incompatibles.")
            old=json.loads(Path(args.retry).read_text(encoding="utf-8"))
            target=date.fromisoformat(old["date"])
            targets=[(x["meeting"],x["race"]) for x in sorted(old["races"], key=lambda x:x["status"]!="DEFERRED_BUDGET") if x["status"]!="RECONCILED"]
            if not targets: raise ValueError("Aucun cas à reprendre.")
            report=reconcile_batch(target,targets,max_races=args.max_races)
            # Preserve successful historical receipts without refetching them.
            report["races"]=[x for x in old["races"] if x["status"]=="RECONCILED"]+report["races"]
            report["reconciled"]=sum(x["status"]=="RECONCILED" for x in report["races"])
            report["pending"]=len(report["races"])-report["reconciled"]
            report["deferred"]=sum(x["status"]=="DEFERRED_BUDGET" for x in report["races"])
            report["quarantined"]=sum(x["status"]=="QUARANTINED" for x in report["races"])
        else:
            if not args.date or (args.meeting is None)!=(args.race is None):
                raise ValueError("Date et, facultativement, réunion/course requises.")
            target=date.fromisoformat(args.date)
            targets=None if args.meeting is None else [(args.meeting,args.race)]
            report=reconcile_batch(target,targets,max_races=args.max_races)
        dest=Path(args.output);dest.parent.mkdir(parents=True,exist_ok=True)
        # Atomic report; previous report remains valid on interruption.
        with tempfile.NamedTemporaryFile("w",encoding="utf-8",dir=dest.parent,delete=False) as f:
            f.write(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+"\n"); temp=f.name
        os.replace(temp,dest)
        print(json.dumps({k:v for k,v in report.items() if k!="races"},ensure_ascii=False))
        return 0 if report["pending"]==0 else 2
    except (ValueError,OSError,KeyError,TypeError) as exc:
        p.exit(1,f"CPK5 France Galop : {exc}\n")


if __name__=="__main__":
    raise SystemExit(main())
