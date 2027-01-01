import unittest
from app.qualitative_chronology import extract_chronology

class QualitativeTimeline(unittest.TestCase):
    def test_user_example_synthetic_paraphrase_exact_spans(self):
        text="Manhattan Emge a pris la tête en bas de la descente, a reculé sur une troisième ligne en montée, puis a bien terminé."
        out=extract_chronology(text,source="DATAHIPPIQUE",horse_name="Manhattan Emge")
        self.assertEqual(out["status"],"EXTRACTED_QUALITATIVE")
        self.assertEqual([e["phase"] for e in out["events"]],["BOTTOM_OF_DESCENT","ASCENT","FINISH"])
        self.assertEqual([e["line"] for e in out["events"]],[None,3,None])
        for e in out["events"]:
            p=e["evidence"]
            self.assertEqual(text[p["start"]:p["end"]],p["text"])
        self.assertEqual(out["events"][0]["attribution"],"NAMED_HORSE")
        self.assertNotIn("speed",out["events"][0])

    def test_negation_and_missing(self):
        for text in ("N'a pu accélérer","N’a pas pu accélérer dans la ligne droite","n'a jamais accéléré"):
            out=extract_chronology(text)
            self.assertEqual(len(out["events"]),1)
            self.assertEqual(out["events"][0]["polarity"],"NEGATED")
            self.assertEqual(out["events"][0]["value"],"ACCELERATED")
        for text in (None,"","   "):
            self.assertEqual(extract_chronology(text)["status"],"MISSING")
        for text in ("aurait accéléré","n'a pas pris la tête","a tenté d'accélérer",
                     "Un autre cheval a accéléré, puis a bien terminé",
                     "a accéléré seulement si le rythme le permettait"):
            self.assertEqual(extract_chronology(text)["events"],[])

    def test_unknown_stage_no_invention(self):
        out=extract_chronology("A accéléré.")
        self.assertIsNone(out["events"][0]["phase"])
        self.assertEqual(out["events"][0]["polarity"],"AFFIRMED")
        self.assertEqual(out["order_basis"],"COMMENT_TEXT_ORDER_ONLY")
        out=extract_chronology("A progressé, un autre cheval a accéléré, puis a bien terminé")
        self.assertEqual([e["value"] for e in out["events"]],["MOVED_FORWARD"])
        self.assertEqual(out["status"],"PARTIAL")

    def test_named_subject_resets_attribution(self):
        out=extract_chronology("Un autre cheval a accéléré; Test a bien terminé",horse_name="Test")
        self.assertEqual([e["value"] for e in out["events"]],["FINISHED_WELL"])
        self.assertEqual(out["status"],"PARTIAL")

    def test_backspace_regression_and_immutable_v2(self):
        from pathlib import Path
        from app.qualitative_chronology import V2_VERSION
        text="A progressé mais bloqué dans le dernier tournant"
        self.assertEqual(extract_chronology(text,version=V2_VERSION)["events"],[])
        current=extract_chronology(text)["events"]
        self.assertEqual([e["value"] for e in current],["MOVED_FORWARD","BLOCKED"])
        self.assertEqual(current[1]["phase"],"LAST_TURN")
        self.assertNotIn(bytes([8]),(Path(__file__).resolve().parents[1]/"app/qualitative_chronology.py").read_bytes())
        self.assertEqual(extract_chronology("Un rival a progressé mais bloqué dans le dernier tournant")["events"],[])
