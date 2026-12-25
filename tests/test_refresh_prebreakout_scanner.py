import importlib.util
import math
import json
import tempfile
import unittest
from datetime import date, timedelta, datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("prebreakout",ROOT/"scripts/refresh_prebreakout_scanner.py")
mod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class CapitalizationCurrencyShadowTests(unittest.TestCase):
    def test_ambiguous_pence_and_fx_hypotheses_do_not_change_input(self):
        rows = [
            {"ticker":"UK.L","quote_type":"EQUITY","currency":"GBp","market_cap":3_000_000_000},
            {"ticker":"EU.PA","quote_type":"EQUITY","currency":"EUR","market_cap":1_900_000_000},
            {"ticker":"US","quote_type":"EQUITY","currency":"USD","market_cap":400_000_000},
            {"ticker":"NOFX","quote_type":"EQUITY","currency":"JPY","market_cap":3_000_000_000},
        ]
        before = json.dumps(rows)
        fx = {"ecb_reference_date":"2026-11-27", "rates_to_eur":{"EUR":1,"USD":0.9,"GBP":1.15,"JPY":0.006},
              "sources":{"EUR":"identity","USD":"ECB 2026-11-27","GBP":"ECB 2026-11-27","JPY":"previous snapshot fallback"}}
        audit = mod.capitalization_currency_shadow(rows,fx,date(2026,11,29))
        self.assertEqual(audit["pence_quote_scenarios_gbp_then_gbp_minor_unit"],{"mid_large_caps|below_minimum":1})
        self.assertEqual(audit["hypothetical_band_transitions"]["EUR"],{"small_caps->mid_large_caps":1})
        self.assertEqual(audit["by_quote_currency"]["JPY"]["fx_scenario_available"],0)
        self.assertFalse(audit["cap_currency_verified"])
        self.assertEqual(json.dumps(rows),before)
        self.assertEqual(mod.capitalization_currency_shadow(rows,fx,date(2026,12,10))["hypothetical_band_transitions"],{})


class WatchBaseEvidenceTests(unittest.TestCase):
    def make_rows(self, already_broke=False):
        first=date(2026,1,1)
        bars=[{"date":(first+timedelta(days=i)).isoformat(),"close":100.0,
               "high":105.0 if i<101 else 101.0,"low":99.0,"volume":100_000}
              for i in range(121)]
        if already_broke:
            bars[50].update(close=110.0,high=110.5,low=100.0,volume=200_000)
        a={"base_sessions":80,"close":100.0,"pivot":110.5 if already_broke else 105.0,
           "last_session":bars[-1]["date"]}
        return bars,a,first+timedelta(days=121)

    def test_selected_base_binds_frozen_actual_prices_and_sessions(self):
        bars,watch,cutoff=self.make_rows()
        proof=mod.watch_base_evidence(bars,watch,cutoff)
        self.assertEqual(proof["state"],"verified_pre_pivot")
        self.assertEqual(proof["base_start_session"],bars[41]["date"])
        self.assertEqual(proof["observed_session"],watch["last_session"])
        self.assertEqual(proof["adjusted_pivot"],watch["pivot"])
        self.assertTrue(proof["prior_breakout_history_complete"])
        self.assertEqual(len(proof["closed_bar_sha256"]),64)
        self.assertEqual(mod.watch_base_evidence(bars,{**watch,"pivot":104},cutoff)["state"],
                         "anchor_conflict")
        self.assertEqual(mod.watch_base_evidence(bars,watch,date.fromisoformat(watch["last_session"]))["state"],
                         "anchor_conflict")

    def test_confirmed_prior_breakout_invalidates_watch_even_with_intact_recent_pivot(self):
        bars,watch,cutoff=self.make_rows(already_broke=True)
        self.assertTrue(all(b["high"]<watch["pivot"] for b in bars[-20:]))
        proof=mod.watch_base_evidence(bars,watch,cutoff)
        self.assertEqual(proof["state"],"confirmed_prior_breakout")
        self.assertEqual(proof["confirmed_breakout_sessions"],[bars[50]["date"]])
        bars[0]["volume"]=0 # Known evidence of a prior event survives unrelated missing volume.
        self.assertEqual(mod.watch_base_evidence(bars,watch,cutoff)["state"],
                         "confirmed_prior_breakout")

    def test_price_break_blocks_initial_lineage_without_fabricating_volume_confirmation(self):
        bars,watch,cutoff=self.make_rows()
        bars[80].update(close=107.0,high=108.0,volume=50_000)
        bars[90].update(high=110.0) # higher resistance can still remain intact
        proof=mod.watch_base_evidence(bars,{**watch,"pivot":110.0},cutoff)
        self.assertEqual(proof["state"],"verified_pre_pivot")
        self.assertEqual(proof["confirmed_breakout_sessions"],[])
        self.assertEqual(proof["initial_watch_price_breakouts"],[
            {"session":bars[80]["date"],"adjusted_close":107.0,"resistance":105.0,"reference_sessions":40}
        ])
        bars[80].update(close=104.9) # intraday wick is not a closed breakout
        proof=mod.watch_base_evidence(bars,{**watch,"pivot":110.0},cutoff)
        self.assertEqual(proof["initial_watch_price_breakouts"],[])

    def test_shorter_range_break_is_not_hidden_by_unbroken_long_range(self):
        bars,watch,cutoff=self.make_rows()
        bars[55].update(high=110.0)
        bars[80].update(close=106.0,high=107.0,volume=100_000)
        proof=mod.watch_base_evidence(bars,{**watch,"pivot":110.0},cutoff)
        self.assertEqual(proof["confirmed_breakout_sessions"],[])
        self.assertEqual(proof["initial_watch_price_breakouts"],[
            {"session":bars[80]["date"],"adjusted_close":106.0,"resistance":105.0,"reference_sessions":20}
        ])

    def test_dated_cap_internal_20day_swing_requires_first_sma150_inflection(self):
        bars,watch,cutoff=self.make_rows()
        bars[55].update(high=110.0)
        bars[80].update(close=106.0,high=107.0,volume=100_000)
        watch["pivot"]=110.0
        proof=mod.watch_base_evidence(bars,watch,cutoff)
        minor=mod.dated_internal_swing_proof(bars,watch,proof)
        self.assertIsNotNone(minor)
        self.assertEqual(minor["cap_session"],bars[55]["date"])
        self.assertEqual(minor["after_cap_price_breakouts"],proof["initial_watch_price_breakouts"])
        a={**watch,"watch_base_evidence":proof,"dated_internal_swing_proof":minor,
           "stage":"fresh_sma150_reclaim","sma150_cross_age_sessions":0,"prior_ma50_slope5_pct":-.2,
           "ma50_slope5_pct":.1,"maturity":{"ma50_rising":True,"ma150_rising":True,
                                           "volatility_contracting":True,"accumulation":True}}
        self.assertTrue(mod.geometry_first_lineage_valid(a))
        for changed in ({"sma150_cross_age_sessions":1},{"stage":"approaching_sma150"},
                        {"prior_ma50_slope5_pct":.01},{"dated_internal_swing_proof":None}):
            self.assertFalse(mod.geometry_first_lineage_valid({**a,**changed}))
        self.assertFalse(mod.geometry_first_lineage_valid({**a,"maturity":{**a["maturity"],"accumulation":False}}))

    def test_internal_swing_never_uses_future_cap_or_forgives_prior_40day_break(self):
        bars,watch,cutoff=self.make_rows()
        bars[80].update(close=106.0,high=107.0,volume=100_000)
        bars[90].update(high=110.0)
        watch["pivot"]=110.0
        proof=mod.watch_base_evidence(bars,watch,cutoff)
        self.assertIsNone(mod.dated_internal_swing_proof(bars,watch,proof))
        # Cap was established first, but the rolling 40-day range had
        # subsequently been breached. No volume confirmation needed to veto.
        bars[45].update(high=110.0)
        bars[90].update(high=105.0)
        bars[96].update(close=108.0,high=109.0,volume=50_000)
        proof=mod.watch_base_evidence(bars,watch,cutoff)
        self.assertIsNone(mod.dated_internal_swing_proof(bars,watch,proof))
        bars[96].update(volume=200_000)
        proof=mod.watch_base_evidence(bars,watch,cutoff)
        self.assertIsNone(mod.dated_internal_swing_proof(bars,watch,proof))

    def test_missing_lookback_or_volume_is_not_an_unbroken_verdict(self):
        bars,watch,cutoff=self.make_rows()
        self.assertEqual(mod.watch_base_evidence(bars[1:],watch,cutoff)["state"],
                         "incomplete_prior_breakout_history")
        bars[70]["volume"]=None
        self.assertEqual(mod.watch_base_evidence(bars,watch,cutoff)["state"],
                         "incomplete_prior_breakout_history")


