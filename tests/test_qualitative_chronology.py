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

    def test_cordeau_development_paraphrases_distinct_observations(self):
        # User-reported paraphrases, not verbatim PMU or independent labels.
        cases={
            "A pris la tête mais a faibli dans les 100 derniers mètres":
                ["TOOK_LEAD","WEAKENED"],
            "A dépensé son effort en montant puis décroché au tournant":
                ["EXPENDED_EFFORT","DROPPED_BY_GROUP"],
            "A perdu du temps dans le dernier tournant":["LOST_TIME_REPORTED"],
            "A progressé à l'abri d'autres chevaux avant de bien finir":
                ["EFFORT_WITH_COVER","FINISHED_WELL"],
            "A tardé à trouver le passage":["DELAYED_CLEAR_RUN"],
            "A progressé sans abri puis a lancé son attaque dans la ligne droite":
                ["EFFORT_WITHOUT_COVER","ATTACKED"],
            "A perdu de la vitesse dans le dernier tournant":["LOST_SPEED_REPORTED"],
        }
        for phrase,expected in cases.items():
            with self.subTest(phrase=phrase):
                out=extract_chronology(phrase)
                self.assertEqual([e["value"] for e in out["events"]],expected)
                for e in out["events"]:
                    p=e["evidence"]
                    self.assertEqual(phrase[p["start"]:p["end"]],p["text"])
                    self.assertNotIn("speed",e)
                    self.assertNotIn("elapsed_ms",e)
        self.assertEqual(extract_chronology("A faibli dans les 100 derniers mètres")["events"][0]["phase"],"LAST_100_METERS")
        self.assertEqual(extract_chronology("A dépensé son effort en montant")["events"][0]["phase"],"ASCENT")

    def test_no_inferred_penalty_or_cover_or_attribution(self):
        out=extract_chronology("Sur une deuxième ligne")
        self.assertEqual([(e["kind"],e["value"],e["line"]) for e in out["events"]],[("POSITION","ON_LINE",2)])
        for phrase in ("Aurait progressé à l'abri","N'a pas progressé sans abri","Bien finir",
                       "Un rival a progressé à l'abri avant de bien finir",
                       "A tardé à trouver le passage si le rythme le permettait"):
            self.assertEqual(extract_chronology(phrase)["events"],[])
        self.assertEqual(extract_chronology("A progressé")["events"][0]["value"],"MOVED_FORWARD")

    def test_named_rival_roles_are_roster_bound(self):
        from app.qualitative_chronology import V4_VERSION
        # Exact grammatical forms from development observations, but no
        # full PMU commentary and no real rival identities in test fixtures.
        text="A progressé à l'abri d'ALPHA dans la montée"
        kwargs=dict(horse_name="BETA",roster_names=["ALPHA","BETA","GAMMA"])
        event=extract_chronology(text,**kwargs)["events"][0]
        self.assertEqual((event["value"],event["phase"],event["rival_name"]),
                         ("EFFORT_WITH_COVER","ASCENT","ALPHA"))
        self.assertEqual(extract_chronology(text,version=V4_VERSION,**kwargs)["events"],[])
        for names in (None,["BETA","GAMMA"],["ALPHA","ALPHA","BETA"],["ALPHA","GAMMA"]):
            self.assertEqual(extract_chronology(text,horse_name="BETA",roster_names=names)["events"],[])
        self.assertEqual(extract_chronology(text,horse_name="ALPHA",roster_names=kwargs["roster_names"])["events"],[])
        self.assertEqual(extract_chronology("ALPHA a progressé à l'abri de GAMMA, puis a bien terminé",**kwargs)["events"],[])
        self.assertEqual(extract_chronology("A progressé à l'abri de INCONNU, puis a bien terminé",**kwargs)["events"],[])

    def test_cordeau_real_form_fragments_not_full_comments(self):
        kwargs=dict(horse_name="BETA",roster_names=["ALPHA","BETA"])
        cases={
            "A subi les attaques dans les 100 derniers mètres":["ATTACKS_SUBJECTED"],
            "A tardé à pouvoir être lancé dans la ligne droite":["DELAYED_LAUNCH"],
            "Rapproché en dehors pour venir aux avant-postes dans la montée":["MOVED_TO_FRONT_GROUP_OUTSIDE"],
            "N'a pu suivre le rythme dans le dernier tournant":["FOLLOWED_PACE"],
            "Longtemps à l'arrière-garde, dans le wagon de trois, à l'abri d'ALPHA, a très bien sprinté":
                ["REAR_GROUP","WIDE_GROUP","COVERED_POSITION","SPRINTED_WELL"],
        }
        for text,values in cases.items():
            with self.subTest(text=text):
                events=extract_chronology(text,**kwargs)["events"]
                self.assertEqual([e["value"] for e in events],values)
                for event in events:
                    p=event["evidence"]
                    self.assertEqual(text[p["start"]:p["end"]],p["text"])
        event=extract_chronology("A subi les attaques",**kwargs)["events"][0]
        self.assertNotEqual(event["value"],"ATTACKED")
        event=extract_chronology("N'a pu suivre le rythme dans le dernier tournant",**kwargs)["events"][0]
        self.assertEqual(event["polarity"],"NEGATED")
