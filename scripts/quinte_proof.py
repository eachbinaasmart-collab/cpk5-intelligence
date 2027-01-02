"""Private, read-only reconciliation. No training, pilot credit or publication.

Inject #45 Enrollment with pinned #26 read-only journal and archive reader.
The caller must verify the runtime checkout separately. No CLI or credentials.
"""
from datetime import timedelta
import json

from scripts.quinte_enrollment import PIN, WINDOW, canonical, digest, utc


def check(condition):
    if not condition:
        raise ValueError("QUINTE_PROOF_REJECTED")


def document(row, name):
    raw = row[name + "_json"]
    check(digest(raw) == row[name + "_sha256"])
    body = json.loads(raw)
    check(type(body) is dict and canonical(body) + "\n" == raw)
    return body


def pinned_pair(f, s, sha, *, reader):
    from app.shadow_archive import verify_shadow_pair
    return verify_shadow_pair(f, s, sha, reader=reader)


def verify(enrollment, cycle_sha, meeting, race, *, pair=pinned_pair):
    """Return a private binding only. pair is a trusted replay implementation."""
    check(all(type(n) is int and 1 <= n <= 99 for n in (meeting, race)))
    check(getattr(enrollment.journal, "write_token", None) is None)
    receipt = enrollment.verify_exact(cycle_sha)
    check(receipt == enrollment.find_existing() and receipt["engine_revision"] == PIN)
    _, report = enrollment.get_exact(cycle_sha)
    manifest = report["enrollment_v1"]
    check(digest(canonical(manifest)) == receipt["manifest_sha256"])
    day = enrollment.day
    key = dict(race_date=day, meeting=meeting, race=race)
    rid = f"{day}/R{meeting}/C{race}"
    targets = [r for r in manifest["races"] if r["race_id"] == rid]
    check(len(targets) == 1 and targets[0]["declared_population"] == "QUINTE_PLUS")
    start = utc(targets[0]["scheduled_start_utc"])
    deadline = start - timedelta(seconds=60)
    row = enrollment.journal.read_race(key)
    f, s = document(row, "forecast"), document(row, "settlement")
    sha = row["forecast_sha256"]
    proof = enrollment.reader.read_forecast_commitment(**key)
    for source in (row, f, proof):
        check(canonical({k: source[k] for k in key}) == canonical(key))
        check(source["scheduled_start"] == f["scheduled_start"] and utc(f["scheduled_start"]) == start)
    check(proof["forecast_sha256"] == s["forecast_sha256"] == sha)
    check(rid == f["race_id"] == s["race_id"] and f["market_policy"] == "EXCLUDED")
    check(f["status"] == "FROZEN_SHADOW_RESEARCH" and f["private_research_only"] is True
          and f["quinte_evidence"]["status"] == "QUINTE_PLUS")
    check(s["status"] == "SETTLED_SHADOW_RESEARCH" and s["quinte_status"] == "QUINTE_PLUS")
    feature, frozen, commit = map(utc, (f["locally_verified_at"], f["frozen_at"], proof["created_at"]))
    available = utc(s["available_at"])
    check(commit == utc(row["created_at"]) and utc(receipt["server_created_at_utc"]) < start - WINDOW
          <= feature <= frozen <= commit < deadline < start < available <= utc(row["settlement_created_at"]))
    ids = {manifest["programme_ref"]["snapshot_id"]}
    for body, expected in ((f, ["participants", "programme"]), (s, ["participants", "result"])):
        refs = body["archive_refs"]
        check(sorted(r["snapshot_type"] for r in refs) == expected)
        for ref in refs:
            check(ref["verified"] is True and ref["race_date"] == day)
            sid = ref["snapshot_id"]
            check(isinstance(sid, str) and sid and sid not in ids)
            ids.add(sid)
            if ref["snapshot_type"] != "programme":
                check((ref["meeting"], ref["race"]) == (meeting, race))
            obj = enrollment.ref_type(**{k: ref[k] for k in enrollment.ref_type.__dataclass_fields__})
            archived = enrollment.reader.read(obj)
            check(archived.ref == obj and digest(canonical(archived.payload)) == ref["payload_sha256"])
            fetched = utc(ref["fetched_at"])
            check(fetched == archived.fetched_at and fetched.replace(microsecond=0) <= archived.created_at)
            if body is f:
                check(max(fetched, archived.created_at) <= feature)
            else:
                check(start < min(fetched, archived.created_at) and max(fetched, archived.created_at) <= available)
    replay = pair(f, s, sha, reader=enrollment.reader)
    check(bool(replay) and all(canonical(s[k]) == canonical(v) for k, v in replay.items()))
    return dict(race_id=rid, cycle_sha256=cycle_sha, forecast_sha256=sha,
                settlement_sha256=row["settlement_sha256"], feature_as_of=feature.isoformat(),
                freeze_committed_at=commit.isoformat(), freeze_deadline=deadline.isoformat(),
                scheduled_start=start.isoformat(), pilot_settled_credit=0)
