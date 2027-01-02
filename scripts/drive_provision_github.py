"""Provision only verified Drive credentials to the dedicated GitHub environment.

Run locally on the owner's trusted PC; no secrets on the command line or in
the output. This tool never enables a schedule, creates an environment, or
changes branch policies or repository secrets.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

from app.google_drive_storage import DriveError, _id
from scripts.drive_onboard import KEYS, private_path, load_credentials, make_client

REPO="eachbinaasmart-collab/cpk5-intelligence"
ENVIRONMENT="cpk5-drive-archive"
GATE="CPK5_DRIVE_SYNC_ENABLED"


class ProvisionError(RuntimeError):
    pass


def run_gh(args, *, value=None):
    gh=shutil.which("gh")
    if not gh:
        raise ProvisionError("GitHub CLI absent; installer la version officielle gratuite.")
    try:
        # Secrets are sent via stdin only; suppress ALL child output on failure.
        run=subprocess.run([gh,*args],input=value,text=True,capture_output=True,timeout=60,
                           env={**os.environ,"GH_PROMPT_DISABLED":"1","GH_DEBUG":""})
    except (OSError,subprocess.TimeoutExpired):
        raise ProvisionError("GitHub CLI non disponible ou délai dépassé.") from None
    if run.returncode:
        raise ProvisionError("GitHub CLI a refusé l'opération; vérifier l'authentification et l'environnement.")
    return run.stdout


def read_json(args, run=run_gh):
    try:
        return json.loads(run(args))
    except (ValueError,TypeError):
        raise ProvisionError("Réponse GitHub non exploitable.") from None


def check_destination(run=run_gh):
    base=f"repos/{REPO}/environments/{ENVIRONMENT}"
    env=read_json(["api",base],run)
    policy=env.get("deployment_branch_policy") or {}
    if policy.get("custom_branch_policies") is not True or policy.get("protected_branches") is not False:
        raise ProvisionError("L'environnement doit restreindre explicitement ses déploiements à main.")
    branches=read_json(["api",base+"/deployment-branch-policies"],run)
    if branches.get("total_count")!=1 or len(branches.get("branch_policies",[]))!=1:
        raise ProvisionError("Politique de branches ambiguë; aucune transmission.")
    branch=branches["branch_policies"][0]
    if branch.get("name")!="main" or branch.get("type","branch")!="branch":
        raise ProvisionError("La seule branche autorisée doit être main.")
    gate=read_json(["api",f"repos/{REPO}/actions/variables/{GATE}"],run)
    if str(gate.get("value","")).strip().lower()!="false":
        raise ProvisionError("Définir explicitement la variable de synchronisation à false avant de provisionner.")
    response=read_json(["api",base+"/secrets?per_page=100"],run)
    names=response.get("secrets",[])
    if response.get("total_count")!=len(names):
        raise ProvisionError("Inventaire de secrets incomplet.")
    return {x["name"] for x in names}


def provision(credentials, receipt, *, apply=False, replace=False, run=run_gh):
    path=private_path(credentials)
    values=load_credentials(path)
    private=json.loads(path.read_text(encoding="utf-8"))
    owner=private.get("CPK5_DRIVE_OWNER_EMAIL")
    if not isinstance(owner,str) or "@" not in owner:
        raise ProvisionError("Adresse propriétaire absente du fichier local.")
    r=json.loads(Path(receipt).read_text(encoding="utf-8"))
    if (r.get("oauth")!="VERIFIED" or r.get("status",{}).get("account_verified") is not True
            or not isinstance(r.get("write_test"),dict) or r["write_test"].get("restoration_verified") is not True):
        raise ProvisionError("Reçu local du test OAuth complet requis.")
    root=_id(r["write_test"].get("root_id"))
    values.update(CPK5_DRIVE_OWNER_EMAIL=owner,CPK5_DRIVE_ROOT_ID=root)
    report={"mode":"LOCAL_DRY_RUN" if not apply else "PROVISIONED",
            "repository":REPO,"environment":ENVIRONMENT,"secret_names":list(values),"activated":False}
    if not apply:
        return report
    existing=check_destination(run)
    if existing.intersection(values) and not replace:
        raise ProvisionError("Des secrets Drive existent déjà. Aucun remplacement sans --replace.")
    client=make_client(values,owner)
    # Check revoked/wrong account and root ownership before transfer.
    client.status()
    client._category_folder(root,"raw")
    completed=[]
    for key,value in values.items():
        try:
            run(["secret","set",key,"--repo",REPO,"--env",ENVIRONMENT],value=value)
        except ProvisionError:
            # Names only; rerun after resolving partial provisioning explicitly.
            raise ProvisionError("Transfert interrompu; secrets confirmés : "+", ".join(completed or ["aucun"])) from None
        completed.append(key)
    if not set(values)<=check_destination(run):
        raise ProvisionError("Liste de secrets distante incomplète; synchronisation non activée.")
    report["confirmed_names"]=completed
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    local=os.environ.get("LOCALAPPDATA")
    default=Path(local)/"CPK5"/"OAuth" if local else None
    p.add_argument("--credentials",default=str(default/"drive_credentials.json") if default else None)
    p.add_argument("--receipt",default=str(default/"test_receipt.json") if default else None)
    p.add_argument("--apply",action="store_true")
    p.add_argument("--replace",action="store_true",help="Autoriser explicitement la rotation de secrets existants")
    args=p.parse_args()
    if not args.credentials or not args.receipt:p.error("Fichier de secrets et reçu privés requis.")
    try:
        output=provision(args.credentials,args.receipt,apply=args.apply,replace=args.replace)
        print(json.dumps(output,ensure_ascii=False))
        return 0
    except Exception as exc:
        message=str(exc) if isinstance(exc,(DriveError,ProvisionError)) else "Contrôle local interrompu; aucun détail sensible affiché."
        p.exit(1,f"CPK5 provision : {message}\n")


if __name__=="__main__":
    raise SystemExit(main())
