"""Preserve incident observations even when no valid unique Top5 exists."""
import unittest
from datetime import timedelta

from app.pmu_sporting_bridge import prepare_pre_race,reconcile_official
from app.ric_history import history_from_archives,fit_confrontations,graph_coverage
from test_sporting_pipeline import fixtures,snapshot,START


class HistoryIncidentTests(unittest.TestCase):
    def test_short_finish_kept_for_risk_without_inventing_top5(self):
        prog,pre,post,res,_=fixtures()
        payload={**res.payload,"ordreArrivee":[[1],[2],[3]],
                 "incidents":[{"type":"DISQUALIFIE","numeroParticipants":[4,5,6,7]},
                              {"type":"NON_PARTANT","numeroParticipants":[8]}]}
        short,_=snapshot("result",payload,res.fetched_at)
        prepared=prepare_pre_race(prog,pre)
        with self.assertRaises(ValueError):
            reconcile_official(prepared,post,short)
        history=history_from_archives(prog,pre,post,short)
        official=reconcile_official(prepared,post,short,require_unique_top5=False)
        self.assertIsNone(official["actual_top5"])
        self.assertEqual(official["classified_count"],3)
        self.assertEqual(official["incident_count"],4)
        self.assertEqual(history.incidents,("horse-4","horse-5","horse-6","horse-7"))
        fit=fit_confrontations([history],as_of=START+timedelta(days=1),target_distance_m=2850)
        self.assertEqual(fit["pair_count"],3)
        rows={r["horse_id"]:r for r in fit["horses"]}
        self.assertIsNone(rows["horse-4"]["class_log_odds"])
        self.assertGreater(rows["horse-4"]["incident_q_smoothed"],rows["horse-1"]["incident_q_smoothed"])

    def test_all_incidents_risk_only(self):
        prog,pre,post,res,_=fixtures()
        payload={**res.payload,"ordreArrivee":[],
                 "incidents":[{"type":"DISQUALIFIE","numeroParticipants":list(range(1,8))},
                              {"type":"NON_PARTANT","numeroParticipants":[8]}]}
        none,_=snapshot("result",payload,res.fetched_at)
        history=history_from_archives(prog,pre,post,none)
        fit=fit_confrontations([history],as_of=START+timedelta(days=1),target_distance_m=2850)
        self.assertEqual(fit["class_fit_status"],"ABSTENTION_NO_PAIRWISE_COMPARISONS")
        self.assertEqual(fit["pair_count"],0)
        self.assertEqual(fit["components"],0)
        self.assertEqual(len(fit["horses"]),7)
        self.assertTrue(all(r["class_log_odds"] is None and r["incidents"]==1 and
                            r["incident_q_smoothed"] is not None for r in fit["horses"]))
        self.assertFalse(graph_coverage(fit,["horse-1"])["eligible_graph"])

    def test_tie_across_fifth_keeps_pairs_not_top5(self):
        prog,pre,post,res,_=fixtures()
        data={**res.payload,"ordreArrivee":[[1],[2],[3],[4],[5,6]]}
        tied,_=snapshot("result",data,res.fetched_at)
        with self.assertRaises(ValueError):
            reconcile_official(prepare_pre_race(prog,pre),post,tied)
        history=history_from_archives(prog,pre,post,tied)
        fit=fit_confrontations([history],as_of=START+timedelta(days=1),target_distance_m=2850)
        rows={r["horse_id"]:r for r in fit["horses"]}
        self.assertEqual(rows["horse-5"]["class_log_odds"],rows["horse-6"]["class_log_odds"])


if __name__=="__main__":
    unittest.main()
