"""Assistant OAuth CPK5 sur ordinateur de confiance, sans divulgation de secrets."""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path

from app.drive_archive import ArchiveIntegrityError, pack
from app.google_drive_storage import DriveClient, DriveError, OAuthRefresh, SCOPE, Transport

KEYS = ("CPK5_DRIVE_CLIENT_ID", "CPK5_DRIVE_CLIENT_SECRET", "CPK5_DRIVE_REFRESH_TOKEN")


def private_path(path):
    path = Path(path).expanduser().resolve()
    if any((p / ".git").exists() for p in (path.parent, *path.parent.parents)):
        raise DriveError("Conserver les identifiants hors de tout dépôt Git.")
    if not path.parent.is_dir():
        raise DriveError("Créer d'abord le dossier privé de destination.")
    return path


def load_credentials(path):
    if not path.is_file():
        raise DriveError("Fichier d'autorisation CPK5 absent.")
    if os.name == "posix" and path.stat().st_mode & 0o077:
        raise DriveError("Fichier d'autorisation non privé : chmod 600 requis.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        selected = {k: data[k] for k in KEYS}
    except (ValueError, KeyError, TypeError, OSError):
        raise DriveError("Fichier d'autorisation CPK5 invalide; aucun secret affiché.") from None
    if not all(isinstance(v, str) and v.strip() for v in selected.values()):
        raise DriveError("Identifiants OAuth incomplets.")
    return selected


def authorize(client_config):
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        raise DriveError("Installer requirements-drive-auth.txt sur cet ordinateur.") from None
    try:
        config = json.loads(Path(client_config).expanduser().read_text(encoding="utf-8"))
        if not isinstance(config, dict) or not isinstance(config.get("installed"), dict):
            raise DriveError("Le JSON doit provenir d'un client OAuth de type Application de bureau.")
        installed = config["installed"]
        if (installed.get("auth_uri") not in {"https://accounts.google.com/o/oauth2/auth",
                                               "https://accounts.google.com/o/oauth2/v2/auth"}
                or installed.get("token_uri") != "https://oauth2.googleapis.com/token"):
            raise DriveError("Points de terminaison OAuth Google inattendus.")
        flow = InstalledAppFlow.from_client_config(config, [SCOPE], autogenerate_code_verifier=True)
        creds = flow.run_local_server(host="127.0.0.1", port=0, access_type="offline",
                                      prompt="consent",
                                      authorization_prompt_message="Autorisez CPK5 dans votre navigateur Google.",
                                      timeout_seconds=300)
        values = dict(zip(KEYS, (creds.client_id, creds.client_secret, creds.refresh_token)))
        if not all(isinstance(v, str) and v.strip() for v in values.values()):
            raise DriveError("Jeton de renouvellement absent; revoir le consentement Google.")
        return values
    except DriveError:
        raise
    except Exception:
        raise DriveError("Consentement non terminé; vérifier le client Desktop et le navigateur.") from None


def make_client(values, owner):
    transport = Transport()
    return DriveClient(OAuthRefresh(*(values[k] for k in KEYS), transport=transport),
                       owner, transport=transport)


def save_credentials(path, values, owner):
    # O_EXCL prevents overwriting an existing file. On Windows use the user's
    # private profile folder and do not share or sync that folder.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({**values, "CPK5_DRIVE_OWNER_EMAIL": owner}, f)


def test_storage(client):
    """Only synthetic data; no other file is shared, modified or deleted."""
    init = client.init()
    root = init["root_id"]
    with tempfile.TemporaryDirectory(prefix="cpk5-probe-") as td:
        tmp = Path(td)
        source = tmp / "probe.json"
        source.write_text(json.dumps({"test_only": True, "purpose": "CPK5 OAuth storage probe v1",
                                      "forecast_races": 0, "settled_races": 0, "metrics": {}}),
                          encoding="utf-8")
        bundle = pack(source, tmp / "outbox", "reports")
        receipt = client.upload(root, bundle["file"])
        restored = tmp / "restored.json"
        client.restore(root, "reports", receipt["file_id"], bundle["sha256"], restored)
        if source.read_bytes() != restored.read_bytes():
            raise DriveError("Restauration différente de l'original synthétique.")
    return {"root_id": root, "archive": receipt, "restoration_verified": True,
            "test_only": True}


def onboard(*, credentials, owner, client_config=None, apply_test=False):
    if not isinstance(owner, str) or "@" not in owner or not owner.strip():
        raise DriveError("Adresse Google du propriétaire requise.")
    path = private_path(credentials)
    existing = path.exists()
    if existing:
        values = load_credentials(path)
    elif client_config:
        values = authorize(client_config)
    else:
        raise DriveError("Indiquer --client-config pour la première autorisation.")
    client = make_client(values, owner)
    status = client.status()  # fresh refresh grant and read-only owner/quota check
    if not existing:
        save_credentials(path, values, owner)
    result = {"oauth": "VERIFIED", "status": status, "write_test": "NOT_REQUESTED"}
    if apply_test:
        # Credentials already saved; retry can reuse them if storage fails.
        result["write_test"] = test_storage(client)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--credentials", required=True, help="Fichier privé OAuth CPK5; créé ou réutilisé")
    parser.add_argument("--owner-email", required=True, help="Compte Google attendu")
    parser.add_argument("--client-config", help="JSON du client Desktop téléchargé depuis Google Cloud")
    parser.add_argument("--apply-test", action="store_true",
                        help="Créer/retrouver le coffre privé et tester un upload/restauration synthétique")
    args = parser.parse_args()
    try:
        report = onboard(credentials=args.credentials, owner=args.owner_email,
                         client_config=args.client_config, apply_test=args.apply_test)
    except Exception as exc:
        # DriveError strings are controlled by our modules; never display raw
        # library errors, credentials, URLs, config, or a Google response body.
        message = str(exc) if isinstance(exc, (DriveError, ArchiveIntegrityError)) else "Opération locale interrompue."
        parser.exit(1, f"CPK5 OAuth : {message}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
