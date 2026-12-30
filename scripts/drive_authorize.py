"""Autorisation OAuth locale, sur l'ordinateur de l'utilisateur.

Télécharger un client OAuth Desktop depuis Google Cloud. Ce script demande
uniquement drive.file et enregistre les valeurs dans un fichier neuf 0600.
Il n'est pas lancé par CI ni par le serveur CPK5.
"""
import argparse
import json
import os
from pathlib import Path

from app.google_drive_storage import SCOPE


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--client-config",required=True,help="JSON du client OAuth Desktop")
    cli.add_argument("--output",required=True,help="Fichier privé neuf; hors dépôt Git")
    args=cli.parse_args()
    output=Path(args.output).resolve()
    if output.exists():
        cli.exit(1,"Destination existante; aucune modification.\n")
    if any((parent/".git").exists() for parent in (output.parent,*output.parent.parents)):
        cli.exit(1,"Stocker les secrets hors de tout dépôt Git.\n")
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
        flow=InstalledAppFlow.from_client_secrets_file(args.client_config, [SCOPE])
        credentials=flow.run_local_server(host="localhost",port=0,access_type="offline",
                                          prompt="consent",authorization_prompt_message="Autorisez CPK5 dans la fenêtre Google de votre navigateur.")
        if not credentials.refresh_token:
            cli.exit(1,"Jeton offline absent; revoir la configuration OAuth.\n")
        data={"CPK5_DRIVE_CLIENT_ID":credentials.client_id,"CPK5_DRIVE_CLIENT_SECRET":credentials.client_secret,
              "CPK5_DRIVE_REFRESH_TOKEN":credentials.refresh_token}
        fd=os.open(output,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,"w") as f:
            json.dump(data,f)
        print("Autorisation acquise. Fichier privé créé; transférer ces valeurs dans un gestionnaire de secrets. Ne pas partager le fichier.")
    except ImportError:
        cli.exit(1,"Installer requirements-drive-auth.txt sur l'ordinateur de confiance.\n")
    except Exception:
        cli.exit(1,"Autorisation Google non terminée. Vérifier le client Desktop, le consentement et la destination.\n")


if __name__=="__main__":
    main()
