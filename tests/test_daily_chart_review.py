import importlib.util
import math
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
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

    def test_short_complete_history_is_independent_of_legacy_220_gate(self):
        bars=self.bars[-180:]
        self.assertFalse(mod.evaluable_recheck(bars,self.cutoff))
        normalized,scope=mod.daily_chart_input(bars,None,self.cutoff)
        self.assertEqual(scope,"complete_160_219")
        setup=mod.daily_chart_setup(normalized,self.features,{},self.cutoff)
        self.assertIsNotNone(setup)
        self.assertEqual(setup["history_sessions_available"],180)
        self.assertEqual(setup["history_scope"],scope)
        self.assertLessEqual(setup["base_sessions"]+41,180)
        self.assertTrue(mod.daily_chart_history_valid(setup))
        self.assertIsNone(mod.daily_chart_input(bars[-159:],None,self.cutoff)[0])
        corrupt=[dict(b) for b in bars]
        corrupt[0]["close"]=None
        self.assertIsNone(mod.daily_chart_input(corrupt,None,self.cutoff)[0])
        corrupt=[dict(b) for b in bars]
        corrupt[25]["volume"]=0
        self.assertIsNone(mod.daily_chart_input(corrupt,None,self.cutoff)[0])
        self.assertIsNone(mod.daily_chart_input(self.bars,None,self.cutoff)[0])

    def test_broad_heartbeat_is_distinct_and_cannot_hide_prior_breakout(self):
        for i in range(180,240):
            c=102.5+1.3*math.sin((i-180)*math.pi/10)
            if i==190:c=70
            self.bars[i].update(close=c,high=c+.8,low=c-.8)
        row=self.evaluate()
        self.assertIsNotNone(row)
        self.assertEqual(row["geometry_mode"],"broad_heartbeat_base")
        self.assertGreater(row["base_width_pct"],35)
        self.assertTrue(mod.daily_chart_geometry_valid(row))
        self.assertEqual(row["watch_base_evidence"]["confirmed_breakout_sessions"],[])
        self.assertFalse(mod.daily_chart_geometry_valid({**row,"broad_geometry_evidence":{
            **row["broad_geometry_evidence"],"between_contact_min_low_ratio":.99}}))
        # An earlier local volume-confirmed breakout remains fatal even
        # though it is below the major resistance of this wider base.
        self.bars[110].update(close=100.,high=100.8,low=96.,volume=200000.)
        audit={}
        self.assertIsNone(mod.daily_chart_setup(self.bars,self.features,{},self.cutoff,audit=audit))
        self.assertEqual(audit["reason"],"prior_breakout_or_incomplete_lineage")

    def test_missing_and_distributive_data_not_promoted(self):
        self.features["normalized_obv_change20"]=None
        self.assertIsNone(self.evaluate())
        self.features["normalized_obv_change20"]=-.2
        self.assertIsNone(self.evaluate())

    def _below_intact_base(self):
        for i,b in enumerate(self.bars):
            c=100+3*math.sin(i*math.pi/10) if i<240 else 92+3*(i-240)/19
            amp=.7 if i<240 else .2
            b.update(close=c,high=c+amp,low=c-amp)
        return self.bars

    def test_geometry_first_retains_intact_base_before_sma150_and_farther_than_major_pivot(self):
        bars=self._below_intact_base()
        audit={}
        self.assertIsNone(mod.daily_chart_setup(bars,self.features,{},self.cutoff,audit=audit))
        self.assertEqual(audit["reason"],"price_below_sma150")
        row=mod.heartbeat_geometry_first(bars,self.features,self.cutoff)
        self.assertEqual(row["stage"],"approaching_sma150")
        self.assertGreater(row["distance_pct"],8)
        self.assertLess(row["ma150_distance_pct"],0)
        self.assertTrue(row["maturity"]["fresh_transition"])
        self.assertFalse(row["maturity"]["ma50_rising"])
        closes=[b["close"] for b in bars]
        recent=sum(closes[-50:])/50
        prior=sum(closes[-55:-5])/50
        earlier=sum(closes[-60:-10])/50
        self.assertEqual(row["ma50_slope5_pct"],round(100*(recent/prior-1),4))
        self.assertAlmostEqual(row["prior_ma50_slope5_pct"],100*(prior/earlier-1))
        self.assertFalse(row["maturity"]["ma150_rising"])
        self.assertIsNone(row["probability"])
        self.assertTrue(row["research_only"])
        self.assertEqual(row["watch_base_evidence"]["confirmed_breakout_sessions"],[])

    def test_geometry_first_does_not_override_same_session_break_or_old_lineage(self):
        bars=self._below_intact_base()
        x=mod.heartbeat_geometry_first(bars,self.features,self.cutoff)
        last=bars[-1]; pivot=x["pivot"]
        current={"date":self.cutoff.isoformat(),"high":pivot,"close":pivot-.1,"low":pivot-.5}
        audit={}
        self.assertIsNone(mod.heartbeat_geometry_first(bars,self.features,self.cutoff,
            audit=audit,session_bars=[last,current]))
        self.assertEqual(audit["reason"],"current_session_pivot_touched_or_breached")
        # A local material close in the last 60 sessions, even below an older
        # fixed high, is still rejected by the unchanged lineage proof.
        bars[215].update(close=104.9,high=105.1,low=102,volume=200000.)
        self.assertIsNone(mod.heartbeat_geometry_first(bars,self.features,self.cutoff))

    def test_geometry_first_unknown_indicators_are_unknown_not_positive(self):
        row=mod.heartbeat_geometry_first(self._below_intact_base(),{},self.cutoff)
        for key in ("volatility_contracting","accumulation","volume_drying_or_seller_asymmetry"):
            self.assertIsNone(row["maturity"][key])

    def test_timing_rank_preserves_first_close_or_approach_before_followup(self):
        common={"ticker":"ABC","ma150_distance_pct":0.01,"distance_pct":4,"watch_kind":"compression_and_accumulation"}
        late={**common,"stage":"fresh_sma150_reclaim","sma150_cross_age_sessions":3}
        early={**common,"stage":"approaching_sma150","ma150_distance_pct":-4}
        first={**common,"stage":"fresh_sma150_reclaim","sma150_cross_age_sessions":0,"watch_kind":"reclaim_with_seller_contraction"}
        self.assertEqual(mod.geometry_first_watch_timing(late),"follow_up")
        self.assertEqual(mod.geometry_first_watch_timing(first),"first_close")
        self.assertEqual(mod.geometry_first_watch_timing(early),"approach")
        self.assertEqual(sorted([late,first,early],key=mod.geometry_first_watch_rank),[early,first,late])
        self.assertIsNone(mod.geometry_first_watch_timing({**late,"sma150_cross_age_sessions":True}))

    def test_geometry_watch_bounded_identity_and_disjoint_slot_carry(self):
        bars=self._below_intact_base()
        row=mod.heartbeat_geometry_first(bars,self.features,self.cutoff)
        # Controlled maturity fixture, not a simulated return or probability.
        row.update(ma50_slope5_pct=.3,ma150_slope10_pct=-.1,prior_ma150_slope10_pct=-.3,
            local_turnover20=6000000,cap_group_index_units="mid_large_caps",source="yahoo:daily_ohlcv")
        row["maturity"].update(ma50_rising=True,ma150_improving=True)
        now=datetime(2026,12,22,12,tzinfo=timezone.utc)
        row["verified_at"]=now.isoformat()
        row["same_session_pivot_evidence"]={"state":"observed_below_pivot","session":"2026-12-22",
            "adjusted_high":row["pivot"]-.1,"adjusted_close":row["pivot"]-.2}
        symbols={f"T{i}" for i in range(6)}
        canonical={t:{"ticker":t,"name":"Issuer "+t,"quote_type":"EQUITY","currency":"USD"} for t in symbols}
        cases=[{**row,"ticker":t} for t in symbols]
        charts={};calls=[]
        def lookup(t):
            calls.append(t)
            charts[t]={"symbol":t,"currency":"USD","instrumentType":"EQUITY","exchangeName":"NYQ"}
        got=mod.build_geometry_first_watch(cases,{},symbols,symbols,canonical,charts,{},now,lookup)
        self.assertEqual(len(calls),4)
        self.assertEqual(got["identity_checks"],4)
        self.assertEqual(got["fresh_verified_count"],4)
        self.assertEqual(len(got["rows"]),4)
        self.assertTrue(all(r["watch_kind"]=="compression_and_accumulation" and r["liquidity_floor_met"] for r in got["rows"]))
        later=now+timedelta(hours=1)
        veto=got["rows"][0]["ticker"]
        carried=mod.build_geometry_first_watch([],{"heartbeat_geometry_first_watch":got},{veto},symbols,canonical,charts,{},later,lookup)
        self.assertEqual(len(carried["rows"]),3)
        self.assertNotIn(veto,{r["ticker"] for r in carried["rows"]})
        self.assertEqual(mod.build_geometry_first_watch([],{"heartbeat_geometry_first_watch":got},set(),symbols,canonical,charts,{},now+timedelta(hours=6),lookup)["rows"],[])
        conflicted={t:None for t in symbols}
        self.assertEqual(mod.build_geometry_first_watch(cases,{},symbols,symbols,canonical,conflicted,{},now,lookup)["rows"],[])
        self.assertEqual(len(calls),4)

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
