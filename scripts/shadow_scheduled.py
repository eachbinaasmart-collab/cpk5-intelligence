"""Private scheduled research runner, with a fresh ephemeral local workspace."""
import argparse
from collections import Counter
from datetime import datetime, timedelta
import json
import os
import tempfile
from zoneinfo import ZoneInfo

from app.shadow_journal import ShadowJournal
from scripts.shadow_cycle import cycle


def summary(report):
    return {"race_date":report["race_date"],"programme_status":report["programme_status"],
            "inventory_courses":len((report.get("inventory") or {}).get("courses",[])),
            "attempts":report["attempts"],
            "status_counts":dict(Counter(entry["status"] for entry in report["entries"]))}


def needs_catchup(previous):
    return (previous is None or previous.get("programme_status")!="VERIFIED" or
            any(c["status"]=="ELIGIBLE_TO_ATTEMPT" for c in (previous.get("inventory") or {}).get("courses",[])))


def run(*, now=None, journal, run_cycle=cycle, url, writer, reader):
    day=(now or datetime.now(ZoneInfo("Europe/Paris"))).astimezone(ZoneInfo("Europe/Paris")).date()
    previous=(day-timedelta(days=1)).isoformat()
    options=dict(archive_required=True,archive_url=url,archive_token=writer,
                 archive_read_token=reader,durable_journal=journal)
    with tempfile.TemporaryDirectory(prefix="cpk5-shadow-private-") as root:
        # Always protect today's pre-start deadline before missed-day recovery.
        reports=[run_cycle(day.isoformat(),root,**options)]
        if needs_catchup(journal.latest_cycle(previous)):
            reports.append(run_cycle(previous,root,**options))
    return [summary(r) for r in reports]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    url=os.environ.get("CPK5_ARCHIVE_URL")
    writer=os.environ.get("CPK5_ARCHIVE_TOKEN")
    reader=os.environ.get("CPK5_ARCHIVE_READ_TOKEN")
    if not url or not writer or not reader or writer==reader:
        parser.error("Collecte privée : URL et jetons distincts requis.")
    try:
        journal=ShadowJournal(url,reader,write_token=writer)
        reports=run(journal=journal,url=url,writer=writer,reader=reader)
    except Exception:
        # Fail without logging credentials, arbitrary server responses or PMU data.
        print(json.dumps({"mode":"SHADOW_PRIVATE_SCHEDULED","status":"ERROR"}))
        raise SystemExit(1) from None
    print(json.dumps({"mode":"SHADOW_PRIVATE_SCHEDULED","cycles":reports},sort_keys=True))
    # Transport failures must remain visibly failed, not silently green.
    if any(report["programme_status"]!="VERIFIED" for report in reports):
        raise SystemExit(1)


if __name__=="__main__":
    main()
