import importlib.util
from pathlib import Path
import sys
import math
import unittest
from datetime import date,timedelta

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))

spec=importlib.util.spec_from_file_location("recovery",Path(__file__).resolve().parents[1]/"scripts/prebreakout_recovery_setup.py")
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class RecoveryTests(unittest.TestCase):
    def bars(self):
        closes=[140-i*.65 for i in range(120)]
        closes += [65+5*math.sin(i*math.pi/10) for i in range(80)]
        closes += [64+i*.25 for i in range(20)]
        return [{"date":str(date(2025,1,1)+timedelta(days=i)), "close":x,"high":x+1,"low":x-1} for i,x in enumerate(closes)]
    def test_insufficient_history(self):
        self.assertIsNone(module.recovery_setup([],{},{}))
    def test_audit_does_not_change_result(self):
        for small in (False,True):
            bars=self.bars()
            technical={"atr14_to_prior46":.7,"volume9_to_prior40":.7,"chaikin_money_flow20":.15}
            audit={}
            plain=module.recovery_setup(bars,technical,{},small)
            traced=module.recovery_setup(bars,technical,{},small,audit=audit)
            self.assertEqual(plain,traced)
            self.assertIn("first_rejection",audit)
            self.assertEqual(audit["first_rejection"] is None,traced is not None)

    def test_audit_insufficient_history(self):
        audit={}
        self.assertIsNone(module.recovery_setup([],{}, {},audit=audit))
        self.assertEqual(audit["first_rejection"],"insufficient_history")

    def test_already_broken_resistance(self):
        bars=self.bars()
        bars[-1].update(close=100,high=101,low=99)
        self.assertIsNone(module.recovery_setup(bars,{},{}))
    def test_sparse_turns_do_not_count_as_heartbeat(self):
        bars=self.bars()
        for i,b in enumerate(bars[-80:]):
            x=70+i*.3
            b.update(close=x,high=x+1,low=x-1)
        technical={"atr14_to_prior46":.7,"volume9_to_prior40":.7,
                   "chaikin_money_flow20":.15}
        self.assertIsNone(module.recovery_setup(bars,technical,{},small=False))

    def test_heartbeat_turns_requires_alternating_excursions(self):
        def rows(values):
            return [{"close": x} for x in values]
        self.assertEqual(module.heartbeat_turns(rows([100, 91, 100, 91, 100]), .07), 4)
        self.assertEqual(module.heartbeat_turns(rows([100, 101, 102, 103]), .07), 0)
        self.assertEqual(module.heartbeat_turns(rows([100, 95, 100, 95, 100]), .07), 0)

    def test_missing_evidence_not_neutral(self):
        self.assertIsNone(module.recovery_setup(self.bars(),{},{}))

    def test_pre_pivot_demands_sustained_up_volume_without_prior_break(self):
        bars=[]
        x=100
        for i in range(90):
            x += .3 if i%4!=3 else -.2
            v=100 if i<80 else 155 if i%4!=3 else 90
            bars.append({"date":str(date(2026,1,1)+timedelta(days=i)),
                         "close":x,"high":x+.2,"low":x-.2,"volume":v})
        setup={"last_session":bars[-1]["date"],"resistance":bars[-1]["close"]*1.04}
        eligible=module.pre_pivot_demand(bars,setup,[])
        self.assertEqual(eligible["stage"],"watch_before_breakout")
        self.assertEqual(eligible["up_session_volume_ratio_10_to_30"],1.55)
        self.assertIsNone(eligible["probability"])
        self.assertEqual(module.pre_pivot_demand(bars,setup,[{}])["reason"],"prior_closed_range_break")
        self.assertEqual(module.pre_pivot_demand(bars,setup,None)["reason"],"unverified_price_lineage")
        for b in bars[-10:]: b["volume"]=100
        bars[-1]["volume"]=3000
        self.assertEqual(module.pre_pivot_demand(bars,setup,[])["reason"],"demand_not_expanding")
        bars[-3]["volume"]=None
        self.assertEqual(module.pre_pivot_demand(bars,setup,[])["reason"],"incomplete_volume")
        bars[-1]["high"]=setup["resistance"]
        self.assertEqual(module.pre_pivot_demand(bars,setup,[])["reason"],"not_within_unbroken_pivot_zone")

    def us_session_fixture(self, exchange, now):
        source = "otherlisted.txt" if exchange == "NYQ" else "nasdaqlisted.txt"
        listing = {"ticker":"EXACT","exchange":exchange,"source":source,
            "policy":"nasdaq_trader_exact_common_stock_at_capture_v1",
            "source_sha256":"a"*64,"source_created_at":"2026-12-24T20:00:00+00:00",
            "security_name":"Exact Common Stock","security_class":"directory_declares_common_stock"}
        chart={"symbol":"EXACT","currency":"USD","instrumentType":"EQUITY","exchangeName":exchange}
        from unittest.mock import Mock
        directory=Mock()
        directory.lookup.return_value=listing
        return chart,listing,directory

    def test_christmas_calendar_requires_exact_current_listing_and_provider_match(self):
        from datetime import datetime,timezone
        now=datetime(2026,12,26,8,tzinfo=timezone.utc)
        for exchange in ("NYQ","NMS"):
            with self.subTest(exchange=exchange):
                chart,listing,directory=self.us_session_fixture(exchange,now)
                check=lambda chart: module.heartbeat_us_session_evidence(
                    "EXACT","USD",chart,directory,now)
                valid=check(chart)
                self.assertEqual(valid["expected_completed_session"],"2026-12-24")
                self.assertEqual(valid["scheduled_closure"],"2026-12-25")
                for bad in ({"symbol":"EXACT.L"},{"instrumentType":"ETF"},
                            {"currency":"CAD"},{"exchangeName":"BTS"},{"exchangeName":"NCM"}):
                    self.assertIsNone(check({**chart,**bad}))
                listing["source_created_at"]="2026-12-20T20:00:00+00:00"
                self.assertIsNone(check(chart))

    def test_christmas_skip_accepts_only_the_real_last_session_and_keeps_other_gates(self):
        from datetime import datetime,timezone
        bars=[]
        x=90
        for i in range(90):
            x += .3 if i%4!=3 else -.2
            bars.append({"date":str(date(2026,12,24)-timedelta(days=89-i)),
                         "close":x,"high":x+.2,"low":x-.2,
                         "volume":100 if i<80 else 155 if i%4!=3 else 90})
        setup={"last_session":bars[-1]["date"],"resistance":bars[-1]["close"]*1.04}
        for day in (26,28):
            now=datetime(2026,12,day,8,tzinfo=timezone.utc)
            chart,listing,directory=self.us_session_fixture("NYQ",now)
            if day==28:
                listing["source_created_at"]="2026-12-28T07:00:00+00:00"
            proof=module.heartbeat_us_session_evidence("EXACT","USD",chart,directory,now)
            checked=lambda input_bars, input_setup, breaks, o=None: module.pre_pivot_demand(
                input_bars,input_setup,breaks,cutoff=now.date(),session_evidence=o)
            self.assertEqual(checked(bars,setup,[])["reason"],"latest_completed_weekday_unverified")
            self.assertEqual(checked(bars,setup,[],proof)["session_calendar_evidence"],proof)
            self.assertEqual(checked(bars,setup,[{}],proof)["reason"],"prior_closed_range_break")
            self.assertEqual(checked(bars[:-1],{**setup,"last_session":"2026-12-23"},[],proof)["reason"],
                             "latest_completed_session_missing")
            self.assertEqual(checked(bars,{**setup,"last_session":"2026-12-25"},[],proof)["reason"],
                             "latest_completed_session_missing")
        # A regular weekday after Christmas must not silently reuse the half-day.
        now=datetime(2026,12,29,8,tzinfo=timezone.utc)
        self.assertIsNone(module.heartbeat_us_session_evidence("EXACT","USD",chart,directory,now))
        self.assertEqual(module.pre_pivot_demand(bars,setup,[],cutoff=now.date())["reason"],
                         "latest_completed_weekday_unverified")
        self.assertEqual(module.pre_pivot_demand(bars,setup,[],cutoff=date(2026,12,25))["stage"],
                         "watch_before_breakout")

    def test_selected_base_lineage_checks_earlier_breaks_and_requires_prehistory(self):
        from scripts.refresh_prebreakout_scanner import closed_range_breakouts
        bars=[]
        x=92
        for i in range(160):
            if i>=119:
                x+=.24 if i%4!=3 else -.14
            close=92 if i<119 else x
            high=94 if i<75 else 100 if i==75 else 99.9 if i<140 else 99.7
            volume=100 if i<150 else 190 if i%4!=3 else 100
            bars.append({"date":str(date(2026,1,1)+timedelta(days=i)),
                         "close":close,"high":high,"volume":volume})
        setup={"last_session":bars[-1]["date"],"resistance":100,"base_reference_sessions":100}
        check=lambda history: module.verified_pre_pivot_demand(history,setup,closed_range_breakouts)
        self.assertEqual(check(bars)["stage"],"watch_before_breakout")
        self.assertEqual(check(bars[1:])["reason"],"unverified_price_lineage")
        bars[70].update(close=96,high=96)
        old_tail=[{**b,"day":date.fromisoformat(b["date"])} for b in bars[-80:]]
        self.assertEqual(closed_range_breakouts(old_tail,40,80),[])
        self.assertEqual(check(bars)["reason"],"prior_closed_range_break")


