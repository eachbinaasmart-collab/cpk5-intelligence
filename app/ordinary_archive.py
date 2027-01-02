"""Bounded ordinary attelé acquisition and exact four-snapshot reconstruction.

No Quinté or ambiguous designation enters this training population. No public
prediction, market price, manufactured time or geometry. D1 server times are
required for pre-start eligibility. Raw snapshots stay in D1.
"""
from datetime import timedelta
from app.pmu_archive_reader import utc_time
from app.pmu_sporting_bridge import _course, _ms_datetime, prepare_pre_race
from app.quinte_cohort import ORDINARY, PRE_START, programme_status
from app.sporting_effects import declared_from_archives
from app.pmu_archive import PMUArchiveError
from app.autostart_geometry import load_geometry_registry

GUARD = timedelta(seconds=60)
WINDOW = timedelta(minutes=30)
POST_DELAY = timedelta(minutes=15)


def candidates(payload):
    root=payload.get('programme',payload)
    found={}
    for meeting in root['reunions']:
        for course in meeting['courses']:
            if course.get('discipline')!='ATTELE' or course.get('specialite') not in (None,'TROT_ATTELE'):
                continue
            if programme_status(course)!=ORDINARY:
                continue
            m,n=meeting['numOfficiel'],course['numOrdre']
            if any(type(v) is not int or not 1<=v<=99 for v in (m,n)) or (m,n) in found:
                raise ValueError('Identité de course ordinaire ambiguë.')
            found[m,n]=(_ms_datetime(course.get('heureDepart')),course.get('statut'))
    return found


class DayEvidence:
    """Per-pass cache; never persists an unverified local trust assertion."""
    def __init__(self, reader, day, *, max_reads=96,geometry_registry=None):
        if type(max_reads) is not int or not 4<=max_reads<=500:
            raise ValueError('Budget de lecture invalide.')
        self.reader=reader; self.day=day; self.max_reads=max_reads; self.reads=0
        self.refs=reader.list_day_for_archive(day,max_pages=30)
        self.cache={}; self.geometry_registry=geometry_registry if geometry_registry is not None else load_geometry_registry()

    def add(self, snapshot):
        if snapshot.ref.race_date!=self.day:
            raise ValueError('Date incohérente.')
        if snapshot.ref not in self.refs:
            self.refs.append(snapshot.ref)
        self.cache[snapshot.ref]=snapshot

    def read(self, ref):
        if ref not in self.cache:
            if self.reads>=self.max_reads:
                raise PMUArchiveError('DEFERRED_BUDGET')
            self.reads+=1
            self.cache[ref]=self.reader.read(ref)
        return self.cache[ref]

    def matching(self, kind, m=None,n=None, *, before=None,after=None):
        refs=[r for r in self.refs if (r.snapshot_type,r.meeting,r.race)==(kind,m,n)
              and (before is None or utc_time(r.fetched_at)<before)
              and (after is None or utc_time(r.fetched_at)>after)]
        return sorted(refs,key=lambda r:(utc_time(r.fetched_at),r.snapshot_id),reverse=True)

    def pre_pair(self,m,n,start,*,programme_refs=None):
        cutoff=start-GUARD
        # Bound total authenticated reads, not candidate versions: a later invalid
        # revision must not hide an earlier valid declaration.
        for pref in self.matching('participants',m,n,before=cutoff):
            pre=self.read(pref)
            if pre.created_at>=cutoff: continue
            for gref in self.matching('programme',before=cutoff):
                if programme_refs is not None and gref not in programme_refs: continue
                programme=self.read(gref)
                if programme.created_at>=cutoff: continue
                try:
                    c=_course(programme.payload,m,n)
                    if (programme_status(c)!=ORDINARY or c.get('statut') not in PRE_START
                            or _ms_datetime(c.get('heureDepart'))!=start): continue
                    prepared=prepare_pre_race(programme,pre)
                    return programme,pre,prepared
                except (ValueError,KeyError,TypeError):
                    continue
        return None

    def completed(self, pair,m,n,start):
        programme,pre,_=pair
        for rref in self.matching('result',m,n,after=start):
            result=self.read(rref)
            for aref in self.matching('participants',m,n,after=start):
                after=self.read(aref)
                try:
                    race=declared_from_archives(programme,pre,after,result,geometry_registry=self.geometry_registry)
                    if race.quinte_status==ORDINARY: return race
                except (ValueError,KeyError,TypeError):
                    continue
        return None


