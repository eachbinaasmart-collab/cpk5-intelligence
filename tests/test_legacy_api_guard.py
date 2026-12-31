"""No missing sport note may be silently imputed in the public legacy API."""
import unittest
from pydantic import ValidationError
from app.main import Runner

class LegacyGuardTests(unittest.TestCase):
    def test_missing_and_non_finite_notes_refused(self):
        fields={k:50 for k in Runner.model_fields if k not in {"number","name","odds"}}
        with self.assertRaises(ValidationError):
            Runner(number=1,name="SYNTHETIC")
        for key in fields:
            missing={k:v for k,v in fields.items() if k!=key}
            with self.subTest(key=key),self.assertRaises(ValidationError):
                Runner(number=1,name="SYNTHETIC",**missing)
        with self.assertRaises(ValidationError):
            Runner(number=1,name="SYNTHETIC",**dict(fields,form=float("nan")))
        self.assertEqual(Runner(number=1,name="SYNTHETIC",**fields).form,50)
