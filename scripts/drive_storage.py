"""Gestion d'archives CPK5. Sans action distante implicite.

python -m scripts.drive_storage --help
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path

from app.drive_archive import (CATEGORIES, ENTRY_BY_CATEGORY, pack, inspect_archive, restore_archive,
                               export_d1_snapshots, ArchiveIntegrityError,digest_file)
from app.google_drive_storage import DriveClient, DriveError
from app.pmu_archive_reader import ArchiveReader
from app.pmu_archive import PMUArchiveError


def _root():
    value=os.environ.get("CPK5_DRIVE_ROOT_ID")
    if not value:
        raise DriveError("CPK5_DRIVE_ROOT_ID non configuré; initialiser le dossier CPK5.")
    return value


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    sub=cli.add_subparsers(dest="command",required=True)
    p=sub.add_parser("pack",help="Créer un ZIP local sans appeler Google")
    p.add_argument("--category",choices=list(ENTRY_BY_CATEGORY),required=True)
    p.add_argument("--input",required=True)
    p.add_argument("--outbox",required=True)
    e=sub.add_parser("export-d1",help="Exporter en GET des snapshots D1 exacts et leurs reçus")
    e.add_argument("--references",required=True,help="JSON: liste des références exactes")
    e.add_argument("--output",required=True)
    sub.add_parser("status",help="Vérifier identité et quota du compte autorisé")
    init=sub.add_parser("init",help="Créer/retrouver le coffre CPK5 privé")
    init.add_argument("--apply",action="store_true",help="Autoriser explicitement la création des dossiers")
    sync=sub.add_parser("sync",help="Inspecter ou téléverser les ZIP de l'outbox")
    sync.add_argument("--outbox",required=True)
    sync.add_argument("--apply",action="store_true",help="Autoriser explicitement les uploads")
    sync.add_argument("--max-files",type=int,default=20)
    sync.add_argument("--reverify",action="store_true",help="Ignorer les reçus locaux et relire les archives distantes")
    sync.add_argument("--offset",type=int,default=0,help="Décalage dans les archives à traiter; utile pour les audits")
    listing=sub.add_parser("list",help="Lister les archives d'une catégorie")
    listing.add_argument("--category",choices=list(CATEGORIES),required=True)
    local=sub.add_parser("restore-local",help="Restaurer un ZIP local vers un fichier neuf")
    local.add_argument("--archive",required=True)
    local.add_argument("--output",required=True)
    local.add_argument("--sha256",required=True)
    restore=sub.add_parser("restore",help="Télécharger et restaurer un ZIP Drive vérifié, sans écrasement")
    restore.add_argument("--category",choices=list(CATEGORIES),required=True)
    restore.add_argument("--file-id",required=True)
    restore.add_argument("--sha256",required=True)
    restore.add_argument("--output",required=True)
    args=cli.parse_args()
    try:
        if args.command=="pack":
            output=pack(args.input,args.outbox,args.category)
        elif args.command=="export-d1":
            reader=ArchiveReader(os.environ.get("CPK5_ARCHIVE_URL",""),
                                 os.environ.get("CPK5_ARCHIVE_READ_TOKEN") or os.environ.get("CPK5_ARCHIVE_TOKEN",""))
            output=export_d1_snapshots(reader,json.loads(Path(args.references).read_text()),args.output)
        elif args.command=="restore-local":
            output=restore_archive(args.archive,args.output,expected_sha=args.sha256)
        elif args.command=="sync":
            if not 1<=args.max_files<=100 or args.offset<0:
                raise DriveError("Budget de fichiers invalide.")
            folder=Path(args.outbox)
            if not folder.is_dir():
                raise DriveError("Outbox inexistante.")
            candidates=sorted(folder.glob("cpk5-*.zip"))
            receipts=folder/".receipts"
            root_hint=os.environ.get("CPK5_DRIVE_ROOT_ID")
            already=[]; pending=[]
            for path in candidates:
                receipt=receipts/(path.stem+".json")
                if not args.reverify and root_hint and receipt.is_file():
                    try:
                        r=json.loads(receipt.read_text())
                        if (r["root_id"]==root_hint and r["status"] in {"UPLOADED_VERIFIED","ALREADY_PRESENT_VERIFIED"}
                            and r["sha256"]==path.stem.split("-")[-1] and digest_file(path)==(r["sha256"],r["size"])):
                            already.append(path.name)
                            continue
                    except (OSError,ValueError,KeyError,TypeError):
                        pass
                pending.append(path)
            selected=pending[args.offset:args.offset+args.max_files]
            deferred=len(pending)-len(selected)
            if not args.apply:
                output={"status":"DRY_RUN_NO_GOOGLE_CALLS","selected":[{"name":p.name,**inspect_archive(p)} for p in selected],
                        "previously_verified_local_receipts":len(already),"deferred":deferred}
            else:
                client=DriveClient.from_env()
                confirmed=[]
                # Stop at first error, don't risk blind retries or delete local files.
                for p in selected:
                    try:
                        root=_root()
                        result=client.upload(root,p)
                        confirmed.append(result)
                        receipts.mkdir(mode=0o700,exist_ok=True)
                        # Local sync cursor, not a remote proof of continued availability.
                        # Always retain independently the archive receipt/hash for restores.
                        fd,temp=tempfile.mkstemp(dir=receipts,prefix=".receipt-")
                        try:
                            with os.fdopen(fd,"w") as f:
                                json.dump({**result,"root_id":root},f)
                            os.replace(temp,receipts/(p.stem+".json"))
                        finally:
                            Path(temp).unlink(missing_ok=True)
                    except (DriveError,ArchiveIntegrityError,OSError) as exc:
                        print(json.dumps({"status":"STOPPED","confirmed":confirmed,"blocked_file":p.name,
                                          "reason":str(exc)},ensure_ascii=False,indent=2))
                        return 1
                output={"status":"VERIFIED" if confirmed else "NO_PENDING_UPLOADS_NO_REMOTE_VERIFICATION","confirmed":confirmed,"previously_verified_local_receipts":len(already),"deferred":deferred}
        elif args.command=="init" and not args.apply:
            output={"status":"DRY_RUN_NO_GOOGLE_CALLS","root":"CPK5 Intelligence","folders":CATEGORIES}
        else:
            client=DriveClient.from_env()
            if args.command=="init":
                output=client.init()
            elif args.command=="status":
                output=client.status()
            elif args.command=="list":
                output=client.list_archives(_root(),args.category)
            else:
                output=client.restore(_root(),args.category,args.file_id,args.sha256,args.output)
        print(json.dumps(output,ensure_ascii=False,indent=2,allow_nan=False))
        return 0
    except (ValueError,KeyError,TypeError,OSError,DriveError,PMUArchiveError) as exc:
        # Never render raw config, access token, URL or response body.
        cli.exit(1,f"CPK5 stockage: {exc}\n")


if __name__=="__main__":
    raise SystemExit(main())
