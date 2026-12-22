import json
import math
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from refresh_prebreakout_scanner import daily_chart_setup
from prebreakout_anticipatory_forward import select_daily_chart_review, report_daily_chart_review

class DailyChartForwardTests(unittest.TestCase):
    def setUp(self):
        cutoff=date(2026,12,22)
        days=[]
        d=cutoff-timedelta(days=1)
        while len(days)<260:
            if d.weekday()<5:days.append(d)
            d-=timedelta(days=1)
        self.bars=[]
        for i,d in enumerate(reversed(days)):
            if i<180:c,amp=95+3*math.sin(i*math.pi/10),.8
            elif i<240:c,amp=99+4*math.sin((i-180)*math.pi/10),.8
            else:c,amp=101+.5*math.sin((i-240)*math.pi/5),.25
            self.bars.append({"date":d.isoformat(),"close":c,"high":c+amp,"low":c-amp,"volume":100000.})
        features={"atr14_to_prior46":.78,"realized_vol10_to_vol40":.65,"volume9_to_prior40":.72,
                  "normalized_obv_change20":.15,"chaikin_money_flow20":.10}
        setup=daily_chart_setup(self.bars,features,{},cutoff)
        self.assertIsNotNone(setup)
        self.stamp="2026-12-22T09:00:00+00:00"
        self.row={**setup,"ticker":"TEST","verified_at":self.stamp,"source":"yahoo:daily_ohlcv",
                  "cap_group_index_units":"small_caps","usd_turnover20":2e6}

    def snapshot(self,rows,raw=None):
        raw=raw if raw is not None else rows
        return {"schema":"vestra_prebreakout_v1","generated_at":self.stamp,"scan_slot_utc":1,
            "daily_chart_review":{"policy":"daily_chart_review_v1","scope":"rolling_18h_observed_cross_slot",
                "captured_at":self.stamp,"probability_calibrated":False,"rows":rows},
            "research_observations":{"point_in_time_capture_not_historical_reconstruction":True,
                "rows":[{"ticker":r["ticker"],"last_session":r["last_session"],"evaluable":True,"daily_chart_setup":r} for r in raw]}}

    def select(self,snapshot):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);target=root/"2026"/"slots"/"2026-12-22-slot1.json"
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps(snapshot))
            return select_daily_chart_review(root,as_of=date(2026,12,22))

    def test_selects_fresh_matching_capture_and_preserves_rank(self):
        cases,total=self.select(self.snapshot([self.row]))
        self.assertEqual(total,1)
        self.assertEqual(cases[0]["initial"],self.row)
        self.assertEqual(cases[0]["publication_rank"],1)

    def test_excludes_carried_duplicate_unranked_and_unverified(self):
        for rows,raw in [
            ([{**self.row,"verified_at":"2026-12-22T02:00:00+00:00"}],None),
            ([self.row,self.row],None),([self.row],[{**self.row,"close":99}]),
            ([{**self.row,"probability":.8}],None),
            ([{**self.row,"watch_base_evidence":{**self.row["watch_base_evidence"],"initial_watch_price_breakouts":[{}]}}],None),
            ([{**self.row,"ticker":f"T{i}","probability":.8} for i in range(12)]+[self.row],None)]:
            with self.subTest(rows=len(rows)):
                self.assertEqual(self.select(self.snapshot(rows,raw)),([],0))

    def test_directional_volume_proof_and_intraday_veto_are_enforced(self):
        e={"policy":"directional_volume_9_40_v1","recent_up_count":5,"recent_down_count":4,
           "prior_up_count":21,"prior_down_count":19,"up_ratio":1.2,"down_ratio":.7}
        valid={**self.row,"volume_ratio":.97,"directional_volume_evidence":e}
        self.assertEqual(self.select(self.snapshot([valid]))[1],1)
        for patch in ({"directional_volume_evidence":None},
                      {"directional_volume_evidence":{**e,"down_ratio":1.0}},
                      {"directional_volume_evidence":{**e,"recent_down_count":2}},
                      {"same_session_pivot_evidence":{"state":"pivot_touched_or_breached"}}):
            self.assertEqual(self.select(self.snapshot([{**valid,**patch}])),([],0))

    def test_short_history_requires_dedicated_capture_not_legacy_evaluable_flag(self):
        raw_bars=self.bars[-180:]
        features={"atr14_to_prior46":.78,"realized_vol10_to_vol40":.65,"volume9_to_prior40":.72,
                  "normalized_obv_change20":.15,"chaikin_money_flow20":.10}
        setup=daily_chart_setup(raw_bars,features,{},date(2026,12,22))
        self.assertIsNotNone(setup)
        valid={**self.row,**setup}
        snap=self.snapshot([valid])
        raw=snap["research_observations"]["rows"][0]
        self.assertEqual(self.select(snap),([],0))
        raw.update(evaluable=False,last_session=None,daily_chart_evaluable=True,
                   daily_chart_history_scope=setup["history_scope"],
                   daily_chart_history_sessions=setup["history_sessions_available"],
                   daily_chart_last_session=setup["last_session"])
        self.assertEqual(self.select(snap)[1],1)
        raw["daily_chart_history_sessions"]=159
        self.assertEqual(self.select(snap),([],0))

    def test_broad_geometry_proof_is_required(self):
        e={"policy":"broad_heartbeat_cap_v1","base_width_pct":48.0,"recent60_width_pct":20.0,
           "prior40_width_pct":18.0,"recent20_width_pct":8.0,"first_contact_offset":2,
           "last_contact_offset":25,"contact_count":3,"min_contact_ratio":.97,
           "between_contact_min_low_ratio":.90}
        valid={**self.row,"geometry_mode":"broad_heartbeat_base","base_width_pct":48.,
               "recent_width_pct":8.,"broad_geometry_evidence":e}
        self.assertEqual(self.select(self.snapshot([valid]))[1],1)
        for patch in ({"broad_geometry_evidence":None},
                      {"broad_geometry_evidence":{**e,"last_contact_offset":10}},
                      {"broad_geometry_evidence":{**e,"between_contact_min_low_ratio":.99}}):
            self.assertEqual(self.select(self.snapshot([{**valid,**patch}])),([],0))

    def test_pending_not_counted_as_failure_and_confirmed_not_calibrated(self):
        cases,total=self.select(self.snapshot([self.row]))
        pending=report_daily_chart_review(cases,total,{"TEST":self.bars})
        self.assertIsNone(pending["horizons"]["5"]["observed_confirmation_pct"])
        self.assertEqual(pending["horizons"]["5"]["unknown_or_pending"],1)
        future=[]
        d=date(2026,12,23)
        while len(future)<12:
            if d.weekday()<5:
                p=self.row["pivot"]*1.03
                future.append({"date":d.isoformat(),"close":p,"high":p+.1,"low":p-1,"volume":200000.})
            d+=timedelta(days=1)
        mature=report_daily_chart_review(cases,total,{"TEST":self.bars+future})
        h=mature["horizons"]["5"]
        self.assertEqual((h["matured"],h["confirmed"],h["five_session_pivot_hold"]),(1,1,1))
        self.assertFalse(mature["probability_calibrated"])
        self.assertTrue(mature["no_matched_control_or_calibrated_probability"])

if __name__=="__main__":unittest.main()
