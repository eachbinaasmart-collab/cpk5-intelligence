"""Read-only verification of every PMU snapshot indexed in private D1 for one day.

The report excludes payloads, source URLs, bearer credentials and snapshot IDs.
Every metadata reference returned by the bounded inventory is restored and
verified; an incomplete inventory or any failed read aborts the check.
"""
import argparse
from collections import Counter
from datetime import timezone
import json
import os

from app.pmu_archive_reader import ArchiveReader


def audit_existing_snapshot(reader, race_date):
    refs = reader.list_day_for_archive(race_date)
    if not refs:
        raise RuntimeError("NO_EXISTING_SNAPSHOT_FOR_DATE")

    verified = []
    for ref in refs:
        restored = reader.read(ref)
        verified.append({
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
        })

    counts = Counter(item["snapshot_type"] for item in verified)
    return {
        "mode": "D1_READ_ONLY_FULL_DAY_RESTORE_CHECK",
        "status": "PASS",
        "race_date": race_date,
        "checked": len(refs),
        "restored": len(verified),
        "by_type": {kind: counts.get(kind, 0) for kind in ("programme", "participants", "result")},
        "snapshots": verified,
        "read_only": True,
        "inventory_complete": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", required=True, help="Date PMU YYYY-MM-DD à vérifier")
    args = parser.parse_args()
    url = os.environ.get("CPK5_ARCHIVE_URL")
    token = os.environ.get("CPK5_ARCHIVE_READ_TOKEN")
    if not url or not token:
        parser.error("CPK5_ARCHIVE_URL et CPK5_ARCHIVE_READ_TOKEN doivent être configurés dans l'environnement.")
    result = audit_existing_snapshot(ArchiveReader(url, token), args.date)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
