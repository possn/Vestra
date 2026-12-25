import hashlib
import json
import sys
import tempfile
import unittest
from datetime import date,datetime,timezone,timedelta
from unittest.mock import patch, Mock
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from refresh_prebreakout_forward_evidence import gather, completed_bars, completed_ohlcv

class ForwardPriceRefreshTests(unittest.TestCase):
    def test_published_geometry_watch_is_separate_and_reuses_same_anchor_download(self):
        def sample(ticker, turnover):
            shadow={"policy":"geometry_first_v1","status":"measured","geometry_pass":True,
                    "alternative_pass":True,"checks":{"features_complete":True,"volume_complete":True},
                    "research_only":True,"probability":None,"close":100.0,"pivot":110.0,
                    "base_sessions":80,"last_session":"2026-10-14"}
            row={"ticker":ticker,"evaluable":True,"last_session":"2026-10-14",
                 "anticipatory_base":{"status":"rejected","reason":"trend_transition"},
                 "anticipatory_geometry_shadow":shadow}
            if turnover is not None:
                row["geometry_watch"]={**shadow,"policy":"geometry_watch_v1","status":"observed",
                    "cap_group_index_units":"small_caps","usd_turnover20":turnover,
                    "unbroken_recent_pivot":True}
            return row
        with tempfile.TemporaryDirectory() as tmp:
            archive=Path(tmp);self.archive(archive)
            folder=archive/"2026"/"slots"
            def capture(day,rows):
                file=folder/f"2026-10-{day}-slot2.json"
                payload=json.loads(file.read_text()) if file.exists() else {}
                payload.update(schema="vestra_prebreakout_v1",scan_slot_utc=2,
                               generated_at=f"2026-10-{day}T14:10:00Z",
                               research_observations={
                                   "point_in_time_capture_not_historical_reconstruction":True,
                                   "rows":rows})
                file.write_text(json.dumps(payload))
            capture(15,[sample("WATCH",None),sample("OLD_ONLY",None)])
            wrong=sample("CONFLICT",2_000_000)
            wrong["geometry_watch"]["pivot"]=111.0
            same_day=sample("SAME_DAY",2_000_000)
            future=sample("FUTURE",2_000_000)
            for row,session in ((same_day,"2026-10-16"),(future,"2026-10-17")):
                row["last_session"]=session
                row["geometry_watch"]["last_session"]=session
                row["anticipatory_geometry_shadow"]["last_session"]=session
            capture(16,[sample("WATCH",2_000_000),sample("LOW",999_999),wrong,same_day,future])
            def proof(row):
                watch=row["geometry_watch"]
                return {"schema":"vestra_watch_pre_pivot_evidence_v1","state":"verified_pre_pivot",
                        "research_only":True,"basis":"yahoo_auto_adjusted_daily_ohlcv_at_capture",
                        "base_sessions":80,"history_sessions":121,"reference_lookback_sessions":40,
                        "base_start_session":"2026-07-14","observed_session":watch["last_session"],
                        "adjusted_close":watch["close"],"adjusted_pivot":watch["pivot"],
                        "closed_bar_sha256":"a"*64,"prior_breakout_history_complete":True,
                        "confirmed_breakout_sessions":[],"corporate_action_adjustment_verified":False}
            later=sample("WATCH",2_000_000)
            later["geometry_watch"]["watch_base_evidence"]=proof(later)
            wrong_proof=sample("SAME_DAY",2_000_000)
            wrong_proof["geometry_watch"]["watch_base_evidence"]={
                **proof(wrong_proof),"confirmed_breakout_sessions":["2026-08-03"]}
            capture(17,[later,wrong_proof])
            even_later=sample("WATCH",2_000_000)
            even_later["geometry_watch"]["watch_base_evidence"]={
                **proof(even_later),"closed_bar_sha256":"b"*64}
            capture(18,[even_later])
            requests=[]
            def download(ticker,**kwargs):
                requests.append(ticker)
                return self.frame()  # No highs/lows/volume: no inferred outcomes.
            out=gather(archive,download,datetime(2026,10,19,tzinfo=timezone.utc))
            shadow=out["geometry_first_forward"]["groups"]["alternative_only"]
            self.assertEqual(shadow["selected_count"],5)
            self.assertEqual(next(r["published_at"] for r in shadow["records"] if r["ticker"]=="WATCH"),
                             "2026-10-15T14:10:00+00:00")
            watch=out["geometry_watch_forward"]
            self.assertEqual(watch["selected_count"],2)
            self.assertEqual({row["ticker"] for row in watch["records"]},{"WATCH","SAME_DAY"})
            self.assertTrue(all(row["published_at"]=="2026-10-16T14:10:00+00:00"
                                for row in watch["records"]))
            self.assertEqual(watch["horizons"]["5"]["return_count"],0)
            self.assertEqual(watch["horizons"]["5"]["matured"],0)
            self.assertEqual(watch["horizons"]["5"]["unknown_or_pending"],2)
            self.assertTrue(watch["capture_not_ui_card_display"])
            self.assertFalse(watch["control_group_available"])
            self.assertEqual(requests.count("WATCH"),1)
            verified=watch["verified_pre_pivot_cohort"]
            self.assertEqual(verified["eligible_unique_first_publications"],1)
            self.assertEqual(verified["selected_count"],1)
            case=verified["records"][0]
            self.assertEqual((case["ticker"],case["published_at"]),("WATCH","2026-10-17T14:10:00+00:00"))
            self.assertEqual(case["initial"]["watch_base_evidence"]["closed_bar_sha256"],"a"*64)
            self.assertEqual(case["anchor_status"],"unverified")
            self.assertIsNone(case["frozen_benchmark_identity"])
            self.assertEqual(verified["horizons"]["5"]["return_count"],0)
            from prebreakout_anticipatory_forward import (
                report_published_geometry_watch,select_published_geometry_watch,
            )
            one,total=select_published_geometry_watch(archive,limit=1,as_of=date(2026,10,17))
            two,_=select_published_geometry_watch(archive,limit=1,as_of=date(2026,10,18))
            self.assertEqual({one[0]["ticker"],two[0]["ticker"]},{"WATCH","SAME_DAY"})
            subset=report_published_geometry_watch(one,total,{},limit=1)
            self.assertEqual(subset["max_cases_per_run"],1)
            self.assertEqual(subset["not_selected_due_to_budget"],1)
            self.assertTrue(subset["horizons_describe_current_selected_slice_not_cumulative"])

    def archive(self,root):
        folder=root/"2026"/"slots"
        folder.mkdir(parents=True)
        slot={"schema":"vestra_prebreakout_v1","scan_slot_utc":2,
            "generated_at":"2026-10-15T14:10:00Z",
            "signals":[{"ticker":"AAA","stage":"compressão",
                        "source":"yahoo:daily_ohlcv","date":"2026-10-15"}]}
        (folder/"2026-10-15-slot2.json").write_text(json.dumps(slot))

    def frame(self):
        class Frame:
            empty=False
            columns=("Close",)
            def __init__(self):
                self.rows=[(datetime(2026,10,day),{"Close":float(value)})
                           for day,value in [(14,100),(15,101),(16,102),(17,105)]]
            def iterrows(self):
                return iter(self.rows)
        return Frame()

    def test_completed_only_and_adjusted_contract(self):
        rows=completed_bars(self.frame(),datetime(2026,10,17,tzinfo=timezone.utc).date())
        self.assertEqual(len(rows),3)
        self.assertEqual(rows[-1]["date"],"2026-10-16")

    def test_collects_real_archive_without_current_day_lookahead(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive=Path(tmp);self.archive(archive)
            capture=archive/"2026"/"slots"/"2026-10-15-slot2.json"
            payload=json.loads(capture.read_text())
            digest="a"*64
            payload["universe_provenance_audit"]={"source_index_sha256":digest}
            payload["research_observations"]={
                "point_in_time_capture_not_historical_reconstruction":True,
                "rows":[{"ticker":"AAA","last_session":"2026-10-15",
                         "prebreakout_validation_benchmark_identity_status":"verified_same_slot",
                         "prebreakout_validation_benchmark_identity":{
                             "ticker":"AAA","benchmark":"SPY",
                             "policy":"geometry_watch_us_usd_broad_market_v1","source_index_sha256":digest,
                             "quote_currency":"USD","quote_type":"EQUITY","canonical_region":"United States",
                             "provider_chart_listing_exchange":"NYQ","price_basis":"yahoo_auto_adjusted_daily_close"}
                         }]}
            capture.write_text(json.dumps(payload))
            requests=[]
            def download(ticker,**kwargs):
                requests.append((ticker,kwargs))
                return self.frame()
            result=gather(archive,download,datetime(2026,10,17,tzinfo=timezone.utc))
            self.assertEqual(result["cohort_count"],1)
            self.assertEqual(sorted(t for t,_ in requests),["AAA","SPY"])
            self.assertTrue(all(k["auto_adjust"] is True for _,k in requests))
            self.assertTrue(all(k["start"] <= "2026-07-20" for _,k in requests))  # enough prior bars for volume baseline
            self.assertTrue(all(k["multi_level_index"] is False for _,k in requests))
            self.assertEqual(result["outcomes"][0]["entry"],"2026-10-16")
            self.assertIsNone(result["outcomes"][0]["results"][5])
            self.assertEqual(result["price_metadata"]["completed_before_utc_date"],"2026-10-17")

    def test_collection_adds_the_selected_joint_arm_and_bounds_scoped_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp)
            self.archive(archive)
            signal = {"ticker":"AAA","signal_session":"2026-10-15"}
            selected = {"ticker":"MATCHED","signal_session":"2026-10-15"}
            requests = []
            def download(ticker, **kwargs):
                requests.append(ticker)
                return self.frame()
            with patch("refresh_prebreakout_forward_evidence.plan_pairs",
                       return_value=({}, [signal], [(signal, selected)])):
                result = gather(archive, download, datetime(2026,10,17,tzinfo=timezone.utc))
            self.assertEqual(requests.count("MATCHED"), 2)  # close-only fixture gets one scoped OHLCV retry
            self.assertEqual(result["price_metadata"]["joint_frozen_arm_tickers_requested"],
                             ["AAA", "MATCHED"])
            self.assertEqual(result["price_metadata"]["joint_arm_downloads_outside_generic_at_risk"],
                             ["AAA", "MATCHED"])

    def test_optional_event_history_fails_closed_when_ohlcv_missing(self):
        self.assertIsNone(completed_ohlcv(self.frame(),datetime(2026,10,17,tzinfo=timezone.utc).date()))
        with tempfile.TemporaryDirectory() as tmp:
            archive=Path(tmp);self.archive(archive)
            result=gather(archive,lambda ticker,**kwargs:self.frame(),
                          datetime(2026,10,17,tzinfo=timezone.utc))
            self.assertEqual(result["price_metadata"]["complete_ohlcv"],0)
            events=result["breakout_event_evidence"]["events"]
            self.assertEqual(len(events),3)
            self.assertTrue(all(e["status"]=="missing_ohlcv" for e in events))
            self.assertTrue(all(e["event_date"] is None for e in events))
            h=result["breakout_event_evidence"]["coverage_by_horizon"]["5"]
            self.assertEqual(h["cohorts"],1)
            self.assertEqual(h["evaluable"],0)
            self.assertIsNone(h["breakout_rate"])
            self.assertEqual(h["by_status"]["missing_ohlcv"],1)
            self.assertEqual({key:h["post_confirmation_durability"]["3"][key] for key in ("observed","held_pivot","lost_pivot")},{"observed":0,"held_pivot":0,"lost_pivot":0})
            self.assertEqual(h["post_confirmation_durability"]["3"]["return_observations"],0)
            self.assertIsNone(h["post_confirmation_durability"]["3"]["mean_net_return_scenario"])
            self.assertEqual(h["post_confirmation_durability"]["10"]["observed"],0)

    def test_transient_download_failure_retries_once_without_backfill(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive=Path(tmp);self.archive(archive)
            calls={}
            def downloader(ticker,**kwargs):
                calls[ticker]=calls.get(ticker,0)+1
                self.assertTrue(kwargs["auto_adjust"])
                if ticker=="AAA" and calls[ticker]==1:
                    raise ConnectionError("transient")
                return self.frame()
            result=gather(archive,downloader,datetime(2026,10,17,tzinfo=timezone.utc))
            self.assertEqual(calls["AAA"],2)
            self.assertEqual(calls["SPY"],1)
            self.assertEqual(result["price_metadata"]["recovered_after_single_retry"],["AAA"])
            self.assertNotIn("AAA",result["price_metadata"]["failed"])

    def test_permanent_download_failure_never_synthesizes_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive=Path(tmp);self.archive(archive)
            calls={}
            def downloader(ticker,**kwargs):
                calls[ticker]=calls.get(ticker,0)+1
                if ticker=="AAA":raise ConnectionError("unavailable")
                return self.frame()
            result=gather(archive,downloader,datetime(2026,10,17,tzinfo=timezone.utc))
            self.assertEqual(calls["AAA"],2)
            self.assertEqual(result["price_metadata"]["failed"]["AAA"],"ConnectionError")
            self.assertEqual(result["price_metadata"]["recovered_after_single_retry"],[])
            self.assertEqual(result["breakout_event_evidence"]["coverage_by_horizon"]["5"]["evaluable"],0)

    def test_missing_spy_retries_first_then_fails_before_any_asset_requests(self):
        for error in (True,False):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as tmp:
                archive=Path(tmp);self.archive(archive)
                calls=[]
                def downloader(ticker,**kwargs):
                    calls.append((ticker,kwargs))
                    if ticker=="SPY":
                        if error:
                            raise ConnectionError("unavailable")
                        return None
                    return self.frame()
                with self.assertRaisesRegex(ValueError,"SPY"):gather(
                    archive,downloader,datetime(2026,10,17,tzinfo=timezone.utc))
                self.assertEqual([ticker for ticker,_ in calls],["SPY","SPY"])
                self.assertEqual(calls[0],calls[1])
                self.assertIs(calls[0][1]["auto_adjust"],True)

    def test_transient_spy_failure_recovers_before_asset_downloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive=Path(tmp);self.archive(archive)
            calls=[]
            def downloader(ticker,**kwargs):
                calls.append((ticker,kwargs))
                if len(calls)==1:
                    return None
                return self.frame()
            result=gather(archive,downloader,datetime(2026,10,17,tzinfo=timezone.utc))
            self.assertEqual([ticker for ticker,_ in calls],["SPY","SPY","AAA"])
            self.assertEqual(calls[0],calls[1])
            self.assertEqual(result["price_metadata"]["recovered_after_single_retry"],["SPY"])
            self.assertEqual(result["price_metadata"]["downloaded"],2)
            self.assertEqual(result["price_metadata"]["failed"],{})

    def test_independent_spy_calendar_rejects_missing_or_null_sessions_before_assets(self):
        from nyse_arca_core_calendar import POLICY, core_sessions
        now=datetime(2026,12,16,12,tzinfo=timezone.utc)
        missing=date(2026,12,15)
        with tempfile.TemporaryDirectory() as tmp:
            archive=Path(tmp);self.archive(archive)
            for problem in ("terminal","interior","null","none"):
                with self.subTest(problem=problem):
                    calls=[]
                    def downloader(ticker,**kwargs):
                        calls.append(ticker)
                        frame=self.frame()
                        if ticker!="SPY":
                            return frame
                        days=core_sessions(date.fromisoformat(kwargs["start"]),now.date())
                        frame.rows=[(datetime.combine(day,datetime.min.time()),
                                     {"Close":None if problem=="null" and day==missing else 100.0})
                                    for day in days
                                    if not (problem=="terminal" and day==missing)
                                    and not (problem=="interior" and day==date(2026,12,11))]
                        return frame
                    if problem=="none":
                        report=gather(archive,downloader,now,require_core_calendar=True)
                        self.assertEqual(report["price_metadata"]["benchmark_core_calendar"],POLICY)
                        joint=report["pre_pivot_joint_outcome_forward"]
                        self.assertEqual(joint["benchmark_core_calendar"],POLICY)
                        self.assertFalse(joint["calendar_is_exact_observed_spy_sessions_not_independently_verified"])
                        self.assertEqual(calls,["SPY","AAA"])
                    else:
                        with self.assertRaisesRegex(ValueError,"benchmark SPY"):
                            gather(archive,downloader,now,require_core_calendar=True)
                        self.assertEqual(calls,["SPY","SPY"])

    def test_benchmark_outage_does_not_block_independent_daily_research(self):
        from refresh_prebreakout_forward_evidence import refresh_with_daily_fallback
        from nyse_arca_core_calendar import core_sessions
        now=datetime(2026,12,23,9,tzinfo=timezone.utc)
        missing=date(2026,12,22)
        with tempfile.TemporaryDirectory() as tmp:
            archive=Path(tmp)/"prebreakout-history"
            self.archive(archive)
            cases=[{"ticker":f"T{i}","initial":{"last_session":"2026-12-21"},
                    "selection_input":{"first_session":"2026-01-02"}} for i in range(8)]
            calls=[]
            def download(ticker,**kwargs):
                calls.append((ticker,kwargs))
                if ticker!="SPY":
                    return None  # Unknown, no synthetic future returns.
                frame=self.frame()
                frame.rows=[(datetime.combine(day,datetime.min.time()),
                             {"Close":float("nan") if day==missing else 100.})
                            for day in core_sessions(date.fromisoformat(kwargs["start"]),now.date())]
                return frame
            with patch("daily_geometry_transition_research.select",return_value=(cases,[],{})) as select, \
                 patch("daily_geometry_transition_research.report",return_value={"research_only":True}) as report:
                full,sidecar=refresh_with_daily_fallback(archive,download,now)
            self.assertIsNone(full)
            self.assertEqual(sidecar["full_evaluation_status"],"benchmark_spy_unavailable_full_report_unchanged")
            self.assertEqual(sidecar["completed_before_utc_date"],"2026-12-23")
            self.assertEqual([ticker for ticker,_ in calls],["SPY","SPY"]+[c["ticker"] for c in cases])
            self.assertTrue(all(k["start"]=="2026-01-02" for _,k in calls[2:]))
            self.assertEqual(sidecar["daily_geometry_transition_forward"]["download_failures"],
                             {c["ticker"]:"incomplete_adjusted_ohlcv" for c in cases})
            select.assert_called_once_with(archive.parent/"heartbeat-daily-research",now.date(),basis_candidates={})
            diag=sidecar["daily_geometry_transition_forward"]["raw_basis_diagnostics"]
            self.assertEqual(diag["total_request_slots"],8)
            self.assertEqual(diag["selected_additional_proofs"],0)
            report.assert_called_once_with(cases,[],{},{})

    def test_raw_basis_replay_uses_only_spare_slots_and_anchor_window(self):
        from refresh_prebreakout_forward_evidence import daily_transition_report
        from same_response_ohlcv import POLICY
        today=date(2026,12,25)
        primary={"ticker":"AAA","source_commit":"a"*40,"published_at":"2026-12-22T11:00:00+00:00",
                 "initial":{"last_session":"2026-12-21"}}
        diagnostic={"ticker":"AAA","source_commit":"b"*40,"published_at":"2026-12-24T11:00:00+00:00",
                    "initial":{"last_session":"2026-12-23"},"selection_input":{"normalization_policy":POLICY,
                        "first_session":"2026-01-02","last_session":"2026-12-23"},"provider_basis_proof":{"policy":"proof"}}
        old_prices={"AAA":[{"date":"2026-12-21","close":10.}]}
        new_prices={"AAA":[{"date":"2026-12-23","close":12.}]}
        def select_with_basis(_archive,_asof,*,basis_candidates):
            basis_candidates["AAA"]=diagnostic
            return [primary],[],{}
        cache={"legacy":"existing"};downloader=Mock()
        with patch("daily_geometry_transition_research.select",side_effect=select_with_basis), \
             patch("daily_geometry_transition_research.report",return_value={"research_only":True}) as report, \
             patch("daily_geometry_transition_research.basis_diagnostic_report",return_value={"not_an_outcome_cohort":True}) as basis_report, \
             patch("refresh_prebreakout_forward_evidence.geometry_history",side_effect=[(old_prices,{}),(new_prices,{})]) as history:
            actual=daily_transition_report(Path("/tmp/prebreakout-history"),downloader,today,cache)
        report.assert_called_once_with([primary],[],{},old_prices)
        basis_report.assert_called_once_with([diagnostic],new_prices,{},{},primary_count=1,available=1)
        self.assertEqual(history.call_args_list[0].args[3],"2026-12-26")
        self.assertIs(history.call_args_list[0].args[4],cache)
        self.assertEqual(history.call_args_list[1].args[3],"2026-12-24")
        self.assertEqual(history.call_args_list[1].args[4],{})
        self.assertEqual(actual["raw_basis_diagnostics"],{"not_an_outcome_cohort":True})

    def test_main_writes_independent_sidecar_without_touching_last_good_report(self):
        import types
        from refresh_prebreakout_forward_evidence import main
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);previous=root/"full.json";sidecar=root/"daily.json";outputs=root/"outputs"
            prior_bytes=b'{"previous":"unchanged"}\n';previous.write_bytes(prior_bytes)
            with patch.dict(sys.modules,{"yfinance":types.SimpleNamespace(download=lambda *_a,**_k:None)}), \
                 patch.dict("os.environ",{"GITHUB_OUTPUT":str(outputs)}), \
                 patch.object(sys,"argv",["refresh","--archive",tmp,"--output",str(previous),"--daily-output",str(sidecar)]), \
                 patch("refresh_prebreakout_forward_evidence.refresh_with_daily_fallback",return_value=(None,{"research_only":True})):
                main()
            self.assertEqual(previous.read_bytes(),prior_bytes)
            self.assertEqual(json.loads(sidecar.read_text()),{"research_only":True})
            self.assertEqual(outputs.read_text(),"full_evaluation=false\n")

    def test_full_report_and_daily_sidecar_share_the_same_evaluation(self):
        from refresh_prebreakout_forward_evidence import refresh_with_daily_fallback
        now=datetime(2026,12,23,9,tzinfo=timezone.utc)
        expected={"daily_geometry_transition_forward":{"research_only":True}}
        with patch("refresh_prebreakout_forward_evidence.gather",return_value=expected) as full_run, \
             patch("refresh_prebreakout_forward_evidence.daily_transition_report") as daily_run:
            full,sidecar=refresh_with_daily_fallback(Path("unused"),None,now)
        self.assertIs(full,expected)
        self.assertIs(sidecar["daily_geometry_transition_forward"],expected["daily_geometry_transition_forward"])
        self.assertEqual(sidecar["full_evaluation_status"],"full_evaluation_available")
        daily_run.assert_not_called()
        full_run.assert_called_once()

    def test_terminal_null_retains_only_prior_historical_events_after_two_attempts(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive=Path(tmp);self.archive(archive)
            slot=archive/"2026"/"slots"/"2026-10-15-slot2.json"
            capture=json.loads(slot.read_text())
            capture["signals"][0].update(signalClose=100.0,resistance=110.0,
                                        signalPriceBasis="yahoo_auto_adjusted_asof_publication")
            slot.write_text(json.dumps(capture))
            now=datetime(2026,11,14,tzinfo=timezone.utc)
            call_log=[]
            problem="terminal"
            class Frame:
                empty=False
                columns=("Close","High","Low","Volume")
                def iterrows(self):
                    for i in range(52):
                        day=datetime(2026,9,23)+timedelta(days=i)
                        close=100.0
                        if problem=="terminal" and i==51 or problem=="interior" and i==45:
                            close=None
                        elif problem=="invalid" and i==51:
                            close=0
                        yield day,{"Close":close,"High":101.0,"Low":99.0,"Volume":100.0}
            def downloader(ticker,**kwargs):
                call_log.append(ticker)
                return self.frame() if ticker=="SPY" else Frame()
            for problem in ("terminal","interior","invalid"):
                call_log.clear()
                result=gather(archive,downloader,now)
                meta=result["price_metadata"]
                self.assertEqual(call_log[:3],["SPY","AAA","AAA"])
                self.assertIn("AAA",meta["failed"])
                self.assertEqual(meta["complete_ohlcv"],0)
                if problem=="terminal":
                    self.assertEqual(meta["historical_prefixes_retained_after_terminal_null"]["AAA"],{
                        "missing_session":"2026-11-13","last_verified_close_session":"2026-11-12",
                        "ohlcv_prefix_retained":True})
                    statuses=[row["status"] for row in result["breakout_event_evidence"]["events"]]
                    self.assertIn("not_confirmed",statuses)
                else:
                    self.assertEqual(meta["historical_prefixes_retained_after_terminal_null"],{})

    def test_v2_scoped_same_provider_recovery_also_reaches_joint_outcomes_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive=Path(tmp)
            self.archive(archive)
            folder=archive/"2026"/"slots"
            digest="a"*64
            observed={
                "ticker":"AAA","evaluable":True,"last_session":"2026-11-23",
                "first_rejection":"passed_structural_gates",
                "prebreakout_validation_benchmark_identity":{
                    "policy":"geometry_watch_us_usd_broad_market_v1","ticker":"AAA",
                    "source_index_sha256":digest,"benchmark":"SPY","quote_currency":"USD",
                    "canonical_region":"United States","quote_type":"EQUITY",
                    "provider_chart_listing_exchange":"NMS",
                    "price_basis":"yahoo_auto_adjusted_daily_close"},
                "geometry_shadow":{"base_width_pass":True,"contractions_pass":True},
                "research_prebreakout_lineage":{"unbroken_prebreakout_position":True},
                "technical_evidence_shadow":{"status":"measured",
                    "atr14_pct":2.0,"volume9_to_prior40":1.1},
                "ma_structure_shadow":{"status":"measured","all_pass":True,
                    "price_order_pass":True,"three_slopes_rising":True,
                    "research_only_no_eligibility_or_score_effect":True},
                "asof_base_price_anchor":{
                    "schema":"vestra_prebreakout_asof_base_anchor_v1",
                    "session":"2026-11-23","adjusted_close":100.0,
                    "adjusted_pivot_high":102.0,"window_bars":40,
                    "reference_bars":39,
                    "historical_adjustment_factor_verified":False,
                    "research_only_no_eligibility_or_score_effect":True}
            }
            slot={"schema":"vestra_prebreakout_v1","scan_slot_utc":0,
                  "generated_at":"2026-11-24T02:26:00Z",
                  "universe_provenance_audit":{"source_index_sha256":digest},
                  "research_observations":{
                      "point_in_time_capture_not_historical_reconstruction":True,
                      "rows":[observed]}}
            (folder/"2026-11-24-slot0.json").write_text(json.dumps(slot))
            class Frame:
                empty=False
                columns=("Close","High","Low","Volume")
                def __init__(self,rows):self.rows=rows
                def iterrows(self):return iter(self.rows)
            base=datetime(2026,9,15)
            history=[]
            for offset in range(108):
                dt=base+timedelta(days=offset)
                if dt.weekday()<5:
                    history.append((dt,{"Close":100.0,"High":102.0,
                                         "Low":98.0,
                                         "Volume":0.0 if offset==0 else 100.0}))
            frozen=[(dt, r) for dt, r in history if dt.date().isoformat()<="2026-11-23"][-40:]
            vectors=[[dt.date().isoformat(),r["Close"],r["High"],r["Low"],r["Volume"]] for dt,r in frozen]
            observed["asof_base_price_anchor"].update(
                basis="yahoo_auto_adjusted_daily_ohlcv_at_capture",
                base_start_session=vectors[0][0],observed_last_high=vectors[-1][2],
                closed_bar_snapshot_sha256=hashlib.sha256(
                    json.dumps(vectors,separators=(",",":")).encode()).hexdigest())
            (folder/"2026-11-24-slot0.json").write_text(json.dumps(slot))
            calls=[]
            conflict=False
            def downloader(ticker,**kwargs):
                calls.append((ticker,kwargs["start"]))
                rows=[x for x in history if x[0].date().isoformat()>=kwargs["start"]]
                if ticker=="AAA" and conflict:
                    field, value, target = {
                        "anchor":("Close",100.1,"2026-11-23"),
                        "pivot":("High",103.0,"2026-11-20"),
                        "digest":("Volume",101.0,"2026-11-20"),
                        "irrelevant":("Volume",0.0,"2026-12-23"),
                        "relevant":("Volume",0.0,"2026-12-01"),
                    }[conflict]
                    rows=[(day,dict(values,**{field:value}) if day.date().isoformat()==target
                            else values) for day,values in rows]
                return Frame(rows if ticker=="AAA" else [
                    (dt,dict(values,Volume=100.0)) for dt,values in rows])
            result=gather(archive,downloader,datetime(2026,12,24,tzinfo=timezone.utc))
            meta=result["price_metadata"]
            self.assertEqual(meta["v2_scoped_same_provider_probe_attempted"],["AAA"])
            self.assertEqual(meta["v2_scoped_complete_ohlcv_recovered"],["AAA"])
            self.assertEqual(meta["v2_scoped_not_recovered"],{})
            self.assertEqual([x for x in calls if x[0]=="AAA"],
                             [("AAA","2026-07-17"),("AAA","2026-09-24")])
            old=result["independent_ma_geometry_forward"]["groups"]["geometry_pass_ma_pass"]
            new=result["independent_ma_geometry_at_risk_forward"]["groups"]["geometry_pass_ma_pass"]
            self.assertEqual(old["by_horizon"]["5"]["unknown_reasons"],
                             {"independent_ohlcv_unavailable":1})
            self.assertEqual(new["by_horizon"]["5"]["unknown_reasons"],{})
            self.assertEqual(new["by_horizon"]["5"]["matured_evaluable"],1)
            self.assertEqual(new["selected_tickers"],1)
            self.assertTrue(all(row["status"]=="missing_ohlcv"
                                for row in result["breakout_event_evidence"]["events"]))
            joint=result["pre_pivot_joint_outcome_forward"]
            self.assertEqual(joint["eligible_candidates_in_bounded_existing_cohort"],1)
            self.assertEqual(joint["candidate_records"][0]["joint_label"],"no_confirmed_breakout")
            self.assertFalse(joint["predictive_validity_established"])

            # A later bad bar does not erase the existing 20-session label,
            # while the same defect inside that horizon still forces abstention.
            for where, recovered in (("irrelevant",True),("relevant",False)):
                conflict=where
                calls.clear()
                replay=gather(archive,downloader,datetime(2026,12,24,tzinfo=timezone.utc))
                self.assertEqual(replay["price_metadata"]["joint_bounded_input_recovered_only"],
                                 ["AAA"] if recovered else [])
                self.assertEqual(replay["price_metadata"]["v2_scoped_complete_ohlcv_recovered"],[])
                self.assertEqual([x for x in calls if x[0]=="AAA"],
                                 [("AAA","2026-07-17"),("AAA","2026-09-24")])
                record=replay["pre_pivot_joint_outcome_forward"]["candidate_records"][0]
                self.assertEqual(record["joint_label"],"no_confirmed_breakout" if recovered else None)

            # Restoring a complete frame does not waive independent, exact
            # same-session anchor reconciliation in either research report.
            calls.clear()
            conflict="pivot"
            pivot_out=gather(archive,downloader,datetime(2026,12,24,tzinfo=timezone.utc))
            pivot_record=pivot_out["pre_pivot_joint_outcome_forward"]["candidate_records"][0]
            self.assertIsNone(pivot_record["joint_label"])
            self.assertEqual(pivot_record["reason"],"frozen_base_highs_mismatched")
            calls.clear()
            conflict="digest"
            digest_out=gather(archive,downloader,datetime(2026,12,24,tzinfo=timezone.utc))
            digest_record=digest_out["pre_pivot_joint_outcome_forward"]["candidate_records"][0]
            self.assertEqual(digest_record["joint_label"],"no_confirmed_breakout")
            self.assertEqual(digest_record["frozen_base_window_status"],"frozen_base_dates_and_highs_reconciled")
            self.assertEqual(digest_record["frozen_base_ohlcv_digest_status"],"mismatch")
            immature=gather(archive,downloader,datetime(2026,12,1,tzinfo=timezone.utc))
            interim=immature["pre_pivot_joint_outcome_forward"]["candidate_records"][0]
            self.assertEqual(interim["trigger_observation"]["status"],"no_confirmation_in_observed_prefix")
            self.assertEqual(interim["frozen_base_window_status"],"frozen_base_dates_and_highs_reconciled")
            self.assertEqual(interim["frozen_base_ohlcv_digest_status"],"mismatch")
            self.assertIsNone(interim["joint_label"])
            calls.clear()
            conflict="anchor"
            conflict_out=gather(archive,downloader,datetime(2026,12,24,tzinfo=timezone.utc))
            self.assertEqual([x for x in calls if x[0]=="AAA"],
                             [("AAA","2026-07-17"),("AAA","2026-09-24")])
            self.assertEqual(conflict_out["price_metadata"]["v2_scoped_complete_ohlcv_recovered"],["AAA"])
            conflict_record=conflict_out["pre_pivot_joint_outcome_forward"]["candidate_records"][0]
            self.assertIsNone(conflict_record["joint_label"])
            self.assertEqual(conflict_record["reason"],"price_basis_unverified")

    def test_emerging_relative_outcome_requires_frozen_identity_and_all_observed_sessions(self):
        from prebreakout_emerging_forward import GROUPS, compare
        anchor=date(2026,12,1)
        days=[day.isoformat() for i in range(-40,25)
              if (day:=anchor+timedelta(days=i)).weekday()<5]
        bars=[{"date":day,"close":100.0,"high":101.0,"low":99.0,"volume":100.0}
              for day in days]
        spy=[{"date":day,"close":100.0} for day in days]
        case={"ticker":"TEST","observed_at":anchor.isoformat()+"T23:11:33+00:00",
              "signal_session":anchor.isoformat(),"signalClose":100.0,"resistance":105.0,
              "resistance84":None,"unbroken_at_capture":True}
        selected={"capture_readiness":"captured_prospective_groups",
                  "groups":{g:[case] if g=="neither" else [] for g in GROUPS}}
        digest="a"*64
        identity={"policy":"geometry_watch_us_usd_broad_market_v1","ticker":"TEST",
                  "benchmark":"SPY","quote_currency":"USD","canonical_region":"United States",
                  "quote_type":"EQUITY","provider_chart_listing_exchange":"NMS",
                  "price_basis":"yahoo_auto_adjusted_daily_close","source_index_sha256":digest}
        row={"ticker":"TEST","last_session":case["signal_session"],
             "prebreakout_validation_benchmark_identity_status":"verified_same_slot",
             "prebreakout_validation_benchmark_identity":identity}
        snap={"schema":"vestra_prebreakout_v1","generated_at":case["observed_at"],"scan_slot_utc":3,
              "universe_provenance_audit":{"source_index_sha256":digest},
              "research_observations":{"point_in_time_capture_not_historical_reconstruction":True,
                                       "rows":[row]}}
        def outcome(prices, archive):
            h5=compare(selected,{"TEST":bars},prices,archive=archive)["groups"]["neither"]["by_horizon"]["5"]
            self.assertEqual(h5["matured_evaluable"],1)
            self.assertEqual(h5["outcomes"]["return_count"],1)
            return h5["outcomes"]
        with tempfile.TemporaryDirectory() as tmp:
            archive=Path(tmp)
            path=archive/"2026"/"slots"/f"{anchor.isoformat()}-slot3.json"
            path.parent.mkdir(parents=True)
            self.assertEqual(outcome(spy,archive)["relative_return_count"],0)
            path.write_text(json.dumps(snap))
            self.assertEqual(outcome(spy,archive)["relative_return_count"],1)
            self.assertEqual(outcome(spy,archive)["median_relative_to_spy"],0.0)
            missing=[bar for bar in spy if bar["date"]!="2026-12-03"]
            self.assertEqual(outcome(missing,archive)["relative_return_count"],0)
            extra=sorted([*spy,{"date":"2026-12-05","close":100.0}],key=lambda bar:bar["date"])
            self.assertEqual(outcome(extra,archive)["relative_return_count"],0)
            identity["quote_currency"]="EUR"
            path.write_text(json.dumps(snap))
            self.assertEqual(outcome(spy,archive)["relative_return_count"],0)

    def test_invalid_prices_rejected(self):
        frame=self.frame()
        frame.rows[1][1]["Close"]=float("nan")
        with self.assertRaises(ValueError):
            completed_bars(frame,datetime(2026,10,17,tzinfo=timezone.utc).date())

if __name__=="__main__":unittest.main()