class HeartbeatSma150TransitionTests(unittest.TestCase):
    cutoff=date(2026,12,19)

    def evaluate(self, high, tailbase, tailend, phase, changes=(), cutoff=None):
        from scripts.refresh_prebreakout_scanner import closed_range_breakouts
        last=date(2026,12,18)
        days=sorted(last-timedelta(days=i) for i in range(310)
                    if (last-timedelta(days=i)).weekday()<5)[-220:]
        c=[high]*100+[92,93,96,98,99,97,94,92,91,92]*10
        c += [tailbase+i*.06+(i%2)*.2 for i in range(10)]
        c += [tailbase+(tailend-tailbase)*(i+1)/10-((i+phase)%3==1)*.8 for i in range(9)]+[tailend]
        for i,value in changes:c[i]=value
        bars=[dict(date=str(day),close=v,high=v+1,low=v-.5,
                   volume=(200 if i>=210 and v>c[i-1] else 170 if i>=210 else 100))
              for i,(day,v) in enumerate(zip(days,c))]
        audit={}
        result=module.heartbeat_pre_cross_setup(bars,{"atr14_to_prior46":.8,"atr14_pct":2},
                  closed_range_breakouts,cutoff=cutoff or self.cutoff,audit=audit)
        return result,audit["reason"]

    def test_explicit_chart_identity_conflict_cannot_use_index_fallback(self):
        from scripts.refresh_prebreakout_scanner import heartbeat_transition_quote_identity
        canonical=dict(ticker="EXACT",quote_type="EQUITY",currency="USD")
        verify=lambda observations: heartbeat_transition_quote_identity("EXACT",canonical,"USD",observations)
        self.assertTrue(verify({}))
        self.assertTrue(verify({"EXACT":dict(symbol="EXACT",currency="USD",instrumentType="EQUITY")}))
        self.assertFalse(verify({"EXACT":None}))
        self.assertFalse(verify({"EXACT":dict(symbol="EXACT",currency="EUR",instrumentType="EQUITY")}))
        self.assertFalse(verify({"EXACT":dict(symbol="EXACT.L",currency="USD",instrumentType="EQUITY")}))

    def test_below_and_first_confirmed_cross_are_distinct(self):
        below,_=self.evaluate(107,90,96.5,0)
        above,_=self.evaluate(107,91,97.5,2)
        both,_=self.evaluate(116,93,100.1,2)
        self.assertEqual(below["stage"],"watch_before_sma150_cross")
        self.assertLess(below["close"],below["ma150"])
        self.assertEqual(above["stage"],"first_close_above_sma150")
        self.assertLess(above["ma150"],above["close"])
        self.assertLess(above["close"],above["resistance"])
        self.assertFalse(above["same_close_price_resistance_break"])
        self.assertEqual(both["stage"],"first_close_above_sma150")
        self.assertTrue(both["same_close_price_resistance_break"])
        self.assertEqual(both["pre_pivot_demand"]["stage"],"first_closed_price_resistance_break")
        self.assertEqual(both["pre_pivot_demand"]["verified_recent_range_break_count"],0)
        self.assertIsNone(both["probability"])

    def test_history_and_first_transition_contradictions_fail_closed(self):
        for changes,cutoff,reason in (
            ([(150,101)],None,"prior_closed_range_break"),
            ([(-2,99)],None,"recent_sma150_touch_or_cross"),
            ([(-1,103)],None,"extended_sma150_cross"),
            ([],date(2026,12,18),"unclosed_or_unordered_history"),
            ([],date(2026,12,22),"latest_completed_weekday_unverified"),
        ):
            with self.subTest(reason=reason):
                self.assertEqual(self.evaluate(107,91,97.5,2,changes,cutoff),(None,reason))
        from scripts.refresh_prebreakout_scanner import closed_range_breakouts
        bars=[{"date":str(date(2026,1,1)+timedelta(days=i)),"close":100.0} for i in range(220)]
        a={}
        self.assertIsNone(module.heartbeat_pre_cross_setup(bars,{},closed_range_breakouts,
                          cutoff=self.cutoff,audit=a))
        self.assertEqual(a["reason"],"sma150_touch_not_cross")


if __name__=="__main__":
    unittest.main()
