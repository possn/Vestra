import sys
import unittest
from pathlib import Path
from datetime import date,timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_heartbeat_forward import evaluate,report,width_stratum,HORIZONS,score_strata,component_ablation,COMPONENT_WEIGHTS

class HeartbeatForwardTests(unittest.TestCase):
    def test_demand_pairs_freeze_only_fresh_same_slot_clean_controls(self):
        import json
        import tempfile
        from prebreakout_heartbeat_forward import select_demand_pairs,report_demand_pairs
        stamp="2026-12-18T02:25:00+00:00"
        base={"last_session":"2026-12-17","resistance":105,"close":100.0,
              "base_width_pct":30,"usd_turnover20":2_000_000,"base_reference_sessions":120,
              "breakout_already_observed":False,"probability":None,"verified_at":stamp}
        policy={"policy":"heartbeat_pre_pivot_demand_v2"}
        treatment={**base,"ticker":"GOOD","pre_pivot_demand":{**policy,
            "stage":"watch_before_breakout","last_session":base["last_session"],"probability":None,
            "verified_recent_range_break_count":0,"adjusted_close":100.0,"adjusted_pivot":105}}
        control={**base,"ticker":"MATCH","pre_pivot_demand":{**policy,
            "stage":"recovery_only","reason":"demand_not_expanding"}}
        snap={"schema":"vestra_prebreakout_v1","scan_slot_utc":0,"generated_at":stamp,
              "recovery_setup_rankings":{"probability_calibrated":False,"small_caps":[
                  treatment,control,{**control,"ticker":"STALE","verified_at":"2026-12-17T22:00:00+00:00"},
                  {**control,"ticker":"BROKEN","pre_pivot_demand":{**policy,
                      "stage":"recovery_only","reason":"prior_closed_range_break"}}]}}
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"2026"/"slots"/"2026-12-18-slot0.json"
            p.parent.mkdir(parents=True)
            p.write_text(json.dumps(snap))
            pairs=select_demand_pairs(Path(t))
            self.assertEqual([(a["ticker"],b["ticker"]) for a,b in pairs],[("GOOD","MATCH")])
            report=report_demand_pairs(pairs,{})
            self.assertFalse(report["probability_calibrated"])
            self.assertEqual(report["horizons"]["5"]["pending_or_unverified"],1)

    def test_authoritative_slot_freezes_control_before_display_cut_and_excludes_carryover(self):
        import json
        import tempfile
        from prebreakout_heartbeat_forward import select_demand_pairs
        from prebreakout_recovery_setup import freeze_heartbeat_slot, HEARTBEAT_DEMAND_POLICY
        stamp="2026-12-18T14:14:00+00:00"
        base={"last_session":"2026-12-17","resistance":105,"close":100.0,
              "base_width_pct":30,"usd_turnover20":2_000_000,"base_reference_sessions":120,
              "breakout_already_observed":False,"probability":None,"verified_at":stamp}
        policy={"policy":HEARTBEAT_DEMAND_POLICY}
        demand={**base,"ticker":"GOOD","pre_pivot_demand":{**policy,
            "stage":"watch_before_breakout","last_session":base["last_session"],"probability":None,
            "verified_recent_range_break_count":0,"adjusted_close":100.0,"adjusted_pivot":105}}
        control={**base,"ticker":"MATCH","pre_pivot_demand":{**policy,
            "stage":"recovery_only","reason":"demand_not_expanding"}}
        broken=[{**base,"ticker":f"B{i:02d}","pre_pivot_demand":{**policy,
            "stage":"recovery_only","reason":"prior_closed_range_break"}} for i in range(49)]
        stale={**control,"ticker":"STALE","verified_at":"2026-12-18T08:20:00+00:00"}
        capture=freeze_heartbeat_slot({"small_caps":[demand,*broken,control,stale]},stamp)
        self.assertEqual(capture["adjudication_counts"]["small_caps"],{
            "watch_before_breakout":1,"demand_not_expanding":1,"prior_closed_range_break":49})
        self.assertEqual([row["ticker"] for row in capture["by_cap_group"]["small_caps"]],["GOOD","MATCH"])
        snap={"schema":"vestra_prebreakout_v1","scan_slot_utc":2,"generated_at":stamp,
              "recovery_setup_rankings":{"probability_calibrated":False,"small_caps":[demand,*broken]}}
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"2026"/"slots"/"2026-12-18-slot2.json"
            p.parent.mkdir(parents=True)
            p.write_text(json.dumps(snap))
            self.assertEqual(select_demand_pairs(Path(t)),[])
            snap["heartbeat_same_slot_capture"]=capture
            p.write_text(json.dumps(snap))
            self.assertEqual([(a["ticker"],b["ticker"]) for a,b in select_demand_pairs(Path(t))],
                             [("GOOD","MATCH")])
            snap["recovery_setup_rankings"]["small_caps"]=[demand,control]
            snap["heartbeat_same_slot_capture"]=freeze_heartbeat_slot({},stamp)
            p.write_text(json.dumps(snap))
            self.assertEqual(select_demand_pairs(Path(t)),[])
            snap["heartbeat_same_slot_capture"]=None
            p.write_text(json.dumps(snap))
            self.assertEqual(select_demand_pairs(Path(t)),[])

    def test_width_boundaries(self):
        self.assertEqual([width_stratum(x) for x in (30,50,70,71)],["<=30","30-50","50-70",">70"])
    def fixture(self):
        start=date(2026,1,1)
        bars=[{"date":str(start+timedelta(days=i)),"close":9.,"high":10. if i<80 else 9.5,
               "low":8.,"volume":100.} for i in range(170)]
        case={"ticker":"TEST","published_at":bars[100]["date"]+"T20:00:00+00:00",
              "initial":{"last_session":bars[99]["date"],"close":9.,"resistance":10.,"base_reference_sessions":80}}
        return case,bars
    def test_all_horizons_and_causal_entry(self):
        c,b=self.fixture()
        r=evaluate(c,b)
        self.assertEqual(r["anchor_status"],"reconciled")
        for h in HORIZONS:
            v=r["outcomes"][str(h)]
            self.assertEqual(v["status"],"observed_sessions_unverified_calendar")
            self.assertEqual(v["entry_session"],b[101]["date"])
            self.assertEqual(v["exit_session"],b[101+h]["date"])
            self.assertEqual(v["return_pct"],0.)
    def test_returns_are_kept_but_unverified_spy_comparisons_are_not_published(self):
        for ticker in ("BATS.L","RDWR"):
            with self.subTest(ticker=ticker):
                case,bars=self.fixture()
                case.update(ticker=ticker,width_stratum="<=30",group="mid_large_caps")
                bars[106]["close"]=9.25
                result=report([case],{ticker:bars})
                self.assertEqual(result["observed_by_horizon"]["5"],1)
                outcome=result["records"][0]["outcomes"]["5"]
                self.assertEqual(outcome["status"],"observed_sessions_unverified_calendar")
                self.assertEqual(outcome["return_pct"],2.7778)
                self.assertIsNone(outcome["spy_relative_local_currency_pct"])
                self.assertIn("without_frozen_currency_identity",result["benchmark_policy"])

    def test_event_and_returns_do_not_share_a_different_end_session(self):
        case,bars=self.fixture()
        # The fifth event session is complete. A later gap straddles the
        # sixth bar, which is required for a five-session close-to-close return.
        sparse=bars[:106]+bars[115:]
        result=evaluate(case,sparse)
        fifth=result["outcomes"]["5"]
        self.assertTrue(fifth["breakout"]["horizon_matured"])
        self.assertEqual(fifth["breakout"]["status"],"not_confirmed")
        self.assertEqual(fifth["status"],"unverifiable")
        self.assertIsNone(fifth["return_pct"])
        self.assertEqual(result["outcomes"]["10"]["breakout"]["status"],"gapped_ohlcv")

    def test_adjusted_pivot_conflict_abstains(self):
        c,b=self.fixture()
        b[99]["close"]=8.8
        r=evaluate(c,b)
        self.assertEqual(r["anchor_status"],"price_basis_or_resistance_conflict")
        self.assertEqual(r["outcomes"]["5"]["status"],"unknown")
    def test_anchor_diagnostics_distinguish_conflicts_without_admitting_them(self):
        for index, field, value, expected in (
            (99, "close", 8.8, "close_mismatch"),
            (0, "high", 10.1, "resistance_mismatch"),
            (99, "high", 10., "prior_resistance_touch"),
        ):
            with self.subTest(expected=expected):
                case,bars=self.fixture()
                bars[index][field]=value
                result=evaluate(case,bars)
                self.assertEqual(result["anchor_status"],"price_basis_or_resistance_conflict")
                self.assertEqual(result["anchor_evidence"]["failure_reasons"],[expected])
                self.assertFalse(result["anchor_evidence"]["adjustment_factor_inferred"])
                self.assertTrue(all(result["outcomes"][str(h)]["status"]=="unknown" for h in HORIZONS))

    def test_resistance_precision_only_with_exact_close_and_no_touch(self):
        for resistance, delta in ((374.24077162920526,-0.0000312522017225092),
                                  (542.0675558529122,0.00012371493289720092),
                                  (683.2730522709687,0.00006241514313387597)):
            case,bars=self.fixture()
            for bar in bars:
                for key in ("high","low","close"):
                    bar[key]*=resistance/10
            case["initial"].update(close=bars[99]["close"],resistance=resistance)
            for bar in bars[:80]:
                bar["high"]=resistance+delta
            result=evaluate(case,bars)
            self.assertEqual(result["anchor_status"],"reconciled")
            self.assertTrue(result["anchor_evidence"]["resistance_precision_exception"])
            self.assertEqual(result["initial"]["resistance"],resistance)
            bars[99]["close"]-=0.000001
            self.assertEqual(evaluate(case,bars)["anchor_status"],"price_basis_or_resistance_conflict")
            bars[99]["close"]=case["initial"]["close"]
            bars[99]["high"]=min(resistance,resistance+delta)
            self.assertIn("prior_resistance_touch",evaluate(case,bars)["anchor_evidence"]["failure_reasons"])

    def test_immature_is_not_negative(self):
        c,b=self.fixture()
        r=evaluate(c,b[:104])
        self.assertEqual(r["outcomes"]["5"]["status"],"pending")
        self.assertIsNone(r["outcomes"]["5"]["return_pct"])

    def test_score_strata_excludes_immature_and_conflicted_events(self):
        def row(score,status,event,mature,ret=None,failed=None):
            return {"group":"small_caps","initial":{"setup_score":score},"anchor_status":status,
                "outcomes":{"5":{"status":"observed_sessions_unverified_calendar" if ret is not None else "pending",
                    "breakout":{"status":event,"horizon_matured":mature},
                    "return_pct":ret,"drawdown_pct":-2 if ret is not None else None,
                    "false_breakout_5_sessions":failed}}}
        rows=[row(80,"reconciled","confirmed",True,8,False),
              row(85,"reconciled","not_confirmed",True,-2),
              row(90,"reconciled","confirmed",False),
              row(95,"price_basis_or_resistance_conflict","confirmed",True,99),
              row(70,"reconciled","pending",False),
              row(59,"reconciled","pending",False)]
        groups=score_strata(rows)["groups"]
        high=groups["all"][">=80"]
        self.assertEqual(high["published"],4)
        self.assertEqual(high["reconciled"],3)
        v=high["horizons"]["5"]
        self.assertEqual(v["mature_event_count"],2)
        self.assertEqual(v["observed_breakout_fraction"],.5)
        self.assertEqual(v["median_return_pct"],3)
        self.assertEqual(v["median_drawdown_pct"],-2)
        self.assertEqual(v["unresolved_or_immature_events"],2)
        self.assertEqual(v["durability_observed"],1)
        self.assertEqual(v["false_breakouts"],0)
        self.assertIsNone(groups["all"]["70-80"]["horizons"]["5"]["observed_breakout_fraction"])
        self.assertEqual(groups["mid_large_caps"][">=80"]["published"],0)

    def test_component_ablation_uses_matched_mature_rows_and_ties(self):
        def row(heartbeat, other, label, mature=True, anchor="reconciled"):
            parts={k:other for k in COMPONENT_WEIGHTS}
            parts["heartbeat"]=heartbeat
            score=sum(COMPONENT_WEIGHTS[k]*v for k,v in parts.items())/100
            return {"group":"small_caps","anchor_status":anchor,
                "initial":{"components":parts,"setup_score":score,"evidence_weight_pct":100},
                "outcomes":{"5":{"breakout":{"status":"confirmed" if label else "not_confirmed",
                    "horizon_matured":mature}}}}
        rows=[row(100,50,False),row(60,55,True),row(100,55,True,False),
              row(100,99,True,True,"price_basis_or_resistance_conflict")]
        result=component_ablation(rows)["groups"]["all"]["heartbeat"]
        self.assertEqual(result["measured"],4)
        self.assertEqual(result["at_ceiling"],3)
        self.assertEqual(result["paired_rank_count"],4)
        v=result["horizons"]["5"]
        self.assertEqual(v["paired_mature_events"],2)
        self.assertEqual(v["baseline_auc"],0)
        self.assertEqual(v["ablated_auc"],1)
        self.assertEqual(v["auc_delta"],1)
        self.assertIsNone(result["horizons"]["10"]["baseline_auc"])
        self.assertIsNone(component_ablation([rows[0]])["groups"]["all"]["heartbeat"]["horizons"]["5"]["ablated_auc"])
        rows[0]["initial"]["evidence_weight_pct"]=95
        self.assertEqual(component_ablation(rows)["groups"]["all"]["heartbeat"]["paired_rank_count"],3)

if __name__=="__main__":
    unittest.main()
