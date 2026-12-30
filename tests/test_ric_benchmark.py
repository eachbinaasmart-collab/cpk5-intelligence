import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from app.ric_benchmark import SNAPSHOT, METADATA, load_trot_dq_benchmark


class BenchmarkTests(unittest.TestCase):
    def test_open_snapshot_actual_counts_and_scope(self):
        r=load_trot_dq_benchmark()
        self.assertEqual(r["national"]["starts"],69369)
        self.assertEqual(r["national"]["disqualifications"],14956)
        self.assertAlmostEqual(r["national"]["rate"],14956/69369)
        self.assertEqual(r["tracks"]["VINCENNES"]["starts"],9604)
        self.assertEqual(len(r["tracks"]),23)
        self.assertFalse(r["may_calibrate_nonclassified_q"])

    def test_hash_and_semantic_validation(self):
        meta=json.loads(METADATA.read_text())
        text=SNAPSHOT.read_text()
        with tempfile.TemporaryDirectory() as tmp:
            csv=Path(tmp)/"data.csv"; manifest=Path(tmp)/"meta.json"
            manifest.write_text(json.dumps(meta))
            csv.write_text(text.replace("1989","1999"))
            with self.assertRaises(ValueError):
                load_trot_dq_benchmark(csv,manifest)
            # Rehashed but incorrect data must fail as well.
            for wrong in (
                text.replace("20,7","90,7",1),
                text.replace("ENGHIEN;","VINCENNES;",1),
                text.replace("calculé le 2026-10-07","calculé le 2026-10-08"),
            ):
                csv.write_text(wrong)
                altered=dict(meta,local_sha256=hashlib.sha256(csv.read_bytes()).hexdigest())
                manifest.write_text(json.dumps(altered))
                with self.assertRaises(ValueError):
                    load_trot_dq_benchmark(csv,manifest)
            csv.write_text(text)
            manifest.write_text(json.dumps(dict(meta,license="other")))
            with self.assertRaises(ValueError):
                load_trot_dq_benchmark(csv,manifest)


if __name__=="__main__":
    unittest.main()
