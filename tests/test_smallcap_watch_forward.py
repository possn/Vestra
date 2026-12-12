"""Prospective small-cap watch snapshots are frozen, not retrospective signals."""
import unittest
from datetime import datetime, timedelta, timezone

from research.prebreakout.smallcap_watch_forward import reconcile


class SmallcapWatchForwardTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,9,2,17,tzinfo=timezone.utc)
        self.start=datetime(2026,8,1,tzinfo=timezone.utc)
        self.days=[(self.start+timedelta(days=i)).date().isoformat() for i in range(80)]
        self.history=[[d,100+i] for i,d in enumerate(self.days)]
        self.spy={d:200+i for i,d in enumerate(self.days)}

    def anchor(self,day):
        return {"geometry_watch_observations":[{"ticker":"ABC", "last_session":day,
                 "status":"partial_geometry_observation_not_signal",
                 "base_width_pass":True,"contractions_pass":False,
                 "technical_evidence":{"return20_pct":2}}]}

    def test_new_anchor_has_no_future_outcomes_even_if_historical_fixture_contains_them(self):
        day=self.days[30]
        out=reconcile({},self.anchor(day),{"ABC":self.history[:31]},
                      dict((d,self.spy[d]) for d in self.days[:31]),self.now)
        self.assertEqual(len(out["prospective_watch_episodes"]),1)
        episode=out["prospective_watch_episodes"][0]
        self.assertEqual(episode["anchor_session"],day)
        self.assertEqual(episode["outcomes"],{})
        self.assertTrue(episode["research_only_not_signal"])

    def test_outcomes_mature_only_after_exact_observed_ticker_session_count(self):
        day=self.days[30]
        initial=reconcile({},self.anchor(day),{"ABC":self.history[:31]},
                          self.spy,self.now)
        previous={"prospective_watch_episodes":initial["prospective_watch_episodes"]}
        later=reconcile(previous,{"geometry_watch_observations":[]},
                        {"ABC":self.history[:36]},self.spy,self.now+timedelta(days=6))
        episode=later["prospective_watch_episodes"][0]
        self.assertEqual(list(episode["outcomes"]),["5"])
        self.assertEqual(episode["outcomes"]["5"]["last_session"],self.days[35])
        self.assertEqual(later["prospective_watch_audit"]["matured_by_horizon"]["5"],1)
        self.assertEqual(later["prospective_watch_audit"]["pending_by_horizon"]["10"],1)
        self.assertIsNone(episode.get("success_probability"))

    def test_missing_benchmark_session_does_not_impute_zero(self):
        day=self.days[30]
        first=reconcile({},self.anchor(day),{"ABC":self.history[:31]},self.spy,self.now)
        spy={k:v for k,v in self.spy.items() if k!=self.days[34]}
        out=reconcile({"prospective_watch_episodes":first["prospective_watch_episodes"]},
                      {"geometry_watch_observations":[]},{"ABC":self.history[:36]},
                      spy,self.now+timedelta(days=6))
        outcome=out["prospective_watch_episodes"][0]["outcomes"]["5"]
        self.assertIn("return_pct",outcome)
        self.assertNotIn("spy_return_pct",outcome)
        self.assertNotIn("excess_return_pct_points",outcome)
        self.assertFalse(outcome["executable_entry"])

    def test_revised_adjusted_anchor_is_not_comparable(self):
        day=self.days[30]
        first=reconcile({},self.anchor(day),{"ABC":self.history[:31]},self.spy,self.now)
        changed=[list(x) for x in self.history[:36]]
        changed[30][1]*=0.9
        out=reconcile({"prospective_watch_episodes":first["prospective_watch_episodes"]},
                      {"geometry_watch_observations":[]},{"ABC":changed},self.spy,
                      self.now+timedelta(days=6))
        self.assertEqual(out["prospective_watch_episodes"][0]["outcomes"],{})

    def test_dst_open_marks_late_capture_without_inventing_executable_return(self):
        from research.prebreakout.smallcap_watch_forward import _outcome
        days=["2026-03-06","2026-03-09","2026-03-10","2026-03-11","2026-03-12","2026-03-13"]
        history=[[d,100+i] for i,d in enumerate(days)]
        mature=datetime(2026,3,14,tzinfo=timezone.utc)
        anchor={"anchor_session":days[0],"anchor_close":100,"captured_at":"2026-03-09T13:29:59+00:00"}
        early=_outcome(anchor,history,{days[1]:200},5,mature)
        late=_outcome({**anchor,"captured_at":"2026-03-09T13:30:00+00:00"},history,{days[1]:200},5,mature)
        self.assertEqual(early["first_observed_session"],"2026-03-09")
        self.assertEqual(early["capture_timing"],"before_first_observed_us_cash_open")
        self.assertEqual(late["capture_timing"],"at_or_after_first_observed_us_cash_open")
        self.assertEqual(early["return_pct"],late["return_pct"])
        self.assertFalse(late["executable_entry"])
        self.assertEqual(_outcome(anchor,history,None,5,mature)["capture_timing"],
                         "first_observed_us_reference_session_unverified")
        self.assertIsNone(_outcome({**anchor,"captured_at":None},history,None,5,mature))

    def test_legacy_projection_preserves_absolute_and_does_not_mutate_archive(self):
        prior={"prospective_watch_episodes":[{"ticker":"CEPU","episode_id":"CEPU:test",
            "anchor_session":self.days[30],"anchor_close":10,"anchor_spy_close":20,
            "outcomes":{"5":{"return_pct":1,"spy_return_pct":2,"excess_return_pct_points":-1,
                "completed_aligned_sessions":5}}}]}
        output=reconcile(prior,{}, {},{},self.now)
        new=output["prospective_watch_episodes"][0]["outcomes"]["5"]
        self.assertEqual(new["return_pct"],1)
        self.assertEqual(new["completed_observed_ticker_sessions"],5)
        self.assertNotIn("excess_return_pct_points",new)
        self.assertEqual(new["capture_timing"],"legacy_timing_not_verified")
        self.assertEqual(prior["prospective_watch_episodes"][0]["outcomes"]["5"]["excess_return_pct_points"],-1)

    def test_duplicate_slot_does_not_create_new_episode(self):
        day=self.days[30]
        first=reconcile({},self.anchor(day),{"ABC":self.history[:31]},self.spy,self.now)
        next_one=reconcile({"prospective_watch_episodes":first["prospective_watch_episodes"]},
                           self.anchor(day),{"ABC":self.history[:31]},self.spy,
                           self.now+timedelta(hours=4))
        self.assertEqual(len(next_one["prospective_watch_episodes"]),1)


if __name__=="__main__":unittest.main()
