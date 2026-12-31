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
import re
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request

from app.pmu_archive_reader import ArchiveReader, _default_open
from app.pmu_archive import ARCHIVE_USER_AGENT, PMUArchiveError

# Pin this manual production diagnostic to the deployed archive origin.
# Never forward credentials to a redirected or unexpected host.
EXPECTED_ORIGIN = "https://cpk5-pmu-archive.auxclimrabat.workers.dev"


def _probe(url, *, token=None, opener=_default_open):
    headers = {"Accept": "application/json", "User-Agent": ARCHIVE_USER_AGENT}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    request = Request(url, method="GET", headers=headers)
    try:
        try:
            response = opener(request, timeout=20)
        except HTTPError as exc:
            response = exc
        with response:
            status = response.status
            headers = response.headers
            body = response.read(8192)
    except (OSError, ValueError, PMUArchiveError):
        return {"http_status": None, "kind": "NETWORK_OR_REDIRECT_REFUSED"}

    # Do not log arbitrary headers, response body, URLs or exception messages.
    result = {"http_status": status,
              "cloudflare": headers.get("Server", "").lower() == "cloudflare",
              "challenge": headers.get("cf-mitigated", "").lower() == "challenge"}
    if result["challenge"]:
        result["kind"] = "CLOUDFLARE_CHALLENGE"
    else:
        try:
            document = json.loads(body)
        except (ValueError, UnicodeError):
            document = None
        if status == 200 and document == {"status": "ok", "service": "cpk5-pmu-archive"}:
            result["kind"] = "WORKER_HEALTH_OK"
        elif status == 401 and document == {"error": "unauthorized"}:
            result["kind"] = "WORKER_UNAUTHORIZED"
        elif status == 200 and isinstance(document, dict) and isinstance(document.get("results"), list):
            result["kind"] = "WORKER_SNAPSHOTS_OK"
        else:
            result["kind"] = "HTTP_REFUSED"
            # Recognize only known Cloudflare block codes, never echo text.
            match = re.search(rb"error(?:\s+code)?\s*:?\s*(1010|1015|1020|1005|1006|1007|1008)\b", body, re.I)
            if match:
                result["cloudflare_error_code"] = int(match.group(1))
    return result


def diagnose_access(url, token, race_date, *, opener=_default_open):
    """Return fixed, non-sensitive categories from GET-only probes."""
    if url.rstrip("/") != EXPECTED_ORIGIN:
        return {"status": "FAIL", "reason": "UNEXPECTED_ARCHIVE_ORIGIN"}
    if not re.fullmatch(r"[A-Za-z0-9._~+/=-]{1,512}", token):
        return {"status": "FAIL", "reason": "INVALID_TOKEN_FORMAT"}
    query = urlencode({"date": race_date, "order": "id", "limit": 1})
    snapshots = EXPECTED_ORIGIN + "/v1/snapshots?" + query
    health = _probe(EXPECTED_ORIGIN + "/health", opener=opener)
    anonymous = _probe(snapshots, opener=opener)
    report = {"status": "FAIL", "health": health, "anonymous": anonymous}
    if health.get("kind") != "WORKER_HEALTH_OK":
        report["reason"] = "PUBLIC_HEALTH_NOT_CONFIRMED"
    elif anonymous.get("kind") != "WORKER_UNAUTHORIZED":
        report["reason"] = "WORKER_AUTH_BOUNDARY_NOT_CONFIRMED"
    else:
        authenticated = _probe(snapshots, token=token, opener=opener)
        report["authenticated"] = authenticated
        if authenticated.get("kind") == "WORKER_SNAPSHOTS_OK":
            report["status"] = "PASS"
        else:
            report["reason"] = "AUTHENTICATED_GET_REFUSED"
    return report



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
    diagnosis = diagnose_access(url, token, args.date)
    print(json.dumps({"mode": "D1_ACCESS_DIAGNOSTIC", **diagnosis}, sort_keys=True), flush=True)
    if diagnosis["status"] != "PASS":
        parser.exit(1, "Diagnostic D1 en échec ; aucune restauration lancée.\n")
    result = audit_existing_snapshot(ArchiveReader(url, token), args.date)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