class FirstFailingGateAuditTests(unittest.TestCase):
    def test_technical_features_are_observed_before_ma_failure_without_zero_imputation(self):
        today=date(2026,11,18)
        bars=[]
        for i in range(240):
            close=100+(i%8)*.2
            bars.append({"date":(today-timedelta(days=239-i)).isoformat(),
                         "close":close,"high":close+1,"low":close-1,"volume":1000})
        trace={}
        self.assertIsNone(mod.scan_bars("FEATURES",bars,today,audit=trace))
        self.assertEqual(trace["first_rejection"],"moving_average_structure")
        feature=trace["technical_evidence_shadow"]
        self.assertEqual(feature["status"],"measured")
        self.assertTrue(trace["emerging_base_shadow"]["research_only"])
        self.assertFalse(trace["emerging_base_shadow"]["all_pass"])
        self.assertIsInstance(feature["atr14_to_atr60"],float)
        self.assertEqual(feature["volume9_to_prior40"],1.0)
        self.assertIsNone(feature["relative_strength_to_index"])
        self.assertTrue(feature["not_signal_or_backtest_or_calibrated_probability"])
        bars[-1]["volume"]=None
        missing={}
        mod.scan_bars("FEATURES",bars,today,audit=missing)
        self.assertIsNone(missing["technical_evidence_shadow"]["volume9_to_prior40"])

    def test_swing_vcp_uses_confirmed_variable_length_pullbacks_without_signal_promotion(self):
        anchors=[(0,100),(10,110),(20,94),(40,108),(50,96),
                 (75,106),(100,99),(119,104)]
        closes=[]
        for (a,va),(b,vb) in zip(anchors,anchors[1:]):
            closes.extend(va+(vb-va)*(i-a)/(b-a) for i in range(a,b))
        closes.append(anchors[-1][1])
        bars=[{"high":x*1.001,"low":x*.999,"close":x} for x in closes]
        report=mod.swing_contraction_shadow(bars)
        self.assertTrue(report["all_geometry_pass"])
        self.assertEqual(report["legs_found"],3)
        self.assertEqual(len(report["leg_depths_pct"]),3)
        self.assertTrue(report["research_only"])
        self.assertTrue(report["not_a_signal_no_volume_liquidity_lineage_or_forward_validation"])
        # A third pullback becoming larger must fail; no threshold relaxation.
        for i in range(95,106):
            bars[i] = {"high":bars[i]["high"],"close":bars[i]["close"],
                       "low":min(bars[i]["low"],93.0)}
        wider=mod.swing_contraction_shadow(bars)
        self.assertFalse(wider["all_geometry_pass"])

    def test_vcp_phase_shadow_is_consistent_and_never_changes_gate(self):
        today=date(2026,11,17)
        bars=[{"date":(today-timedelta(days=240-i)).isoformat(),
               "close":100.0,"high":101.0+(240-i)*0.02,
               "low":99.0-(240-i)*0.02,"volume":1000}
              for i in range(240)]
        audit={}
        self.assertIsNone(mod.scan_bars("PHASE",bars,today,audit=audit))
        canonical=audit["geometry_shadow"]["both_pass"]
        phase=audit["geometry_phase_shadow"]
        self.assertEqual(phase["canonical_both_pass"],canonical)
        self.assertEqual(phase["phase_offsets_sessions"],list(range(11)))
        self.assertGreaterEqual(phase["both_pass_count"],int(canonical))
        self.assertLessEqual(phase["both_pass_count"],11)
        self.assertTrue(phase["research_only_no_eligibility_or_score_effect"])

    def test_older_corruption_does_not_invalidate_complete_recent_window(self):
        today=date(2026,11,17)
        bars=[{"date":(today-timedelta(days=270-i)).isoformat(),
               "close":100.0,"high":101.0,"low":99.0,"volume":1000.0}
              for i in range(270)]
        baseline={}
        mod.scan_bars("RECENT",bars,today,audit=baseline)
        bars[0]["close"]=None
        current={}
        mod.scan_bars("RECENT",bars,today,audit=current)
        self.assertEqual(current["first_rejection"],baseline["first_rejection"])
        self.assertTrue(mod.evaluable_recheck(bars,today))
        bars[-2]["close"]=None
        self.assertFalse(mod.evaluable_recheck(bars,today))
        self.assertIsNone(mod.scan_bars("RECENT",bars,today,audit=current))
        self.assertEqual(current["first_rejection"],"invalid_ohlcv_or_date")

    def test_base_geometry_is_measured_even_when_ma_structure_fails(self):
        today=date(2026,11,13)
        bars=[]
        for i in range(220):
            # Flat closes deliberately fail rising MA, while later ranges
            # contract independently of that trend filter.
            offset=220-i
            spread=(15 if 60<offset<=100 else
                    10 if 40<offset<=60 else
                    6 if 20<offset<=40 else 3)
            bars.append({"date":(today-timedelta(days=220-i)).isoformat(),
                         "close":100.0,"high":100.0+spread,"low":100.0-spread,
                         "volume":1000.0})
        audit={}
        self.assertIsNone(mod.scan_bars("GEOMETRY",bars,today,audit=audit))
        self.assertEqual(audit["first_rejection"],"moving_average_structure")
        self.assertEqual({key:audit["geometry_shadow"][key] for key in (
            "base_width_pass","contractions_pass","both_pass",
            "research_only_not_eligibility")},{
            "base_width_pass":True,"contractions_pass":True,"both_pass":True,
            "research_only_not_eligibility":True})
        self.assertTrue(all(isinstance(audit["geometry_shadow"][key],float)
                            for key in ("prior_width_pct","base_width_pct",
                                        "w1_pct","w2_pct","w3_pct")))

    def test_zero_width_late_windows_cannot_qualify_as_vcp(self):
        today=date(2026,11,24)
        for final_spread in (0.0, 0.01):
            bars=[]
            for i in range(240):
                age=239-i
                spread=(15.0 if 60<=age<100 else
                        10.0 if 40<=age<60 else
                        0.0 if 20<=age<40 else final_spread)
                bars.append({"date":(today-timedelta(days=age)).isoformat(),
                             "close":100.0,"high":100.0+spread,
                             "low":100.0-spread,"volume":1000.0})
            trace={}
            self.assertIsNone(mod.scan_bars("FLAT",bars,today,audit=trace))
            geometry=trace["geometry_shadow"]
            self.assertTrue(geometry["base_width_pass"])
            self.assertFalse(geometry["contractions_pass"])
            self.assertFalse(geometry["both_pass"])
            self.assertFalse(geometry["all_contraction_windows_nonflat"])
            self.assertEqual(geometry["w2_pct"],0)
            self.assertFalse(trace["geometry_phase_shadow"]["canonical_both_pass"])
            # Shifted windows can differ; their aggregate never changes the canonical gate.
            self.assertLessEqual(trace["geometry_phase_shadow"]["both_pass_count"],11)

    def test_nonzero_sequential_ranges_remain_vcp_research_evidence(self):
        today=date(2026,11,24)
        bars=[]
        for i in range(240):
            age=239-i
            spread=(15.0 if 60<=age<100 else
                    10.0 if 40<=age<60 else
                    6.0 if 20<=age<40 else 3.0)
            bars.append({"date":(today-timedelta(days=age)).isoformat(),
                         "close":100.0,"high":100.0+spread,
                         "low":100.0-spread,"volume":1000.0})
        trace={}
        self.assertIsNone(mod.scan_bars("RANGES",bars,today,audit=trace))
        geometry=trace["geometry_shadow"]
        self.assertTrue(geometry["contractions_pass"])
        self.assertTrue(geometry["all_contraction_windows_nonflat"])
        self.assertEqual(trace["geometry_phase_shadow"]["canonical_both_pass"],
                         geometry["both_pass"])

    def test_short_history_is_data_unavailable_not_bad_setup(self):
        trace = {}
        self.assertIsNone(mod.scan_bars("SHORT", [], date(2026, 11, 8), audit=trace))
        self.assertEqual(trace["first_rejection"], "insufficient_daily_sessions")

    def test_invalid_ohlc_is_explicit_and_not_a_market_signal(self):
        trace = {}
        bars = [{"date": "2026-11-07", "close": 100, "high": 99,
                 "low": 98, "volume": 1000}]
        self.assertIsNone(mod.scan_bars("INVALID", bars, date(2026, 11, 8), audit=trace))
        self.assertEqual(trace["first_rejection"], "inconsistent_ohlc")

    def test_invalid_bar_diagnostics_preserve_original_fail_closed_gate(self):
        cases=[
            (None,"non_mapping_bar"),
            ({"date":"bad","close":10,"high":11,"low":9,"volume":20},
             "invalid_or_missing_date"),
            ({"date":"2026-11-06","close":None,"high":11,"low":9,"volume":20},
             "invalid_or_missing_close"),
            ({"date":"2026-11-06","close":10,"high":None,"low":9,"volume":20},
             "invalid_or_missing_high"),
            ({"date":"2026-11-06","close":10,"high":11,"low":None,"volume":20},
             "invalid_or_missing_low"),
            ({"date":"2026-11-06","close":True,"high":11,"low":9,"volume":20},
             "boolean_price_or_volume"),
        ]
        for bar,reason in cases:
            with self.subTest(reason=reason):
                audit={}
                self.assertIsNone(mod.scan_bars("BAD",[bar],date(2026,11,8),audit=audit))
                self.assertEqual(audit["first_rejection"],"invalid_ohlcv_or_date")
                self.assertEqual(audit["invalid_ohlcv_detail"],reason)
                self.assertIsNone(mod.scan_bars("BAD",[bar],date(2026,11,8)))

    def test_nonfinite_ohlc_keeps_original_rejection_gate(self):
        audit={}
        bad={"date":"2026-11-06","close":float("nan"),"high":11,
             "low":9,"volume":20}
        self.assertIsNone(mod.scan_bars("BAD",[bad],date(2026,11,8),audit=audit))
        self.assertEqual(audit["first_rejection"],"nonfinite_ohlc")
        self.assertEqual(audit["nonfinite_ohlc_detail"],"close")

    def test_invalid_bar_diagnostic_is_first_bad_bar_only(self):
        good={"date":"2026-11-05","close":10,"high":11,"low":9,"volume":100}
        bad={"date":"2026-11-06","close":10,"high":None,"low":9,"volume":100}
        audit={}
        self.assertIsNone(mod.scan_bars("BAD",[good,bad],date(2026,11,8),audit=audit))
        self.assertEqual(audit["invalid_ohlcv_detail"],"invalid_or_missing_high")

    def test_flat_220_session_history_fails_moving_average_gate_without_relaxation(self):
        today = date(2026, 11, 8)
        bars = [{"date": (today - timedelta(days=219-i)).isoformat(),
                 "close": 100, "high": 101, "low": 99,
                 "volume": 1000} for i in range(220)]
        trace = {}
        self.assertIsNone(mod.scan_bars("FLAT", bars, today, audit=trace))
        self.assertEqual(trace["first_rejection"], "moving_average_structure")
        self.assertIsNone(mod.scan_bars("FLAT", bars, today))

    def test_trace_is_opt_in_and_publication_declares_first_gate_not_intersections(self):
        src = (ROOT / "scripts/refresh_prebreakout_scanner.py").read_text()
        self.assertIn('"gate_funnel":', src)
        self.assertIn("first_failing_gate_in_order_not_independent_gate_intersections", src)
        self.assertIn("missing_downloads_not_negative_evidence", src)


class StandaloneGapRecoveryTests(unittest.TestCase):
    def setUp(self):
        today=date(2026,11,13)
        self.today=today
        self.bars=[{"date":(today-timedelta(days=220-i)).isoformat(),
                    "close":100.0,"high":101.0,"low":99.0,"volume":1000.0}
                   for i in range(220)]

    def test_verified_independent_history_recovers_outer_join_null(self):
        batch=[dict(x) for x in self.bars]
        batch.insert(100,{"date":"2026-07-12","close":None,"high":None,"low":None,"volume":None})
        self.assertEqual(mod.verified_standalone_recovery(batch,self.bars,self.today),self.bars)

    def test_unused_gap_slots_expand_exact_rechecks_without_growing_ticker_cap(self):
        for gap_candidates, exact_budget in ((0,12),(2,12),(4,12),(6,12),
                                             (7,11),(10,8),(12,6),(34,6)):
            with self.subTest(gap_candidates=gap_candidates):
                self.assertEqual(mod.exact_roundoff_retry_budget(gap_candidates),exact_budget)
                self.assertLessEqual(min(12,gap_candidates)+exact_budget,18)

    def test_gap_recovery_keeps_corroborated_batch_candle_exactly(self):
        batch = [dict(x) for x in self.bars]
        batch[20]["close"] = 100.005
        batch[45] = dict.fromkeys(batch[45])
        batch[45]["date"] = self.bars[45]["date"]
        result = mod.verified_standalone_recovery(batch, self.bars, self.today)
        self.assertEqual(result[45], self.bars[45])
        self.assertEqual(result[20], batch[20])
        self.assertEqual(result[20]["close"], 100.005)

    def test_gap_recovery_cannot_hide_crossed_range_in_another_candle(self):
        batch = [dict(x) for x in self.bars]
        batch[20].update(high=99.999, close=100.0)
        standalone = [dict(x) for x in self.bars]
        standalone[20].update(high=100.0)
        batch[45] = dict.fromkeys(batch[45])
        batch[45]["date"] = self.bars[45]["date"]
        audit = {}
        self.assertIsNone(mod.verified_standalone_recovery(
            batch, standalone, self.today, audit=audit))
        self.assertEqual(audit["rejection_reason"], "batch_invalid_observed_ohlcv")

    def test_overlap_with_different_reported_volume_is_a_conflict(self):
        batch = [dict(x) for x in self.bars]
        standalone = [dict(x) for x in self.bars]
        batch[20]["volume"] = 100_001
        standalone[20]["volume"] = 100_000
        audit = {}
        self.assertIsNone(mod.verified_standalone_recovery(
            batch, standalone, self.today, audit=audit))
        self.assertEqual(audit["rejection_reason"], "conflicting_observed_ohlcv")

    def test_independent_history_cannot_reorder_observed_batch_dates(self):
        batch = list(self.bars)
        batch[10], batch[11] = batch[11], batch[10]
        audit = {}
        self.assertIsNone(mod.verified_standalone_recovery(
            batch, self.bars, self.today, audit=audit))
        self.assertEqual(audit["rejection_reason"], "batch_out_of_order_observed_dates")

    def test_single_ticker_download_multilevel_columns_are_extracted(self):
        class Columns:
            nlevels=2
            def __init__(self,position):self.position=position
            def get_level_values(self,level):
                return ["AAA"] if level==self.position else ["Close","High","Low","Volume"]
        class Frame:
            def __init__(self,position):
                self.columns=Columns(position)
                self.extracted=[]
            def xs(self,ticker,axis,level):
                self.extracted.append((ticker,axis,level))
                return "observed single-ticker OHLCV"
        for position in (0,1):
            with self.subTest(ticker_column_level=position):
                frame=Frame(position)
                self.assertEqual(mod.single_ticker_ohlcv_frame(frame,"AAA"),
                                 "observed single-ticker OHLCV")
                self.assertEqual(frame.extracted,[("AAA",1,position)])
                with self.assertRaises(KeyError):
                    mod.single_ticker_ohlcv_frame(frame,"OTHER")
        flat=object()
        self.assertIs(mod.single_ticker_ohlcv_frame(flat,"AAA"),flat)

    def test_missing_or_disagreeing_independent_bars_fail_closed(self):
        batch=[dict(x) for x in self.bars]
        bad=[dict(x) for x in self.bars]
        bad[20]["close"]=105
        self.assertIsNone(mod.verified_standalone_recovery(batch,bad,self.today))
        self.assertIsNone(mod.verified_standalone_recovery(batch,self.bars[:-1],self.today))

    def test_partial_batch_bar_is_never_silently_dropped(self):
        batch=[dict(x) for x in self.bars]
        batch[20]["close"]=None
        self.assertIsNone(mod.verified_standalone_recovery(batch,self.bars,self.today))

    def test_recovery_audit_distinguishes_independent_and_overlap_failures(self):
        trace={}
        self.assertIsNone(mod.verified_standalone_recovery(self.bars,self.bars[:10],self.today,audit=trace))
        self.assertEqual(trace["rejection_reason"],"independent_history_not_evaluable")
        changed=[dict(x) for x in self.bars]
        changed[15]["volume"]=2000
        trace={}
        self.assertIsNone(mod.verified_standalone_recovery(self.bars,changed,self.today,audit=trace))
        self.assertEqual(trace["rejection_reason"],"conflicting_observed_ohlcv")
        trace={}
        self.assertEqual(mod.verified_standalone_recovery(self.bars,self.bars,self.today,audit=trace),self.bars)
        self.assertTrue(trace["verified"])


