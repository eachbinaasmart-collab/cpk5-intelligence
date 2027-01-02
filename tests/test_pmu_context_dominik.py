"""Regression: public PMU R1C6 on 2027-01-01, no forecast or result."""
import unittest
from app.sporting_foundation import course_context, comparable

# Exact public conditions field obtained from PMU's R1/C6 JSON on 2026-12-31.
DOMINIK = (
    "PRIX DOMINIK CORDEAU Course  3 PRIX D'ANGOULEME Course A Course Européenne "
    "Départ à l'Autostart 71.000. - Attelé. - 2.100 mètres (G. P.) 31.950, 17.750, "
    "9.940, 5.680, 3.550, 1.420, 710. Pour 5 et 6 ans (M et L), ayant gagné au "
    "moins 35.000, mais pas 245.000. sont seuls admis à participer à cette épreuve "
    "les chevaux n'ayant pas, dans es 12 mois précédant la course, été classés, "
    "au trot attelé, 1er, 2ème ou 3ème d'une épreuve de Groupe I."
)

def ctx(conditions):
    return course_context(dict(conditions=conditions, categorieParticularite="EUROPEENNE_AUTOSTART",
        conditionSexe="TOUS_CHEVAUX", parcours="GRANDE PISTE", distance=2100,
        distanceUnit="METRE", hippodrome={"codeHippodrome":"VIN"}))

class PmuContextTests(unittest.TestCase):
    def test_actual_dominik_conditions(self):
        c=ctx(DOMINIK)
        self.assertEqual(c.grade,"COURSE_A")
        self.assertEqual(c.condition_age,"5 à 6")
        self.assertEqual(c.start,"AUTOSTART")

    def test_age_sets_do_not_fill_gaps(self):
        a=ctx("Course A Pour 4 et 6 ans")
        self.assertEqual(a.condition_age,"4,6")
        self.assertFalse(comparable(a,ctx("Course A Pour 4 à 6 ans")))
        self.assertTrue(comparable(a,ctx("Course A Pour 6 ou 4 ans")))
        self.assertEqual(ctx("Course A Pour 4, 5 et 6 ans").condition_age,"4 à 6")
        self.assertEqual(ctx("Course A Pour les chevaux de 4 ans").condition_age,"4")
        self.assertEqual(ctx("Course A Pour 5 ou 6 ans").condition_age,"5 à 6")
        self.assertEqual(ctx("Course A Pour 5 ans et 6 ans").condition_age,"5 à 6")

    def test_ambiguous_eligibility_fails_closed(self):
        for text in ("Pour 6 à 4 ans","Pour 4 à 6 et 8 ans","Pour 5 ans et plus",
                     "Pour 5 ans et au-dessus","Pour 5 ans minimum",
                     "Pour 4 ans Pour 6 ans","Pour chevaux n'ayant pas couru avant l'âge de 4 ans"):
            with self.subTest(text=text):
                self.assertIsNone(ctx("Course A "+text).condition_age)

    def test_grade_header_and_exclusions(self):
        self.assertEqual(ctx("PRIX EXEMPLE Groupe II Pour 5 ans").grade,"GROUPE_2")
        self.assertEqual(ctx("Course C Pour juments de 5 ans non placées de Groupe I").grade,"COURSE_C")
        self.assertIsNone(ctx("Prix du Groupe I Pour 5 ans").grade)
        self.assertIsNone(ctx("Pour 5 ans, n'ayant pas été classés de Groupe I").grade)
        self.assertIsNone(ctx("PRIX EXEMPLE Course A / Groupe II Pour 5 ans").grade)
        self.assertIsNone(ctx("PRIX EXEMPLE Course A Course C Pour 5 ans").grade)
        self.assertIsNone(ctx("PRIX EXEMPLE sans Groupe I Pour 5 ans").grade)

if __name__=="__main__":
    unittest.main()
