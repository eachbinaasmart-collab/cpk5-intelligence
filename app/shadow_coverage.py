"""Coverage denominator from authenticated PMU programme archives, not settlements."""
from collections import Counter
from datetime import date,timedelta
from app.quinte_cohort import QUINTE_PLUS,programme_status
from app.pmu_sporting_bridge import _ms_datetime
from app.pmu_archive_reader import utc_time
from app.pmu_archive import PMUArchiveError


def coverage_report(reader,journal,start,end,*,verified_rows=(),max_programmes=30):
    first,last=date.fromisoformat(start),date.fromisoformat(end)
    if not 0<=(last-first).days<31 or type(max_programmes) is not int or not 1<=max_programmes<=100:
        raise ValueError('Période ou budget de couverture invalide.')
    observed={}; incomplete=[]; counts=Counter()
    for offset in range((last-first).days+1):
        day=(first+timedelta(days=offset)).isoformat()
        try:
            refs=[r for r in reader.list_day_for_archive(day,max_pages=30) if r.snapshot_type=='programme']
            if not refs or len(refs)>max_programmes:
                incomplete.append(day);continue
            for ref in refs:
                data=reader.read(ref).payload
                root=data.get('programme',data)
                for m in root['reunions']:
                    for c in m['courses']:
                        if programme_status(c)!=QUINTE_PLUS: continue
                        meeting,race=m['numOfficiel'],c['numOrdre']
                        if any(type(x) is not int or not 1<=x<=99 for x in (meeting,race)):
                            raise ValueError('Identité Quinté invalide.')
                        _ms_datetime(c['heureDepart'])
                        ident=f'{day}/R{meeting}/C{race}'
                        observed[ident]=day
        except (ValueError, KeyError,TypeError,PMUArchiveError,OSError):
            if day not in incomplete: incomplete.append(day)
    settled={r['f']['race_id']:(r['forecast_sha256'],r['settlement_sha256']) for r in verified_rows if r.get('d1_verified') is True}
    indexed={}
    for row in journal.listing():
        ident=f"{row['race_date']}/R{row['meeting']}/C{row['race']}"
        if ident in indexed: raise ValueError('Gel journal dupliqué.')
        if ident in observed:
            indexed[ident]=row
    for ident in observed:
        if ident in settled and ident in indexed and settled[ident]==(indexed[ident].get('forecast_sha256'),indexed[ident].get('settlement_sha256')):
            counts['SETTLED_4_VERIFIED']+=1
        elif ident in indexed:
            row=indexed[ident]
            # journal metadata is authenticated; count only commitments earlier
            # than the declared guard, not arbitrary local receipts.
            if utc_time(row['created_at'],db_clock=True)<utc_time(row['scheduled_start'])-timedelta(seconds=60):
                counts['FROZEN_NOT_4_VERIFIED']+=1
            else:
                counts['COMMITMENT_INVALID']+=1
        else:
            counts['NO_FROZEN_FORECAST']+=1
    total=len(observed)
    return {'scope':'EXPLICIT_QUINTE_IN_ARCHIVED_PROGRAMMES','start':start,'end':end,
            'scheduled_observed':total,'days_incomplete':incomplete,
            'archive_inventory_complete':not incomplete,
            'counts':dict(counts),'settled_coverage':counts['SETTLED_4_VERIFIED']/total if total and not incomplete else None,
            'note':'Coverage of observed official programmes only; unobserved programme revisions cannot be excluded.'}
