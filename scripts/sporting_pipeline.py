"""CLI du pilote CPK5 : uniquement GET D1 et journal SQLite local.

Exécuter depuis la racine: python -m scripts.sporting_pipeline --help
Ne jamais fournir les secrets sur la ligne de commande.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from app.pmu_archive_reader import ArchiveReader, SnapshotRef, PMUArchiveError
from app.pmu_sporting_bridge import SportingReview
from app.ric_ledger import RICReview
from app.ric31_ledger import RIC31Review, RIC31Ledger
from app.sporting_ledger import SportingLedger, replay_baseline, summarize
from app.drive_archive import archived_d1_snapshot, digest_file


def _json_file(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cli = parser.add_subparsers(dest="command", required=True)
    discovery = cli.add_parser("list", help="Lister des références D1, sans payload")
    discovery.add_argument("date")
    discovery.add_argument("type", choices=["programme","participants","result"])
    discovery.add_argument("--meeting", type=int)
    discovery.add_argument("--race", type=int)
    for cmd in ("freeze", "settle", "freeze-31", "settle-31"):
        sub = cli.add_parser(cmd)
        sub.add_argument("--db", required=True)
        sub.add_argument("--manifest", required=True)
    report = cli.add_parser("report")
    report.add_argument("--db", required=True)
    report.add_argument("--start", help="UTC ISO start inclusive")
    report.add_argument("--end", help="UTC ISO end exclusive")
    report31 = cli.add_parser("report-31", help="Journal prospectif RIC 3.1 dédié")
    report31.add_argument("--db", required=True)
    replay = cli.add_parser("replay", help="Rejeu historique de la référence musicale, sans écriture du journal")
    replay.add_argument("--manifest", required=True, help="JSON contenant une liste de manifestes")
    replay_archive = cli.add_parser("replay-archive", help="Rejeu local à partir d'exports D1 restaurés depuis le coffre")
    replay_archive.add_argument("--manifest", required=True, help="Liste de manifestes capture_file/capture_sha256/snapshot_id")
    args = parser.parse_args()
    try:
        if args.command == "report-31":
            if not Path(args.db).is_file():
                raise ValueError("Journal SQLite RIC 3.1 inexistant.")
            output = RIC31Ledger(args.db,create=False).report()
        elif args.command == "report":
            # Ne pas créer une DB vide si le chemin de rapport est erroné.
            if not Path(args.db).is_file():
                raise ValueError("Journal SQLite inexistant.")
            output = SportingLedger(args.db).report(start=args.start, end=args.end)
        elif args.command=="replay-archive":
            manifest=_json_file(args.manifest)
            if not isinstance(manifest,list):
                raise ValueError("Liste de manifestes requise.")
            evaluated,rejected,seen=[],[],set()
            for i,m in enumerate(manifest):
                try:
                    items=[]
                    for k in ("programme","pre","after","result"):
                        ref=m[k]
                        if digest_file(ref["capture_file"])[0]!=ref["capture_sha256"]:
                            raise ValueError("Empreinte externe de l'export restauré divergente.")
                        items.append(archived_d1_snapshot(ref["capture_file"],ref["snapshot_id"]))
                    row=replay_baseline(*items)
                    if row["race_id"] in seen:
                        raise ValueError("Course dupliquée dans le replay.")
                    seen.add(row["race_id"])
                    evaluated.append(row)
                except (ValueError,KeyError,TypeError,OSError) as exc:
                    rejected.append({"manifest_index":i,"reason":str(exc)})
            output={"mode":"HISTORICAL_REPLAY_ONLY","source":"RESTORED_D1_EXPORT_TRUSTED_COPY",
                    "evaluated_races":len(evaluated),"excluded":rejected,"races":evaluated,"summary":summarize(evaluated)}
        else:
            reader = ArchiveReader(os.environ.get("CPK5_ARCHIVE_URL", ""), os.environ.get("CPK5_ARCHIVE_READ_TOKEN") or os.environ.get("CPK5_ARCHIVE_TOKEN", ""))
            if args.command == "list":
                output = reader.list_metadata(args.date, args.type, args.meeting, args.race)
            else:
                def load(manifest, key):
                    return reader.read(SnapshotRef(**manifest[key]))
                manifest = _json_file(args.manifest)
                if args.command == "replay":
                    if not isinstance(manifest, list):
                        raise ValueError("Manifestes de replay attendus sous forme de liste.")
                    evaluated, rejected, seen = [], [], set()
                    for m in manifest:
                        try:
                            candidate = replay_baseline(*(load(m, key) for key in ("programme","pre","after","result")))
                            if candidate["race_id"] in seen:
                                raise ValueError("Course déjà présente dans ce replay.")
                            seen.add(candidate["race_id"])
                            evaluated.append(candidate)
                        except (ValueError, KeyError, TypeError, PMUArchiveError) as exc:
                            rejected.append({"reason": str(exc), "manifest_index": len(evaluated)+len(rejected)})
                    output = {"mode": "HISTORICAL_REPLAY_ONLY", "evaluated_races": len(evaluated),
                              "excluded": rejected, "races": evaluated, "summary": summarize(evaluated)}
                else:
                    if args.command in ("settle","settle-31") and not Path(args.db).is_file():
                        raise ValueError("Journal SQLite inexistant.")
                    programme, pre = load(manifest, "programme"), load(manifest, "pre")
                    if args.command in ("freeze-31","settle-31"):
                        ledger31=RIC31Ledger(args.db,create=args.command=="freeze-31")
                        if args.command=="freeze-31":
                            review31=RIC31Review.model_validate(manifest["ric31_review"])
                            output=ledger31.forecast(programme,pre,review31)
                        else:
                            output=ledger31.settle(programme,pre,load(manifest,"after"),load(manifest,"result"))
                    else:
                        ledger = SportingLedger(args.db)
                        if args.command == "freeze":
                            review = SportingReview.model_validate(manifest["review"]) if "review" in manifest else None
                            ric_review = RICReview.model_validate(manifest["ric_review"]) if "ric_review" in manifest else None
                            output = ledger.forecast(programme, pre, review, ric_review=ric_review)
                        else:
                            output = ledger.settle(programme, pre, load(manifest, "after"), load(manifest, "result"))
        print(json.dumps(output, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, KeyError, TypeError, PMUArchiveError) as exc:
        parser.exit(1, f"CPK5: {exc}\n")


if __name__ == "__main__":
    main()
