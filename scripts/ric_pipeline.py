"""Offline experimental RIC CLI; only reads verified restored archives.

Run from the repository root: python -m scripts.ric_pipeline --help
"""
import argparse
import json
from datetime import datetime
from pathlib import Path

from app.drive_archive import archived_d1_snapshot,digest_file
from app.ric_engine import RICRace,simulate_ric,RIC31Request,simulate_ric31
from app.ric_risk import RiskContext,RiskHistoryRace,history_profile,walk_forward
from app.ric_history import history_from_archives,fit_confrontations
from app.ric_postrace import audit_postrace_capture,fit_postrace_capture
from app.ric_benchmark import load_trot_dq_benchmark
from app.ric_holdout import HoldoutArchive, run_holdout
from app.ric_label_holdout import LabelArchive, label_holdout
from app.ric_reviewed_result import ReviewedRace, reconcile_reviewed_result
from app.sporting_effects import declared_from_archives, fit_effects, gain_band, Geometry
from app.sporting_foundation import course_context
from app.pmu_archive_reader import utc_time
from app.pmu_sporting_bridge import _course, _ms_datetime
from app.quinte_cohort import PRE_START


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def fit_archive(manifest, *, as_of, distance, target):
    if not isinstance(manifest,list) or not manifest:
        raise ValueError("Liste non vide de courses historiques requise.")
    history=[]
    for m in manifest:
        items=[]
        for k in ("programme","pre","after","result"):
            ref=m[k]
            if digest_file(ref["capture_file"])[0]!=ref["capture_sha256"]:
                raise ValueError("Empreinte de l'archive restaurée divergente.")
            items.append(archived_d1_snapshot(ref["capture_file"],ref["snapshot_id"]))
        history.append(history_from_archives(*items))
    report=fit_confrontations(history,as_of=as_of,target_distance_m=distance,target_race_id=target)
    return dict(report,source="RESTORED_D1_EXPORT_TRUSTED_COPY",mode="HISTORICAL_GRAPH_PILOT_ONLY")


def fit_effect_archive(manifest):
    """Read only restored hash-pinned D1 snapshots; geometry is a reviewed input."""
    def snap(ref):
        if digest_file(ref["capture_file"])[0]!=ref["capture_sha256"]:
            raise ValueError("Empreinte de l’archive restaurée divergente.")
        return archived_d1_snapshot(ref["capture_file"],ref["snapshot_id"])
    as_of=utc_time(manifest["as_of"])
    target=manifest["target"]
    programme=snap(target["programme"])
    if programme.ref.snapshot_type!="programme":
        raise ValueError("Programme cible requis.")
    c=_course(programme.payload,target["meeting"],target["race"])
    if (max(programme.created_at,programme.fetched_at)>as_of
            or as_of>=_ms_datetime(c.get("heureDepart")) or c.get("statut") not in PRE_START
            or c.get("discipline")!="ATTELE"):
        raise ValueError("Contexte cible non attesté avant le départ.")
    rows=[]
    for m in manifest["races"]:
        g=m.get("geometry")
        geometry=Geometry(g["front_width"],g["reference"],utc_time(g["available_at"])) if g is not None else None
        rows.append(declared_from_archives(*(snap(m[k]) for k in ("programme","pre","after","result")),geometry=geometry))
    return fit_effects(rows,target_context=course_context(c),target_gain_band=gain_band(c),
                       as_of=as_of,target_race_id=f"{programme.ref.race_date}/R{target['meeting']}/C{target['race']}")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    sim=sub.add_parser("simulate")
    sim.add_argument("--input",required=True)
    sim31=sub.add_parser("simulate-31")
    sim31.add_argument("--input",required=True)
    profile=sub.add_parser("risk-profile")
    profile.add_argument("--input",required=True)
    walk=sub.add_parser("risk-walk-forward")
    walk.add_argument("--history",required=True)
    holdout=sub.add_parser("risk-holdout")
    holdout.add_argument("--history",required=True)
    labels=sub.add_parser("label-holdout")
    labels.add_argument("--history",required=True)
    labels.add_argument("--labels",required=True)
    reconcile=sub.add_parser("reconcile-reviewed-result")
    reconcile.add_argument("--input",required=True)
    effects=sub.add_parser("fit-effects")
    effects.add_argument("--manifest",required=True)
    fit=sub.add_parser("fit-archive")
    fit.add_argument("--manifest",required=True)
    fit.add_argument("--as-of",required=True,help="ISO timestamp with timezone")
    fit.add_argument("--distance",required=True,type=int)
    fit.add_argument("--target-race-id",required=True)
    audit=sub.add_parser("audit-postrace")
    audit.add_argument("--capture",required=True)
    hist=sub.add_parser("fit-postrace")
    hist.add_argument("--capture",required=True)
    hist.add_argument("--discipline",choices=["ATTELE","MONTE","HAIES","STEEPLE"],required=True)
    hist.add_argument("--as-of",required=True,help="ISO timestamp with timezone")
    hist.add_argument("--distance",type=int,required=True)
    hist.add_argument("--target-race-id",required=True)
    sub.add_parser("risk-benchmark")
    args=p.parse_args()
    try:
        if args.command=="fit-effects":
            output=fit_effect_archive(load(args.manifest))
        elif args.command=="simulate":
            output=simulate_ric(RICRace.model_validate(load(args.input)))
        elif args.command=="simulate-31":
            output=simulate_ric31(RIC31Request.model_validate(load(args.input)))
        elif args.command=="risk-profile":
            output=history_profile(RiskContext.model_validate(load(args.input)))
        elif args.command=="risk-walk-forward":
            output=walk_forward([RiskHistoryRace.model_validate(r) for r in load(args.history)])
        elif args.command=="risk-holdout":
            output=run_holdout(HoldoutArchive.model_validate(load(args.history)))
        elif args.command=="label-holdout":
            output=label_holdout(HoldoutArchive.model_validate(load(args.history)),
                                 LabelArchive.model_validate(load(args.labels)))
        elif args.command=="reconcile-reviewed-result":
            output=reconcile_reviewed_result(ReviewedRace.model_validate(load(args.input)))
        elif args.command=="risk-benchmark":
            output=load_trot_dq_benchmark()
        elif args.command=="audit-postrace":
            _,output=audit_postrace_capture(args.capture)
        elif args.command=="fit-postrace":
            output=fit_postrace_capture(args.capture,discipline=args.discipline,
                                       as_of=datetime.fromisoformat(args.as_of),distance=args.distance,
                                       target_race_id=args.target_race_id)
        else:
            output=fit_archive(load(args.manifest),as_of=datetime.fromisoformat(args.as_of),
                               distance=args.distance,target=args.target_race_id)
        print(json.dumps(output,ensure_ascii=False,indent=2,allow_nan=False))
    except (ValueError,KeyError,TypeError,OSError) as exc:
        p.exit(1,f"CPK5-RIC: {exc}\n")


if __name__=="__main__":
    main()
