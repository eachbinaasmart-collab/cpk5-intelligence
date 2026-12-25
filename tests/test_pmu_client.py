import unittest

from app.pmu_client import _date_token


class PMUClientTests(unittest.TestCase):
    def test_date_token(self):
        self.assertEqual(_date_token("2026-12-25"), "25122026")

    def test_invalid_date_format(self):
        with self.assertRaises(ValueError):
            _date_token("25-12-2026")


if __name__ == "__main__":
    unittest.main()