class _ProviderTestFrame:
    """Small yfinance-like frame: no optional pandas dependency in architecture CI."""
    def __init__(self, closes):
        self._closes = closes
        self.empty = not bool(closes)
        self.columns = type("Columns", (), {"nlevels": 1})()

    def __getitem__(self, key):
        if key != "Close":
            raise KeyError(key)
        return self._closes


class ProviderBatchRetryTests(unittest.TestCase):
    def test_calendar_proxy_batches_preserve_tickers_and_separate_suffixes(self):
        names=["A","B.PA","C","D.L","E.PA","F.L","G"]
        groups=mod.provider_calendar_batches(names,batch_size=2)
        self.assertEqual(groups,[["A","C"],["G"],["B.PA","E.PA"],["D.L","F.L"]])
        self.assertEqual(sorted(t for group in groups for t in group),sorted(names))
        for group in groups:
            self.assertEqual(len({t.rpartition(".")[2] if "." in t else "" for t in group}),1)
        with self.assertRaises(ValueError):mod.provider_calendar_batches(names,0)

    def test_retry_once_recovers_transient_failure(self):
        class Provider:
            calls=0
            def download(self,group,**kwargs):
                self.calls+=1
                if self.calls==1: raise ConnectionError("transient")
                return _ProviderTestFrame([12.0])
        p=Provider()
        result,retries=mod.fetch_ohlcv_batch(p,["AAA"])
        self.assertIsInstance(result,_ProviderTestFrame)
        self.assertEqual(retries,1)
        self.assertEqual(p.calls,2)
    def test_persistent_failure_is_bounded_and_visible(self):
        class Broken:
            calls=0
            def download(self,group,**kwargs):
                self.calls+=1
                raise TimeoutError("timeout")
        p=Broken()
        with self.assertRaisesRegex(RuntimeError,'ohlcv_batch_failed_after_retry'):
            mod.fetch_ohlcv_batch(p,["AAA"])
        self.assertEqual(p.calls,2)
    def test_success_never_issues_extra_request(self):
        class Working:
            calls=0
            def download(self,group,**kwargs):
                self.calls+=1
                return _ProviderTestFrame([12.0])
        p=Working()
        result,retries=mod.fetch_ohlcv_batch(p,["AAA"])
        self.assertIsInstance(result,_ProviderTestFrame)
        self.assertEqual(retries,0)
        self.assertEqual(p.calls,1)


class SlotQualityAuditTests(unittest.TestCase):
    def test_integrity_counts_inconsistent_rows_without_changing_legacy_guard(self):
        # Published 2026-12-09 22:25 UTC first-exclusion counts (400 attempted).
        exclusions={"base_width":42,"inconsistent_ohlc":18,"insufficient_daily_sessions":30,
                    "moving_average_structure":302,"sequential_vcp_contractions":8}
        value=mod.slot_ohlcv_integrity_audit(400,exclusions)
        self.assertEqual(value["hard_invalid_ohlcv_slot_rows"],18)
        self.assertEqual(value["hard_invalid_ohlcv_slot_pct"],4.5)
        self.assertEqual(value["hard_invalid_ohlcv_first_rejection_counts"]["inconsistent_ohlc"],18)
        self.assertEqual(value["invalid_ohlcv_slot_pct"],0)
        self.assertFalse(value["ohlcv_integrity_alert"])

    def test_integrity_separates_hard_rejections_from_unobserved_and_stale(self):
        exclusions={"invalid_ohlcv_or_date":10,"nonfinite_ohlc":1,"inconsistent_ohlc":5,
                    "duplicate_or_out_of_order_sessions":2,"provider_batch_unobserved":30,
                    "stale_or_future_daily_session":3}
        value=mod.slot_ohlcv_integrity_audit(100,exclusions)
        self.assertEqual(value["hard_invalid_ohlcv_slot_rows"],18)
        self.assertEqual(value["hard_invalid_ohlcv_slot_pct"],18)
        self.assertEqual(value["invalid_ohlcv_slot_pct"],10)
        self.assertFalse(value["ohlcv_integrity_alert"])
        self.assertTrue(mod.slot_ohlcv_integrity_audit(99,exclusions)["ohlcv_integrity_alert"])
        self.assertIsNone(mod.slot_ohlcv_integrity_audit(0,{})["hard_invalid_ohlcv_slot_pct"])

    def test_quality_is_observed_and_missing_not_implicitly_complete(self):
        t={"rows_attempted":300,"rows_evaluable":220,"rows_without_ohlcv":35,
           "rows_with_processing_error":3,"batches_failed":2,"batches_attempted":20}
        c={"distinct_ohlcv_tickers":480,"eligible_universe":1183,"coverage_pct":40.57}
        result=mod.slot_quality_audit(t,c)
        self.assertEqual(result["status"],"partial_observed_24h")
        self.assertFalse(result["full_universe_verified"])
        self.assertAlmostEqual(result["slot_evaluable_pct"],73.33)
        self.assertEqual(result["slot_failed_batches"],2)
        self.assertIsNone(mod.slot_quality_audit({**t,"rows_attempted":0,"rows_evaluable":0,"rows_without_ohlcv":0},c)["slot_evaluable_pct"])
        full=mod.slot_quality_audit(t,{"distinct_ohlcv_tickers":1183,"eligible_universe":1183,"coverage_pct":100})
        self.assertTrue(full["full_universe_verified"])
    def test_rejects_inconsistent_telemetry(self):
        t={"rows_attempted":4,"rows_evaluable":5,"rows_without_ohlcv":0,
           "rows_with_processing_error":0,"batches_failed":0,"batches_attempted":1}
        with self.assertRaises(ValueError):
            mod.slot_quality_audit(t,{"distinct_ohlcv_tickers":0,"eligible_universe":10})


class SlotTelemetryContractTests(unittest.TestCase):
    def test_publication_keeps_observed_and_theoretical_metrics_distinct(self):
        src=(ROOT/"scripts/refresh_prebreakout_scanner.py").read_text()
        for name in ('batches_attempted','batches_completed','batches_failed',
                     'rows_without_ohlcv','rows_with_processing_error',
                     'rows_evaluable','duration_seconds'):
            self.assertIn('"'+name+'"',src)
        self.assertIn('"scan_slot_telemetry":slot_telemetry',src)
        self.assertIn('"coverage_audit_24h":',src)
        self.assertIn('"measurement":"slot_observed_not_full_universe_or_provider_rate_limit_estimate"',src)


class OverlapCoverageTests(unittest.TestCase):
    def test_repeat_and_new_24h_observations(self):
        now=datetime(2026,10,28,12,tzinfo=timezone.utc)
        previous={"schema":"vestra_prebreakout_v1","signals":[],
                  "coverage_observations_24h":[
                      {"ticker":"AAA","verified_at":(now-timedelta(hours=2)).isoformat()},
                      {"ticker":"OLD","verified_at":(now-timedelta(hours=25)).isoformat()}]}
        audit=mod.scanner_coverage_audit(previous,["AAA","BBB"],["AAA","BBB","BBB"],now,10,[],[])
        self.assertEqual((audit["slot_new_verified_24h"],audit["slot_repeat_verified_24h"]),(1,1))
        self.assertEqual(audit["slot_repeat_verified_pct"],50.0)
        self.assertEqual(audit["distinct_ohlcv_tickers"],2)
    def test_coverage_uses_current_eligible_intersection_not_stale_universe(self):
        now=datetime(2026,11,7,12,tzinfo=timezone.utc)
        previous={"schema":"vestra_prebreakout_v1","signals":[],
                  "coverage_observations_24h":[
                      {"ticker":"CURRENT","verified_at":(now-timedelta(hours=2)).isoformat()},
                      {"ticker":"DELISTED","verified_at":(now-timedelta(hours=2)).isoformat()},
                      {"ticker":"OLD_CAP","verified_at":(now-timedelta(hours=2)).isoformat()}]}
        audit=mod.scanner_coverage_audit(previous,[],[],now,2,[],[],
                                         eligible_tickers={"CURRENT","OTHER"})
        self.assertEqual(audit["distinct_ohlcv_tickers"],3)
        self.assertEqual(audit["current_eligible_verified_distinct"],1)
        self.assertEqual(audit["outside_current_universe_distinct"],2)
        self.assertEqual(audit["coverage_pct"],50)
        self.assertFalse(mod.slot_quality_audit(
            {"rows_attempted":0,"rows_evaluable":0,"rows_without_ohlcv":0,
             "rows_with_processing_error":0,"batches_failed":0,"batches_attempted":0},
            audit)["full_universe_verified"])
        self.assertEqual(len(audit["observations"]),3)
        with self.assertRaises(ValueError):
            mod.scanner_coverage_audit(previous,[],[],now,3,[],[],
                                       eligible_tickers={"CURRENT","OTHER"})

    def test_empty_verified_rate_unknown(self):
        audit=mod.scanner_coverage_audit({},[],[],datetime(2026,10,28,12,tzinfo=timezone.utc),10,[],[])
        self.assertIsNone(audit["slot_repeat_verified_pct"])


class RotationPlanAuditTests(unittest.TestCase):
    def test_planned_not_reported_as_observed(self):
        stocks=[{"ticker":f"T{i:04d}","quote_type":"EQUITY",
                 "market_cap":2_000_000_000-i} for i in range(1183)]
        plan=mod.rotation_plan_audit(stocks,date(2026,10,28),["T0001","T0002"])
        self.assertEqual(plan["status"],"planned_not_observed")
        self.assertTrue(plan["not_actual_ohlcv_coverage"])
        self.assertEqual(plan["planned_requests"],1600)
        self.assertEqual(plan["planned_distinct"]+plan["planned_repeats"],1600)
        self.assertLessEqual(plan["planned_distinct"],1183)
    def test_four_slots_can_plan_full_current_1524_name_universe(self):
        stocks=[{"ticker":f"T{i:04d}","quote_type":"EQUITY",
                 "market_cap":10_000_000_000-i} for i in range(1524)]
        plan=mod.rotation_plan_audit(stocks,date(2026,11,21))
        self.assertEqual(plan["planned_requests"],1600)
        self.assertEqual(plan["planned_distinct"],1524)
        self.assertEqual(plan["planned_distinct_pct"],100.0)
        self.assertTrue(plan["not_actual_ohlcv_coverage"])
        self.assertEqual(mod.daily_coverage_capacity(1524)["max_daily_coverage_pct"],100.0)
    def test_adaptive_1616_universe_has_disjoint_four_slot_plan(self):
        stocks=[{"ticker":f"T{i:04d}","quote_type":"EQUITY",
                 "market_cap":10_000_000_000-i} for i in range(1616)]
        day=date(2026,11,24)
        self.assertEqual(mod.slot_scan_budget(1616),429)
        for watch in ([],[f"T{i:04d}" for i in range(25)]):
            slots=[mod.candidates(stocks,day,slot,watch) for slot in range(4)]
            self.assertTrue(all(len(x)==429 and len(x)==len(set(x)) for x in slots))
            self.assertEqual(len(set().union(*(set(x) for x in slots))),1616)
            plan=mod.rotation_plan_audit(stocks,day,watch)
            self.assertEqual(plan["planned_requests"],1716)
            self.assertEqual(plan["planned_distinct"],1616)
            self.assertEqual(plan["planned_distinct_pct"],100.0)
        self.assertEqual(mod.daily_coverage_capacity(1616)["requests_per_slot"],429)
        self.assertTrue(mod.daily_coverage_capacity(1616)["not_actual_coverage"])

    def test_adaptive_budget_remains_capped_without_false_full_coverage_claims(self):
        self.assertEqual(mod.slot_scan_budget(1600),400)
        self.assertEqual(mod.slot_scan_budget(2100),500)
        self.assertEqual(mod.slot_scan_budget(4000),500)
        self.assertLess(mod.daily_coverage_capacity(4000)["max_daily_coverage_pct"],100)
        for invalid in (-1,1.5,True):
            with self.assertRaises(ValueError):mod.slot_scan_budget(invalid)

    def test_adaptive_capacity_counts_repeated_watchlist_once_not_four_times(self):
        # 1,950 names need 513 requests/slot to preserve 25 watch rechecks,
        # but the hard provider-safe cap is 500. Thus 25 + 4*475 = 1,925
        # distinct names in the most favorable four-slot plan, not 1,950.
        n=1950
        stats=mod.daily_coverage_capacity(n)
        self.assertEqual(stats["requests_per_slot"],500)
        self.assertEqual(stats["watchlist_recheck_reservation_per_slot"],25)
        self.assertEqual(stats["max_distinct_daily"],1925)
        self.assertEqual(stats["max_daily_coverage_pct"],98.72)
        self.assertTrue(stats["planning_capacity_not_verified_ohlcv"])
        self.assertTrue(stats["not_actual_coverage"])
        stocks=[{"ticker":f"T{i:04d}","quote_type":"EQUITY",
                 "market_cap":10_000_000_000-i} for i in range(n)]
        watch=[f"T{i:04d}" for i in range(25)]
        plan=mod.rotation_plan_audit(stocks,date(2026,11,25),watch)
        self.assertEqual(plan["planned_requests"],2000)
        self.assertEqual(plan["planned_distinct"],1925)
        self.assertLess(plan["planned_distinct_pct"],100.0)

    def test_adaptive_reservation_still_allows_full_1616_plan_not_observed_claim(self):
        stats=mod.daily_coverage_capacity(1616)
        self.assertEqual(stats["requests_per_slot"],429)
        self.assertEqual(stats["watchlist_recheck_reservation_per_slot"],25)
        self.assertEqual(stats["max_distinct_daily"],1616)
        self.assertEqual(stats["max_daily_coverage_pct"],100.0)
        self.assertTrue(stats["planning_capacity_not_verified_ohlcv"])

    def test_empty_universe_does_not_invent_coverage(self):
        plan=mod.rotation_plan_audit([],date(2026,10,28))
        self.assertIsNone(plan["planned_distinct_pct"])
        self.assertEqual(plan["planned_requests"],0)


