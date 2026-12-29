"""Entrée planifiable CPK5 : découverte, réconciliation, file et reprise."""
import argparse
from datetime import date, datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from app.fg_reconcile_queue import tick


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",required=True,help="SQLite sur un volume persistant")
    p.add_argument("--enqueue-date",action="append",default=[],help="Dates historiques supplémentaires, optionnelles")
    args=p.parse_args()
    try:
        db=Path(args.db);db.parent.mkdir(parents=True,exist_ok=True)
        r=tick(db,today=datetime.now(ZoneInfo("Europe/Paris")).date(),
               extra_dates=[date.fromisoformat(x) for x in args.enqueue_date])
        print(json.dumps(r,ensure_ascii=False,allow_nan=False))
        return 0
    except (ValueError,OSError,KeyError,TypeError) as e:
        p.exit(1,f"CPK5 France Galop queue : {e}\n")


if __name__=="__main__":
    raise SystemExit(main())
