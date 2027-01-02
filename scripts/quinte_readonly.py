"""Manual read-only review. The only result channel is the exit status."""
from datetime import date, datetime, timezone
import os
from pathlib import Path
import re
import subprocess
import sys

PROOF = "7a4fdce29a074555100c14263e09aa88541aff2f"
ENGINE = "a309b99153aec76bd9dd88c131232d0857ee527f"


def require(ok):
    if not ok:
        raise ValueError("BLOCKED")


def target(env):
    require(env["GITHUB_EVENT_NAME"] == "workflow_dispatch" and env["GITHUB_REF"] == "refs/heads/main")
    require(env["GITHUB_REPOSITORY"] == "eachbinaasmart-collab/cpk5-intelligence")
    day = env["RACE_DATE"]
    require(date.fromisoformat(day).isoformat() == day)
    numbers = env["MEETING"], env["RACE"]
    require(all(re.fullmatch("[1-9][0-9]?", n) for n in numbers))
    return day, *map(int, numbers)


def get_only(opener):
    def read(request, *, timeout):
        require(request.get_method() == "GET" and request.data is None)
        return opener(request, timeout=timeout)
    return read


def load(proof, engine):
    require(sys.flags.isolated and sys.dont_write_bytecode and sys.pycache_prefix is None)
    for root, revision in ((proof, PROOF), (engine, ENGINE)):
        def git(*args):
            return subprocess.check_output(["git", "--no-replace-objects", "-C", str(root), *args],
                                           text=True).strip()
        require(git("rev-parse", "--show-toplevel") == str(root))
        require(git("rev-parse", "HEAD") == revision)
        require(not git("status", "--porcelain", "--ignored", "--untracked-files=all"))
    sys.path.insert(0, str(proof))
    from scripts import quinte_proof, quinte_enrollment
    for module in (quinte_proof, quinte_enrollment):
        require(Path(module.__file__).resolve().parent == proof / "scripts")
    sys.path.insert(0, str(engine))
    require(quinte_proof.require_engine() == ENGINE)
    from app.shadow_journal import ShadowJournal
    from app.pmu_archive_reader import ArchiveReader, SnapshotRef, _default_open
    from app.quinte_cohort import programme_status, PRE_START
    require(quinte_proof.require_engine() == ENGINE)

    def connect(url, token, day):
        read = get_only(_default_open)
        return quinte_enrollment.Enrollment(
            ShadowJournal(url, token, opener=read), ArchiveReader(url, token, opener=read),
            SnapshotRef, programme_status, PRE_START, day, lambda: datetime.now(timezone.utc))
    return connect, quinte_proof.verify


def review(enrollment, verify, meeting, race):
    # Resolve privately, then independently recheck exact enrollment and uniqueness.
    receipt = enrollment.find_existing()
    require(receipt and receipt["status"] == "PASS")
    binding = verify(enrollment, receipt["cycle_sha256"], meeting, race)
    require(binding["replay_revision"] == ENGINE and binding["pilot_settled_credit"] == 0)


def main():
    day, meeting, race = target(os.environ)
    url = os.environ.pop("CPK5_ARCHIVE_URL").strip()
    token = os.environ.pop("CPK5_ARCHIVE_READ_TOKEN").strip()
    require(url and token)
    base = Path.cwd()
    connect, verify = load(base / "proof", base / "engine")
    review(connect(url, token, day), verify, meeting, race)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit(1) from None
