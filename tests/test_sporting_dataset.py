import unittest

from app.sporting_dataset import normalize_pmu_participant, normalize_race_context


class SportingDatasetTests(unittest.TestCase):
    def test_trot_normalizes_driver_and_keeps_source_fields(self):
        raw = {
            "idCheval": "horse-1", "numPmu": 4, "nom": "CHEVAL TEST",
            "statut": "PARTANT", "age": 7, "sexe": "H",
            "driver": "DRIVER TEST", "entraineur": "TRAINER TEST",
            "musique": "1a2aDa", "nombreCourses": 30,
            "nombreVictoires": 5, "nombrePlaces": 12,
            "dernierRapportDirect": {"rapport": 3.4},
            "deferre": "D4", "placeCorde": 2,
        }

        row = normalize_pmu_participant(raw, discipline="TROT_ATTELE")

        self.assertEqual(row["person_role"], "driver")
        self.assertEqual(row["person_name"], "DRIVER TEST")
        self.assertEqual(row["career_places_raw_uninterpreted"], 12)
        self.assertNotIn("career_top5", row)
        self.assertEqual(row["music_raw"], "1a2aDa")
        self.assertEqual(row["chrono"], None)
        self.assertEqual(row["chrono_status"], "CHRONO_MANQUANT")
        self.assertIs(row["source_raw"], raw)
        self.assertEqual(row["market_data_status"], "AVAILABLE")

    def test_galop_maps_pmu_driver_field_to_jockey(self):
        row = normalize_pmu_participant(
            {"numPmu": 1, "driver": "JOCKEY TEST", "statut": "PARTANT"},
            discipline="PLAT",
        )
        self.assertEqual(row["person_role"], "jockey")
        self.assertEqual(row["person_name"], "JOCKEY TEST")

    def test_missing_fields_are_flags_not_neutral_scores(self):
        row = normalize_pmu_participant(
            {"numPmu": 2, "nom": "INCOMPLET", "statut": "PARTANT"},
            discipline="OBSTACLE",
        )
        self.assertIn("MUSIQUE_MANQUANTE", row["quality_flags"])
        self.assertIn("NOMBRE_COURSES_MANQUANT", row["quality_flags"])
        self.assertIn("COTE_DIRECTE_MANQUANTE", row["quality_flags"])
        self.assertEqual(row["market_data_status"], "MISSING")
        self.assertIsNone(row["career_starts_raw"])

    def test_unknown_discipline_does_not_guess_person_role(self):
        row = normalize_pmu_participant(
            {"driver": "PERSONNE"}, discipline="DISCIPLINE_INCONNUE"
        )
        self.assertEqual(row["person_role"], "unknown")

    def test_race_context_keeps_course_context_and_raw_payload(self):
        raw = {
            "libelle": "PRIX TEST", "specialite": "TROT_ATTELE",
            "distance": 2700, "corde": "GAUCHE",
            "nombreDeclaresPartants": 16, "conditions": "CONDITIONS TEST",
        }
        race = normalize_race_context(
            raw, race_date="2026-12-26", meeting=1, race=3
        )
        self.assertEqual(race["distance_m"], 2700)
        self.assertEqual(race["declared_runners"], 16)
        self.assertIs(race["source_raw"], raw)


if __name__ == "__main__":
    unittest.main()