class UnseenFirstRotationTests(unittest.TestCase):
    def stocks(self, count=420):
        return [{"ticker":f"T{i:04d}","quote_type":"EQUITY",
                 "market_cap":2_000_000_000-i} for i in range(count)]

    def test_unseen_names_replace_recent_rechecks_without_more_requests(self):
        stocks=self.stocks()
        day=date(2026,11,10)
        baseline=mod.candidates(stocks,day,slot=3)
        unseen=set(mod.eligible_universe_tickers(stocks))-set(baseline)
        self.assertTrue(unseen)
        picked=mod.candidates(stocks,day,slot=3,
                              recently_verified=set(baseline))
        self.assertEqual(len(picked),400)
        self.assertEqual(len(set(picked)),400)
        self.assertTrue(unseen.issubset(set(picked)))
        self.assertEqual(len(set(picked)&set(baseline)),400-len(unseen))

    def test_reserved_watchlist_is_preserved_even_when_already_verified(self):
        stocks=self.stocks()
        watch=["T0001","T0002"]
        baseline=mod.candidates(stocks,date(2026,11,10),slot=2,watch=watch)
        selected=mod.candidates(stocks,date(2026,11,10),slot=2,watch=watch,
                                recently_verified=set(baseline))
        self.assertEqual(selected[:2],watch)
        self.assertEqual(len(selected),400)
        self.assertEqual(len(set(selected)),400)

    def test_repeat_tail_renews_oldest_without_changing_watch_unseen_or_cap_mix(self):
        day=date(2026,11,10)
        stocks=[{**r,"market_cap":3_000_000_000 if i%2 else 1_000_000_000}
                for i,r in enumerate(self.stocks())]
        watch=["T0000","T0001"]
        unseen={"T0002","T0003"}
        all_names=mod.eligible_universe_tickers(stocks)
        before=mod.candidates(stocks,day,slot=3,watch=watch,
                              recently_verified=all_names-unseen)
        newer=datetime(2026,11,10,3,tzinfo=timezone.utc)
        older=datetime(2026,11,9,23,tzinfo=timezone.utc)
        # One older identity in each lane was wholly excluded from the old scan.
        expired_priority={next(t for t in sorted(all_names-set(before)) if int(t[1:])%2==lane)
                          for lane in (0,1)}
        history={t:older if t in expired_priority else newer for t in all_names-unseen}
        after=mod.candidates(stocks,day,slot=3,watch=watch,recently_verified=history)
        self.assertEqual(len(after),len(set(after)))
        self.assertEqual(len(after),len(before))
        self.assertEqual(after[:4],before[:4])
        self.assertEqual(after[:2],watch)
        self.assertTrue(expired_priority.issubset(after))
        self.assertEqual([int(t[1:])%2 for t in after],[int(t[1:])%2 for t in before])
        self.assertEqual(mod.candidates(stocks,day,slot=3,watch=watch,
                                       recently_verified=dict.fromkeys(history,newer)),before)

    def test_short_history_retargets_only_unverified_same_lane_and_retries_debt(self):
        caps={"WATCH":1e9,"SHORT":1e9,"BAD_OHLC":3e9,"ALT":1e9,"VERIFIED":1e9,"FOREIGN_LANE":3e9}
        picked=["WATCH","SHORT","BAD_OHLC"]
        audit={}
        mod.short_history_retry_rotation(picked,["VERIFIED","FOREIGN_LANE","ALT"],caps,1,
                                         {"VERIFIED"},{"WATCH","SHORT"},[],audit)
        self.assertEqual(picked,["WATCH","ALT","BAD_OHLC"])
        self.assertEqual(audit["retry_next_reachable_same_lane"],["SHORT"])
        audit={}
        picked=["WATCH","VERIFIED","BAD_OHLC"]
        mod.short_history_retry_rotation(picked,["ALT"],caps,1,{"VERIFIED"},
                                         {"SHORT"},["SHORT"],audit)
        self.assertEqual(picked,["WATCH","SHORT","BAD_OHLC"])
        self.assertEqual(audit["retry_selected"],["SHORT"])
        self.assertEqual(audit["retry_next_reachable_same_lane"],[])

    def test_retry_inputs_need_two_correct_immutable_slots_and_same_reason(self):
        capture=lambda stamp, rows:{"schema":"vestra_prebreakout_v1","generated_at":stamp,
            "research_observations":{"rows":[{"ticker":ticker,"evaluable":False,
                "first_rejection":reason} for ticker,reason in rows.items()]}}
        earlier=capture("2026-12-10T03:55:00+00:00",
                        {"SHORT":"insufficient_daily_sessions","BAD":"inconsistent_ohlc"})
        later=capture("2026-12-10T09:43:00+00:00",
                      {"SHORT":"insufficient_daily_sessions","BAD":"inconsistent_ohlc"})
        later["slot_selection_audit"]={"short_history_retry":{"retry_next_reachable_same_lane":["DEBT"]}}
        now=datetime(2026,12,10,12,20,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as temp:
            slots=Path(temp)/"2026"/"slots"
            slots.mkdir(parents=True)
            older=slots/"2026-12-10-slot0.json"
            recent=slots/"2026-12-10-slot1.json"
            older.write_text(json.dumps(earlier))
            self.assertEqual(mod.short_history_retry_inputs(later,now,Path(temp)),(set(),[]))
            recent.write_text(json.dumps(later))
            self.assertEqual(mod.short_history_retry_inputs(later,now,Path(temp)),({"SHORT"},["DEBT"]))
            older.unlink()
            self.assertEqual(mod.short_history_retry_inputs(later,now,Path(temp)),(set(),["DEBT"]))
            self.assertEqual(mod.short_history_retry_inputs(later,now.replace(hour=17),Path(temp)),
                             (set(),["DEBT"]))
            self.assertEqual(mod.short_history_retry_inputs(later,now.replace(hour=20),Path(temp)),
                             (set(),["DEBT"]))

    def test_short_history_carries_debt_without_same_lane_non_watch_position(self):
        caps={"WATCH":1e9,"DEBT":1e9,"OTHER":3e9,"NEW":3e9}
        audit={}
        picked=["WATCH","OTHER"]
        mod.short_history_retry_rotation(picked,["NEW"],caps,1,set(),
                                         {"OTHER"},["DEBT"],audit)
        self.assertEqual(picked,["WATCH","OTHER"])
        self.assertEqual(audit["retry_waiting_no_same_lane_slot"],["DEBT"])
        self.assertEqual(audit["deferrals"],[])

    def test_empty_history_keeps_existing_rotation_and_plan(self):
        stocks=self.stocks()
        day=date(2026,11,10)
        for slot in range(4):
            self.assertEqual(mod.candidates(stocks,day,slot),
                             mod.candidates(stocks,day,slot,recently_verified=set()))
        plan=mod.rotation_plan_audit(stocks,day)
        self.assertEqual(plan["status"],"planned_not_observed")
        self.assertTrue(plan["not_actual_ohlcv_coverage"])

class DailyCoverageCapacityTests(unittest.TestCase):
    def test_capacity_is_an_upper_bound_not_observed_coverage(self):
        c=mod.daily_coverage_capacity(1173)
        self.assertEqual(c["max_distinct_daily"],1173)
        self.assertEqual(c["max_daily_coverage_pct"],100.0)
        self.assertTrue(c["not_actual_coverage"])
        self.assertEqual(mod.daily_coverage_capacity(200)["max_daily_coverage_pct"],100.0)
        self.assertIsNone(mod.daily_coverage_capacity(0)["max_daily_coverage_pct"])
        with self.assertRaises(ValueError):mod.daily_coverage_capacity(-1)
        self.assertEqual(mod.SCAN_BUDGET_PER_SLOT,400)
        self.assertEqual(mod.SCANNER_SLOTS_PER_DAY,4)


class StructuralReadinessShadowTests(unittest.TestCase):
    def test_contraction_support_and_position_are_only_research_evidence(self):
        good={"quantitativeDiagnostics":{"atrContractionRatio":.67,
              "baseSupportRetention10":.9,"basePositionPct":93}}
        weak={"quantitativeDiagnostics":{"atrContractionRatio":1.15,
              "baseSupportRetention10":.3,"basePositionPct":66}}
        self.assertTrue(mod.structural_readiness_shadow(good)["eligible"])
        self.assertEqual(mod.structural_readiness_shadow(weak)["status"],"research_rejected")
        self.assertIsNone(mod.structural_readiness_shadow(None)["eligible"])
        self.assertIsNone(mod.structural_readiness_shadow({"quantitativeDiagnostics":{
            "atrContractionRatio":float("nan"),"baseSupportRetention10":.9,
            "basePositionPct":90}})["eligible"])
        self.assertIsNone(mod.structural_readiness_shadow({"quantitativeDiagnostics":{
            "atrContractionRatio":.6,"baseSupportRetention10":True,
            "basePositionPct":90}})["eligible"])

    def test_shadow_record_does_not_change_live_eligibility(self):
        legacy={"ticker":"AAA","date":"2026-10-24","stage":"pré-breakout",
            "resistance":101,"signalClose":99}
        good={"quantitativeDiagnostics":{"atrContractionRatio":.7,
              "baseSupportRetention10":.9,"basePositionPct":95}}
        record=mod.quality_shadow_record(legacy,good)
        self.assertTrue(record["strict_eligible"])
        self.assertTrue(record["structural_readiness_shadow"]["eligible"])
        missing=mod.quality_shadow_record(legacy,None)
        self.assertFalse(missing["strict_eligible"])
        self.assertIsNone(missing["structural_readiness_shadow"]["eligible"])


class BestAvailableFocusTests(unittest.TestCase):
    def test_developing_base_is_selected_when_no_strict_candidate(self):
        today=date.today()
        base={"date":today.isoformat(),"stage":"compressão",
              "source":"yahoo:daily_ohlcv","vcpConfirmed":True,
              "volumeConfirmed":False,"volumeDry":False,"distancePct":5.2,"score":74,
              "quantitativeDiagnostics":{"basePositionPct":92,
                  "atrContractionRatio":.66,"baseSupportRetention10":.9,
                  "averageDollarVolume20":9_000_000}}
        pick=mod.daily_focus([{**base,"ticker":"FORMATION"}],today)
        self.assertEqual(pick["ticker"],"FORMATION")
        self.assertEqual(pick["selection_tier"],"developing_setup")
        self.assertIsNone(pick["success_probability"])
        strict={**base,"ticker":"READY","stage":"pré-breakout",
                "volumeDry":True,"distancePct":2.2}
        self.assertEqual(mod.daily_focus([base|{"ticker":"FORMATION"},strict],today)["ticker"],"READY")

    def test_invalid_or_broken_bases_still_abstain(self):
        today=date.today()
        base={"ticker":"BAD","date":today.isoformat(),"stage":"compressão",
              "source":"yahoo:daily_ohlcv","vcpConfirmed":False,
              "volumeConfirmed":False,"distancePct":2,"score":99}
        self.assertEqual(mod.daily_focus([base],today)["status"],"no_qualified_setup")
        self.assertEqual(mod.daily_focus([{**base,"vcpConfirmed":True,
            "distancePct":9}],today)["status"],"no_qualified_setup")


class ProviderCurrencyFailureTests(unittest.TestCase):
    def test_network_and_timeout_fail_closed(self):
        class BrokenProvider:
            def Ticker(self,ticker):
                raise ConnectionError("rate limit")
        self.assertIsNone(mod.safe_quote_currency(BrokenProvider(),"AAA"))
        class TimeoutProvider:
            def Ticker(self,ticker):
                class Ticker:
                    @property
                    def fast_info(self):
                        raise TimeoutError("timeout")
                return Ticker()
        self.assertIsNone(mod.safe_quote_currency(TimeoutProvider(),"AAA"))
        class Working:
            def Ticker(self,ticker):
                class Ticker:
                    fast_info={"currency":"USD"}
                return Ticker()
        self.assertEqual(mod.safe_quote_currency(Working(),"AAA"),"USD")


class CurrencyLiquidityTests(unittest.TestCase):
    def test_units_and_fx_are_verified(self):
        fx={"ecb_reference_date":"2026-10-23","rates_to_eur":{"USD":0.9,"GBP":1.2,"EUR":1.0}}
        d=date(2026,10,25)
        self.assertAlmostEqual(mod.verified_usd_liquidity(6_000_000,"USD",fx,d),6_000_000)
        self.assertAlmostEqual(mod.verified_usd_liquidity(6_000_000,"GBP",fx,d),8_000_000)
        self.assertAlmostEqual(mod.verified_usd_liquidity(600_000_000,"GBp",fx,d),8_000_000)
        self.assertAlmostEqual(mod.verified_usd_liquidity(600_000_000,"GBX",fx,d),8_000_000)
        self.assertAlmostEqual(mod.verified_usd_liquidity(9_000_000,"EUR",fx,d),10_000_000)
        self.assertIsNone(mod.verified_usd_liquidity(9_000_000,None,fx,d))
        self.assertIsNone(mod.verified_usd_liquidity(9_000_000,"CAD",fx,d))
        self.assertIsNone(mod.verified_usd_liquidity(9_000_000,"EUR",fx,date(2026,11,10)))
        self.assertIsNone(mod.verified_usd_liquidity(float("nan"),"USD",fx,d))

    def test_native_usd_strict_floor_does_not_require_a_fake_fx_date(self):
        day=date(2026,12,19)
        stale={"ecb_reference_date":"2026-12-11","rates_to_eur":{"USD":0.9242,"CAD":0.6442}}
        for fx in ({},stale,None):
            with self.subTest(fx=fx):
                proof=mod.strict_liquidity_diagnostics(5_000_000,"USD",fx,day)
                self.assertEqual(proof["averageDollarVolume20"],5_000_000)
                self.assertEqual(proof["liquidityUsdBasis"],"verified_native_usd_quote")
                self.assertNotIn("liquidityFxReferenceDate",proof)
                self.assertTrue(mod.has_carried_strict_liquidity(proof))
                self.assertFalse(mod.has_carried_strict_liquidity({**proof,"quoteCurrency":"CAD"}))
                self.assertFalse(mod.has_carried_strict_liquidity({**proof,"averageLocalTurnover20":1}))
                self.assertFalse(mod.has_carried_strict_liquidity({**proof,"liquidityCurrencySource":"guessed"}))
                self.assertIsNone(mod.strict_liquidity_diagnostics(4_999_999.999,"USD",fx,day))
                self.assertIsNone(mod.strict_liquidity_diagnostics(9_000_000,"CAD",fx,day))
                self.assertIsNone(mod.strict_liquidity_diagnostics(9_000_000,None,fx,day))
        converted=mod.strict_liquidity_diagnostics(9_000_000,"CAD",stale,date(2026,12,18))
        self.assertEqual(converted["liquidityUsdBasis"],"dated_fx_conversion")
        self.assertEqual(converted["liquidityFxReferenceDate"],"2026-12-11")
        self.assertTrue(mod.has_carried_strict_liquidity(converted))

    def test_boolean_fx_and_turnover_never_authorize_liquidity(self):
        day=date(2026,10,25)
        good={"ecb_reference_date":"2026-10-23",
              "rates_to_eur":{"USD":0.9,"GBP":1.2,"EUR":1.0}}
        for bad in (True,False):
            with self.subTest(field="turnover",value=bad):
                self.assertIsNone(mod.verified_usd_liquidity(bad,"USD",good,day))
            for code in ("USD","GBP"):
                with self.subTest(field=code,value=bad):
                    fx={"ecb_reference_date":good["ecb_reference_date"],
                        "rates_to_eur":dict(good["rates_to_eur"])}
                    fx["rates_to_eur"][code]=bad
                    self.assertIsNone(mod.verified_usd_liquidity(10_000_000,"GBP",fx,day))


class EvaluableRecheckTests(unittest.TestCase):
    def test_only_complete_recent_ohlcv_can_invalidate(self):
        today=date(2026,10,25)
        start=today-timedelta(days=320)
        bars=[{"date":(start+timedelta(days=i)).isoformat(),"close":100.0,
               "high":101.0,"low":99.0,"volume":100_000} for i in range(220)]
        # Shift the final trading-day date into the freshness window.
        bars=[{**row,"date":(today-timedelta(days=219-i)).isoformat()}
              for i,row in enumerate(bars)]
        self.assertTrue(mod.evaluable_recheck(bars,today))
        self.assertFalse(mod.evaluable_recheck(bars[:10],today))
        self.assertFalse(mod.evaluable_recheck([{**bars[0],"volume":None}]+bars[1:],today))
        self.assertFalse(mod.evaluable_recheck(bars[:-1]+[{**bars[-1],"high":90}],today))
        self.assertFalse(mod.evaluable_recheck(bars[:-1]+[{**bars[-1],"date":bars[-2]["date"]}],today))
        stale=[{**row,"date":(date.fromisoformat(row["date"])-timedelta(days=8)).isoformat()} for row in bars]
        self.assertFalse(mod.evaluable_recheck(stale,today))
        src=(ROOT/"scripts/refresh_prebreakout_scanner.py").read_text()
        self.assertIn("evaluable=not missing_session and evaluable_recheck(bars,now.date())",src)
        self.assertIn("if evaluable:successful.append(ticker)",src)

class CrossSlotPersistenceTests(unittest.TestCase):
    def test_retains_only_verified_recent_nonrechecked_rows(self):
        now=datetime(2026,10,25,12,tzinfo=timezone.utc)
        row={"ticker":"AAA","date":"2026-10-24","source":"yahoo:daily_ohlcv",
             "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION,
             "strict_base_lineage_revision":mod.STRICT_BASE_LINEAGE_REVISION,
             "vcpConfirmed":True,"stage":"pré-breakout","score":75,"distancePct":2,
             "scanner_verified_at":"2026-10-25T08:00:00+00:00",
             "quantitativeDiagnostics":{"averageDollarVolume20":6_000_000,
                "liquidityCurrencySource":"yahoo_fast_info","liquidityFxReferenceDate":"2026-10-23"}}
        previous={"schema":"vestra_prebreakout_v1","quality_model":"vcp_before_pivot_v3",
                  "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION,
                  "generated_at":"2026-10-25T08:00:00+00:00","signals":[row]}
        self.assertEqual(mod.recent_verified_signals(previous,["BBB"],now),[row])
        native={**row,"quantitativeDiagnostics":mod.strict_liquidity_diagnostics(
            6_000_000,"USD",None,now.date())}
        self.assertEqual(mod.recent_verified_signals({**previous,"signals":[native]},["BBB"],now),[native])
        self.assertEqual(mod.recent_verified_signals({**previous,"signals":[native]},["AAA"],now),[])
        self.assertEqual(mod.recent_verified_signals({**previous,"early_setup_policy_version":"legacy"},["BBB"],now),[])
        self.assertEqual(mod.recent_verified_signals({**previous,"signals":[{**row,"early_setup_policy_version":"legacy"}]},["BBB"],now),[])
        before_inclusive_check={k:v for k,v in row.items() if k!="strict_base_lineage_revision"}
        self.assertEqual(mod.recent_verified_signals({**previous,"signals":[before_inclusive_check]},["BBB"],now),[])
        self.assertEqual(mod.recent_verified_signals({**previous,"signals":[{**row,"strict_base_lineage_revision":"unknown"}]},["BBB"],now),[])
        # Publishing a fresh feed must never renew the timestamp of an old row.
        old_row={**row,"scanner_verified_at":"2026-10-24T12:00:00+00:00"}
        refreshed={**previous,"generated_at":"2026-10-25T11:59:00+00:00","signals":[old_row]}
        self.assertEqual(mod.recent_verified_signals(refreshed,["BBB"],now),[])
        unknown={**row}
        del unknown["scanner_verified_at"]
        self.assertEqual(mod.recent_verified_signals({**previous,"signals":[unknown]},[],now),[])
        self.assertEqual(mod.recent_verified_signals(previous,["AAA"],now),[])
        stale={**previous,"generated_at":"2026-10-24T08:00:00+00:00"}
        self.assertEqual(mod.recent_verified_signals(stale,["BBB"],now),[])
        old_model={**previous,"quality_model":"vcp_volume_v2"}
        self.assertEqual(mod.recent_verified_signals(old_model,[],now),[])
        unverified={**row,"quantitativeDiagnostics":{"averageDollarVolume20":6_000_000}}
        self.assertEqual(mod.recent_verified_signals({**previous,"signals":[unverified]},[],now),[])
        earlier={**row,"date":"2026-10-19"}
        self.assertEqual(mod.recent_verified_signals({**previous,"signals":[earlier]},[],now),[])

class CoverageAuditTests(unittest.TestCase):
    def test_rolling_coverage_counts_only_successful_ohlcv_and_expires(self):
        now=datetime(2026,10,25,12,tzinfo=timezone.utc)
        previous={"schema":"vestra_prebreakout_v1","signals":[{"ticker":"OLD"},{"ticker":"FAIL"}],
                  "coverage_observations_24h":[
                     {"ticker":"OLD","verified_at":"2026-10-25T02:00:00+00:00"},
                     {"ticker":"STALE","verified_at":"2026-10-24T10:00:00+00:00"}]}
        result=mod.scanner_coverage_audit(previous,["NEW"],["NEW"],now,10,[],[])
        self.assertEqual(result["distinct_ohlcv_tickers"],2)
        self.assertEqual(result["coverage_pct"],20)
        self.assertEqual(result["rechecked_removed"],0)
        self.assertEqual(result["not_rechecked_removed"],2)
        self.assertEqual({r["ticker"] for r in result["observations"]},{"OLD","NEW"})
        kept=mod.scanner_coverage_audit(previous,["FAIL"],[],now,10,[{"ticker":"OLD"}],[])
        self.assertEqual(kept["not_rechecked_removed"],0)
        # A failed download is not a recheck rejection: only successful names
        # may enter the invalidation set in the main publication path.
        scanner=(Path(__file__).resolve().parents[1]/"scripts/refresh_prebreakout_scanner.py").read_text()
        self.assertIn("recent_verified_signals(watch_previous,successful,now)",scanner)
        self.assertIn('r["ticker"] not in missing_us_sessions',scanner)
        self.assertIn("scanner_coverage_audit(previous,successful,successful,now",scanner)
        old=mod.scanner_coverage_audit(previous,[],[],now,10,[],[])
        self.assertEqual(old["rechecked_removed"],0)
        self.assertEqual(old["not_rechecked_removed"],2)


class EarningsPickGateTests(unittest.TestCase):
    def test_future_dates_unknown_and_staleness(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"latest.json"
            feed={"schema":"vestra_earnings_latest_v1","generated_at":"2026-10-27T12:00:00+00:00","stocks":[
                {"ticker":"NEAR","analyst_next_earnings_date":"2026-11-06"},
                {"ticker":"FAR","analyst_next_earnings_date":"2027-01-10"},
                {"ticker":"MISSING","analyst_next_earnings_date":None}]}
            path.write_text(json.dumps(feed))
            result=mod.earnings_risk_from_latest(path,date(2026,10,27),["NEAR","FAR","MISSING","ABSENT"])
            self.assertEqual(result["NEAR"]["status"],"near_term")
            self.assertEqual(result["FAR"]["status"],"dated_beyond_buffer")
            self.assertEqual(result["MISSING"]["status"],"unknown")
            self.assertEqual(result["ABSENT"]["status"],"unknown")
            self.assertEqual(mod.earnings_risk_from_latest(path,date(2026,11,1),["FAR"])["FAR"]["status"],"unknown")
    def test_daily_pick_never_treats_unknown_as_clear(self):
        d=date(2026,10,27)
        row={"ticker":"NEAR","date":d.isoformat(),"stage":"compressão","source":"yahoo:daily_ohlcv",
             "vcpConfirmed":True,"volumeConfirmed":False,"distancePct":2,"score":80}
        self.assertEqual(mod.daily_focus([row],d,{"NEAR":{"status":"unknown"}})["status"],"no_qualified_setup")
        self.assertEqual(mod.daily_focus([row],d,{"NEAR":{"status":"near_term"}})["status"],"no_qualified_setup")
        self.assertEqual(mod.daily_focus([row],d,{"NEAR":{"status":"dated_beyond_buffer"}})["ticker"],"NEAR")

class EarningsCoverageTests(unittest.TestCase):
    def test_stale_calendar_is_unknown_not_clear(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"earnings.json"
            path.write_text(json.dumps({"schema":"vestra_earnings_latest_v1","generated_at":"2026-10-25T01:00:00+00:00","stocks":[
                {"ticker":"AAA","analyst_next_earnings_date":"2026-10-01"}]}))
            result=mod.earnings_event_diagnostic(path,date(2026,10,25),["AAA"])
            self.assertEqual(result["status"],"no_future_event_coverage")
            self.assertEqual(result["interpretation"],"unknown_not_clear")
            self.assertIsNone(result["candidates_with_no_known_event"])
            path.write_text(json.dumps({"schema":"vestra_earnings_latest_v1","generated_at":"2026-10-25T01:00:00+00:00","stocks":[
                {"ticker":"AAA","analyst_next_earnings_date":"2026-10-29"},
                {"ticker":"BBB","analyst_next_earnings_date":"2026-11-15"},
                {"ticker":"TODAY","analyst_next_earnings_date":"2026-10-25"}]}))
            result=mod.earnings_event_diagnostic(path,date(2026,10,25),["AAA","CCC","TODAY"])
            self.assertEqual(result["status"],"partial_calendar_evidence")
            self.assertEqual(result["upcoming_dates"],{"AAA":"2026-10-29","TODAY":"2026-10-25"})
            self.assertIsNone(result["candidates_with_no_known_event"])
            self.assertEqual(result["future_events_in_feed"],3)
            self.assertEqual(result["date_basis"],"provider_listed_not_issuer_confirmed")
            self.assertEqual(mod.earnings_risk_from_latest(path,date(2026,10,25),["CCC"])["CCC"]["status"],"unknown")
            self.assertEqual(mod.earnings_event_diagnostic(path,date(2026,10,28),["AAA"])["status"],"unavailable")
            path.unlink()
            self.assertEqual(mod.earnings_event_diagnostic(path,date(2026,10,25),["AAA"])["status"],"unavailable")

class AnticipatoryBaseTests(unittest.TestCase):
    def test_geometry_watch_requires_liquidity_and_distinguishes_accumulation(self):
        shadow={"alternative_pass":True,"geometry_pass":True}
        evidence={"normalized_obv_change20":.18,"chaikin_money_flow20":.22,
                  "atr14_to_prior46":.89,"realized_vol10_to_vol40":.52}
        for usd in (None,999999,float("nan")):
            self.assertIsNone(mod.geometry_watch_quality(shadow,evidence,{},usd,"small_caps"))
        self.assertIsNone(mod.geometry_watch_quality(shadow,evidence,{},2_000_000,"mid_large_caps"))
        result=mod.geometry_watch_quality(shadow,evidence,{},6_000_000,"mid_large_caps")
        self.assertEqual(result["accumulation_strength"],"concordant")
        self.assertIsNone(result.get("relative_strength_pct"))
        evidence.update(normalized_obv_change20=.007,chaikin_money_flow20=-.002)
        result=mod.geometry_watch_quality(shadow,evidence,{},6_000_000,"mid_large_caps")
        self.assertEqual(result["accumulation_strength"],"marginal")
        self.assertIsNone(mod.geometry_watch_quality(shadow,evidence,{},6_000_000,"unknown_cap"))

    def test_geometry_shadow_independent_of_missing_technical_features(self):
        bars=[]
        for i in range(260):
            if i<180:
                c=90+i*.04
                amp=1
            elif i<240:
                c=100+5*math.sin((i-180)*math.pi/10)
                amp=.8
            else:
                c=103+(i-240)*.025
                amp=.25
            bars.append({"date":str(i),"close":c,"high":c+amp,"low":c-amp,"volume":100000})
        shadow=mod.anticipatory_geometry_shadow(bars,{})
        self.assertTrue(shadow["geometry_pass"],shadow)
        self.assertFalse(shadow["alternative_pass"])
        evidence={"atr14_to_prior46":.95,"normalized_obv_change20":.2,"chaikin_money_flow20":-.01,"volume9_to_prior40":.95}
        shadow=mod.anticipatory_geometry_shadow(bars,evidence)
        self.assertTrue(shadow["alternative_pass"],shadow)
        self.assertEqual(mod.anticipatory_base(bars,evidence,{})["status"],"rejected")
        bars[-1]["high"]=110
        self.assertFalse(mod.anticipatory_geometry_shadow(bars,evidence)["geometry_pass"])

    def test_missing_volume_or_features_fail_closed(self):
        bars=[{"date":str(i),"close":100.0,"high":101.0,"low":99.0,"volume":0} for i in range(250)]
        self.assertEqual(mod.anticipatory_base(bars,{}, {})["reason"],"volume_history_incomplete")
    def test_constructive_base_can_pass_without_classic_ma_alignment(self):
        bars=[]
        for i in range(260):
            if i<180:
                c=90+i*.04
                amp=1
            elif i<240:
                c=100+5*math.sin((i-180)*math.pi/10)
                amp=.8
            else:
                c=103+(i-240)*.025
                amp=.25
            bars.append({"date":str(i),"close":c,"high":c+amp,"low":c-amp,"volume":100000})
        evidence={"atr14_to_prior46":.7,"normalized_obv_change20":.2,"chaikin_money_flow20":.2,"volume9_to_prior40":.6}
        setup=mod.anticipatory_base(bars,evidence,{})
        self.assertEqual(setup["status"],"observed",setup)
        self.assertIsNone(setup["probability"])
        bars[-1]["high"]=110
        self.assertEqual(mod.anticipatory_base(bars,evidence,{})["status"],"rejected")

    def test_preexisting_breakout_does_not_qualify(self):
        bars=[{"date":str(i),"close":100+i*.1,"high":101+i*.1,"low":99+i*.1,"volume":100000} for i in range(260)]
        evidence={"atr14_to_prior46":.7,"normalized_obv_change20":.2,"chaikin_money_flow20":.2,"volume9_to_prior40":.6}
        self.assertEqual(mod.anticipatory_base(bars,evidence,{})["status"],"rejected")

class PrebreakoutDataTests(unittest.TestCase):
    def bars(self,trend=True):
        today=date.today()
        rows=[]
        for i in range(260):
            base=50+(0.075*i if trend else -0.04*i)
            amp=5 if 160<=i<200 else 1.8 if 200<=i<220 else 1.0 if 220<=i<240 else .30
            wiggle=amp*math.sin(i*1.4)
            c=base+wiggle
            vol=60000 if i>=250 else 100000
            rows.append({"date":(today-timedelta(days=259-i)).isoformat(),
                         "close":c,"high":c+amp*.3,"low":c-amp*.3,"volume":vol})
        rows[-1]["volume"]=180000
        return rows

    def test_atr_and_liquidity_diagnostics_are_as_of_bar(self):
        rows=self.bars()
        candidate=mod.scan_bars("TEST",rows)
        self.assertIsNotNone(candidate)
        q=candidate["quantitativeDiagnostics"]
        self.assertEqual(q["high52WeekWindowSessions"],252)
        self.assertEqual(q["high52WeekBasis"],"last_252_closed_ohlcv_bars_asof_signal")
        expected_high=max(x["high"] for x in rows[-252:])
        self.assertAlmostEqual(q["high52Week"],expected_high,places=4)
        self.assertAlmostEqual(q["closeToHigh52WeekPct"],round(rows[-1]["close"]/expected_high*100,2),places=2)
        # The ongoing bar must never be a future observation.
        extended=rows+[{"date":(date.today()+timedelta(days=1)).isoformat(),
                        "close":99999,"high":100000,"low":99998,"volume":200000}]
        assert mod.scan_bars("TEST",extended,today=date.today()) is None
        self.assertGreater(q["atrPct14"],0)
        self.assertGreater(q["atrContractionRatio"],0)
        self.assertGreater(q["averageDollarVolume20"],0)
        older=mod.scan_bars("TEST",rows[:-1])
        self.assertIsNotNone(older)
        self.assertNotEqual(q["atrPct14"],older["quantitativeDiagnostics"]["atrPct14"])
        missing=self.bars()
        missing[-5]["volume"]=None
        result=mod.scan_bars("TEST",missing)
        if result is not None:
            self.assertIsNone(result["quantitativeDiagnostics"]["averageDollarVolume20"])

    def test_prior_major_rally_is_continuation_not_initial_prebreakout(self):
        original=self.bars()
        self.assertIsNotNone(mod.scan_bars("EARLY",original))
        # Preserve the exact latest base and contraction. Introduce a major
        # older rally strictly before it, with no future-bar information.
        extended=[dict(bar) for bar in original]
        for bar in extended[:160]:
            for field in ("close","high","low"):
                bar[field]*=.70
        trace={}
        result=mod.scan_bars("EXTENDED",extended,audit=trace)
        self.assertIsNone(result)
        self.assertEqual(trace["first_rejection"],"prior_impulse_continuation")
        self.assertGreaterEqual(trace["trend_phase"]["prebase_impulse_pct"],25)
        self.assertEqual(trace["trend_phase"]["classification"],
                         "continuation_after_prior_impulse")

    def test_prior_volume_confirmed_breakout_is_not_an_initial_setup(self):
        observations=self.bars()
        self.assertIsNotNone(mod.scan_bars("BASE",observations))
        past=[dict(bar) for bar in observations]
        historical_pivot=max(x["high"] for x in past[85:125])
        past[125].update({"close":historical_pivot*1.12,
                          "high":historical_pivot*1.125,
                          "low":historical_pivot*1.08,"volume":1_000_000})
        trace={}
        self.assertIsNone(mod.scan_bars("LATE",past,audit=trace))
        self.assertEqual(trace["first_rejection"],"prior_impulse_continuation")
        self.assertEqual(trace["trend_phase"]["classification"],
                         "continuation_after_confirmed_breakout")
        self.assertEqual(trace["trend_phase"]["previous_confirmed_breakout_date"],
                         past[125]["date"])

    def test_quality_gate_requires_liquidity_and_upper_base(self):
        good=self.bars()
        accepted=mod.scan_bars("TEST",good)
        self.assertIsNotNone(accepted)
        q=accepted["quantitativeDiagnostics"]
        self.assertGreaterEqual(q["averageDollarVolume20"],5_000_000)
        self.assertGreaterEqual(q["basePositionPct"],65)
        self.assertIn("price_above_sma50",q["qualityGates"])
        # Identical price structure but insufficient trading capacity is rejected.
        thin=[{**bar,"volume":bar["volume"]*.01} for bar in good]
        self.assertIsNone(mod.scan_bars("TEST",thin))

    def test_shadow_legacy_gate_can_be_measured_without_promoting_invalid_setup(self):
        valid=self.bars()
        self.assertIsNotNone(mod.scan_bars("TEST",valid))
        legacy=mod.scan_bars("TEST",valid,strict_quality=False)
        self.assertIsNotNone(legacy)
        self.assertEqual(legacy["quantitativeDiagnostics"]["qualityGates"],[])
        thin=[{**row,"volume":row["volume"]*.01} for row in valid]
        self.assertIsNotNone(mod.scan_bars("TEST",thin,strict_quality=False))
        self.assertIsNone(mod.scan_bars("TEST",thin))
        self.assertIsNone(mod.scan_bars("TEST",self.bars(trend=False),strict_quality=False))

    def test_unfinished_utc_daily_bar_is_excluded_from_live_scan(self):
        today=date(2026,10,15)
        bars=[{"date":"2026-10-13","close":1},{"date":"2026-10-14","close":2},
              {"date":"2026-10-15","close":1000}]
        finished=mod.completed_sessions(bars,today)
        self.assertEqual([r["date"] for r in finished],["2026-10-13","2026-10-14"])
        self.assertEqual(mod.completed_sessions(bars,date(2026,10,16)),bars)

    def test_eligible_coverage_deduplicates_symbols_and_excludes_funds(self):
        stocks=[
            {"ticker":"AAA","quote_type":"EQUITY","market_cap":900_000_000},
            {"ticker":"aaa","quote_type":"EQUITY","market_cap":900_000_000},
            {"ticker":"BBB","quote_type":"ETF","market_cap":900_000_000},
            {"ticker":"CCC","quote_type":"EQUITY","market_cap":299_999_999},
            {"ticker":"DDD","quote_type":"EQUITY","market_cap":float("nan")},
            {"ticker":"EEE","quote_type":"EQUITY","market_cap":300_000_000},
            {"ticker":"FFF","quote_type":"EQUITY","market_cap":400_000_000}
        ]
        self.assertEqual(mod.eligible_universe_size(stocks),3)
        self.assertEqual(set(mod.candidates(stocks,date(2026,10,15),1)),{"AAA","EEE","FFF"})

    def test_scan_slots_rotate_across_a_broader_universe(self):
        stocks=[{"ticker":f"T{i:04d}","quote_type":"EQUITY","market_cap":10_000_000_000-i}
                for i in range(700)]
        day=date(2026,10,14)
        scans=[mod.candidates(stocks,day,slot) for slot in range(4)]
        self.assertTrue(all(len(scan)==400 for scan in scans))
        self.assertEqual(len(set().union(*(set(scan) for scan in scans))),700)
        # The 700-name toy universe is smaller than two 400-name slots;
        # overlapping later slots are inevitable, but each slot is unique.
        self.assertTrue(all(len(set(scan))==len(scan) for scan in scans))
        with self.assertRaises(ValueError):mod.candidates(stocks,day,4)

    def test_watchlist_rechecks_old_signals_without_expanding_scan_budget(self):
        stocks=[{"ticker":f"T{i:04d}","quote_type":"EQUITY","market_cap":10_000_000_000-i} for i in range(700)]
        day=date(2026,10,15)
        normal=mod.candidates(stocks,day,1)
        tracked=next(f"T{i:04d}" for i in range(700) if f"T{i:04d}" not in normal)
        chosen=mod.candidates(stocks,day,1,[tracked,"T0001",tracked,"NOT-IN-UNIVERSE"])
        self.assertEqual(len(chosen),mod.SCAN_BUDGET_PER_SLOT)
        self.assertEqual(chosen[0],tracked)
        self.assertEqual(len(chosen),len(set(chosen)))
        self.assertTrue(set(chosen[2:]).issubset(set(normal)))

    def test_published_watchlist_is_time_bounded_and_historical_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"observations.json"
            when=datetime(2026,10,15,12,tzinfo=timezone.utc)
            rows=[{"ticker":"AAA","stage":"compressão","current":False,"observed_at":"2026-10-15T07:00:00Z"},
                  {"ticker":"FAKE","stage":"confirmado","current":True,"observed_at":"2026-10-15T07:00:00Z"},
                  {"ticker":"OLD","stage":"pré-breakout","current":False,"observed_at":"2026-10-01T07:00:00Z"}]
            path.write_text(json.dumps({"schema":"vestra_prebreakout_observations_v1",
                "historical_only":True,"generated_at":"2026-10-15T11:00:00Z","observations":rows}))
            self.assertEqual(mod.watched_tickers(when,path),["AAA"])
            self.assertEqual(mod.watched_tickers(datetime(2026,10,25,tzinfo=timezone.utc),path),[])
            path.unlink()
            self.assertEqual(mod.watched_tickers(when,path),[])

    def test_daily_focus_prefers_confirmed_structural_quality_to_raw_score(self):
        today=date.today()
        def row(ticker,score,position,contraction,liquidity):
            return {"ticker":ticker,"date":today.isoformat(),"stage":"pré-breakout",
                "source":"yahoo:daily_ohlcv","vcpConfirmed":True,"volumeDry":True,
                "volumeConfirmed":False,"distancePct":2,"score":score,
                "quantitativeDiagnostics":{"basePositionPct":position,
                    "atrContractionRatio":contraction,"averageDollarVolume20":liquidity}}
        weak=row("HIGH_SCORE",95,65,1.05,5_000_000)
        stronger=row("QUALITY",70,92,.65,25_000_000)
        focus=mod.daily_focus([weak,stronger],today)
        self.assertEqual(focus["ticker"],"QUALITY")
        self.assertIsNone(focus["success_probability"])
        self.assertFalse(focus["probability_calibrated"])

    def test_daily_focus_missing_diagnostics_do_not_get_quality_credit(self):
        today=date.today()
        row={"ticker":"UNKNOWN","date":today.isoformat(),"stage":"pré-breakout",
             "source":"yahoo:daily_ohlcv","vcpConfirmed":True,"volumeDry":True,
             "volumeConfirmed":False,"distancePct":2,"score":90}
        verified={**row,"ticker":"VERIFIED","score":75,
                  "quantitativeDiagnostics":{"basePositionPct":90,
                    "atrContractionRatio":.70,"averageDollarVolume20":25_000_000}}
        self.assertEqual(mod.daily_focus([row,verified],today)["ticker"],"VERIFIED")

    def test_base_support_retention_uses_only_current_history(self):
        rows=self.bars()
        candidate=mod.scan_bars("TEST",rows)
        self.assertIsNotNone(candidate)
        q=candidate["quantitativeDiagnostics"]
        midpoint=(max(x["high"] for x in rows[-40:])+min(x["low"] for x in rows[-40:]))/2
        expected=sum(x["close"]>=midpoint for x in rows[-10:])
        self.assertEqual(q["baseUpperHalfCloses10"],expected)
        self.assertEqual(q["baseSupportRetention10"],round(expected/10,2))

    def test_focus_prefers_resilient_base_only_with_same_primary_quality(self):
        today=date.today()
        def candidate(ticker,retention,score=75):
            return {"ticker":ticker,"date":today.isoformat(),"stage":"pré-breakout",
                "source":"yahoo:daily_ohlcv","vcpConfirmed":True,"volumeDry":True,
                "volumeConfirmed":False,"distancePct":2,"score":score,
                "quantitativeDiagnostics":{"basePositionPct":90,
                    "atrContractionRatio":.70,"averageDollarVolume20":25_000_000,
                    "baseSupportRetention10":retention}}
        weak=candidate("WEAK",.2,90)
        stable=candidate("STABLE",.9,70)
        self.assertEqual(mod.daily_focus([weak,stable],today)["ticker"],"STABLE")
        # Missing durability evidence cannot outrank verified support merely via score.
        missing=candidate("MISSING",.9,95)
        del missing["quantitativeDiagnostics"]["baseSupportRetention10"]
        self.assertEqual(mod.daily_focus([missing,stable],today)["ticker"],"STABLE")

    def test_focus_rejects_nonfinite_and_out_of_range_input(self):
        today=date.today()
        candidate={"ticker":"VALID","date":today.isoformat(),"stage":"pré-breakout",
            "source":"yahoo:daily_ohlcv","vcpConfirmed":True,"volumeDry":True,
            "volumeConfirmed":False,"distancePct":2.0,"score":70}
        invalid=[{**candidate,"ticker":"NAN_DISTANCE","distancePct":float("nan"),"score":99},
                 {**candidate,"ticker":"NEG_SCORE","score":-10},
                 {**candidate,"ticker":"OVER_SCORE","score":1000},
                 {**candidate,"ticker":"INFINITE_DISTANCE","distancePct":float("inf") }]
        self.assertEqual(mod.daily_focus([*invalid,candidate],today)["ticker"],"VALID")
        self.assertEqual(mod.daily_focus(invalid,today)["status"],"no_qualified_setup")

    def test_focus_prefers_current_setup_when_quality_is_equal(self):
        today=date.today()
        def signal(ticker,age,score,position=90):
            return {"ticker":ticker,"date":(today-timedelta(days=age)).isoformat(),
                "stage":"pré-breakout","source":"yahoo:daily_ohlcv",
                "vcpConfirmed":True,"volumeDry":True,"volumeConfirmed":False,
                "distancePct":2.0,"score":score,
                "quantitativeDiagnostics":{"basePositionPct":position,
                    "atrContractionRatio":.7,"averageDollarVolume20":25_000_000,
                    "baseSupportRetention10":.9}}
        old=signal("OLD",4,95)
        fresh=signal("FRESH",0,70)
        self.assertEqual(mod.daily_focus([old,fresh],today)["ticker"],"FRESH")
        # Verified technical quality retains precedence over recency.
        weak_today=signal("WEAK_TODAY",0,99,65)
        self.assertEqual(mod.daily_focus([weak_today,old],today)["ticker"],"OLD")

    def test_focus_prioritizes_structure_over_excess_liquidity(self):
        today=date.today()
        def candidate(ticker,position,atr,liquidity,score):
            return {"ticker":ticker,"date":today.isoformat(),"stage":"pré-breakout",
                    "source":"yahoo:daily_ohlcv","vcpConfirmed":True,
                    "volumeDry":True,"volumeConfirmed":False,
                    "distancePct":2,"score":score,
                    "quantitativeDiagnostics":{"basePositionPct":position,
                        "atrContractionRatio":atr,
                        "averageDollarVolume20":liquidity,
                        "baseSupportRetention10":.9}}
        structural=candidate("STRUCTURE",90,.60,10_000_000,75)
        liquid=candidate("LIQUID",70,1.0,250_000_000,95)
        self.assertEqual(mod.daily_focus([liquid,structural],today)["ticker"],"STRUCTURE")
        # If structure is equivalent, prefer verified market capacity.
        tie=candidate("TIE",90,.60,50_000_000,70)
        self.assertEqual(mod.daily_focus([structural,tie],today)["ticker"],"TIE")

    def test_published_signals_always_include_featured_candidate(self):
        today=date.today()
        signals=[]
        for i in range(76):
            signals.append({"ticker":f"T{i:03d}","date":today.isoformat(),
                            "stage":"pré-breakout","source":"yahoo:daily_ohlcv",
                            "vcpConfirmed":True,"volumeDry":True,"volumeConfirmed":False,
                            "distancePct":2,"score":100-i,
                            "quantitativeDiagnostics":{
                                "basePositionPct":90 if i==75 else 70,
                                "atrContractionRatio":.5 if i==75 else 1.0,
                                "averageDollarVolume20":25_000_000,
                                "baseSupportRetention10":.9}})
        published,focus=mod.published_signals_with_focus(signals,today)
        self.assertEqual(len(published),75)
        self.assertEqual(focus["ticker"],"T075")
        self.assertIn(focus["ticker"],[row["ticker"] for row in published])
        self.assertNotIn("T074",[row["ticker"] for row in published])

    def test_home_uses_canonical_focus_instead_of_reselecting_by_score(self):
        script=(ROOT/"vestra-intelligence-home.js").read_text(encoding="utf-8")
        self.assertIn("const focus = feed.daily_focus;",script)
        self.assertIn("focus.status === 'research_candidate'",script)
        self.assertIn("row.ticker === focus.ticker",script)
        self.assertIn("row.date === focus.signal_date",script)
        self.assertIn("const pick = hasCanonicalFocus ? canonicalPick : qualified[0];",script)
        self.assertNotIn("const pick = qualified[0];",script)

    def test_requires_200_day_ma_and_rising_alignment(self):
        self.assertIsNone(mod.scan_bars("TEST",self.bars()[:190]))
        self.assertIsNone(mod.scan_bars("TEST",self.bars(trend=False)))

    def test_real_shrinking_base_can_be_scored(self):
        rows=self.bars()
        result=mod.scan_bars("TEST",rows)
        self.assertIsNotNone(result)
        self.assertEqual(result["source"],"yahoo:daily_ohlcv")
        self.assertAlmostEqual(result["signalClose"],round(rows[-1]["close"],5))
        self.assertEqual(result["signalPriceBasis"],"yahoo_auto_adjusted_asof_publication")
        self.assertGreater(result["sma50"],result["sma200"])
        self.assertGreater(result["priorWidthPct"],result["widthPct"])
        self.assertIn(result["stage"],("compressão","pré-breakout"))
        self.assertTrue(result["vcpConfirmed"])
        self.assertTrue(result["volumeDry"])

    def test_breakout_quality_is_observation_not_extra_alpha(self):
        rows=self.bars()
        baseline=mod.scan_bars("TEST",rows)
        self.assertIsNotNone(baseline)
        self.assertIn("breakoutCloseLocationPct",baseline)
        self.assertIn("breakoutVolumeRatio",baseline)
        self.assertIn("breakoutExtensionPct",baseline)
        self.assertIsNotNone(baseline["breakoutVolumeRatio"])
        self.assertGreater(baseline["breakoutVolumeRatio"],0)
        self.assertEqual(baseline["stage"],mod.scan_bars("TEST",rows)["stage"])

    def test_absent_today_volume_does_not_invent_breakout_volume_ratio(self):
        rows=self.bars()
        rows[-1]["volume"]=None
        observed=mod.scan_bars("TEST",rows)
        self.assertIsNone(observed)  # Incomplete volume cannot prove $5M liquidity.

    def test_stale_data_are_not_included(self):
        rows=self.bars()
        for row in rows:
            row["date"]=(date.fromisoformat(row["date"])-timedelta(days=60)).isoformat()
        self.assertIsNone(mod.scan_bars("TEST",rows))

    def test_out_of_order_history_rejected(self):
        rows=self.bars()
        rows[-1]["date"]=rows[-2]["date"]
        self.assertIsNone(mod.scan_bars("TEST",rows))

    def test_missing_high_or_low_does_not_fabricate_structure(self):
        rows=self.bars()
        rows[-1]["high"]=None
        self.assertIsNone(mod.scan_bars("TEST",rows))

    def test_high_volume_without_three_contractions_is_rejected(self):
        rows=self.bars()
        for i in range(240,260):
            rows[i]["high"]=rows[i]["close"]+6
            rows[i]["low"]=rows[i]["close"]-6
        self.assertIsNone(mod.scan_bars("TEST",rows))

    def test_breakout_requires_strong_close_near_session_high(self):
        self.assertTrue(mod.strong_breakout_close(102, 100, 101, 102.5, 99, True))
        self.assertFalse(mod.strong_breakout_close(102, 100, 101, 110, 99, True))
        self.assertFalse(mod.strong_breakout_close(102, 100, 101, 102.5, 99, False))
        self.assertFalse(mod.strong_breakout_close(102, 103, 101, 102.5, 99, True))
        self.assertFalse(mod.strong_breakout_close(102, 100, 101, 102, 102, True))

    def test_prebreakout_rejects_close_above_previous_resistance(self):
        rows=self.bars()
        pivot=max(r["high"] for r in rows[-40:-1])
        rows[-1]["close"]=pivot*1.01
        rows[-1]["high"]=rows[-1]["close"]*1.001
        rows[-1]["low"]=rows[-1]["close"]*.995
        self.assertIsNone(mod.scan_bars("TEST",rows),
                          "already crossed pivot must not appear as pre-breakout")

    def test_prebreakout_rejects_intraday_failed_breakout(self):
        rows=self.bars()
        pivot=max(r["high"] for r in rows[-40:-1])
        rows[-1]["high"]=max(rows[-1]["high"],pivot*1.012)
        self.assertIsNone(mod.scan_bars("TEST",rows),
                          "prior failed breakout is not an untouched VCP base")

    def test_historical_confirmed_breakout_guard_and_lineage(self):
        rows=self.bars()
        # A volume-backed breakout within the putative recent base disqualifies
        # reuse of that base; the same event farther back is historical context.
        def event_at(i):
            pivot=max(b["high"] for b in rows[i-40:i])
            rows[i]["close"]=pivot*1.02
            rows[i]["low"]=pivot*1.01
            rows[i]["high"]=pivot*1.021
            rows[i]["volume"]=600000
        event_at(230)
        self.assertIn(rows[230]["date"],mod.historical_breakout_dates([
            {**b,"day":date.fromisoformat(b["date"])} for b in rows],220,240))
        self.assertIsNone(mod.scan_bars("TEST",rows))
        rows=self.bars()
        result=mod.scan_bars("TEST",rows)
        self.assertIsNotNone(result)
        self.assertEqual(result["baseStartDate"],rows[-40]["date"])
        self.assertIn("previousConfirmedBreakoutDate",result)

    def test_first_dated_base_session_is_not_skipped(self):
        def scan(past_breakout_index):
            rows=self.bars()
            rows[-60]["low"]*=.94  # preserve non-overlapping contractions
            if past_breakout_index is not None:
                i=past_breakout_index
                pivot=max(b["high"] for b in rows[i-40:i])
                close=pivot*1.0051
                rows[i].update(close=close,high=close*1.0001,low=close*.998,volume=500000)
            # Preserve the latest upper-base position without crossing pivot.
            current=max(b["high"] for b in rows[-40:-1])*.98
            rows[-1].update(close=current,high=current*1.001,low=current*.999)
            audit={}
            signal=mod.scan_bars("BOUNDARY",rows,audit=audit)
            self.assertEqual(bool(signal),bool(mod.scan_bars("BOUNDARY",rows)))
            return signal,audit,rows[-40]["date"]
        signal,audit,_=scan(None)
        self.assertIsNotNone(signal)
        self.assertTrue(audit["research_prebreakout_lineage"]["unbroken_prebreakout_position"])
        _,before,_=scan(-41)
        earlier=before["research_prebreakout_lineage"]
        self.assertEqual(earlier["prior_confirmed_breakouts_before_base"],1)
        self.assertEqual(earlier["prior_confirmed_breakouts_in_base"],0)
        self.assertNotEqual(before["first_rejection"],"prior_confirmed_breakout_in_base")
        signal,audit,start=scan(-40)
        self.assertIsNone(signal)
        self.assertTrue(audit["geometry_shadow"]["both_pass"])
        self.assertEqual(audit["asof_base_price_anchor"]["base_start_session"],start)
        self.assertEqual(audit["first_rejection"],"prior_confirmed_breakout_in_base")
        self.assertEqual(audit["research_prebreakout_lineage"]["prior_confirmed_breakouts_in_base"],1)
        self.assertFalse(audit["research_prebreakout_lineage"]["unbroken_prebreakout_position"])

    def test_strict_rejects_closed_range_break_on_first_base_bar_without_volume_confirmation(self):
        rows=self.bars()
        rows[-60]["low"]*=.94
        i=len(rows)-40
        pivot=max(b["high"] for b in rows[i-40:i])
        close=pivot*1.0051
        rows[i].update(close=close,high=close*1.001,low=close*.998,volume=100_000)
        current=max(b["high"] for b in rows[-40:-1])*.98
        rows[-1].update(close=current,high=current*1.001,low=current*.999)
        audit={}
        self.assertIsNone(mod.scan_bars("PRICE_ONLY",rows,audit=audit))
        self.assertTrue(audit["geometry_shadow"]["both_pass"])
        self.assertEqual(audit["research_prebreakout_lineage"]["prior_confirmed_breakouts_in_base"],0)
        self.assertEqual(audit["first_rejection"],"prior_closed_range_break_in_base")
        self.assertEqual(audit["strict_base_price_breakouts"][0]["session"],rows[i]["date"])
        self.assertEqual(audit["strict_base_price_breakouts"][0]["reference_sessions"],40)

    def test_price_only_break_is_measured_before_an_early_ma_rejection(self):
        rows=self.bars()
        for row in rows[:120]:
            for field in ("close","high","low"):
                row[field]*=2
        i=len(rows)-40
        pivot=max(b["high"] for b in rows[i-40:i])
        close=pivot*1.0051
        rows[i].update(close=close,high=close*1.001,low=close*.998,volume=100_000)
        current=max(b["high"] for b in rows[-40:-1])*.98
        rows[-1].update(close=current,high=current*1.001,low=current*.999)
        audit={}
        self.assertIsNone(mod.scan_bars("MA_REJECTED",rows,audit=audit))
        self.assertEqual(audit["first_rejection"],"moving_average_structure")
        proof=audit["research_prebreakout_lineage"]
        self.assertEqual(proof["prior_confirmed_breakouts_in_base"],0)
        self.assertEqual(proof["first_closed_range_breakout_session_in_base"],rows[i]["date"])
        self.assertGreaterEqual(proof["prior_closed_range_breakout_count_in_base"],1)
        self.assertEqual(proof["initial_base_closed_range_policy"],mod.STRICT_BASE_LINEAGE_REVISION)
        self.assertNotIn("strict_base_price_breakouts",audit)

    def test_near_pivot_rechecks_never_displace_unseen_names(self):
        now=datetime.fromisoformat("2026-12-18T00:07:00+00:00")
        stocks=[{"ticker":f"T{i}","quote_type":"EQUITY","market_cap":1_000_000_000+i}
                for i in range(550)]
        recent={f"T{i}":now-timedelta(hours=1) for i in range(200,550)}
        previous={"schema":"vestra_prebreakout_v1","recovery_setup_rankings":{
            "scope":"rolling_36h_last_observation","small_caps":[
                {"ticker":"T549","verified_at":"2026-12-17T22:00:00+00:00","last_session":"2026-12-16",
                 "breakout_already_observed":False,"close":100.0,"resistance":103.0}]}}
        focus=mod.recovery_near_pivot_rechecks(previous,now)
        self.assertEqual(focus,["T549"])
        a=mod.candidates(stocks,now.date(),recently_verified=recent)
        b=mod.candidates(stocks,now.date(),recently_verified=recent,recovery_rechecks=focus)
        self.assertEqual(len(a),len(b))
        self.assertEqual(set(a)-set(recent),set(b)-set(recent))
        self.assertIn("T549",b)
        row=previous["recovery_setup_rankings"]["small_caps"][0]
        row["last_session"]="2026-12-17"
        self.assertEqual(mod.recovery_near_pivot_rechecks(previous,now),[])

    def test_prior_breaks_do_not_consume_special_repeat_priority(self):
        now=datetime.fromisoformat("2026-12-18T20:59:59+00:00")
        stocks=[{"ticker":f"T{i}","quote_type":"EQUITY","market_cap":1_000_000_000+i}
                for i in range(406)]
        recent={f"T{i}":now-timedelta(hours=8) for i in range(399,406)}
        recent["T399"]=now-timedelta(hours=20)
        def record(ticker,resistance,policy,reason):
            return {"ticker":ticker,"verified_at":"2026-12-18T08:22:30+00:00",
                    "last_session":"2026-12-16","breakout_already_observed":False,
                    "close":100.0,"resistance":resistance,
                    "pre_pivot_demand":{"stage":"recovery_only","policy":policy,"reason":reason}}
        rows=[record("T405",101.0,"heartbeat_pre_pivot_demand_v1","prior_closed_range_break"),
              record("T404",102.0,"heartbeat_pre_pivot_demand_v2","prior_closed_range_break"),
              record("T403",103.0,"heartbeat_pre_pivot_demand_v2","latest_completed_weekday_unverified")]
        previous={"schema":"vestra_prebreakout_v1","recovery_setup_rankings":{
            "scope":"rolling_36h_last_observation","small_caps":rows}}
        baseline=mod.candidates(stocks,now.date(),recently_verified=recent)
        focused=mod.recovery_near_pivot_rechecks(previous,now)
        self.assertEqual(focused,["T403"])
        chosen=mod.candidates(stocks,now.date(),recently_verified=recent,recovery_rechecks=focused)
        self.assertEqual(len(chosen),len(baseline))
        self.assertEqual(set(chosen)-recent.keys(),set(baseline)-recent.keys())
        self.assertNotIn("T405",chosen)
        self.assertIn("T403",chosen)
        # With no intact/unverified priority, the ordinary oldest repeat is
        # restored. A known veto never globally removes its ticker.
        rows.pop()
        self.assertEqual(mod.recovery_near_pivot_rechecks(previous,now),[])
        self.assertIn("T399",baseline)
        recent["T405"]=now-timedelta(hours=23)
        self.assertIn("T405",mod.candidates(stocks,now.date(),recently_verified=recent))

    def test_unverified_volume_never_confirms_breakout(self):
        rows=self.bars()
        rows[-1]["volume"]=None
        result=mod.scan_bars("TEST",rows)
        self.assertIsNone(result)  # Missing volume cannot qualify the new liquidity gate.

if __name__=="__main__":
    unittest.main()
