"""Instantané privé du Quinté+ du jour (date Europe/Paris), avant départ.

Sur Linux/macOS, créer un dossier local hors dépôt et hors synchronisation
avec mkdir -m 700 "$HOME/.cpk5-prive". Exemple pour le 3 janvier 2027,
uniquement le jour même après contrôle du programme officiel :

python -m app.dev3_private_mobile --race 2027-01-03/R1/C4 --expect-title "Prix de Bourgogne" --private-output "$HOME/.cpk5-prive/20270103-R1C4-0800.json"

Deux lectures PMU publiques. Le titre optionnel doit correspondre au libellé
complet (casse et espaces ignorés). Fichier neuf 0600, jamais écrasé.
Importer immédiatement en privé dans un lecteur compatible sporting_facts_v2.
Rejeter après 15 min depuis la capture la plus ancienne ou dès le départ.
Ne jamais publier le JSON. Aucune authentification D1, unité supposée,
prédiction ou sélection. Code 0 si écrit, 1 si refusé, 2 si syntaxe invalide.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
from zoneinfo import ZoneInfo

from app import pmu_client
from app.dev3_sporting_observations import (
    ObservationError, collect_public_observation, project_mobile,
)


def _now():
    return datetime.now(timezone.utc)


def _check_day(day, now):
    if day != now.astimezone(ZoneInfo("Europe/Paris")).date().isoformat():
        raise ObservationError("NOT_TODAY")


def _destination(path):
    if os.name != "posix" or not path.is_absolute() or path.suffix != ".json":
        raise ObservationError("PRIVATE_PATH_REQUIRED")
    folder = path.parent.resolve(strict=True)
    info = folder.stat()
    if (info.st_uid != os.getuid() or info.st_mode & 0o077
            or any((p / ".git").exists() for p in (folder, *folder.parents))):
        raise ObservationError("PRIVATE_DIRECTORY_REQUIRED")
    target = folder / path.name
    if os.path.lexists(target):
        raise ObservationError("OUTPUT_EXISTS")
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--race", required=True, metavar="YYYY-MM-DD/R1/C4")
    parser.add_argument("--expect-title")
    parser.add_argument("--private-output", type=Path, required=True)
    args = parser.parse_args(argv)
    match = re.fullmatch(r"([0-9]{4}-[0-9]{2}-[0-9]{2})/R([1-9][0-9]?)/C([1-9][0-9]?)", args.race)
    if not match:
        parser.error("INVALID_RACE_ID")
    day, meeting, race = match.groups()
    try:
        _check_day(day, _now())
        target = _destination(args.private_output)
        obs = collect_public_observation(day, int(meeting), int(race))
        if obs["race_id"] != args.race:
            raise ObservationError("IDENTITY_MISMATCH")
        if args.expect_title is not None and (
                args.expect_title.casefold().split() != obs["title"].casefold().split()):
            raise ObservationError("TITLE_MISMATCH")
        dto = project_mobile(obs, now=_now(), facts_version=2)
        # Publish a complete file atomically without replacing an earlier capture.
        with tempfile.NamedTemporaryFile(dir=target.parent, mode="w", encoding="utf-8") as tmp:
            json.dump(dto, tmp, ensure_ascii=False, allow_nan=False)
            tmp.flush()
            os.fsync(tmp.fileno())
            now = _now()
            _check_day(day, now)
            project_mobile(obs, now=now, facts_version=2)
            os.link(tmp.name, target)
    except ObservationError as exc:
        print(str(exc) if re.fullmatch("[A-Z_0-9]+", str(exc)) else "INVALID_OBSERVATION")
        return 1
    except pmu_client.PMUError:
        print("SOURCE_UNAVAILABLE")
        return 1
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        print("PRIVATE_EXPORT_FAILED")
        return 1
    print("PRIVATE_MOBILE_V2_SAVED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
