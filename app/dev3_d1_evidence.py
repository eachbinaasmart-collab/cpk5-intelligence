"""Private, read-only bridge to the exact #26 research interfaces (#35).

No production wiring, secrets, public payloads, fabricated ArchiveSnapshots or
forecast. The #26 code is an optional dependency in an isolated checkout.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, date
from itertools import combinations
import re
from types import SimpleNamespace

from app.dev3_source_identity import validate_calendar, IdentityError, official_surface_ground

PINNED_INTERFACES = "7067f6246a716ebaad3606e468ce9b63c58bf6d3"
LOOKBACK = timedelta(days=180)
GUARD = timedelta(seconds=60)
RACE_ID = re.compile(r"\d{4}-\d{2}-\d{2}/R[1-9]\d?/C[1-9]\d?")
REF_KEYS = {"snapshot_id","race_date","snapshot_type","meeting","race","fetched_at","payload_sha256"}


class EvidenceError(ValueError):
    pass


def _check(condition, code):
    if not condition:
        raise EvidenceError(code)


def _bindings():
    try:
        from app.pmu_archive_reader import ArchiveReader, SnapshotRef, utc_time
        from app.pmu_archive import PMUArchiveError
        from app.pmu_sporting_bridge import prepare_pre_race, reconcile_official, _course, _ms_datetime
        from app.quinte_cohort import freeze_quinte_status
        from app.sporting_foundation import course_context
        from app.sporting_effects import declared_from_archives, gain_band
        from app.sporting_factor_evidence import factor_evidence
        from app.ordinary_archive import restore_training
    except ImportError:
        raise EvidenceError("PINNED_RESEARCH_INTERFACES_UNAVAILABLE") from None
    return SimpleNamespace(**locals())


def _identity(race_id):
    _check(isinstance(race_id,str) and RACE_ID.fullmatch(race_id), "INVALID_RACE_ID")
    day,m,n=race_id.split("/")
    try:
        date.fromisoformat(day)
    except ValueError:
        raise EvidenceError("INVALID_RACE_ID") from None
    return day,int(m[1:]),int(n[1:])


def _refs(race_id, refs, *, target, b):
    day,m,n=_identity(race_id)
    kinds=("programme","participants") if target else ("programme","participants","participants","result")
    _check(isinstance(refs,(tuple,list)) and len(refs)==len(kinds),"INCOMPLETE_ARCHIVES")
    validated=[]
    for raw,kind in zip(refs,kinds):
        _check(isinstance(raw,dict) and set(raw)==REF_KEYS,"INVALID_REF")
        try:
            ref=b.SnapshotRef(**raw)
        except (TypeError,ValueError):
            raise EvidenceError("INVALID_REF") from None
        _check((ref.race_date,ref.snapshot_type,ref.meeting,ref.race)==
               (day,kind,None if kind=="programme" else m,None if kind=="programme" else n),
               "REF_IDENTITY_MISMATCH")
        validated.append(ref)
    _check(len({r.snapshot_id for r in validated})==len(validated),"DUPLICATE_ARCHIVES")
    return validated


def _read(reader, refs, b):
    rows=[]
    for ref in refs:
        try:
            snap=reader.read(ref)
        except (b.PMUArchiveError, OSError, TimeoutError):
            raise EvidenceError("D1_READ_UNAVAILABLE") from None
        except (ValueError, KeyError, TypeError):
            raise EvidenceError("D1_SOURCE_OR_HASH_REJECTED") from None
        _check(snap.ref==ref,"D1_REF_MISMATCH")
        rows.append(snap)
    return rows


def _label(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def _runner_context(row, family, base):
    """Explicit source units only. Never infer zero from a missing handicap."""
    trot = family in ("ATTELE_VOLTE", "ATTELE_AUTOSTART", "MONTE")
    age = row.get("age")
    axes = {"age": age if type(age) is int and age > 0 else None}
    if trot:
        actual = row.get("handicapDistance")
        unit = _label(row.get("handicapDistanceUnit"))
        valid = (unit == "METRE" and type(actual) is int and type(base) is int
                 and actual >= base > 0)
        axes.update(actual_distance_m=actual if valid else None,
                    setback_m=actual-base if valid else None,
                    distance_unit=unit if valid else None,
                    weight_kg="NOT_APPLICABLE", weight_unit="NOT_APPLICABLE")
    else:
        weight = row.get("handicapPoids")
        unit = _label(row.get("handicapPoidsUnit"))
        valid = unit == "KILOGRAMME" and type(weight) in (int, float) and 0 < weight < float("inf")
        axes.update(actual_distance_m=base, setback_m="NOT_APPLICABLE",
                    distance_unit="METRE" if base else None,
                    weight_kg=weight if valid else None, weight_unit=unit if valid else None)
    return axes


def _pair_context(target, history, left, right):
    axes = {}
    def compare(prefix, current, previous):
        for name, value in current.items():
            other = previous.get(name)
            axes[prefix + name] = ("UNKNOWN" if value is None or other is None else
                                   "DIFFERENT" if value != other else
                                   "NOT_APPLICABLE" if value == "NOT_APPLICABLE" else "EQUAL")
    compare("", {k:v for k,v in target.items() if k != "runners"}, history)
    for prefix, horse in (("left.", left), ("right.", right)):
        compare(prefix, target["runners"][horse], history["runners"][horse])
    relation = ("DIFFERENT_CONTEXT" if "DIFFERENT" in axes.values() else
                "UNKNOWN_CONTEXT" if "UNKNOWN" in axes.values() else "EXACT_DECLARED_CONTEXT")
    return relation, axes


def _target_meta(pg,pre,race_id,b):
    day,m,n=_identity(race_id)
    try:
        prepared=b.prepare_pre_race(pg,pre,ric31=True,shadow_uniform=True)
        course=b._course(pg.payload,m,n)
        root=pg.payload.get("programme",pg.payload)
        meeting=next(r for r in root["reunions"] if r["numOfficiel"]==m)
        start=validate_calendar(day,m,n,pg.payload,meeting,course)
        _check(prepared.race_id==race_id and prepared.scheduled_start==start,
               "D1_CALENDAR_MISMATCH")
        context=b.course_context(course,meeting=meeting)
        available=max(pg.fetched_at,pre.fetched_at,pg.created_at,pre.created_at)
        _check(available<start-GUARD,"D1_PRE_TOO_LATE")
        population=b.freeze_quinte_status(pg,prepared,available)["status"]
        if prepared.discipline=="ATTELE":
            family="ATTELE_"+context.start if context.start in ("VOLTE","AUTOSTART") else None
        else:
            family={"PLAT":"PLAT","HAIES":"HAIE","STEEPLE":"STEEPLECHASE","MONTE":"MONTE"}.get(prepared.discipline)
        # Unknown surface/going remain unknown, no inference from course name.
        sg=official_surface_ground(course,available_at=pg.fetched_at)
        surface=sg["surface"]
        ground=sg["ground"]
        base = context.distance if course.get("distanceUnit") == "METRE" else None
        pen = course.get("penetrometre")
        pen = pen if isinstance(pen, dict) else {}
        by_number = {row["numPmu"]: row for row in pre.payload["participants"]}
        strict_context={"family":family,"track":context.track,"layout":context.layout,
                        "distance_m":base,"surface":surface if isinstance(surface,str) and surface else None,
                        "ground":ground if isinstance(ground,str) and ground else None,
                        "class":context.grade, "conditions":_label(course.get("conditions")),
                        "sex_condition":_label(course.get("conditionSexe")),
                        "ground_scale":_label(pen.get("echelle")),
                        "runners":{horse:_runner_context(by_number[num], family, base)
                                   for num,horse,status in prepared.roster if status=="PARTANT"}}
        return prepared,course,context,available,population,family,strict_context
    except EvidenceError:
        raise
    except (IdentityError,ValueError,TypeError,KeyError,StopIteration):
        raise EvidenceError("PRE_RACE_SOURCE_REJECTED") from None


@dataclass(frozen=True)
class VerifiedOrdinary:
    race_id: str
    family: str | None
    context: dict
    available_at: datetime
    event_at: datetime
    finish_groups: tuple
    incidents: tuple
    refs: tuple
    hashes: tuple
    declared: object | None


def _ordinary(reader, entry, *, as_of, b):
    _check(isinstance(entry,dict) and set(entry)=={"race_id","refs"},"INVALID_MANIFEST_ENTRY")
    race_id=entry["race_id"]
    refs=_refs(race_id,entry["refs"],target=False,b=b)
    pg,pre,after,result=_read(reader,refs,b)
    prepared,course,context,_,population,family,strict_context=_target_meta(pg,pre,race_id,b)
    _check(population=="ORDINARY","HISTORY_NOT_VERIFIED_ORDINARY")
    try:
        official=b.reconcile_official(prepared,after,result,require_unique_top5=False)
        event=b._ms_datetime(result.payload.get("heureDepart"))
        available=max(after.fetched_at,result.fetched_at,after.created_at,result.created_at)
        _check(event<available<as_of and event<min(after.fetched_at,result.fetched_at),
               "HISTORY_POST_CUTOFF_OR_BAD_EVENT")
        _check(as_of-event<=LOOKBACK,"HISTORY_TOO_OLD")
        ids={n:h for n,h,status in prepared.roster if status=="PARTANT"}
        groups=tuple(tuple(ids[n] for n in group) for group in result.payload["ordreArrivee"])
        finished={h for g in groups for h in g}
        incidents=tuple(sorted(set(ids.values())-finished))
        declared=None
        if prepared.discipline=="ATTELE":
            declared=b.declared_from_archives(pg,pre,after,result)
            _check(declared.quinte_status=="ORDINARY","HISTORY_NOT_VERIFIED_ORDINARY")
        return VerifiedOrdinary(race_id,family,strict_context,available,event,groups,incidents,
                               tuple(r.snapshot_id for r in refs),tuple(r.payload_sha256 for r in refs),declared)
    except EvidenceError:
        raise
    except b.PMUArchiveError:
        raise EvidenceError("D1_READ_UNAVAILABLE") from None
    except (ValueError,KeyError,TypeError):
        raise EvidenceError("OFFICIAL_RECONCILIATION_REJECTED") from None


def restore_manifest(reader, entries, *, as_of, b=None):
    """Exact receipts only; no selection of random history from an index."""
    _check(isinstance(as_of,datetime) and as_of.utcoffset() is not None,"INVALID_CUTOFF")
    _check(isinstance(entries,(list,tuple)) and len(entries)<=250,"MANIFEST_OUT_OF_BUDGET")
    b=_bindings() if b is None else b
    out,excluded=[],[]
    identities=Counter(entry.get("race_id") for entry in entries if isinstance(entry,dict)
                       and isinstance(entry.get("race_id"),str))
    for entry in entries:
        rawid=entry.get("race_id") if isinstance(entry,dict) else None
        race_id=rawid if isinstance(rawid,str) and RACE_ID.fullmatch(rawid) else None
        try:
            _check(race_id is None or identities[race_id]==1,"DUPLICATE_RACE")
            out.append(_ordinary(reader,entry,as_of=as_of,b=b))
        except EvidenceError as exc:
            excluded.append({"race_id":race_id,"reason":str(exc)})
    return out,excluded


def build_descriptive(reader,target_pair,history_quads,*,as_of,b=None):
    """Private descriptive #35 bridge; only official Quinté+ is a target."""
    b=_bindings() if b is None else b
    _check(isinstance(as_of,datetime) and as_of.utcoffset() is not None,"INVALID_CUTOFF")
    _check(isinstance(target_pair,dict) and set(target_pair)=={"race_id","refs"},"INVALID_TARGET")
    target_id=target_pair["race_id"]
    pg,pre=_read(reader,_refs(target_id,target_pair["refs"],target=True,b=b),b)
    prepared,course,ctx,available,pop,family,context=_target_meta(pg,pre,target_id,b)
    _check(pop=="QUINTE_PLUS","TARGET_NOT_VERIFIED_QUINTE_PLUS")
    _check(available<=as_of<prepared.scheduled_start,"TARGET_CUTOFF_INVALID")
    rows,excluded=restore_manifest(reader,history_quads,as_of=as_of,b=b)
    active={h:n for n,h,status in prepared.roster if status=="PARTANT"}
    pairs=[]; covered=set(); coverage=Counter()
    for h in rows:
        if h.race_id==target_id:
            excluded.append({"race_id":h.race_id,"reason":"HISTORY_IS_TARGET"});continue
        if family is None or h.family!=family:
            excluded.append({"race_id":h.race_id,"reason":"DISCIPLINE_OR_START_MISMATCH"});continue
        # Compare only two classified horses; incidents are separate. This is
        # same-family evidence, not a claim of exact class/course or an effect.
        rank={horse:i for i,g in enumerate(h.finish_groups) for horse in g}
        for left,right in combinations(sorted(set(active)&rank.keys()),2):
            proximity, axes = _pair_context(context, h.context, left, right)
            pairs.append({"context_axes":axes, "left":active[left],"right":active[right],"race_id":h.race_id,
                          "comparison":"TIED" if rank[left]==rank[right] else "AHEAD" if rank[left]<rank[right] else "BEHIND",
                          "context_relation":proximity,"event_at":h.event_at.isoformat(),
                          "available_at":h.available_at.isoformat(),"source_refs":h.refs,
                          "source_hashes":h.hashes})
            covered.update((left,right))
            coverage[proximity]+=1
    # Reuse #26's class/near-course/ferrure/driver evidence only inside
    # the same verified attelé departure family; no cross-discipline pooling.
    attel=None
    if family in ("ATTELE_VOLTE","ATTELE_AUTOSTART"):
        same=[h.declared for h in rows if h.family==family and h.declared is not None and h.race_id!=target_id]
        attel=b.factor_evidence(prepared,ctx,b.gain_band(course),same,as_of=as_of)
    return {"race_id":target_id,"population":"QUINTE_PLUS","family":family,"target_source_refs":tuple(s.ref.snapshot_id for s in (pg,pre)),
            "target_available_at":available.isoformat(),"as_of":as_of.isoformat(),
            "ordinary_history_count":len(rows),"excluded":excluded,"context":context,
            "pairs":pairs,"pair_coverage":dict(coverage),"covered_starters":len(covered),
            "starter_count":len(active),"attelage_evidence":attel,"public_p5":None,
            "status":"DESCRIPTIVE_NOT_CALIBRATED" if pairs else "ABSTENTION_NO_COMPARABLE_EVIDENCE"}