def collect(day, *, programme_reader, participants_reader, result_reader, archive, reader, clock,
            max_attempts=4,max_reads=96,geometry_registry=None):
    if type(max_attempts) is not int or not 1<=max_attempts<=10:
        raise ValueError('Budget de collecte invalide.')
    programme_raw=programme_reader(day)
    races=candidates(programme_raw['payload'])
    ev=DayEvidence(reader,day,max_reads=max_reads,geometry_registry=geometry_registry)
    attempts=0; results=[]; current_programme=None
    # Today's pre-race deadlines always have priority. No retroactive declaration.
    def priority(entry):
        (m,n),(start,status)=entry
        instant=clock()
        return (0 if status in PRE_START and start-WINDOW<=instant<start-GUARD else 1,start,m,n)
    for (m,n),(start,status) in sorted(races.items(),key=priority):
        base={'meeting':m,'race':n}
        instant=clock()
        if status in PRE_START and instant<start-WINDOW:
            results.append(dict(base,status='WAITING_WINDOW'));continue
        if instant<start+POST_DELAY and not (status in PRE_START and instant<start-GUARD):
            results.append(dict(base,status='PENDING_RESULT'));continue
        if attempts>=max_attempts or ev.reads>=ev.max_reads:
            results.append(dict(base,status='DEFERRED_BUDGET'));continue
        try:
            pair=ev.pre_pair(m,n,start)
            if status in PRE_START and instant<start-GUARD:
                if pair:
                    results.append(dict(base,status='PRE_ALREADY_VERIFIED'));continue
                attempts+=1
                if current_programme is None:
                    current_programme=archive('programme',day,None,None,programme_raw)
                    ev.add(current_programme)
                if clock()>=start-GUARD or current_programme.created_at>=start-GUARD:
                    raise ValueError('Départ trop proche.')
                pre=archive('participants',day,m,n,participants_reader(day,m,n));ev.add(pre)
                if clock()>=start-GUARD or max(pre.created_at,pre.fetched_at)>=start-GUARD:
                    raise ValueError('Archive trop tardive.')
                prepare_pre_race(current_programme,pre)
                results.append(dict(base,status='PRE_VERIFIED'));continue
            if not pair:
                results.append(dict(base,status='NO_VERIFIED_PRE'));continue
            if ev.completed(pair,m,n,start):
                results.append(dict(base,status='FOUR_VERIFIED_ALREADY'));continue
            attempts+=1
            after_raw=participants_reader(day,m,n);result_raw=result_reader(day,m,n)
            if result_raw['payload'].get('statut')!='ARRIVEE_DEFINITIVE_COMPLETE':
                results.append(dict(base,status='PENDING_RESULT'));continue
            after=archive('participants',day,m,n,after_raw);ev.add(after)
            result=archive('result',day,m,n,result_raw);ev.add(result)
            race=declared_from_archives(pair[0],pair[1],after,result,geometry_registry=ev.geometry_registry)
            if race.quinte_status!=ORDINARY: raise ValueError('Population non ordinaire.')
            results.append(dict(base,status='FOUR_VERIFIED'))
        except PMUArchiveError as exc:
            results.append(dict(base,status='DEFERRED_BUDGET' if str(exc)=='DEFERRED_BUDGET' else 'ARCHIVE_REJECTED'))
        except (ValueError,KeyError,TypeError,OSError,RuntimeError):
            results.append(dict(base,status='EVIDENCE_REJECTED'))
    return {'race_date':day,'population':'ORDINARY_ATTELE','attempts':attempts,'archive_reads':ev.reads,
            'inventory_count':len(races),'entries':results}


def restore_training(day, *, reader, max_reads=96,geometry_registry=None):
    """Scan the complete paginated D1 inventory, never a recent-only sample.

    A budget failure counts as incomplete coverage, not as zero missing races.
    The return is all-or-partial; only fully reconciled observations are emitted.
    """
    races={};out=[];missing=0; scanned=0; total=None; ev=None
    status="COMPLETE"; index_mode="FULL_RAW_SCAN"
    try:
        ev=DayEvidence(reader,day,max_reads=max_reads,geometry_registry=geometry_registry)
        programmes=ev.matching("programme")
        indexed=None
        if hasattr(reader,"list_ordinary_programmes"):
            try:
                indexed=reader.list_ordinary_programmes(day)
                if not indexed<=set(programmes):
                    raise PMUArchiveError("Index et inventaire D1 divergents.")
                programmes=[ref for ref in programmes if ref in indexed]
                index_mode="D1_CANDIDATE_INDEX"
            except PMUArchiveError as exc:
                if str(exc)!="ORDINARY_INDEX_LEGACY_WORKER": raise
        total=len(programmes)
        # Older declarations first; later final cards cannot crowd them out.
        for ref in reversed(programmes):
            programme=ev.read(ref)
            for key,(start,race_status) in candidates(programme.payload).items():
                if (race_status in PRE_START and max(programme.created_at,programme.fetched_at)<start-GUARD):
                    races.setdefault(key,set()).add(start)
            scanned+=1
        for (m,n),starts in sorted(races.items()):
            # Conflicting documented start times require review, not a guess.
            if len(starts)==1:
                start=next(iter(starts))
                pair=ev.pre_pair(m,n,start,programme_refs=indexed)
                if pair:
                    race=ev.completed(pair,m,n,start)
                    if race:
                        out.append(race);continue
            missing+=1
    except PMUArchiveError as exc:
        status="DEFERRED_BUDGET" if "DEFERRED_BUDGET" in str(exc) else "ARCHIVE_REJECTED"
    except (ValueError,KeyError,TypeError,OSError):
        status="EVIDENCE_REJECTED"
    complete=status=="COMPLETE"
    return out,{"race_date":day,"candidate_races":len(races),"restored":len(out),
                "incomplete":missing if complete else None,
                "known_incomplete":missing,
                "archive_reads":ev.reads if ev is not None else 0,
                "programmes_scanned":scanned,"programmes_total":total,
                "programme_scan_truncated":total is None or scanned<total,
                "inventory_complete":complete,"status":status,"index_mode":index_mode}
