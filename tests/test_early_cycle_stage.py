import sys
import unittest
from datetime import datetime,date,timedelta,timezone
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from test_first_ignition_research import make,F
from prebreakout_structural_cycle import classify,classify_inner_cycle,observe_stage,ignition_long_context
from refresh_prebreakout_scanner import cycle_history_observation,independent_long_stage_capture

def example(extra=()):
    c=[100.0]*1020+[108.0]*30+[98.0-i*.04 for i in range(60)]+[97,98,99,100]+list(extra)
    b=make(c);return b,date.fromisoformat(b[-1]["date"])+timedelta(days=1)

class StageTests(unittest.TestCase):
    def test_approaching_then_first_reclaim_preserves_predated_cap(self):
        b,now=example()
        a=observe_stage(b,F,now)
        self.assertEqual(a["stage"],"approach")
        self.assertIsNone(a["first_sma150_reclaim_session"])
        self.assertEqual(a["ma50_turn_age_sessions"],0)
        self.assertLess(a["ma150_distance_pct"],0)
        b,now=example([101,102])
        r=observe_stage(b,F,now)
        self.assertEqual(r["stage"],"synchronized_reclaim")
        self.assertEqual(r["first_transition_session"],a["first_transition_session"])
        self.assertEqual(r["prior_high_cap"],a["prior_high_cap"])
        self.assertEqual(r["ma50_turn_age_sessions"],2)
        self.assertEqual(r["reclaim_age_sessions"],1)
        self.assertTrue(ignition_long_context(b,r)["anchor_verified"])
    def test_cap_touch_veto_and_lost_reclaim(self):
        b,now=example([101,102]);r=observe_stage(b,F,now)
        b[-1]["high"]=r["prior_high_cap"]
        self.assertEqual(observe_stage(b,F,now)["status"],"prior_cap_touched")
        b,now=example([101,98])
        self.assertNotEqual(observe_stage(b,F,now)["status"],"observed_stage")
    def test_zero_volume_is_not_invalid_price_or_buying_pressure(self):
        b,now=example([101,102])
        b[-10]["volume"]=0
        self.assertEqual(observe_stage(b,F,now)["status"],"zero_volume_recent_history")
        b[-10]["high"]=None
        self.assertEqual(observe_stage(b,F,now)["status"],"invalid_recent_ohlcv")
    def test_retest_veto_detects_elevated_prior_breakout(self):
        b=make([100]*760+[101]+[102]*27+[99]+[102]*9+[99]+[102]*202)
        p=classify(b,b[-120]["date"],b[-1]["date"])
        self.assertEqual(p["state"],"continuation")
        self.assertEqual(p["prior_breakout"]["follow_observed_sessions"],80)
        self.assertEqual(p["prior_breakout"]["follow_above_sessions"],78)
        self.assertEqual(len(p["prior_breakout"]["retest_sessions"]),2)
    def test_prior_rise_inside_frozen_year_is_not_new_initial(self):
        # The older year started before a previous confirmed breakout. Current
        # price retests its cap, then rises again. A pre-base-only screen misses it.
        b=make([100]*760+[101]+[102]*100+[99]*20+[102]*130)
        start=730;end=start+252
        r=classify_inner_cycle(b,b[start]["date"],b[end]["date"],b[-1]["date"])
        self.assertEqual(r["state"],"prior_breakout_unreset")
        self.assertLess(r["prior_breakout"]["follow_through_end"],b[end]["date"])
    def test_inner_breakout_requires_pretransition_confirmation_and_no_reset(self):
        b=make([100]*760+[101]+[102]*80+[98]*90+[100]*120)
        start=730;end=start+252
        r=classify_inner_cycle(b,b[start]["date"],b[end]["date"],b[-1]["date"])
        self.assertEqual(r["state"],"reset_observed")
        b=make([100]*960+[101]+[102]*60)
        start=730;end=start+252
        r=classify_inner_cycle(b,b[start]["date"],b[end]["date"],b[-1]["date"])
        self.assertEqual(r["state"],"prior_breakout_confirmation_pending") # no future follow-through used
    def test_single_cached_provider_read_with_matching_currency(self):
        class Fake:
            count=0
            def Ticker(self,ticker):
                self.count+=1
                return self
            def history(self,**kwargs):return object()
            def get_history_metadata(self):return {"symbol":"TEST","currency":"USD","instrumentType":"EQUITY","exchangeName":"NYQ"}
        b,day=example();now=datetime.combine(day,datetime.min.time(),timezone.utc)
        p=Fake();cache={}
        raw=[{**x,"reported_adjusted_close":x["close"]} for x in b]
        with patch("refresh_prebreakout_scanner.dataframe_bars",return_value=raw):
            a=cycle_history_observation(p,"TEST","USD",now,cache)
            self.assertIs(a,cycle_history_observation(p,"TEST","USD",now,cache))
        self.assertEqual(p.count,1)
        self.assertEqual(a["quote"]["symbol"],"TEST")
        self.assertIn("source_read_at",a)
    def test_new_response_is_separate_and_original_anchor_untouched(self):
        b,day=example([101,102]);now=datetime.combine(day,datetime.min.time(),timezone.utc)
        r=observe_stage(b,F,day);original=r["anchor_sha256"]
        r.update(ticker="TEST",cap_group_index_units="mid_large_caps")
        b[-1]["volume"]+=1
        self.assertFalse(ignition_long_context(b,r)["anchor_verified"])
        quote={"symbol":"TEST","currency":"USD","instrumentType":"EQUITY","exchangeName":"NYQ"}
        obs={"closed":b,"adjusted":b,"quote":quote,"source_read_at":now.isoformat()}
        with patch("refresh_prebreakout_scanner.technical_evidence_shadow",return_value=F),patch("prebreakout_session_integrity.session_integrity",return_value="known_us_sessions_complete"):
            fresh=independent_long_stage_capture(obs,r,{"ticker":"TEST","currency":"USD","quote_type":"EQUITY"},None,None,now)
        self.assertEqual(fresh["status"],"independent_stage_observed")
        self.assertTrue(fresh["no_eligibility_effect"] and fresh["long_context"]["anchor_verified"])
        self.assertEqual(fresh["old_anchor_sha256"],original)
        self.assertNotEqual(fresh["fresh_stage"]["anchor_sha256"],original)
        self.assertEqual(r["anchor_sha256"],original)

if __name__=="__main__":unittest.main()