def ordinary_day_coverage(reader, day, *, expected_count, as_of, b=None):
    """Consume #26's own authenticated ordinary restore, read-only.
    
    The explicit receipt denominator is not replaced by the archived subset.
    No payload/identity/individual values in the returned aggregate.
    """
    _check(type(expected_count) is int and expected_count>=0,"INVALID_EXPECTED_COUNT")
    _check(isinstance(as_of,datetime) and as_of.utcoffset() is not None,"INVALID_CUTOFF")
    b=_bindings() if b is None else b
    try:
        rows,report=b.restore_training(day,reader=reader)
    except (b.PMUArchiveError, OSError):
        raise EvidenceError("D1_READ_UNAVAILABLE") from None
    counts=Counter();seen=set()
    identities=Counter(row.history.race_id for row in rows)
    for row in rows:
        h=row.history
        if row.quinte_status!="ORDINARY":
            counts["UNVERIFIED_ORDINARY"]+=1
        elif not isinstance(h.race_id,str) or not RACE_ID.fullmatch(h.race_id) or h.race_id.split("/")[0]!=day:
            counts["RECEIPT_IDENTITY_MISMATCH"]+=1
        elif identities[h.race_id]!=1:
            counts["DUPLICATE_RACE"]+=1
        elif (len(h.snapshot_refs)!=4 or len(set(h.snapshot_refs))!=4 or
              not row.source_hashes or len(row.source_hashes)!=4 or
              not all(re.fullmatch(r"[a-f0-9]{64}",s) for s in row.source_hashes)):
            counts["FOUR_PROOF_INVALID"]+=1
        elif not h.event_at < h.available_at < as_of or as_of-h.event_at>LOOKBACK:
            counts["HISTORY_POST_CUTOFF_OR_OLD"]+=1
        else:
            seen.add(h.race_id)
    _check(len(seen)<=expected_count,"RECEIPT_DENOMINATOR_DIVERGENT")
    return {"race_date":day,"population":"ORDINARY_LEARNING_ONLY","expected_count":expected_count,
            "restored_4_of_4":len(seen),"not_reproduced":expected_count-len(seen),
            "excluded":dict(counts),"inventory_complete":report.get("inventory_complete",False),
            "restore_status":report.get("status"),"public_p5":None}


def main(argv=None):
    """Private operator runner, aggregate only; never read writer credentials."""
    import argparse,json,os
    p=argparse.ArgumentParser(description="D1 ordinary read-only coverage")
    p.add_argument("--ordinary-day",required=True)
    p.add_argument("--expected-count",required=True,type=int)
    args=p.parse_args(argv)
    url=os.environ.get("CPK5_ARCHIVE_URL","")
    token=os.environ.get("CPK5_ARCHIVE_READ_TOKEN","")
    if not url or not token:
        print(json.dumps({"status":"MISSING_AUTHENTICATED_D1_CONFIGURATION","restored":None}))
        return 2
    try:
        b=_bindings()
        reader=b.ArchiveReader(url,token)
        out=ordinary_day_coverage(reader,args.ordinary_day,expected_count=args.expected_count,
                                  as_of=datetime.now(timezone.utc),b=b)
        print(json.dumps(out))
        return 0 if out["inventory_complete"] else 1
    except (EvidenceError,ValueError,TypeError,OSError):
        print(json.dumps({"status":"D1_RECETTE_REFUSED","restored":None}))
        return 2


if __name__=="__main__":
    raise SystemExit(main())
