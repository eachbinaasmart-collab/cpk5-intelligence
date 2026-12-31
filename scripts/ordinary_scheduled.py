"""Private ordinary attelé collection; run only after the Quinté SHADOW pass."""
import json
import os
from collections import Counter
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from app.pmu_archive import archive_snapshot,PMUArchiveError
from app.pmu_archive_reader import ArchiveReader,SnapshotRef
from app.pmu_client import get_programme_snapshot,get_participants_snapshot,get_course_result_snapshot
from app.ordinary_archive import collect
from scripts.shadow_scheduled import config_error,environment_config

def archive_writer(url,writer,reader):
    def archive(kind,day,m,n,raw):
        row=dict(raw,snapshot_type=kind,race_date=day,meeting=m,race=n)
        stored=archive_snapshot(row,archive_url=url,token=writer)
        provenance=raw['provenance']
        ref=SnapshotRef(stored['snapshot_id'],day,kind,m,n,provenance['fetched_at'],provenance['payload_sha256'])
        actual=reader.read(ref)
        if actual.payload!=raw['payload']:
            raise PMUArchiveError('Restored payload mismatch.')
        return actual
    return archive

def run(*,now=None,reader,archive,collect_fn=collect):
    day=(now or datetime.now(timezone.utc)).astimezone(ZoneInfo('Europe/Paris')).date()
    options=dict(programme_reader=get_programme_snapshot,participants_reader=get_participants_snapshot,
                 result_reader=get_course_result_snapshot,archive=archive,reader=reader,
                 clock=lambda:datetime.now(timezone.utc))
    # Prioritize current day. Yesterday only if budget remains; no new historical
    # pre-start claims. At most 6 attempts combined per invocation.
    reports=[collect_fn(day.isoformat(),**options,max_attempts=4)]
    remaining=6-reports[0]['attempts']
    reports.append(collect_fn((day-timedelta(days=1)).isoformat(),**options,max_attempts=min(2,remaining)))
    return reports

def main():
    url,writer,token=environment_config(os.environ)
    issue=config_error(url,writer,token)
    if issue:
        print(json.dumps({'mode':'ORDINARY_PRIVATE','status':'CONFIG_ERROR','category':issue}))
        raise SystemExit(1)
    try:
        reader=ArchiveReader(url,token)
        reports=run(reader=reader,archive=archive_writer(url,writer,reader))
        summary=[{**{k:r[k] for k in ('race_date','population','attempts','archive_reads','inventory_count')},
                  'status_counts':dict(Counter(x['status'] for x in r['entries']))} for r in reports]
        print(json.dumps({'mode':'ORDINARY_PRIVATE','reports':summary},sort_keys=True))
        if any(x['status']=='ARCHIVE_REJECTED' for r in reports for x in r['entries']):
            raise SystemExit(1)
    except Exception:
        # No URL, participant, payload, forecast, user credentials or traceback.
        print(json.dumps({'mode':'ORDINARY_PRIVATE','status':'ERROR'}))
        raise SystemExit(1) from None

if __name__=='__main__':
    main()
