import sys
import unittest
from datetime import date,timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_structural_cycle import measure_ignition, ignition_long_context

F={"atr14_to_prior46":.55,"realized_vol10_to_vol40":.2,
   "normalized_obv_change20":.3,"chaikin_money_flow20":.2,"volume9_to_prior40":.8}
def make(closes):
    return [{"date":(date(2023,1,1)+timedelta(days=i)).isoformat(),
             "close":float(c),"high":float(c)+.2,"low":float(c)-.2,"volume":100000.0}
            for i,c in enumerate(closes)]
def setup():
    # A stable prior-year ceiling, late pullback, subsequent recovery.
    # Search only a deterministic hand-built rising segment for its first turn.
    c=[100.0]*1020+[108.0]*30+[98.0-i*.04 for i in range(60)]
    for p in [99,100,101,102,103,104,105,106,107]:
        c.append(float(p))
        b=make(c); now=date.fromisoformat(b[-1]["date"])+timedelta(days=1)
        r=measure_ignition(b,F,now)
        if r["status"]=="synchronized_transition_measured":return b,now,r
    raise AssertionError("synthetic setup did not synchronize")
class TestFirstIgnition(unittest.TestCase):
    def test_measures_before_frozen_cap(self):
        bars,now,r=setup()
        self.assertTrue(r["research_only"] and r["no_eligibility_effect"])
        self.assertGreater(r["prior_close_cap"],r["close"])
        self.assertGreater(r["prior_high_cap"],r["prior_close_cap"])
        self.assertGreater(r["ma50_slope5_pct"],0)
        self.assertLessEqual(r["ma50_previous_day_slope5_pct"],0)
        self.assertLess(r["prior_cap_last_session"],r["first_reclaim_session"])
        self.assertEqual(r["anchor_sessions"],252+r["age_sessions"]+1)
        self.assertNotEqual(measure_ignition(bars,{},now)["status"],"synchronized_transition_measured")
    def test_conflicting_context_and_stale(self):
        bars,now,r=setup()
        context=ignition_long_context(bars,r)
        self.assertTrue(context["anchor_verified"])
        self.assertIn(context["state"],("no_elevated_prior_breakout","reset_observed"))
        bars[-1]["volume"]+=1
        self.assertFalse(ignition_long_context(bars,r)["anchor_verified"])
        self.assertEqual(measure_ignition(bars,F,now+timedelta(days=7))["status"],"stale_or_unclosed_history")
        self.assertEqual(measure_ignition(bars[-250:],F,now)["status"],"insufficient_long_history")
    def test_older_high_defect_does_not_invent_pivot(self):
        bars,now,r=setup()
        bars[-170]["high"]=bars[-170]["close"]-1
        result=measure_ignition(bars,F,now)
        self.assertEqual(result["status"],"close_only_transition_high_cap_unverified")
        self.assertIsNone(result["prior_high_cap"])
        self.assertIsNone(result["anchor_sha256"])
        self.assertFalse(result["cap_intact_since_reclaim"])
    def test_not_ignition_after_old_move(self):
        b=make([100+i*.2 for i in range(310)])
        now=date.fromisoformat(b[-1]["date"])+timedelta(days=1)
        self.assertEqual(measure_ignition(b,F,now)["status"],"no_continuous_fresh_reclaim")
    def test_prior_cap_touch_and_invalid_bar(self):
        b,now,r=setup()
        b[-1]["high"]=r["prior_high_cap"]
        self.assertEqual(measure_ignition(b,F,now)["status"],"prior_cap_touched")
        b[-20]["low"]=b[-20]["close"]+1
        self.assertEqual(measure_ignition(b,F,now)["status"],"invalid_ohlcv")
