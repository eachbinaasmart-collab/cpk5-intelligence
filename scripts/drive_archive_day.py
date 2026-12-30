"""Archive incrémentale D1 -> coffre Drive. Sans suppression ni apprentissage."""
from __future__ import annotations
import argparse
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo

from app.drive_archive import export_d1_snapshots, pack, archived_d1_snapshot, ArchiveIntegrityError
from app.google_drive_storage import DriveClient, DriveError
from app.pmu_archive_reader import ArchiveReader, sha_json
from app.pmu_archive import PMUArchiveError

def archive_day(day, reader, client, root, *, max_new=12, max_pages=12, reverify=False):
    if type(max_new) is not int or not 1<=max_new<=30:
        raise ValueError("Budget de transferts invalide.")
    refs=reader.list_day_for_archive(day,max_pages=max_pages)
    remote=client.d1_day_index(root,day)
    report={"date":day,"status":"COMPLETE","discovered":len(refs),
            "metadata_verified":0,"full_readback_verified":0,"uploaded":0,
            "deferred":0,"conflicts":0,"remote_orphans":len(set(remote)-{r.snapshot_id for r in refs}),
            "promotion":"NONE"}
    attempted=0
    with tempfile.TemporaryDirectory(prefix="cpk5-d1-drive-") as td:
        work=Path(td)
        for i,ref in enumerate(refs):
            existing=remote.get(ref.snapshot_id)
            if existing is not None:
                if existing["ref_sha256"]!=sha_json(vars(ref)):
                    # Genuine identity conflict; never overwrite and continue others.
                    report["conflicts"]+=1
                    continue
                if existing["checksum_confirmed"] and not reverify:
                    report["metadata_verified"]+=1
                    continue
                try:
                    restored=work/f"restore-{i}.json"
                    client.restore(root,"raw",existing["file_id"],existing["sha256"],restored)
                    if archived_d1_snapshot(restored,ref.snapshot_id).ref!=ref:
                        raise ArchiveIntegrityError("Référence restaurée divergente.")
                    report["full_readback_verified"]+=1
                    continue
                except ArchiveIntegrityError:
                    report["conflicts"]+=1
                    continue
            if attempted>=max_new:
                report["deferred"]+=1
                continue
            attempted+=1
            try:
                source=work/f"capture-{i}.json"
                export_d1_snapshots(reader,[vars(ref)],source)
                bundle=pack(source,work/"outbox","raw")
            except (ArchiveIntegrityError,ValueError):
                # A malformed individual source does not prevent other archives.
                report["conflicts"]+=1
                continue
            result=client.upload(root,bundle["file"],d1_ref=ref)
            report["full_readback_verified"]+=1
            if result["status"]=="UPLOADED_VERIFIED": report["uploaded"]+=1
        if report["conflicts"] or report["remote_orphans"]:
            report["status"]="REVIEW_REQUIRED"
        elif report["deferred"]:
            report["status"]="DEFERRED_BUDGET"
        elif not refs:
            report["status"]="NO_D1_SNAPSHOTS"
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--date",help="Date sportive ISO; défaut : J-1 Paris")
    p.add_argument("--max-new",type=int,default=12)
    p.add_argument("--max-pages",type=int,default=12)
    p.add_argument("--apply",action="store_true",help="Autoriser explicitement l'envoi Drive")
    p.add_argument("--reverify",action="store_true",help="Relire intégralement les archives déjà présentes")
    args=p.parse_args()
    try:
        today=datetime.now(ZoneInfo("Europe/Paris")).date()
        day=date.fromisoformat(args.date) if args.date else today-timedelta(days=1)
        if day>=today:
            raise ValueError("Archiver une journée passée uniquement.")
        if not args.apply:
            print(json.dumps({"mode":"DRY_RUN_NO_NETWORK","date":day.isoformat(),"max_new":args.max_new,"max_pages":args.max_pages}))
            return 0
        # Require a separately provisioned read-only token, not the ingest token.
        reader=ArchiveReader(os.environ.get("CPK5_ARCHIVE_URL",""),os.environ.get("CPK5_ARCHIVE_READ_TOKEN",""))
        client=DriveClient.from_env()
        root=os.environ.get("CPK5_DRIVE_ROOT_ID")
        if not root:
            raise DriveError("Racine Drive non configurée.")
        report=archive_day(day.isoformat(),reader,client,root,max_new=args.max_new,max_pages=args.max_pages,reverify=args.reverify)
        print(json.dumps(report,ensure_ascii=False,allow_nan=False))
        return 1 if report["status"]=="REVIEW_REQUIRED" else 0
    except (DriveError,PMUArchiveError,ArchiveIntegrityError,ValueError,OSError,KeyError,TypeError) as exc:
        # Do not render untrusted transport exceptions or secrets. Drive/Archive
        # error messages are controlled by their modules.
        safe=str(exc) if isinstance(exc,(DriveError,PMUArchiveError,ArchiveIntegrityError)) else "Opération locale invalide ou interrompue."
        p.exit(1,f"CPK5 archivage : {safe}\n")


if __name__=="__main__":
    raise SystemExit(main())
