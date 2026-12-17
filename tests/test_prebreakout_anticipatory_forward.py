import sys
import unittest
from pathlib import Path
from datetime import date,timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_anticipatory_forward import evaluate,report

class AnticipatoryForwardTests(unittest.TestCase):
    def test_watch_spy_uses_same_actual_complete_window_or_leaves_excess_null(self):
        from prebreakout_anticipatory_forward import report_published_geometry_watch
        bars=[{"date":str(date(2026,1,1)+timedelta(days=i)),
               "close":100.0+max(0,i-80)*.2,"high":105 if i<60 else 103,
               "low":99,"volume":100000} for i in range(86)]
        anchor={"close":100.0,"pivot":105.0,"last_session":bars[79]["date"],"base_sessions":80}
        case={"ticker":"TEST","initial":anchor,"published_at":anchor["last_session"]+"T22:00:00+00:00",
              "frozen_benchmark_identity":{"benchmark":"SPY"}}
        spy=[{"date":b["date"],"close":200.0+max(0,i-80)*.8} for i,b in enumerate(bars)]
        result=report_published_geometry_watch([case],1,{"TEST":bars},benchmark=spy)
        outcome=result["records"][0]["outcomes"]["5"]
        self.assertAlmostEqual(outcome["return_pct"],1.0)
        self.assertAlmostEqual(outcome["benchmark_return_pct"],2.0)
        self.assertAlmostEqual(outcome["benchmark_excess_return_pct_points"],-1.0)
        self.assertEqual(outcome["observed_session_dates"],[b["date"] for b in bars[80:86]])
        self.assertEqual(result["horizons"]["5"]["benchmark_matched_return_count"],1)
        self.assertEqual(result["horizons"]["10"]["benchmark_matched_return_count"],0)
        mismatched=report_published_geometry_watch([case],1,{"TEST":bars},
            benchmark=spy[:83]+spy[84:])
        missing=mismatched["records"][0]["outcomes"]["5"]
        self.assertAlmostEqual(missing["return_pct"],1.0)
        self.assertIsNone(missing["benchmark_excess_return_pct_points"])
        self.assertEqual(missing["benchmark_alignment"],"closed_sessions_not_exactly_matched")
        no_assignment={**case,"frozen_benchmark_identity":None}
        self.assertEqual(report_published_geometry_watch([no_assignment],1,{"TEST":bars},benchmark=spy)
                         ["horizons"]["5"]["benchmark_matched_return_count"],0)

    def test_watch_freezes_only_exact_canonical_us_usd_benchmark_vintage(self):
        import json
        import tempfile
        from prebreakout_anticipatory_forward import select_published_geometry_watch
        from refresh_prebreakout_scanner import geometry_watch_benchmark_identity
        unit={"ticker":"US","quote_type":"EQUITY","region":"United States","currency":"USD"}
        digest="a"*64
        chart={"symbol":"US","currency":"USD","instrumentType":"EQUITY","exchangeName":"NYQ"}
        valid=geometry_watch_benchmark_identity("US",unit,"USD",digest,chart)
        self.assertIsNotNone(valid)
        self.assertIsNone(geometry_watch_benchmark_identity("US",{**unit,"region":"Europe"},"USD",digest,chart))
        self.assertIsNone(geometry_watch_benchmark_identity("US",unit,"EUR",digest,chart))
        self.assertIsNone(geometry_watch_benchmark_identity("ALIEN",unit,"USD",digest,chart))
        self.assertIsNone(geometry_watch_benchmark_identity("US",unit,"USD",digest,
                          {**chart,"exchangeName":"PNK"}))
        self.assertIsNone(geometry_watch_benchmark_identity("US",unit,"USD",digest,
                          {**chart,"symbol":"OTHER"}))
        def row(ticker,identity):
            shadow={"policy":"geometry_first_v1","last_session":"2026-12-08",
                    "close":100.0,"pivot":105.0,"base_sessions":80}
            return {"ticker":ticker,"evaluable":True,"price_basis":"yahoo_auto_adjusted_daily_close",
                    "last_session":"2026-12-08","anticipatory_geometry_shadow":shadow,
                    "geometry_watch":{**shadow,"policy":"geometry_watch_v1","status":"observed",
                        "research_only":True,"probability":None,"geometry_pass":True,
                        "alternative_pass":True,"unbroken_recent_pivot":True,
                        "cap_group_index_units":"small_caps","usd_turnover20":2_000_000,
                        "benchmark_identity":identity}}
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); slots=root/"2026"/"slots"; slots.mkdir(parents=True)
            data={"schema":"vestra_prebreakout_v1","generated_at":"2026-12-09T14:45:00+00:00",
                  "scan_slot_utc":2,"universe_provenance_audit":{"source_index_sha256":digest},
                  "research_observations":{"point_in_time_capture_not_historical_reconstruction":True,
                     "rows":[row("US",valid),row("FOREIGN",None),
                             row("MISMATCH",{**valid,"ticker":"MISMATCH","source_index_sha256":"b"*64})]}}
            (slots/"2026-12-09-slot2.json").write_text(json.dumps(data))
            results={r["ticker"]:r["frozen_benchmark_identity"] for r in select_published_geometry_watch(root)[0]}
            self.assertEqual(results,{"US":valid,"FOREIGN":None,"MISMATCH":None})

    def test_frozen_pivot_and_pending_horizon(self):
        bars=[{"date":str(date(2026,1,1)+timedelta(days=i)),"close":100.0,"high":105.0 if i<60 else 101.0,"low":99.0,"volume":100000} for i in range(80)]
        a={"close":100.0,"pivot":105.0,"last_session":bars[-1]["date"],"base_sessions":80}
        case={"ticker":"TEST","initial":a,"published_at":a["last_session"]+"T22:00:00+00:00"}
        r=evaluate(case,bars)
        self.assertEqual(r["anchor_status"],"reconciled")
        self.assertEqual(r["outcomes"]["5"]["event"]["status"],"pending")
        self.assertEqual(report([case],1,{"TEST":bars})["horizons"]["5"]["unknown_or_pending"],1)
        bars[0]["high"]=106
        self.assertEqual(evaluate(case,bars)["anchor_status"],"unverified")


    def test_prior_confirmed_breakout_moves_legacy_followup_out_of_pre_pivot_results(self):
        bars=[{"date":str(date(2026,1,1)+timedelta(days=i)),
               "close":100.0,"high":101.0,"low":99.0,"volume":100_000}
              for i in range(135)]
        start=44
        anchor=123
        bars[start].update(close=110.0,high=110.05,volume=200_000)
        bars[125].update(close=112.0,high=112.05,volume=200_000)
        case={"ticker":"TEST","initial":{"close":100.0,"pivot":110.05,
              "last_session":bars[anchor]["date"],"base_sessions":80},
              "published_at":bars[anchor]["date"]+"T22:00:00+00:00"}
        summary=report([case],1,{"TEST":bars},include_sessions=True)
        result=summary["records"][0]
        self.assertEqual(result["initial"],case["initial"])
        self.assertEqual(result["anchor_status"],"reconciled")
        self.assertEqual(result["pre_pivot_reconstruction"]["observed_prior_breakout_dates"],
                         [bars[start]["date"]])
        self.assertEqual(result["outcomes"],{})
        followup=result["follow_up_after_prior_breakout"]["5"]
        self.assertEqual(followup["event"]["status"],"confirmed")
        self.assertTrue(followup["event"]["horizon_matured"])
        self.assertEqual(followup["return_pct"],0.0)
        self.assertAlmostEqual(followup["mae_pct"],-1.0)
        self.assertEqual(followup["observed_session_dates"],[bar["date"] for bar in bars[124:130]])
        for cell in summary["horizons"].values():
            self.assertEqual((cell["confirmed"],cell["unknown_or_pending"],cell["excluded_prior_breakout"]),(0,0,1))
            self.assertEqual(cell["matured"]+cell["unknown_or_pending"]+cell["excluded_prior_breakout"],1)
            self.assertEqual(cell["return_count"],0)
        self.assertEqual(summary["selected_count"],1)
        # An incomplete prefix is not evidence that the frozen base broke.
        short=evaluate(case,bars[start:])
        self.assertNotIn("pre_pivot_reconstruction",short)
        self.assertEqual(short["outcomes"]["5"]["event"]["status"],"confirmed")
        # A pivot conflict cannot become an inferred historical contradiction.
        invalid={**case,"initial":{**case["initial"],"pivot":111.0}}
        self.assertEqual(evaluate(invalid,bars)["anchor_status"],"unverified")

    def test_watch_does_not_count_low_volume_prior_range_break_as_early(self):
        bars = [{"date": str(date(2026,1,1)+timedelta(days=i)),
                 "close": 100.0, "high": 101.0, "low": 99.0, "volume": 100_000}
                for i in range(135)]
        bars[44]["high"] = 110.0  # Old pivot, never closed above.
        bars[70].update(close=102.0, high=103.0, volume=10_000)  # Broke lower range.
        bars[125].update(close=112.0, high=112.05, volume=200_000)
        anchor = {"close": 100.0, "pivot": 110.0, "last_session": bars[123]["date"],
                  "base_sessions": 80}
        case = {"ticker": "TEST", "initial": anchor,
                "capture_type": "usd_liquidity_gated_geometry_watch",
                "published_at": anchor["last_session"]+"T22:00:00+00:00"}
        summary = report([case], 1, {"TEST": bars})
        r = summary["records"][0]
        self.assertEqual(r["pre_pivot_reconstruction"]["observed_prior_breakout_dates"], [bars[70]["date"]])
        self.assertTrue(r["pre_pivot_reconstruction"]["not_contemporaneous_attestation"])
        self.assertEqual(r["outcomes"], {})
        self.assertEqual(r["follow_up_after_prior_breakout"]["5"]["event"]["status"], "confirmed")
        self.assertEqual(summary["horizons"]["5"]["confirmed"], 0)
        self.assertEqual(summary["horizons"]["5"]["excluded_prior_breakout"], 1)
        # An intraday wick alone is not a break, nor is the later outcome.
        bars[70]["close"] = 100.0
        self.assertEqual(evaluate(case, bars)["outcomes"]["5"]["event"]["status"], "confirmed")

    def test_watch_frozen_reset_and_closed_range_break_are_excluded_even_without_new_prices(self):
        case = {"ticker": "TEST", "initial": {"last_session": "2026-06-01",
                  "new_base_after_confirmed_breakout": {"last_prior_breakout_session": "2026-01-02"}},
                "capture_type": "usd_liquidity_gated_verified_pre_pivot_geometry_watch"}
        self.assertEqual(evaluate(case, None)["pre_pivot_reconstruction"]["status"],
                         "excluded_frozen_previous_breakout_reset")
        case["initial"] = {"last_session": "2026-06-01", "watch_base_evidence": {
            "base_start_session": "2026-01-03",
            "initial_watch_lineage_policy": "no_recent_closed_range_break_v1",
            "initial_watch_price_breakouts": [{"session": "2026-05-01"}, {"session": "2026-06-02"}]}}
        self.assertEqual(evaluate(case, None)["pre_pivot_reconstruction"]["observed_prior_breakout_dates"],
                         ["2026-05-01"])

    def test_geometry_controls_are_frozen_at_first_complete_capture(self):
        import json
        import tempfile
        from prebreakout_anticipatory_forward import select_geometry_comparison,report_geometry_comparison
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            slots=root/"2026"/"slots"
            slots.mkdir(parents=True)
            def capture(day,alternative):
                a={"policy":"geometry_first_v1","status":"measured","research_only":True,
                   "probability":None,"geometry_pass":True,"alternative_pass":alternative,
                   "checks":{"features_complete":True,"volume_complete":True,"test":alternative},
                   "close":100.0,"pivot":105.0,"base_sessions":80,"last_session":day}
                snap={"schema":"vestra_prebreakout_v1","generated_at":day+"T06:00:00+00:00",
                      "scan_slot_utc":1,"research_observations":{"point_in_time_capture_not_historical_reconstruction":True,
                      "rows":[{"ticker":"TEST","evaluable":True,"last_session":day,
                      "anticipatory_geometry_shadow":a,"anticipatory_base":{"status":"rejected","reason":"trend_transition"}}]}}
                (slots/(day+"-slot1.json")).write_text(json.dumps(snap))
            capture("2026-12-09",False)
            capture("2026-12-10",True)
            groups,totals=select_geometry_comparison(root)
            self.assertEqual(totals,{"neither":1})
            self.assertEqual(len(groups["alternative_only"]),0)
            report=report_geometry_comparison(groups,totals,{})
            self.assertEqual(report["groups"]["neither"]["horizons"]["5"]["unknown_or_pending"],1)


if __name__ == "__main__":
    unittest.main()
