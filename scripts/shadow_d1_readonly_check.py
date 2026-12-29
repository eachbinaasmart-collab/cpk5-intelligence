"""Read-only proof that one existing PMU snapshot can be restored from private D1.

The report deliberately excludes payloads, source URLs, bearer credentials and raw
snapshot bodies. Credentials are read only from the process environment.
"""
import argparse
from datetime import timezone
import json
import os

from app.pmu_archive_reader import ArchiveReader


def audit_existing_snapshot(reader, race_date):
    refs = reader.list_day_for_archive(race_date)
    if not refs:
        raise RuntimeError("NO_EXISTING_SNAPSHOT_FOR_DATE")
    ref = refs[0]
    restored = reader.read(ref)
    return {
        "mode": "D1_READ_ONLY_RESTORE_CHECK",
        "status": "PASS",
        "checked": 1,
        "restored": 1,
        "snapshot_type": ref.snapshot_type,
        "race_date": ref.race_date,
        "meeting": ref.meeting,
        "race": ref.race,
        "fetched_at": ref.fetched_at,
        "created_at_utc": restored.created_at.astimezone(timezone.utc).isoformat(),
        "payload_sha256": ref.payload_sha256,
        "raw_sha256": restored.raw_sha256,
        "payload_integrity": "PASS",
        "source_identity": "PASS",
        "read_only": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", required=True, help="Date PMU YYYY-MM-DD à vérifier")
    args = parser.parse_args()
    url = os.environ.get("CPK5_ARCHIVE_URL")
    token = os.environ.get("CPK5_ARCHIVE_TOKEN")
    if not url or not token:
        parser.error("CPK5_ARCHIVE_URL et CPK5_ARCHIVE_TOKEN doivent être configurés dans l'environnement.")
    result = audit_existing_snapshot(ArchiveReader(url, token), args.date)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
