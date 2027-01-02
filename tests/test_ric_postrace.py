import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path

from app.pmu_archive_reader import sha_json
from app.ric_postrace import audit_postrace_capture, fit_postrace_capture
from app.drive_archive import ArchiveIntegrityError

START = datetime(2026, 12, 25, 13, tzinfo=timezone.utc)
AFTER = START + timedelta(hours=2)


def entry(kind, payload, *, fetch=AFTER, race=1):
    route = f"https://online.turfinfo.api.pmu.fr/rest/client/61/programme/25122026/R1/C{race}"
    if kind == "participants":
        route += "/participants"
    return {
        "snapshot_type": kind, "race_date": "2026-12-25", "meeting": 1, "race": race,
        "payload": payload, "provenance": {
            "source": "PMU_TURFINFO", "source_url": route, "fetched_at": fetch.isoformat(),
            "http_status": 200, "payload_sha256": sha_json(payload), "raw_sha256": "a"*64
        },
    }


def fixture():
    # Four classified, two incidents, one non-starter. Two tied runners.
    ranks = {1: 1, 2: 2, 3: 2, 4: 4}
    reasons = {5: "DISQUALIFIE", 6: "ARRETE", 7: "NON_PARTANT"}
    participants = {"participants": [
        {"numPmu": n, "idCheval": f"horse-{n}", "nom": f"Horse {n}",
         "statut": "NON_PARTANT" if n == 7 else "PARTANT",
         "ordreArrivee": ranks.get(n), "incident": reasons.get(n)}
        for n in range(1, 8)
    ]}
    result = {
        "numReunion": 1, "numOrdre": 1, "heureDepart": int(START.timestamp()*1000),
        "timezoneOffset": 3_600_000, "discipline": "ATTELE", "specialite": "TROT_ATTELE",
        "libelle": "EXEMPLE FICTIF", "hippodrome": {"codeHippodrome": "VIN"},
        "distance": 2850, "distanceUnit": "METRE", "nombreDeclaresPartants": 7,
        "statut": "ARRIVEE_DEFINITIVE_COMPLETE", "arriveeDefinitive": True,
        "ordreArrivee": [[1], [2, 3], [4]],
        "incidents": [{"type": r, "numeroParticipants": [n]} for n, r in reasons.items()],
    }
    return {"snapshots": [entry("participants", participants), entry("result", result)]}


class PostRaceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "fixture.json"

    def save(self, value, *, rehash=True):
        if rehash:
            for e in value["snapshots"]:
                e["provenance"]["payload_sha256"] = sha_json(e["payload"])
        self.path.write_text(json.dumps(value), encoding="utf-8")
        return self.path

    def test_history_not_forecast_and_short_tie_incidents(self):
        rows, audit = audit_postrace_capture(self.save(fixture()))
        self.assertEqual(audit["prospective_forecasts"], 0)
        self.assertEqual(audit["accepted_races"], 1)
        self.assertEqual(audit["by_discipline"]["ATTELE"],
                         {"races": 1, "starts": 6, "non_starters": 1, "classified": 4, "nonclassified": 2})
        h = rows[0][0]
        self.assertEqual(h.finish_groups[1], ("horse-2", "horse-3"))
        self.assertEqual(h.incidents, ("horse-5", "horse-6"))
        self.assertEqual(h.event_at, START)
        self.assertEqual(h.available_at, AFTER)
        self.assertTrue(all(ref.startswith("capture:") for ref in h.snapshot_refs))

    def test_refuse_partial_ambiguous_and_changed_data(self):
        f = fixture()
        f["snapshots"].pop()
        self.assertEqual(audit_postrace_capture(self.save(f))[1]["rejected_races"], 1)
        f = fixture()
        f["snapshots"].append(copy.deepcopy(f["snapshots"][1]))
        self.assertEqual(audit_postrace_capture(self.save(f))[1]["rejected_races"], 1)
        f = fixture()
        f["snapshots"][0]["payload"]["participants"][0]["ordreArrivee"] = 2
        with self.assertRaises(ArchiveIntegrityError):
            audit_postrace_capture(self.save(f, rehash=False))

    def test_reject_inconsistent_result_or_roster(self):
        for change in (
            lambda f: f["snapshots"][0]["payload"]["participants"][0].update(ordreArrivee=2),
            lambda f: f["snapshots"][0]["payload"]["participants"][4].update(incident="TOMBE"),
            lambda f: f["snapshots"][1]["payload"].update(arriveeDefinitive=False),
            lambda f: f["snapshots"][1]["payload"].update(numReunion=3),
            lambda f: f["snapshots"][1]["payload"]["incidents"].pop(),
            lambda f: f["snapshots"][1]["payload"]["incidents"][0].update(type="INCONNU"),
            lambda f: f["snapshots"][1]["payload"].update(distanceUnit="UNKNOWN"),
            lambda f: f["snapshots"][1]["payload"].update(timezoneOffset=60_000_000),
            lambda f: f["snapshots"][0]["provenance"].update(fetched_at=START.isoformat()),
            lambda f: f["snapshots"][1]["payload"].update(discipline="PLAT", specialite="PLAT"),
        ):
            with self.subTest(change=change):
                f = fixture()
                change(f)
                audit = audit_postrace_capture(self.save(f))[1]
                self.assertEqual(audit["accepted_races"], 0)
                self.assertEqual(audit["rejected_races"], 1)

    def test_fit_cutoff_and_discipline(self):
        self.save(fixture())
        kwargs = dict(discipline="ATTELE", distance=2850, target_race_id="2026-12-26/R1/C1")
        with self.assertRaises(ValueError):
            fit_postrace_capture(self.path, as_of=AFTER, **kwargs)
        fit = fit_postrace_capture(self.path, as_of=AFTER+timedelta(days=1), **kwargs)["fit"]
        self.assertEqual(fit["pair_count"], 6)
        self.assertEqual(fit["race_count"], 1)
        self.assertEqual(len(fit["horses"]), 6)
        with self.assertRaises(ValueError):
            fit_postrace_capture(self.path, as_of=AFTER+timedelta(days=1),
                                **{**kwargs, "discipline": "MONTE"})
        with self.assertRaises(ValueError):
            fit_postrace_capture(self.path, as_of=AFTER+timedelta(days=1),
                                **{**kwargs, "target_race_id": "2026-12-25/R1/C1"})


if __name__ == "__main__":
    unittest.main()
