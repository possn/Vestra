import importlib.util
from pathlib import Path
import sys
import math
import unittest
from datetime import date,timedelta

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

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


if __name__=="__main__":
    unittest.main()
