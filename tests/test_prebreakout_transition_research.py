import json
import sys
import tempfile
import unittest
from datetime import date,timedelta
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/"scripts"))
from scripts.prebreakout_transition_research import (capture_case,demand_shadow,prefix_digest,outcomes,report,
    select_pairs,existing_series,POLICY)
from scripts.nyse_arca_core_calendar import core_sessions

class TransitionResearchTests(unittest.TestCase):
    def bars(self):
        dates=core_sessions(date(2026,1,1),date(2026,12,22))[-220:]
        return [{"date":day.isoformat(),"close":round(90+i*.03+(.3 if i%2 else 0),6),
                 "high":round(91+i*.03+(.3 if i%2 else 0),6),
                 "low":round(89+i*.03+(.3 if i%2 else 0),6),"volume":1000} for i,day in enumerate(dates)]
    def case(self,bars,role="control",same_close=False):
        stage="first_closed_price_resistance_break" if same_close else "watch_before_breakout"
        return {"policy":"heartbeat_sma150_transition_v1","stage":"first_close_above_sma150",
            "probability":None,"last_session":bars[-1]["date"],"same_close_price_resistance_break":same_close,
            "base_reference_sessions":150,"resistance":100,"distance_pct":1,"ma150_distance_pct":-.5,"base_width_pct":20,
            "pre_pivot_demand":{"policy":"heartbeat_pre_pivot_demand_v2","probability":None,
                "verified_recent_range_break_count":0,"last_session":bars[-1]["date"],
                "stage":stage if role=="treatment" else "recovery_only","reason":None if role=="treatment" else "demand_not_expanding"}}
    def capture(self,bars,case):
        return capture_case(case,bars,ticker="TEST",group="mid_large_caps",usd=6_000_000,
            stamp="2026-12-22T02:11:00+00:00",identity={"provider_chart_listing_exchange":"NYQ"},index_digest="a"*64)
    def test_only_volume_failure_not_weak_progress_enters_control(self):
        bars=self.bars()
        self.assertTrue(demand_shadow(bars)["price_progress"])
        control=self.capture(bars,self.case(bars));self.assertEqual(control["role"],"control")
        for b,p in zip(bars[-10:],bars[-11:-1]):b["volume"]=2000 if b["close"]>p["close"] else 1000
        self.assertIsNone(self.capture(bars,self.case(bars))) # contradictory control
        self.assertEqual(self.capture(bars,self.case(bars,"treatment"))["role"],"treatment")
        bars[-1]["close"]=bars[-11]["close"]-1;bars[-1]["low"]=bars[-1]["close"]-.5
        self.assertIsNone(self.capture(bars,self.case(bars)))
    def test_same_close_is_continuation_not_a_predicted_break(self):
        prefix=self.bars()
        row=self.capture(prefix,self.case(prefix,same_close=True))
        future=[{"date":d.isoformat(),"close":101,"high":102,"low":99,"volume":2000}
                for d in core_sessions(date(2026,12,22),date(2026,12,30))]
        labels=outcomes(row,prefix+future,date(2026,12,30))
        self.assertEqual(labels["5"],{"continuation_held_pivot":True})
        broken=[dict(b) for b in future];broken[0]["close"]=99.5
        self.assertEqual(outcomes(row,prefix+broken,date(2026,12,30))["5"],{"continuation_held_pivot":False})
        changed=[dict(b) for b in prefix];changed[0]["volume"]+=1
        self.assertEqual(outcomes(row,changed+future,date(2026,12,30)),{})
        self.assertEqual(outcomes(row,prefix+future[1:],date(2026,12,30)),{})
        self.assertEqual(outcomes({**row,"verified_at":"2026-12-23T02:11:00+00:00"},prefix+future,date(2026,12,30)),{})
    def test_same_slot_role_stage_and_legacy_absence(self):
        bars=self.bars();a=self.capture(bars,self.case(bars));a["role"]="treatment"
        b={**a,"ticker":"CONTROL","role":"control"}
        different={**b,"ticker":"OTHER","same_close_price_resistance_break":True}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);slots=root/"2026"/"slots";slots.mkdir(parents=True)
            stamp="2026-12-22T02:11:00+00:00"
            body={"generated_at":stamp,"universe_provenance_audit":{"source_index_sha256":"a"*64},
                  "heartbeat_sma150_transition_research":{"policy":POLICY,"captured_at":stamp,
                  "probability_calibrated":False,"rows":[a,b,different]}}
            (slots/"2026-12-22-slot0.json").write_text(json.dumps(body))
            (slots/"2026-12-22-slot1.json").write_text(json.dumps({"generated_at":"2026-12-22T08:57:00+00:00"}))
            with patch("scripts.prebreakout_joint_outcome_forward._spy_identity_verified",return_value=True):
                pairs,counts=select_pairs(root)
                self.assertEqual([(a["ticker"],b["ticker"]) for a,b in pairs],[("TEST","CONTROL")])
                self.assertEqual(counts["slots_not_instrumented"],1)
                result=report(root,{},date(2026,12,30),calendar_verified=True)
                self.assertEqual(result["groups"]["first_close_above_sma150"]["horizons"]["5"]["certified_endpoint_pairs"],0)
                self.assertEqual(result["groups"]["first_close_above_sma150"]["horizons"]["5"]["pending_or_unverified"],1)
    def test_price_conflict_never_overrides_existing_series(self):
        a=self.bars();b=[dict(r) for r in a];b[-1]["volume"]+=1
        self.assertEqual(existing_series({"A":a},{"A":b}),{})
        self.assertEqual(existing_series({"A":a},{"A":a[-40:]}),{"A":a})
        invalid=[dict(r) for r in a];invalid[-1]["volume"]=True
        with self.assertRaises(ValueError):prefix_digest(invalid)
if __name__=="__main__":unittest.main()
