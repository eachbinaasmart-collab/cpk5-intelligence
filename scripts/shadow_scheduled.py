"""Private scheduled research runner, with a fresh ephemeral local workspace."""
import argparse
from collections import Counter
from datetime import datetime, timedelta
import json
import os
import re
import tempfile
import traceback
from zoneinfo import ZoneInfo

from app.shadow_journal import ShadowJournal, JournalHTTPError
from app.pmu_archive import PMUArchiveError
from scripts.shadow_d1_readonly_check import EXPECTED_ORIGIN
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


def error_summary(exc):
    # Only static source function names from our own modules, no arbitrary messages,
    # file paths, source lines, payloads, URL or traceback locals.
    known = {"shadow_scheduled.py", "shadow_cycle.py", "shadow_journal.py",
             "pmu_archive.py", "pmu_archive_reader.py"}
    frames = [{"module":frame.filename.rsplit("/",1)[-1], "function":frame.name}
              for frame in traceback.extract_tb(exc.__traceback__)
              if frame.filename.rsplit("/",1)[-1] in known]
    category = ("JOURNAL_HTTP" if isinstance(exc,JournalHTTPError) else
                "ARCHIVE" if isinstance(exc,PMUArchiveError) else
                "VALIDATION" if isinstance(exc,ValueError) else
                "TYPE" if isinstance(exc,TypeError) else
                "KEY" if isinstance(exc,KeyError) else
                "IO" if isinstance(exc,OSError) else "UNEXPECTED")
    result = {"mode":"SHADOW_PRIVATE_SCHEDULED", "status":"ERROR",
              "category":category, "stages":frames}
    if isinstance(exc,JournalHTTPError):
        result.update(route=exc.path,method=exc.method,http_status=exc.status)
    return result


def config_error(url, writer, reader):
    if not url or url.rstrip("/") != EXPECTED_ORIGIN:
        return "UNEXPECTED_ARCHIVE_ORIGIN"
    if not writer:
        return "MISSING_WRITER_TOKEN"
    if not re.fullmatch(r"[A-Za-z0-9._~+/=-]{1,512}",writer):
        return "INVALID_WRITER_TOKEN_FORMAT"
    if not reader:
        return "MISSING_READER_TOKEN"
    if not re.fullmatch(r"[A-Za-z0-9._~+/=-]{1,512}",reader):
        return "INVALID_READER_TOKEN_FORMAT"
    return "NON_DISTINCT_TOKENS" if writer == reader else None


def environment_config(environ):
    # Match the original archive client's handling of accidental copy/paste
    # whitespace. Never remove inner whitespace or rewrite a token.
    return tuple(environ.get(k,"").strip() for k in
                 ("CPK5_ARCHIVE_URL","CPK5_ARCHIVE_TOKEN","CPK5_ARCHIVE_READ_TOKEN"))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    url, writer, reader = environment_config(os.environ)
    problem = config_error(url,writer,reader)
    if problem:
        print(json.dumps({"mode":"SHADOW_PRIVATE_SCHEDULED","status":"ERROR","category":problem}))
        raise SystemExit(1)
    try:
        journal=ShadowJournal(url,reader,write_token=writer)
        reports=run(journal=journal,url=url,writer=writer,reader=reader)
    except Exception as exc:
        # Fail without logging credentials, arbitrary server responses or PMU data.
        print(json.dumps(error_summary(exc),sort_keys=True))
        raise SystemExit(1) from None
    print(json.dumps({"mode":"SHADOW_PRIVATE_SCHEDULED","cycles":reports},sort_keys=True))
    # Transport failures must remain visibly failed, not silently green.
    if any(report["programme_status"]!="VERIFIED" for report in reports):
        raise SystemExit(1)


if __name__=="__main__":
    main()
