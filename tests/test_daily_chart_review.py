import importlib.util
import math
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

spec=importlib.util.spec_from_file_location("prebreakout",Path(__file__).resolve().parents[1]/"scripts/refresh_prebreakout_scanner.py")
mod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class DailyChartReviewTests(unittest.TestCase):
    def setUp(self):
        self.cutoff=date(2026,12,22)
        self.bars=[]
        for i in range(260):
            # Repeated broad oscillation, then progressively narrower range.
            if i<180:
                c=95+3*math.sin(i*math.pi/10)
                amp=.8
            elif i<240:
                c=99+4*math.sin((i-180)*math.pi/10)
                amp=.8
            else:
                c=101+ .5*math.sin((i-240)*math.pi/5)
                amp=.25
            self.bars.append({"date":(self.cutoff-timedelta(days=260-i)).isoformat(),
                              "close":c,"high":c+amp,"low":c-amp,"volume":100000.})
        # Test eligibility against frozen measured feature inputs; actual
        # indicator calculation separately covered by scanner suite.
        self.features={"atr14_to_prior46":.78,"realized_vol10_to_vol40":.65,
                       "volume9_to_prior40":.72,"normalized_obv_change20":.15,
                       "chaikin_money_flow20":.10}

    def evaluate(self):
        return mod.daily_chart_setup(self.bars,self.features,{},self.cutoff)

    def test_base_with_rising_ma150_and_unbroken_pivot(self):
        row=self.evaluate()
        self.assertIsNotNone(row)
        self.assertGreaterEqual(row["base_sessions"],80)
        self.assertGreater(row["pivot"],row["close"])
        self.assertEqual(row["watch_base_evidence"]["confirmed_breakout_sessions"],[])
        self.assertIsNone(row["probability"])

    def test_confirmed_prior_break_and_missing_volume_never_pass(self):
        self.assertIsNotNone(self.evaluate())
        self.bars[210].update(close=112.,high=112.5,low=101.,volume=200000.)
        self.assertIsNone(self.evaluate())
        self.setUp()
        self.bars[-50]["volume"]=0
        self.assertIsNone(self.evaluate())

    def test_current_pivot_cross_is_not_a_candidate(self):
        self.bars[-1].update(close=106.,high=107.,low=105.)
        self.assertIsNone(self.evaluate())

    def test_same_session_touch_veto_uses_matching_adjusted_anchors(self):
        row=self.evaluate()
        last=self.bars[-1]
        pivot=row["pivot"]
        current={"date":self.cutoff.isoformat(),"high":pivot,"close":pivot-.1,"low":pivot-.5}
        audit={}
        self.assertIsNone(mod.daily_chart_setup(self.bars,self.features,{},self.cutoff,
            audit=audit,session_bars=[last,current]))
        self.assertEqual(audit["reason"],"current_session_pivot_touched_or_breached")
        below={**current,"high":pivot-.05}
        self.assertEqual(mod.daily_chart_setup(self.bars,self.features,{},self.cutoff,
            session_bars=[last,below])["same_session_pivot_evidence"]["state"],"observed_below_pivot")
        wrong={**last,"high":last["high"]+1}
        self.assertEqual(mod.daily_chart_setup(self.bars,self.features,{},self.cutoff,
            session_bars=[wrong,current])["same_session_pivot_evidence"]["state"],"unverified")

    def test_directional_volume_allows_flat_total_only_with_drying_sellers(self):
        indices=range(len(self.bars)-10,len(self.bars)-1)
        ups=[i for i in indices if self.bars[i]["close"]>self.bars[i-1]["close"]]
        downs=[i for i in indices if self.bars[i]["close"]<self.bars[i-1]["close"]]
        self.assertGreaterEqual(min(len(ups),len(downs)),3)
        flat=9-len(ups)-len(downs)
        up=(.97*9-.65*len(downs)-flat)/len(ups)
        for i in ups:self.bars[i]["volume"]=up*100000
        for i in downs:self.bars[i]["volume"]=65000
        measured=mod.technical_evidence_shadow(self.bars)
        self.features["volume9_to_prior40"]=measured["volume9_to_prior40"]
        self.assertAlmostEqual(self.features["volume9_to_prior40"],.97,places=3)
        row=self.evaluate()
        self.assertIsNotNone(row)
        self.assertEqual(row["volume_evidence_mode"],"seller_volume_contracting")
        self.assertAlmostEqual(row["directional_volume_evidence"]["down_ratio"],.65)
        for i in downs:self.bars[i]["volume"]=100000
        self.assertIsNone(self.evaluate())
        self.bars[-3]["volume"]=None
        self.assertIsNone(self.evaluate())

    def test_missing_and_distributive_data_not_promoted(self):
        self.features["normalized_obv_change20"]=None
        self.assertIsNone(self.evaluate())
        self.features["normalized_obv_change20"]=-.2
        self.assertIsNone(self.evaluate())

    def test_cross_slot_carry_dedupe_expiry_and_attempt_failure(self):
        now=datetime(2026,12,22,12,tzinfo=timezone.utc)
        setup=self.evaluate()
        self.assertIsNotNone(setup)
        a={**setup,"ticker":"A","verified_at":(now-timedelta(hours=6)).isoformat()}
        old={**a,"ticker":"OLD","verified_at":(now-timedelta(hours=19)).isoformat()}
        b={**a,"ticker":"B"}
        c={**a,"ticker":"C"}
        previous={"daily_chart_review":{"policy":mod.DAILY_CHART_POLICY,"rows":[a,b,c,old]}}
        fresh={**a,"ticker":"D","verified_at":now.isoformat()}
        result=mod.daily_chart_review(previous,[fresh],{"B","D"},{"A","B","D","OLD"},now)
        self.assertEqual({r["ticker"] for r in result["rows"]},{"A","D"})
        self.assertFalse(result["probability_calibrated"])

if __name__=="__main__":
    unittest.main()
