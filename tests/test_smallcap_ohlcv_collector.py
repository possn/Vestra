import importlib.util
import unittest
from datetime import datetime, timezone, date
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("collector",ROOT/"research/prebreakout/smallcap_ohlcv_collector.py")
mod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class FakeFrame:
    empty=False
    def iterrows(self):
        from datetime import timedelta
        start=datetime(2025,11,1,tzinfo=timezone.utc)
        for i in range(250):
            yield start+timedelta(days=i),{"Open":10,"High":11,"Low":9,"Close":10,"Volume":600_000}

class Ticker:
    fast_info={"currency":"USD"}

class Provider:
    def __init__(self):
        self.calls=[]
    def Ticker(self,ticker):
        self.calls.append(("currency",ticker))
        return Ticker()
    def download(self,ticker,**kwargs):
        self.calls.append(("download",ticker))
        return FakeFrame()

class SmallcapSessionContinuityTests(unittest.TestCase):
    def setUp(self):
        from scripts.nyse_arca_core_calendar import core_sessions
        from scripts.prebreakout_listing_class import POLICY
        self.now=datetime(2026,12,23,17,21,tzinfo=timezone.utc)
        self.identity={"ticker":"ULH","currency":"USD","quote_type":"EQUITY",
                       "name":"Universal Logistics Holdings","market_cap":500_000_000}
        self.sessions=core_sessions(date(2026,1,1),self.now.date())
        record={"policy":POLICY,"ticker":"ULH","exchange":"NMS",
                "security_name":"Universal Logistics Holdings, Inc. - Common Stock",
                "security_class":"directory_declares_common_stock","source":"nasdaqlisted.txt",
                "source_created_at":self.now.isoformat(),"source_sha256":"a"*64}
        class Directory:
            def lookup(self,ticker):return record if ticker=="ULH" else None
        self.directory=Directory()

    def frame(self,dates):
        class Frame:
            empty=False
            def iterrows(self):
                for d in dates:
                    yield datetime.combine(d,datetime.min.time(),timezone.utc),{
                        "Open":10,"High":11,"Low":9,"Close":10,"Volume":600_000}
        return Frame()

    def inspect(self,dates,identity=None):
        return mod.inspect("ULH",self.frame(dates),"USD",self.now,
            chart_identity=self.identity if identity is None else identity,
            listing_directory=self.directory)

    def test_numeric_history_missing_entire_latest_or_interior_session(self):
        self.assertEqual(self.sessions[-1],date(2026,12,22))
        complete=self.inspect(self.sessions)
        self.assertEqual(complete["status"],"evaluable_ohlcv")
        self.assertEqual(complete["chart_session_integrity"],"known_us_sessions_complete")
        for dates in (self.sessions[:-1],self.sessions[:-2]+self.sessions[-1:]):
            row=self.inspect(dates)
            self.assertEqual(row["status"],"known_us_sessions_incomplete")
            self.assertTrue(row["setup_blocked"])
            self.assertNotIn("verified_prebreakout_setup",row)
            self.assertNotIn("__closed_history",row)
        unknown=self.inspect(self.sessions[:-1],{**self.identity,"quote_type":"ETF"})
        self.assertEqual(unknown["chart_session_integrity"],"calendar_not_verified")

    def test_collect_vetoes_before_technical_engine_and_reports_reason(self):
        from unittest.mock import patch
        provider=Provider()
        with patch.object(provider,"download",return_value=self.frame(self.sessions[:-1])), \
             patch("scripts.refresh_prebreakout_scanner.scan_bars") as score:
            report=mod.collect([self.identity],provider,budget=1,checked_at=self.now,
                listing_directory=self.directory)
        score.assert_not_called()
        self.assertEqual(report["provider_attempt_status_counts"],{"known_us_sessions_incomplete":1})
        self.assertEqual(report["chart_session_integrity_counts"],{"known_us_sessions_incomplete":1})
        self.assertEqual(report["evaluable_ohlcv"],0)
        self.assertEqual(report["signals"],[])
        self.assertEqual(report["heartbeat_sma150_transition"]["rows"],[])

    def test_priority_recovery_replaces_only_a_complete_exact_listing_response(self):
        import pandas as pd
        from unittest.mock import patch
        raw=pd.DataFrame({"Open":10., "High":11., "Low":9., "Close":10.,
                          "Adj Close":10., "Volume":600000.},index=pd.to_datetime(self.sessions))
        old=self.frame(self.sessions[:-1])
        for venue, expected in (("NMS","evaluable_ohlcv"),("NYQ","known_us_sessions_incomplete")):
            with self.subTest(venue=venue):
                class Instrument:
                    fast_info={"currency":"USD"}
                    def history(self,**kwargs):
                        self.kwargs=kwargs
                        return raw
                    def get_history_metadata(self):
                        return {"symbol":"ULH","currency":"USD","instrumentType":"EQUITY","exchangeName":venue}
                instrument=Instrument()
                provider=Provider()
                with patch.object(provider,"Ticker",return_value=instrument), patch.object(provider,"download",return_value=old):
                    report=mod.collect([self.identity],provider,budget=1,checked_at=self.now,
                                       listing_directory=self.directory)
                row=report["observations"][0]
                self.assertEqual(row["status"],expected)
                trace=report["priority_chart_recheck_audit"]
                self.assertEqual(trace["attempted"],1)
                self.assertEqual(trace["verified"],int(venue=="NMS"))
                self.assertEqual(report["volume_recheck_audit"]["available_after_priority"],7)
                self.assertFalse(instrument.kwargs["auto_adjust"])
                if venue=="NMS":
                    self.assertEqual(row["last_session"],"2026-12-22")
                    self.assertEqual(row["priority_chart_recheck"]["replacement_scope"],"complete_new_response_no_mixed_bars")
                else:
                    self.assertEqual(row["priority_chart_recheck"]["result"],"identity_or_venue_conflict")

    def test_priority_recheck_cap_current_nasdaq_only_and_recent_failure_cooldown(self):
        proof=self.directory.lookup("ULH")
        names=[f"X{i}" for i in range(6)]
        rows=[{"ticker":t,"status":"known_us_sessions_incomplete"} for t in names]
        identity={t:{**self.identity,"ticker":t} for t in names}
        class Directory:
            def lookup(self,t):
                if t=="X5": return {**proof,"ticker":t,"source":"otherlisted.txt","exchange":"NYQ"}
                return {**proof,"ticker":t}
        prior={"observations":[{"ticker":"X0","priority_chart_recheck":{
            "original_status":"known_us_sessions_incomplete","attempted_at":self.now.isoformat()}}]}
        jobs=mod.select_priority_chart_rechecks(rows,identity,Directory(),self.now,prior)
        self.assertEqual([i for i,_ in jobs],[1,2,3,4])
        self.assertEqual(mod.select_priority_chart_rechecks(rows,identity,None,self.now,prior),[])

    def test_priority_reconstruction_proves_only_exact_endpoint_and_preserves_invalid_raw(self):
        import pandas as pd
        import math
        f=pd.DataFrame({"Open":[1.003,1.005],"High":[1.1,1.003],"Low":[1.003,.9],
                        "Close":[1.003,1.003],"Adj Close":[.616,.616],"Volume":[1.,1.]},
                       index=pd.to_datetime(["2026-12-21","2026-12-22"]))
        result,corr=mod.normalize_priority_chart(f)
        self.assertEqual(result["Low"].iloc[0],.616)
        self.assertEqual(result["Open"].iloc[0],.616)
        self.assertIn({"date":"2026-12-21","field":"low"},corr)
        self.assertIn({"date":"2026-12-21","field":"open"},corr)
        self.assertTrue(math.isnan(result["Open"].iloc[1]))
        self.assertEqual(f["Open"].iloc[0],1.003)

    def test_carried_old_setup_not_current_even_with_recent_check_timestamp(self):
        previous={"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1",
            "generated_at":self.now.isoformat(),"observations":[{
              "ticker":"ULH","status":"evaluable_ohlcv","last_session":"2026-12-21",
              "ohlcv_observed_at":self.now.isoformat(),
              "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION,
              "verified_prebreakout_setup":{"ticker":"ULH",
                "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION,
                "strict_base_lineage_revision":mod.STRICT_BASE_LINEAGE_REVISION}}]}
        current={"schema":previous["schema"],"universe_100m_2b_count":1,"observations":[]}
        merged=mod.merge_slots(current,previous,self.now,eligible_tickers=["ULH"],
             listing_directory=self.directory,identity_by_ticker={"ULH":self.identity})
        self.assertEqual(merged["signals"],[])
        self.assertEqual(merged["current_action_rows_excluded_missing_known_us_session"],1)
        self.assertEqual(merged["observations"][0]["last_session"],"2026-12-21")

class ResearchCollectorTests(unittest.TestCase):
    def test_heartbeat_pre_pivot_publishes_only_fresh_usd_below_general_floor(self):
        from unittest.mock import patch
        now=datetime(2026,7,12,tzinfo=timezone.utc)
        rows=[{"ticker":ticker,"quote_type":"EQUITY","name":ticker,"currency":currency,
               "market_cap":cap} for ticker,currency,cap in [
                   ("ELIG","USD",299_999_999),("HIGH","USD",300_000_000),
                   ("FX","CAD",200_000_000),("UNKWN",None,200_000_000)]]
        provider=Provider()
        with patch("scripts.prebreakout_recovery_setup.recovery_setup",
                   side_effect=lambda bars,*a,**kw: {
                       "setup_score":72,"last_session":bars[-1]["date"],
                       "base_reference_sessions":100,
                       "resistance":max(b["high"] for b in bars[-120:-20])}) as recover, \
             patch("scripts.prebreakout_recovery_setup.pre_pivot_demand",
                   return_value={"stage":"watch_before_breakout","probability":None}) as demand:
            report=mod.collect(rows,provider,budget=4,checked_at=now)
        recover.assert_called_once()
        demand.assert_called_once()
        self.assertEqual(len(recover.call_args.args[0]),250)
        self.assertEqual(demand.call_args.args[2],[])
        self.assertEqual(len(report["heartbeat_pre_pivot_watch"]),1)
        signal=report["heartbeat_pre_pivot_watch"][0]
        self.assertEqual(signal["ticker"],"ELIG")
        self.assertEqual(signal["verified_at"],report["generated_at"])
        self.assertEqual(signal["marketCapUSD"],299_999_999)
        self.assertEqual(signal["currencyVerified"],"USD")
        self.assertEqual(signal["usd_turnover20"],6_000_000)
        self.assertFalse(any("__heartbeat_pre_pivot_watch" in x for x in report["observations"]))
        self.assertEqual(report["signals"],[])
        next_report=mod.collect([],provider,budget=1,checked_at=now)
        self.assertEqual(mod.merge_slots(next_report,report,now)["heartbeat_pre_pivot_watch"],[])


    def test_heartbeat_reuses_long_history_without_changing_strict_coverage(self):
        from datetime import timedelta
        from unittest.mock import patch
        now=datetime(2026,7,12,tzinfo=timezone.utc)

        class LongFrame:
            empty=False
            def __init__(self,break_field=None):
                self.break_field=break_field
            def iterrows(self):
                for i in range(321):
                    bar={"Open":10,"High":11,"Low":9,"Close":10,"Volume":600_000}
                    if i==52 and self.break_field:
                        bar[self.break_field]=0
                    yield now-timedelta(days=321-i),bar

        for span in (200,220,240):
            with self.subTest(span=span), patch(
                "scripts.prebreakout_recovery_setup.recovery_setup",
                side_effect=lambda bars,*a,**kw: {
                    "setup_score":72,"last_session":bars[-1]["date"],
                    "base_reference_sessions":span,"resistance":11,
                } if len(bars)>=span+60 else None,
            ) as recover, patch(
                "scripts.prebreakout_recovery_setup.pre_pivot_demand",
                return_value={"stage":"watch_before_breakout","probability":None},
            ) as demand:
                unbroken=mod.inspect("ELIG",LongFrame(),"USD",now,heartbeat_cap=200_000_000)
                self.assertEqual(len(recover.call_args.args[0]),320)
                demand.assert_called_once()
                self.assertEqual(demand.call_args.args[2],[])
                self.assertTrue(unbroken.pop("__heartbeat_pre_pivot_watch"))
                for damaged in ("Volume","Low"):
                    interrupted=mod.inspect("ELIG",LongFrame(damaged),"USD",now,
                                            heartbeat_cap=200_000_000)
                    self.assertEqual(len(recover.call_args.args[0]),268)
                    interrupted.pop("__heartbeat_pre_pivot_watch")
                    self.assertEqual(unbroken,interrupted)

    def test_zero_volume_retry_budget_prefers_fewer_gaps_and_skips_identical_recent_checks(self):
        from datetime import timedelta
        now=datetime(2026,7,12,tzinfo=timezone.utc)
        rows=[{"ticker":ticker,"zero_volume_sessions":zeros,"closed_bars":closed,
               "bars":bars,"zero_volume_window_sha256":ticker}
              for ticker,zeros,closed,bars in (
                  ("DENSE",240,252,0),("ONE",1,252,26),("NEAR",3,252,177),
                  ("SHORT",1,219,218),("UNCHANGED",1,252,190),("REPRICE",2,252,20))]
        points=[(i,None,"USD") for i in range(len(rows))]
        prior={"observations":[{"ticker":ticker,"zero_volume_window_sha256":fingerprint,
                                 "volume_recheck_last_attempt_at":(now-timedelta(hours=4)).isoformat(),
                                 "volume_recheck_last_result":"zero_volume_unresolved"}
                               for ticker,fingerprint in [("UNCHANGED","UNCHANGED"),
                                                           ("REPRICE","old-fingerprint")]]}
        plan,skipped=mod.plan_zero_volume_rechecks(points,rows,prior,now,3)
        self.assertEqual([rows[i]["ticker"] for i,_,_ in plan],["ONE","REPRICE","NEAR"])
        self.assertEqual(skipped,{"retry_budget_exhausted":1,"too_few_observed_sessions":1,
                                  "unchanged_recently_rechecked_window":1})
        self.assertEqual(rows[4]["volume_recheck_last_attempt_at"],prior["observations"][0]["volume_recheck_last_attempt_at"])
        later,_=mod.plan_zero_volume_rechecks(points,rows,prior,now+timedelta(days=1),3)
        self.assertEqual(rows[later[0][0]]["ticker"],"UNCHANGED")

    def test_retry_recovery_requires_same_exact_provider_identity_and_preserves_input_evidence(self):
        class LastGapFrame(FakeFrame):
            def iterrows(self):
                for i,(stamp,row) in enumerate(super().iterrows()):
                    yield stamp,{**row,"Volume":0} if i==249 else row
        class RetryProvider(Provider):
            def Ticker(self,ticker):
                super().Ticker(ticker)
                class Instrument(Ticker):
                    def history(self,**kwargs):
                        return FakeFrame()
                    def get_history_metadata(self):
                        return {"symbol":("WRONG" if ticker=="B" else ticker),"currency":"USD"}
                return Instrument()
            def download(self,ticker,**kwargs):
                super().download(ticker,**kwargs)
                return FakeFrame() if ticker=="SPY" else LastGapFrame()
        rows=[{"ticker":ticker,"market_cap":200e6,"quote_type":"EQUITY"} for ticker in ("A","B")]
        report=mod.collect(rows,RetryProvider(),budget=2,checked_at=datetime(2026,7,12,tzinfo=timezone.utc))
        observed={row["ticker"]:row for row in report["observations"]}
        self.assertEqual(observed["A"]["status"],"evaluable_ohlcv")
        self.assertTrue(observed["A"]["volume_recheck_verified"])
        self.assertEqual(observed["A"]["zero_volume_sessions_in_original"],1)
        self.assertTrue(observed["A"]["zero_volume_window_sha256"])
        self.assertEqual(observed["B"]["status"],"zero_volume_interrupted_history")
        self.assertEqual(observed["B"]["volume_recheck_status"],"alternative_identity_or_quote_currency_conflict")
        self.assertEqual(report["volume_recheck_audit"]["attempted"],2)

    def test_isolated_close_collector_preserves_original_and_existing_retry_budget(self):
        try:
            import pandas as pd
        except ImportError:
            self.skipTest("pandas required for Small Caps collector frame roundtrip")
        now=datetime(2026,12,17,tzinfo=timezone.utc)
        dates=pd.bdate_range(end="2026-12-16",periods=280)
        full=pd.DataFrame({"Open":25.0,"High":25.1,"Low":24.9,
                           "Close":25.05,"Volume":400000.0},index=dates)
        eligible=full.copy()
        eligible.iloc[-1,eligible.columns.get_loc("Close")]=float("nan")
        pke=eligible.copy()
        pke.iloc[-1,pke.columns.get_loc("Open")]=25.20
        pke.iloc[-1,pke.columns.get_loc("High")]=25.09
        zero=full.copy()
        zero.iloc[-1,zero.columns.get_loc("Volume")]=0

        class CloseProvider:
            def __init__(self):
                self.history_calls=[]
            def Ticker(self,ticker):
                calls=self.history_calls
                class Instrument(Ticker):
                    def history(self,**kwargs):
                        calls.append(ticker)
                        return full.copy()
                    def get_history_metadata(self):
                        return {"symbol":("WRONG" if ticker=="CONFLICT" else ticker),
                                "currency":"USD","instrumentType":"EQUITY"}
                return Instrument()
            def download(self,ticker,**kwargs):
                if isinstance(ticker,list):
                    return pd.concat({t:self.download(t) for t in ticker},axis=1)
                return {"SPY":full,"PKE":pke}.get(
                    ticker,zero if ticker.startswith("VOL") else eligible)

        def rows(tickers):
            return [{"ticker":t,"market_cap":200e6,"quote_type":"EQUITY"} for t in tickers]

        for batch in (False,True):
            with self.subTest(batch=batch):
                provider=CloseProvider()
                report=mod.collect(rows(["AVO","CONFLICT","PKE","VOL0"]),provider,budget=4,
                                   checked_at=now,batch_prices=batch)
                results={row["ticker"]:row for row in report["observations"]}
                self.assertEqual(results["AVO"]["status"],"evaluable_ohlcv")
                self.assertEqual(results["AVO"]["isolated_close_recheck"]["close"],25.05)
                self.assertTrue(pd.isna(eligible["Close"].iloc[-1]))
                self.assertEqual(results["PKE"]["status"],"invalid_ohlcv")
                self.assertEqual(results["CONFLICT"]["status"],"invalid_ohlcv")
                self.assertEqual(provider.history_calls[0],"VOL0")
                self.assertNotIn("PKE",provider.history_calls)
                self.assertEqual(report["isolated_close_recheck_audit"]["attempted"],2)
                self.assertEqual(report["isolated_close_recheck_audit"]["verified"],1)

        provider=CloseProvider()
        exhausted=mod.collect(rows(["AVO",*(f"VOL{i}" for i in range(8))]),
                              provider,budget=9,checked_at=now)
        self.assertEqual(exhausted["volume_recheck_audit"]["attempted"],8)
        self.assertEqual(exhausted["isolated_close_recheck_audit"]["needed"],1)
        self.assertEqual(exhausted["isolated_close_recheck_audit"]["attempted"],0)
        self.assertNotIn("AVO",provider.history_calls)

    def test_known_non_usd_does_not_spend_slots_or_change_nominal_roster(self):
        class MixedProvider(Provider):
            def Ticker(self,ticker):
                self.calls.append(("currency",ticker))
                return type("Metadata",(),{"fast_info":{"currency":"USD" if ticker=="US" else None}})()
        provider=MixedProvider()
        rows=[
            {"ticker":ticker,"market_cap":200e6,"quote_type":"EQUITY","currency":currency}
            for ticker,currency in [("AAA.PA","EUR"),("AAA.L","GBp"),("AAA.TO","CAD"),
                                     ("US","USD"),("UNKNOWN.L",None),("UNRECOGNIZED","unverified")]
        ]
        report=mod.collect(rows,provider,slot=0,budget=3,
                           checked_at=datetime(2026,7,12,tzinfo=timezone.utc))
        self.assertEqual(report["universe_100m_2b_count"],6)
        self.assertEqual(report["provider_tickers_attempted"],3)
        self.assertEqual({ticker for action,ticker in provider.calls if action=="currency"},
                         {"US","UNKNOWN.L","UNRECOGNIZED"})
        self.assertEqual({ticker for action,ticker in provider.calls if action=="download"},{"SPY","US"})
        self.assertEqual(report["provider_attempt_status_counts"],
                         {"currency_not_verified_usd":2,"evaluable_ohlcv":1})
        self.assertEqual(report["quote_unit_allocation_audit"],{
            "nominal_cap_roster":6,"eligible_for_provider_attempt":3,
            "known_incompatible_quote_units":3,
            "by_incompatible_quote_unit":{"CAD":1,"EUR":1,"GBp":1},
            "fresh_attempts":3,"provider_usd_quote_gate_unchanged":True,
        })

    def test_volume_recheck_requires_same_sessions_prices_and_existing_volume(self):
        from datetime import timedelta
        now=datetime(2026,7,12,tzinfo=timezone.utc)
        class Frame:
            def __init__(self,zero=False,conflict=False,missing=False):
                self.zero=zero;self.conflict=conflict;self.missing=missing
            def iterrows(self):
                for i in range(250):
                    if self.missing and i==240:continue
                    yield now-timedelta(days=250-i),{
                        "Open":10,"High":11,"Low":9,
                        "Close":10.5 if self.conflict and i==240 else 10,
                        "Volume":0 if self.zero and i==240 else 600000}
        original=Frame(zero=True)
        self.assertEqual(mod.verify_zero_volume_recheck(original,Frame(),now),"verified")
        self.assertEqual(mod.verify_zero_volume_recheck(original,Frame(zero=True),now),"zero_volume_unresolved")
        self.assertEqual(mod.verify_zero_volume_recheck(original,Frame(conflict=True),now),"price_conflict")
        self.assertEqual(mod.verify_zero_volume_recheck(original,Frame(missing=True),now),"session_mismatch")

    def test_batch_symbol_isolation_without_optional_dependencies(self):
        class Columns:
            nlevels=2
            def get_level_values(self, level):
                return ["A"]
        class Part(FakeFrame):
            index=[0,249]
            @property
            def loc(self):
                return self
            def __getitem__(self, selection):
                return self
            def dropna(self, **kwargs):
                return self
        class Batch:
            columns=Columns()
            def __getitem__(self, ticker):
                if ticker!="A":
                    raise KeyError(ticker)
                return Part()
        class BatchProvider(Provider):
            def download(self,ticker,**kwargs):
                if isinstance(ticker,list):
                    self.calls.append(("batch",tuple(ticker)))
                    return Batch()
                self.calls.append(("download",ticker))
                return FakeFrame() if ticker=="SPY" else None
        provider=BatchProvider()
        rows=[{"ticker":x,"market_cap":200e6,"quote_type":"EQUITY"} for x in ("A","B")]
        report=mod.collect(rows,provider,slot=0,budget=2,
                           checked_at=datetime(2026,7,12,tzinfo=timezone.utc),batch_prices=True)
        observed={r["ticker"]:r for r in report["observations"]}
        self.assertEqual(observed["A"]["status"],"evaluable_ohlcv")
        self.assertEqual(observed["B"]["status"],"no_ohlcv")
        self.assertIn(("download","B"),provider.calls)
        self.assertNotIn(("download","A"),provider.calls)

    def test_batch_missing_symbol_falls_back_without_borrowing_peer_prices(self):
        try:
            import pandas as pd
        except ImportError:
            self.skipTest("Real DataFrame integration requires optional pandas; dependency-free batch contract still runs")
        from datetime import timedelta
        now=datetime(2026,7,12,tzinfo=timezone.utc)
        days=pd.date_range("2025-11-01",periods=250,tz="UTC")
        frame=pd.DataFrame({"Open":10.0,"High":11.0,"Low":9.0,"Close":10.0,"Volume":600000.0},index=days)
        class BatchProvider(Provider):
            def download(self,ticker,**kwargs):
                if isinstance(ticker,list):
                    self.calls.append(("batch",tuple(ticker)))
                    return pd.concat({"A":frame},axis=1)
                self.calls.append(("download",ticker))
                return frame if ticker=="SPY" else None
        provider=BatchProvider()
        rows=[{"ticker":x,"market_cap":200e6,"quote_type":"EQUITY"} for x in ("A","B")]
        report=mod.collect(rows,provider,slot=0,budget=2,checked_at=now,batch_prices=True)
        observed={r["ticker"]:r for r in report["observations"]}
        self.assertEqual(observed["A"]["status"],"evaluable_ohlcv")
        self.assertEqual(observed["B"]["status"],"no_ohlcv")
        self.assertIn(("download","B"),provider.calls)
        self.assertNotIn(("download","A"),provider.calls)

    def test_relative_strength_requires_exact_completed_session_alignment(self):
        from datetime import timedelta
        start=datetime(2026,9,1,tzinfo=timezone.utc)
        dates=[(start+timedelta(days=i)).date().isoformat() for i in range(21)]
        stock=[{"date":day,"close":100+i} for i,day in enumerate(dates)]
        spy={day:200+i for i,day in enumerate(dates)}
        self.assertEqual(mod.relative_strength_20(stock,spy),10.0)
        self.assertIsNone(mod.relative_strength_20(stock,{k:v for k,v in spy.items() if k!=dates[10]}))
        self.assertIsNone(mod.relative_strength_20(stock,{}))
        self.assertIsNone(mod.relative_strength_20(stock[:20],spy))

    def test_benchmark_excludes_unfinished_and_future_sessions(self):
        from datetime import timedelta
        class Frame:
            empty=False
            def iterrows(self):
                start=datetime(2026,10,1,tzinfo=timezone.utc)
                for i in range(25):
                    yield start+timedelta(days=i),{"Close":200+i}
        closes=mod.benchmark_closes(Frame(),datetime(2026,10,23,tzinfo=timezone.utc))
        self.assertEqual(len(closes),22)
        self.assertNotIn("2026-10-23",closes)

    def test_relative_strength_audit_counts_only_observed_values(self):
        rows=[{"status":"evaluable_ohlcv","technical_first_rejection":"moving_average_structure",
               "technical_evidence_shadow":{"status":"measured","relative_return_20_vs_spy_pct":2.5}},
              {"status":"evaluable_ohlcv","technical_first_rejection":"moving_average_structure",
               "technical_evidence_shadow":{"status":"measured","relative_return_20_vs_spy_pct":None}}]
        self.assertEqual(mod.technical_evidence_audit(rows)["relative_strength_observed_rows"],1)

    def test_feature_availability_is_measured_not_interpreted_as_probability(self):
        rows=[{"status":"evaluable_ohlcv",
               "technical_first_rejection":"moving_average_structure",
               "technical_evidence_shadow":{"status":"measured",
                   "atr14_to_atr60":.72,"volume9_to_prior40":None,
                   "return20_pct":4.2}},
              {"status":"evaluable_ohlcv",
               "technical_first_rejection":"below_1m_usd_turnover",
               "technical_evidence_shadow":{"status":"measured",
                   "atr14_to_atr60":.5,"volume9_to_prior40":.6}}]
        report=mod.technical_evidence_audit(rows)
        self.assertEqual(report["eligible_rows"],1)
        self.assertEqual(report["measured_rows"],1)
        self.assertEqual(report["available_by_metric"]["volume9_to_prior40"],0)
        self.assertEqual(report["atr_contraction_below_0_8"],1)
        self.assertEqual(report["volume_dry_below_0_8"],0)
        self.assertTrue(report["not_independent_predictive_validation_or_signal"])

    def test_swing_geometry_is_diagnostic_and_does_not_promote_a_rejected_setup(self):
        rows=[{"ticker":"OBS","status":"evaluable_ohlcv",
               "technical_first_rejection":"moving_average_structure",
               "technical_swing_geometry_shadow":{"status":"measured",
                    "legs_found":3,"sequential_contraction_pass":True,
                    "base_width_pass":True,"all_geometry_pass":True},
               "verified_prebreakout_setup":None},
              {"ticker":"ILLIQ","status":"evaluable_ohlcv",
               "technical_first_rejection":"below_1m_usd_turnover",
               "technical_swing_geometry_shadow":{"status":"measured",
                    "all_geometry_pass":True}}]
        report=mod.swing_geometry_audit(rows)
        self.assertEqual(report["measured_rows"],1)
        self.assertEqual(report["all_geometry_pass"],1)
        self.assertTrue(report["research_only_no_signal_promotion_or_performance_claim"])
        self.assertIsNone(rows[0]["verified_prebreakout_setup"])
        watch=mod.swing_watch_observations([{
            **rows[0],"last_session":"2026-11-18",
            "average_dollar_volume_20_usd":2_000_000,
            "technical_swing_geometry_shadow":{
                **rows[0]["technical_swing_geometry_shadow"],
                "leg_depths_pct":[17.0,12.0,7.0],
                "base_width_pct":18.0,"distance_to_resistance_pct":2.0}}])
        self.assertEqual([w["ticker"] for w in watch],["OBS"])
        self.assertEqual(watch[0]["status"],"swing_geometry_research_not_signal")

    def test_unseen_cohort_cannot_starve_continuous_and_phase_backfill(self):
        now=datetime(2026,11,17,12,tzinfo=timezone.utc)
        stamp=now.isoformat()
        complete={"prior_width_pct":30.0,"base_width_pct":18.0,
                  "w1_pct":12.0,"w2_pct":10.0,"w3_pct":8.0}
        previous={"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1",
                  "observations":[
                      {"ticker":"LEG1","status":"evaluable_ohlcv","observation_checked_at":stamp,
                       "average_dollar_volume_20_usd":2_000_000,
                       "technical_geometry_shadow":{"both_pass":False}},
                      {"ticker":"LEG2","status":"evaluable_ohlcv","observation_checked_at":stamp,
                       "average_dollar_volume_20_usd":2_000_000,
                       "technical_geometry_shadow":{"both_pass":False}},
                      {"ticker":"PHASE","status":"evaluable_ohlcv","observation_checked_at":stamp,
                       "average_dollar_volume_20_usd":2_000_000,
                       "technical_geometry_shadow":complete}]}
        names=[f"NEW{i}" for i in range(10)]+["LEG1","LEG2","PHASE"]
        selected=mod.pick_research_tickers(names,0,6,previous,now)
        self.assertEqual(len(selected),6)
        self.assertEqual(len([t for t in selected if t.startswith("NEW")]),4)
        self.assertEqual(set(selected)&{"LEG1","LEG2","PHASE"},{"LEG1","LEG2"})

    def test_phase_research_cannot_create_verified_signal(self):
        p={"base_width_pass_count":5,"contractions_pass_count":4,
           "both_pass_count":2,"canonical_both_pass":False}
        rows=[{"status":"evaluable_ohlcv","technical_geometry_phase_shadow":p},
              {"status":"evaluable_ohlcv","technical_geometry_phase_shadow":{
                  **p,"both_pass_count":4,"canonical_both_pass":True}}]
        audit=mod.phase_robustness_audit(rows)
        self.assertEqual(audit["measured_rows"],2)
        self.assertEqual(audit["canonical_both_pass"],1)
        self.assertEqual(audit["alternate_phase_only_both_pass"],1)
        self.assertEqual(audit["multi_phase_both_pass"],1)
        self.assertTrue(audit["not_eligibility_or_backtest"])

    def test_partial_geometry_watch_is_not_promoted_to_signal(self):
        now=datetime(2026,11,17,tzinfo=timezone.utc)
        measure={"prior_width_pct":30.0,"base_width_pct":19.0,
                 "w1_pct":12.0,"w2_pct":14.0,"w3_pct":11.0,
                 "base_width_pass":True,"contractions_pass":False}
        def row(ticker,geometry=measure,turnover=2_000_000,day="2026-11-16"):
            return {"ticker":ticker,"status":"evaluable_ohlcv",
                    "average_dollar_volume_20_usd":turnover,
                    "last_session":day,"technical_geometry_shadow":geometry,
                    "technical_first_rejection":"sequential_vcp_contractions"}
        rows=[row("WATCH"),row("ILLQ",turnover=100_000),
              row("STALE",day="2026-10-01"),
              row("OLD",geometry={"base_width_pass":True,"contractions_pass":False}),
              row("BOTH",geometry={**measure,"contractions_pass":True})]
        watch=mod.geometry_watch_observations(rows,now)
        self.assertEqual([r["ticker"] for r in watch],["WATCH"])
        self.assertEqual(watch[0]["status"],"partial_geometry_observation_not_signal")
        self.assertNotIn("score",watch[0])
        self.assertNotIn("verified_prebreakout_setup",watch[0])

    def test_old_corrupt_bar_outside_technical_window_does_not_block(self):
        from datetime import timedelta
        now=datetime(2026,11,17,tzinfo=timezone.utc)
        class ExtendedFrame:
            empty=False
            def __init__(self,bad_recent=False):self.bad_recent=bad_recent
            def iterrows(self):
                for i in range(300):
                    close=None if i==(298 if self.bad_recent else 0) else 10
                    yield now-timedelta(days=300-i),{
                        "Open":10,"High":11,"Low":9,"Close":close,"Volume":600_000}
        old=mod.inspect("TEST",ExtendedFrame(),"USD",now)
        recent=mod.inspect("TEST",ExtendedFrame(True),"USD",now)
        self.assertEqual(old["status"],"evaluable_ohlcv")
        self.assertEqual(recent["status"],"invalid_ohlcv")

    def test_legacy_geometry_is_rechecked_after_coverage_without_starving_it(self):
        from datetime import timedelta
        now=datetime(2026,11,15,12,tzinfo=timezone.utc)
        stamp=(now-timedelta(hours=2)).isoformat()
        def observed(ticker,status="evaluable_ohlcv",**other):
            return {"ticker":ticker,"status":status,"observation_checked_at":stamp,**other}
        prior={"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1",
               "generated_at":now.isoformat(),"observations":[
                   observed("A",technical_geometry_shadow={"both_pass":False}),
                   observed("B",average_dollar_volume_20_usd=1_800_000),
                   observed("C",technical_first_rejection="below_1m_usd_turnover",
                            average_dollar_volume_20_usd=400_000),
                   observed("D","provider_error")]}
        names=["A","B","C","D","E"]
        self.assertEqual(mod.pick_research_tickers(names,0,5,prior,now),
                         ["E","A","B","D","C"])
        self.assertEqual(mod.pick_research_tickers(names,0,2,prior,now),["E","A"])
        # Recently failed provider requests wait before another attempt;
        # missing geometry is prioritized during that cooling-off window.
        prior["observations"].append(observed("E",technical_geometry_shadow={"both_pass":False}))
        self.assertEqual(mod.pick_research_tickers(names,0,3,prior,now),["A","B","E"])

    def test_legacy_boolean_geometry_is_prioritized_for_quantitative_backfill(self):
        from datetime import timedelta
        now=datetime(2026,11,16,12,tzinfo=timezone.utc)
        stamp=(now-timedelta(hours=2)).isoformat()
        measured={"prior_width_pct":35.0,"base_width_pct":20.0,
                  "w1_pct":15.0,"w2_pct":10.0,"w3_pct":5.0,"both_pass":False}
        previous={"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1",
                  "observations":[
                      {"ticker":"FULL","status":"evaluable_ohlcv","observation_checked_at":stamp,
                       "average_dollar_volume_20_usd":2_000_000,"technical_geometry_shadow":measured},
                      {"ticker":"LEGACY","status":"evaluable_ohlcv","observation_checked_at":stamp,
                       "average_dollar_volume_20_usd":2_000_000,
                       "technical_geometry_shadow":{"base_width_pass":False,"both_pass":False}},
                      {"ticker":"ILLIQUID","status":"evaluable_ohlcv","observation_checked_at":stamp,
                       "average_dollar_volume_20_usd":100_000,
                       "technical_first_rejection":"below_1m_usd_turnover"}]}
        self.assertEqual(mod.pick_research_tickers(
            ["FULL","LEGACY","ILLIQUID"],0,3,previous,now),
            ["LEGACY","FULL","ILLIQUID"])

    def test_due_accumulation_followup_has_bounded_lane(self):
        from datetime import timedelta
        now=datetime(2026,12,1,12,tzinfo=timezone.utc)
        names=[f"NEW{i}" for i in range(10)]+["DUE","RECENT","FUTURE","DONE"]
        prior={"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1",
            "generated_at":now.isoformat(),
            "observations":[{"ticker":t,"status":"evaluable_ohlcv",
                "observation_checked_at":(now-timedelta(hours=30 if t=="DUE" else 2)).isoformat(),
                "average_dollar_volume_20_usd":2_000_000,
                "last_adjusted_close":10.0,
                "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION,
                "technical_geometry_shadow":{k:10.0 for k in ("prior_width_pct","base_width_pct","w1_pct","w2_pct","w3_pct")},
                "technical_geometry_phase_shadow":{"both_pass_count":0}}
                for t in names[-4:]],
            "incremental_atr_episodes":[
                {"ticker":"DUE","anchor_session":"2026-11-20","outcomes":{}},
                {"ticker":"RECENT","anchor_session":"2026-11-20","outcomes":{}},
                {"ticker":"FUTURE","anchor_session":"2026-12-02","outcomes":{}},
                {"ticker":"DONE","anchor_session":"2026-09-01","outcomes":{"5":{},"10":{},"20":{},"60":{}}}]}
        chosen=mod.pick_research_tickers(names,0,8,prior,now)
        self.assertEqual(len(chosen),8)
        self.assertIn("DUE",chosen)
        self.assertEqual(sum(t.startswith("NEW") for t in chosen),7)
        self.assertNotIn("RECENT",chosen)
        self.assertNotIn("FUTURE",chosen)
        self.assertNotIn("DONE",chosen)

    def test_universe_churn_requires_exact_prior_roster_not_only_hash(self):
        current={"universe_tickers":["A","B","C"]}
        prior={"universe_tickers_sha256":"hash_only","universe_100m_500m_count":2}
        unavailable=mod.cohort_churn_audit(current,prior,[])
        self.assertEqual(unavailable["status"],"previous_exact_membership_unavailable")
        self.assertIsNone(unavailable["added"])
        self.assertIsNone(unavailable["removed"])

    def test_cohort_turnover_and_current_observation_reconcile(self):
        current={"universe_tickers":["A","B","C","D"]}
        prior={"universe_tickers":["A","C","X"]}
        rows=[{"ticker":"A","status":"evaluable_ohlcv"},
              {"ticker":"B","status":"no_ohlcv"},
              {"ticker":"C","status":"evaluable_ohlcv"}]
        audit=mod.cohort_churn_audit(current,prior,rows)
        self.assertEqual(audit,{"status":"exact_roster_compared",
            "added":2,"removed":1,"retained":2,"newly_added_evaluable":0,
            "retained_evaluable":2,"newly_added_unobserved":1,
            "not_market_cap_point_in_time_history":True})
        self.assertEqual(audit["added"]+audit["retained"],len(current["universe_tickers"]))

    def test_geometry_shadow_counts_ma_rejected_without_promoting_setups(self):
        rows=[{"status":"evaluable_ohlcv","technical_first_rejection":"moving_average_structure",
               "technical_geometry_shadow":{"base_width_pass":True,"contractions_pass":True,
                                            "both_pass":True}},
              {"status":"evaluable_ohlcv","technical_first_rejection":"base_width",
               "technical_geometry_shadow":{"base_width_pass":False,"contractions_pass":True,
                                            "both_pass":False}},
              {"status":"evaluable_ohlcv","technical_first_rejection":"below_1m_usd_turnover"},
              {"status":"evaluable_ohlcv","technical_first_rejection":"not_recorded_legacy"}]
        self.assertEqual(mod.independent_geometry_audit(rows),{
            "scope":"evaluable_liquid_series_including_ma_rejections",
            "liquid_evaluable_rows":3,"geometry_diagnosed_rows":2,
            "continuous_geometry_measurement_rows":0,
            "legacy_boolean_only_geometry_rows":2,
            "base_width_pass":1,"contractions_pass":2,"both_pass":1,
            "not_eligibility_or_success_probability":True})

    def test_collector_never_turns_shadow_geometry_into_signal(self):
        rows=[{"ticker":"A","market_cap":150e6,"quote_type":"EQUITY"}]
        report=mod.collect(rows,Provider(),slot=0,budget=1,
                           checked_at=datetime(2026,7,10,tzinfo=timezone.utc))
        self.assertEqual(report["validated_prebreakout_setups"],0)
        self.assertEqual(report["independent_geometry_audit"]["geometry_diagnosed_rows"],1)
        self.assertEqual(report["independent_geometry_audit"]["both_pass"],0)
        self.assertIsInstance(report["observations"][0]["technical_geometry_shadow"],dict)

    def test_overlapping_ma_rejections_remain_nonexclusive(self):
        sample=[{"status":"evaluable_ohlcv","technical_first_rejection":"moving_average_structure",
                 "technical_failed_ma_checks":["price_above_ma50","ma50_rising_10"]},
                {"status":"evaluable_ohlcv","technical_first_rejection":"moving_average_structure",
                 "technical_failed_ma_checks":["ma50_rising_10"]},
                {"status":"evaluable_ohlcv","technical_first_rejection":"base_width"}]
        self.assertEqual(mod.technical_structure_audit(sample),{
            "ma_rejected_rows":2,"diagnosed_ma_rejected_rows":2,
            "nonexclusive_failed_check_counts":{"ma50_rising_10":2,"price_above_ma50":1},
            "not_independent_pass_rates":True})

    def test_technical_rejections_reconcile_with_evaluable_observations(self):
        rows=[{"ticker":"A","market_cap":150e6,"quote_type":"EQUITY"},
              {"ticker":"B","market_cap":200e6,"quote_type":"EQUITY"}]
        report=mod.collect(rows,Provider(),slot=0,budget=2,
                           checked_at=datetime(2026,7,10,tzinfo=timezone.utc))
        self.assertEqual(sum(report["technical_first_rejection_counts"].values()),
                         report["evaluable_ohlcv"])
        self.assertTrue(all("technical_first_rejection" in row
                            for row in report["observations"]
                            if row["status"]=="evaluable_ohlcv"))

    def test_workflow_default_budget_matches_bounded_collector_capacity(self):
        workflow=(ROOT/".github/workflows/smallcap-prebreakout-research.yml").read_text(encoding="utf-8")
        self.assertEqual(mod.MAX_PER_RUN,96)
        self.assertIn("default: '96'",workflow)
        self.assertIn("github.event.inputs.budget || '96'",workflow)

    def test_weekend_slots_preserve_bounded_budget_and_rolling_coverage(self):
        # A Friday-close daily history remains observable on the weekend;
        # All slots use the 96-name budget; this is capacity, not coverage.
        workflow=(ROOT/".github/workflows/smallcap-prebreakout-research.yml").read_text(encoding="utf-8")
        self.assertIn("cron: '23 0,4,8,12,16,20 * * *'",workflow)
        self.assertIn('MAX_PER_RUN=96', (ROOT/"research/prebreakout/smallcap_ohlcv_collector.py").read_text())
        self.assertIn("--budget \"$BUDGET\"",workflow)

    def test_redundant_market_triggers_skip_fresh_collection(self):
        workflow=(ROOT/".github/workflows/smallcap-prebreakout-research.yml").read_text(encoding="utf-8")
        self.assertIn(
            'workflows: ["Update market data", "Recover missing canonical market publication", "Refresh prebreakout scanner"]',
            workflow,
        )
        self.assertIn("github.event.workflow_run.conclusion == 'success'",workflow)
        self.assertIn("github.event.workflow_run.head_branch == 'main'",workflow)
        self.assertIn("python scripts/smallcap_collection_due.py",workflow)
        helper=(ROOT/"scripts/smallcap_collection_due.py").read_text(encoding="utf-8")
        self.assertIn("timedelta(hours=3, minutes=30)",helper)
        self.assertIn("steps.collection_due.outputs.collect == 'true'",workflow)


    def test_reviewed_successor_uses_one_current_listing_slot(self):
        old={"ticker":"BITF","name":"Keel Infrastructure Corp.","quote_type":"EQUITY",
             "region":"United States","currency":"USD","market_cap":772_354_880}
        active={**old,"ticker":"KEEL","market_cap":40_000_000}
        now=datetime(2026,12,13,17,48,tzinfo=timezone.utc)
        self.assertEqual(mod.current_listing_rows([old],date(2026,4,6)),[old])
        self.assertEqual(mod.current_listing_rows([old,active],now.date()),[active])
        unknown={**old,"name":"Bitfarms Ltd."}
        self.assertEqual(mod.current_listing_rows([unknown],now.date()),[unknown])
        self.assertEqual(mod.current_listing_rows([old,unknown],now.date()),[old,unknown])
        provider=Provider()
        mid={**old,"ticker":"D","name":"Unaffiliated D"}
        report=mod.collect([old,mid],provider,slot=0,budget=1,checked_at=now)
        self.assertEqual(report["universe_tickers"],["D","KEEL"])
        self.assertEqual(report["provider_tickers_attempted"],1)
        self.assertEqual([x["ticker"] for x in report["observations"]],["KEEL"])
        self.assertEqual(report["observations"][0]["status"],"insufficient_ohlcv")
        self.assertEqual(report["observations"][0]["verified_listing_start_session"],"2026-04-06")
        self.assertLess(report["observations"][0]["bars"],mod.MIN_BARS)
        self.assertEqual(report["signals"],[])
        self.assertEqual(report["geometry_watch_observations"],[])
        self.assertEqual([r for r in provider.calls if r[0]=="currency"],[("currency","KEEL")])
        self.assertNotIn(("download","BITF"),provider.calls)
        self.assertIn(("download","KEEL"),provider.calls)

    def test_psql_starts_at_combined_operating_company_listing(self):
        row={"ticker":"PSQL","name":"Pasqal Holding SA","quote_type":"EQUITY",
             "region":"United States","currency":"USD","market_cap":687_831_552}
        provider=Provider()
        as_of=datetime(2026,12,13,20,46,tzinfo=timezone.utc)

        class JoinedHistory:
            empty=False
            def iterrows(self):
                from datetime import timedelta
                for offset in range(250):
                    stamp=datetime(2026,4,1,tzinfo=timezone.utc)+timedelta(days=offset)
                    yield stamp,{"Open":10,"High":11,"Low":9,"Close":10,
                                 "Volume":0 if offset==4 else 600_000}

        provider.download=lambda *args,**kw: JoinedHistory()
        report=mod.collect([row],provider,budget=1,checked_at=as_of)
        found=report["observations"][0]
        self.assertEqual(found["status"],"insufficient_ohlcv")
        self.assertEqual(found["verified_listing_start_session"],"2026-08-28")
        self.assertEqual(found["bars"],101)
        self.assertEqual(found["zero_volume_sessions"],0)
        self.assertEqual(report["signals"],[])
        self.assertEqual(report["geometry_watch_observations"],[])
        self.assertIsNone(mod.current_listing_start("PSQL",{**row,"name":"Unrelated Issuer"}))
        self.assertIsNone(mod.current_listing_start("PSQLW",row))

    def test_retired_omh_does_not_consume_a_live_smallcap_slot(self):
        retired={"ticker":"OMH","name":"Ohmyhome Limited","quote_type":"EQUITY",
                 "region":"United States","currency":"USD","market_cap":144_494_480}
        successor={**retired,"ticker":"OMSW","name":"Ohmyswift Limited","market_cap":63_238_416}
        other={**retired,"ticker":"OTHER","name":"Other"}
        provider=Provider()
        self.assertEqual(mod.cohort([retired,successor,other],as_of=date(2026,12,8)),["OMH","OTHER"])
        self.assertEqual(mod.cohort([{**retired,"name":"Unrelated Issuer"}],
                                    as_of=date(2026,12,12)),["OMH"])
        self.assertEqual(mod.cohort([{**retired,"region":"Canada"}],
                                    as_of=date(2026,12,12)),["OMH"])
        report=mod.collect([retired,successor,other],provider,slot=0,budget=1,
                           checked_at=datetime(2026,12,12,16,27,tzinfo=timezone.utc))
        self.assertEqual(report["universe_tickers"],["OTHER"])
        self.assertEqual(report["provider_tickers_attempted"],1)
        self.assertNotIn(("currency","OMH"),provider.calls)
        self.assertNotIn(("currency","OMSW"),provider.calls)
        self.assertIn(("download","OTHER"),provider.calls)

    def test_cohort_excludes_live_floor_and_non_equities(self):
        rows=[{"ticker":"A","market_cap":120e6,"quote_type":"EQUITY"},
              {"ticker":"B","market_cap":499e6,"quote_type":"EQUITY"},
              {"ticker":"C","market_cap":500e6,"quote_type":"EQUITY"},
              {"ticker":"ETF","market_cap":200e6,"quote_type":"ETF"}]
        self.assertEqual(mod.cohort(rows),["A","B","C"])
        expanded=mod.collect(rows,Provider(),slot=0,budget=3,
                             checked_at=datetime(2026,7,10,tzinfo=timezone.utc))
        self.assertEqual(expanded["universe_100m_2b_count"],3)
        self.assertEqual(expanded["universe_100m_500m_count"],2)
        self.assertEqual(expanded["universe_cap_range_usd"],[100_000_000,2_000_000_000])
    def test_confirmed_funds_require_exact_current_identity_and_do_not_spend_ohlcv_budget(self):
        ec={"ticker":"ECAT","name":"BlackRock ESG Capital Allocation Term Trust",
            "market_cap":180e6,"quote_type":"EQUITY","currency":"USD"}
        vcx={"ticker":"VCX","name":"Fundrise Growth Tech Fund, LLC",
             "market_cap":200e6,"quote_type":"EQUITY","currency":"USD"}
        ordinary={"ticker":"OPCO","name":"Operating Fund Services",
                  "market_cap":200e6,"quote_type":"EQUITY","currency":"USD"}
        day=date(2026,12,10)
        self.assertEqual(mod.cohort([ec,vcx,ordinary],as_of=day),["OPCO"])
        self.assertEqual(mod.cohort([{**vcx,"name":"Venture Copper Exploration"},ordinary],as_of=day),
                         ["OPCO","VCX"])
        self.assertEqual(mod.cohort([ec],as_of=date(2026,12,9)),["ECAT"])
        self.assertEqual(mod.cohort([ec],as_of=date(2027,3,10)),["ECAT"])
        provider=Provider()
        collected=mod.collect([ec,vcx,ordinary],provider,slot=0,budget=2,
                              checked_at=datetime(2026,12,10,tzinfo=timezone.utc))
        self.assertEqual(collected["universe_tickers"],["OPCO"])
        self.assertEqual([x["ticker"] for x in collected["observations"]],["OPCO"])
        self.assertFalse({"ECAT","VCX"} & {t for _,t in provider.calls})

    def test_preferred_issue_does_not_consume_a_research_request(self):
        rows=[{"ticker":"CHMI-PB","market_cap":227_134_080,"quote_type":"PREFERRED","currency":"USD"},
              {"ticker":"SAFE","market_cap":150e6,"quote_type":"EQUITY","currency":"USD"},
              {"ticker":"UNKNOWN","market_cap":150e6,"currency":"USD"}]
        provider=Provider()
        report=mod.collect(rows,provider,slot=0,budget=2,
                           checked_at=datetime(2026,12,10,tzinfo=timezone.utc))
        self.assertEqual(report["universe_tickers"],["SAFE"])
        self.assertEqual(report["provider_tickers_attempted"],1)
        self.assertNotIn("CHMI-PB",[ticker for _,ticker in provider.calls])
        self.assertNotIn("UNKNOWN",[ticker for _,ticker in provider.calls])

    def test_duplicate_symbol_is_excluded_regardless_of_row_order(self):
        # A ticker alone is not issuer identity across multiple index rows.
        eligible={"ticker":"DUPE", "market_cap":150e6, "quote_type":"EQUITY"}
        outside={"ticker":"dupe", "market_cap":800e6, "quote_type":"EQUITY"}
        other_type={"ticker":"dupe", "market_cap":200e6, "quote_type":"ETF"}
        safe={"ticker":"SAFE", "market_cap":180e6, "quote_type":"EQUITY"}
        for collision in (outside, other_type, eligible):
            for items in ([eligible,collision,safe],
                          [safe,collision,eligible]):
                with self.subTest(collision=collision["quote_type"],
                                  reversed=items[0] is safe):
                    self.assertEqual(mod.cohort(items), ["SAFE"])
                    provider=Provider()
                    report=mod.collect(items, provider, slot=0, budget=3,
                                       checked_at=datetime(2026,7,10,tzinfo=timezone.utc))
                    self.assertEqual(report["universe_100m_500m_count"],1)
                    self.assertEqual([x["ticker"] for x in report["observations"]],["SAFE"])
                    self.assertNotIn("DUPE", [t for _,t in provider.calls])

    def test_three_way_duplicate_symbol_remains_excluded(self):
        rows=[{"ticker":"DUP3","market_cap":150e6,"quote_type":"EQUITY"}
              for _ in range(3)]
        rows.append({"ticker":"SAFE","market_cap":180e6,
                     "quote_type":"EQUITY"})
        self.assertEqual(mod.cohort(rows),["SAFE"])

    def test_universe_fingerprint_is_stable_and_changes_with_eligible_members(self):
        import hashlib
        def row(t, cap=150e6):
            return {"ticker": t, "market_cap": cap, "quote_type": "EQUITY"}
        now = datetime(2026, 7, 10, tzinfo=timezone.utc)
        first = mod.collect([row("B"), row("A")], Provider(), slot=0, budget=1, checked_at=now)
        reordered = mod.collect([row("A"), row("B")], Provider(), slot=0, budget=1, checked_at=now)
        changed = mod.collect([row("A"), row("C")], Provider(), slot=0, budget=1, checked_at=now)
        self.assertEqual(first["universe_tickers_sha256"],
                         hashlib.sha256(bytes([65, 10, 66])).hexdigest())
        self.assertEqual(first["universe_tickers_sha256"], reordered["universe_tickers_sha256"])
        self.assertNotEqual(first["universe_tickers_sha256"], changed["universe_tickers_sha256"])
        self.assertNotIn("universe_source_index_sha256", first)

    def test_bounded_rotation_real_ohlcv_not_signals(self):
        rows=[{"ticker":t,"market_cap":150e6,"quote_type":"EQUITY"} for t in ("A","B","C")]
        p=Provider()
        result=mod.collect(rows,p,slot=1,budget=2,
                           checked_at=datetime(2026,7,10,tzinfo=timezone.utc))
        self.assertEqual([x["ticker"] for x in result["observations"]],["C","A"])
        self.assertEqual(result["evaluable_ohlcv"],2)
        self.assertEqual(result["not_observed"],1)
        self.assertTrue(result["not_breakout_candidates"])
        self.assertTrue(all(x["liquidity_5m_usd_verified"] for x in result["observations"]))
        self.assertEqual(len([c for c in p.calls if c[0]=="download"]),3)
        self.assertEqual(len([c for c in p.calls if c==("download","SPY")]),1)
    def test_fresh_provider_attempt_outcomes_are_reported_separately_from_rolling_coverage(self):
        class MixedProvider(Provider):
            def Ticker(self, ticker):
                if ticker == "B":
                    raise TimeoutError("simulated transient provider outage")
                if ticker == "C":
                    return type("T", (), {"fast_info": {"currency": None}})()
                return super().Ticker(ticker)
        rows = [{"ticker": x, "market_cap": 150e6, "quote_type": "EQUITY"}
                for x in ("A", "B", "C")]
        report = mod.collect(rows, MixedProvider(), slot=0, budget=3,
                             checked_at=datetime(2026, 7, 10, tzinfo=timezone.utc))
        self.assertEqual(report["provider_tickers_attempted"], 3)
        self.assertEqual(report["provider_attempt_status_counts"], {
            "currency_not_verified_usd": 1, "evaluable_ohlcv": 1, "provider_error": 1})
        self.assertEqual(report["provider_error_type_counts"], {"TimeoutError": 1})
        self.assertEqual(sum(report["provider_attempt_status_counts"].values()), 3)
        self.assertNotIn("simulated transient provider outage", str(report))

    def test_unobserved_current_cohort_names_are_prioritized(self):
        from datetime import timedelta
        now=datetime(2026,11,9,6,tzinfo=timezone.utc)
        names=["A","B","C","D","E"]
        old={"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1",
             "generated_at":(now-timedelta(hours=2)).isoformat(),
             "observations":[
               {"ticker":"A","observation_checked_at":(now-timedelta(hours=2)).isoformat()},
               {"ticker":"B","observation_checked_at":(now-timedelta(hours=3)).isoformat()},
               {"ticker":"E","observation_checked_at":(now-timedelta(hours=6)).isoformat()}]}
        selected=mod.pick_research_tickers(names,slot=0,budget=2,previous=old,checked_at=now)
        self.assertEqual(selected,["C","D"])
        # Second slot picks the remaining unobserved ticker, not blindly A/B.
        old["observations"].extend({"ticker":t,"observation_checked_at":now.isoformat()}
                                    for t in selected)
        self.assertEqual(mod.pick_research_tickers(names,slot=1,budget=2,
                           previous=old,checked_at=now),["E","B"])

    def test_failed_provider_observations_retry_after_unseen_before_valid_refresh(self):
        from datetime import timedelta
        now=datetime(2026,11,9,12,tzinfo=timezone.utc)
        def record(ticker,status,age_hours):
            return {"ticker":ticker,"status":status,
                    "observation_checked_at":(now-timedelta(hours=age_hours)).isoformat()}
        previous={"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1",
                  "generated_at":now.isoformat(),
                  "observations":[
                      record("A","evaluable_ohlcv",10),
                      record("B","provider_error",2),
                      record("C","insufficient_ohlcv",3),
                      record("D","evaluable_ohlcv",20)]}
        names=["A","B","C","D","E","F"]
        self.assertEqual(mod.pick_research_tickers(names,0,2,previous,now),["E","F"])
        self.assertEqual(mod.pick_research_tickers(names,0,4,previous,now),["E","F","D","A"])
        self.assertEqual(mod.pick_research_tickers(names,0,6,previous,now),
                         ["E","F","D","A","C","B"])
        # A legacy record without status retains the old observed priority.
        previous["observations"].append({"ticker":"F",
            "observation_checked_at":now.isoformat()})
        self.assertEqual(mod.pick_research_tickers(names,0,2,previous,now),["E","D"])

    def test_stale_outside_cohort_and_future_dates_do_not_block_new_coverage(self):
        from datetime import timedelta
        now=datetime(2026,11,9,6,tzinfo=timezone.utc)
        old={"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1",
             "generated_at":now.isoformat(),"observations":[
                {"ticker":"A","observation_checked_at":(now-timedelta(hours=97)).isoformat()},
                {"ticker":"B","observation_checked_at":(now+timedelta(hours=1)).isoformat()},
                {"ticker":"Z","observation_checked_at":now.isoformat()}]}
        self.assertEqual(mod.pick_research_tickers(["A","B","C"],0,3,old,now),
                         ["A","B","C"])
        self.assertEqual(mod.pick_research_tickers(["A","B","C"],0,2,old,now),
                         ["A","B"])
        old["observations"]=[{"ticker":"A","observation_checked_at":now.isoformat()},
                             {"ticker":"B","observation_checked_at":
                              (now-timedelta(hours=2)).isoformat()},
                             {"ticker":"C","observation_checked_at":
                              (now-timedelta(hours=1)).isoformat()}]
        self.assertEqual(mod.pick_research_tickers(["A","B","C"],0,2,old,now),
                         ["B","C"])

    def test_expiring_valid_history_precedes_due_failed_retry(self):
        from datetime import timedelta
        now=datetime(2026,12,4,12,tzinfo=timezone.utc)
        def record(ticker,status,age):
            return {"ticker":ticker,"status":status,
                    "observation_checked_at":(now-timedelta(hours=age)).isoformat(),
                    "average_dollar_volume_20_usd":500_000,
                    "technical_first_rejection":"below_1m_usd_turnover"}
        previous={"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1",
                  "generated_at":now.isoformat(),
                  "observations":[record("A","provider_error",48),
                                  record("B","evaluable_ohlcv",92),
                                  record("C","evaluable_ohlcv",20),
                                  record("D","evaluable_ohlcv",89)]}
        names=["A","B","C","D","E"]
        self.assertEqual(set(mod.pick_research_tickers(names,0,3,previous,now)),
                         {"E","B","D"})
        self.assertEqual(set(mod.pick_research_tickers(names,0,4,previous,now)),
                         {"E","B","D","A"})
        self.assertEqual(mod.pick_research_tickers(names,0,1,previous,now),["E"])

    def test_recent_failures_do_not_starve_missing_geometry_diagnostics(self):
        from datetime import timedelta
        now=datetime(2026,11,15,12,tzinfo=timezone.utc)
        def record(ticker,status,hours,**extra):
            return {"ticker":ticker,"status":status,
                    "observation_checked_at":(now-timedelta(hours=hours)).isoformat(),
                    **extra}
        old={"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1",
             "generated_at":now.isoformat(),"observations":[
                 record("A","provider_error",2),
                 record("B","zero_volume_interrupted_history",3),
                 record("C","evaluable_ohlcv",5,
                        average_dollar_volume_20_usd=2_000_000,
                        technical_first_rejection="moving_average_structure"),
                 record("D","evaluable_ohlcv",6,
                        average_dollar_volume_20_usd=3_000_000,
                        technical_first_rejection="moving_average_structure",
                        technical_geometry_shadow={"both_pass":False}),
                 record("E","insufficient_ohlcv",25),
                 record("F","evaluable_ohlcv",7,
                        average_dollar_volume_20_usd=500_000,
                        technical_first_rejection="below_1m_usd_turnover")]}
        # Unseen names first, then due failure retries, then missing geometry.
        self.assertEqual(mod.pick_research_tickers(
            ["A","B","C","D","E","F","G"],0,4,old,now),["G","E","D","C"])
        # After one day provider retries remain eligible, but one of three
        # slots is reserved for a quantified geometry backfill.
        self.assertEqual(mod.pick_research_tickers(
            ["A","B","C","D","E","F"],0,3,old,now+timedelta(hours=25)),
            ["E","B","D"])

    def test_missing_adjusted_price_gets_reserved_refresh_without_starving_unseen(self):
        now=datetime(2026,11,18,12,tzinfo=timezone.utc)
        ready={"prior_width_pct":20.0,"base_width_pct":10.0,
               "w1_pct":15.0,"w2_pct":12.0,"w3_pct":10.0}
        phase={"both_pass_count":0}
        def observed(ticker,price):
            return {"ticker":ticker,"status":"evaluable_ohlcv",
                    "observation_checked_at":now.isoformat(),
                    "average_dollar_volume_20_usd":2_000_000,
                    "technical_geometry_shadow":ready,
                    "technical_geometry_phase_shadow":phase,
                    "last_adjusted_close":price}
        old={"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1",
             "generated_at":now.isoformat(),"observations":[
                 observed("A",12.5),observed("B",None),observed("C",None),
                 observed("D",15.0),observed("E",20.0)]}
        chosen=mod.pick_research_tickers(["A","B","C","D","E","F"],0,3,old,now)
        self.assertIn("F",chosen)  # Unseen cohort remains served.
        self.assertTrue(bool(set(chosen)&{"B","C"}))  # Price backfill reserved.

    def test_collect_uses_previous_evidence_for_bounded_provider_budget(self):
        now=datetime(2026,7,10,tzinfo=timezone.utc)
        rows=[{"ticker":x,"market_cap":150e6,"quote_type":"EQUITY"}
              for x in ("A","B","C","D")]
        prior={"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1",
               "generated_at":now.isoformat(),
               "observations":[{"ticker":"A","observation_checked_at":now.isoformat()},
                               {"ticker":"B","observation_checked_at":now.isoformat()}]}
        provider=Provider()
        result=mod.collect(rows,provider,slot=0,budget=2,checked_at=now,previous=prior)
        self.assertEqual([r["ticker"] for r in result["observations"]],["C","D"])
        self.assertEqual(len([c for c in provider.calls if c[0]=="download"]),3)
        self.assertEqual(len([c for c in provider.calls if c==("download","SPY")]),1)

    def test_recent_zero_volume_is_incomplete_research_not_an_invalid_price(self):
        from datetime import timedelta
        class NoTradeFrame:
            empty=False
            def iterrows(self):
                start=datetime(2025,11,1,tzinfo=timezone.utc)
                for i in range(250):
                    yield start+timedelta(days=i), {
                        "Open":10,"High":11,"Low":9,"Close":10,
                        "Volume":0 if i==230 else 600_000}
        from unittest.mock import patch
        with patch("scripts.refresh_prebreakout_scanner.scan_bars") as scanner:
            row=mod.inspect("ZERO",NoTradeFrame(),"USD",
                            datetime(2026,7,10,tzinfo=timezone.utc))
        self.assertEqual(row["status"],"zero_volume_interrupted_history")
        self.assertEqual(row["zero_volume_sessions"],1)
        self.assertTrue(row["setup_blocked"])
        self.assertEqual(row["bars"],19)
        scanner.assert_not_called()

    def test_ancient_zero_volume_outside_220_consecutive_sessions_does_not_invalidate_fresh_data(self):
        from datetime import timedelta
        class OldNoTradeFrame:
            empty=False
            def iterrows(self):
                start=datetime(2025,11,1,tzinfo=timezone.utc)
                for i in range(250):
                    yield start+timedelta(days=i), {
                        "Open":10,"High":11,"Low":9,"Close":10,
                        "Volume":0 if i==10 else 600_000}
        from unittest.mock import patch
        with patch("scripts.refresh_prebreakout_scanner.scan_bars",return_value=None) as scanner:
            row=mod.inspect("ZERO",OldNoTradeFrame(),"USD",
                            datetime(2026,7,10,tzinfo=timezone.utc))
        self.assertEqual(row["status"],"evaluable_ohlcv")
        self.assertEqual(row["zero_volume_sessions_before_contiguous_window"],1)
        self.assertEqual(row["bars"],239)
        bars=scanner.call_args.args[1]
        self.assertEqual(len(bars),239)
        self.assertTrue(all(b["volume"]>0 for b in bars))

    def test_currency_unknown_prevents_provider_download(self):
        class UnknownProvider(Provider):
            def Ticker(self,ticker):
                return type("T",(),{"fast_info":{"currency":None}})()
        p=UnknownProvider()
        rows=[{"ticker":"A","market_cap":200e6,"quote_type":"EQUITY"}]
        report=mod.collect(rows,p,checked_at=datetime(2026,7,10,tzinfo=timezone.utc))
        self.assertEqual(report["evaluable_ohlcv"],0)
        self.assertEqual(report["observations"][0]["status"],"currency_not_verified_usd")
        self.assertFalse(any(x[0]=="download" for x in p.calls))
    def test_verified_setup_is_only_published_after_real_ohlcv_and_usd_gate(self):
        from unittest.mock import patch
        rows=[{"ticker":"A","market_cap":180e6,"quote_type":"EQUITY"}]
        fake={"ticker":"A","stage":"pré-breakout","score":72,
              "date":"2026-07-08","distancePct":2.5,"vcpConfirmed":True}
        with patch("scripts.refresh_prebreakout_scanner.scan_bars",return_value=fake) as scanner:
            report=mod.collect(rows,Provider(),checked_at=datetime(2026,7,10,tzinfo=timezone.utc))
        self.assertEqual(len(report["signals"]),1)
        self.assertEqual(report["signals"][0]["marketCapUSD"],180e6)
        self.assertEqual(report["signals"][0]["strict_base_lineage_revision"],mod.STRICT_BASE_LINEAGE_REVISION)
        self.assertEqual(report["signals"][0]["source"],"yahoo:smallcap_daily_ohlcv")
        self.assertFalse(report["signals"][0]["spreadVerified"])
        self.assertEqual(report["signals"][0]["earningsRiskGate"],"unknown")
        self.assertEqual(scanner.call_args.kwargs["liquidity_floor"],1_000_000)

    def test_no_price_pattern_never_becomes_a_signal(self):
        rows=[{"ticker":"A","market_cap":200e6,"quote_type":"EQUITY"}]
        report=mod.collect(rows,Provider(),checked_at=datetime(2026,7,10,tzinfo=timezone.utc))
        self.assertEqual(report["signals"],[])
        self.assertEqual(report["validated_prebreakout_setups"],0)

    def test_current_day_daily_bar_is_not_treated_as_closed(self):
        from datetime import timedelta
        class SessionFrame:
            empty=False
            def iterrows(self):
                last=datetime(2026,7,10,tzinfo=timezone.utc)
                for i in range(250):
                    yield last-timedelta(days=249-i),{"Open":10,"High":11,"Low":9,"Close":10,"Volume":600_000}
        result=mod.inspect("A",SessionFrame(),"USD",datetime(2026,7,10,12,tzinfo=timezone.utc))
        self.assertEqual(result["last_session"],"2026-07-09")
        self.assertEqual(result["bars"],249)

    def test_merge_slots_retains_recent_distinct_observations(self):
        from datetime import timedelta
        now=datetime(2026,10,30,18,tzinfo=timezone.utc)
        old={"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1",
             "generated_at":(now-timedelta(hours=6)).isoformat(),
             "observations":[{"ticker":"A","status":"evaluable_ohlcv",
                              "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION,
                              "verified_prebreakout_setup":{"ticker":"A","score":70,
                              "strict_base_lineage_revision":mod.STRICT_BASE_LINEAGE_REVISION,
                  "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION}},
                             {"ticker":"B","status":"no_ohlcv"}]}
        current={"schema":old["schema"],"generated_at":now.isoformat(),
                 "universe_100m_500m_count":5,
                 "observations":[{"ticker":"C","status":"evaluable_ohlcv",
                                  "verified_prebreakout_setup":None}],
                 "signals":[]}
        merged=mod.merge_slots(current,old,now)
        self.assertEqual({x["ticker"] for x in merged["observations"]},{"A","B","C"})
        self.assertEqual([x["ticker"] for x in merged["signals"]],["A"])
        self.assertEqual(merged["distinct_tickers_observed"],3)
        self.assertEqual(merged["not_observed"],2)
        self.assertEqual(next(x for x in merged["observations"] if x["ticker"]=="C")["observation_checked_at"],now.isoformat())

    def test_recent_prior_policy_setup_is_not_republished_as_initial_breakout(self):
        now=datetime(2026,11,18,10,tzinfo=timezone.utc)
        schema="vestra_breakout_lab_smallcap_ohlcv_research_v1"
        previous={"schema":schema,"generated_at":now.isoformat(),"observations":[
            {"ticker":"LEGACY","status":"evaluable_ohlcv",
             "average_dollar_volume_20_usd":2_000_000,
             "verified_prebreakout_setup":{"ticker":"LEGACY","score":91}}]}
        current={"schema":schema,"generated_at":now.isoformat(),
                 "universe_100m_500m_count":2,
                 "observations":[{"ticker":"NEW","status":"no_ohlcv"}]}
        merged=mod.merge_slots(current,previous,now,eligible_tickers={"LEGACY","NEW"})
        self.assertEqual(merged["signals"],[])
        self.assertEqual(merged["previous_policy_setups_excluded"],1)
        self.assertIn("LEGACY",mod.pick_research_tickers(
            ["LEGACY","NEW"],0,2,previous,now))

    def test_rolling_coverage_cannot_repromote_stale_setups(self):
        from datetime import timedelta
        now=datetime(2026,11,9,12,tzinfo=timezone.utc)
        schema="vestra_breakout_lab_smallcap_ohlcv_research_v1"
        prior={"schema":schema,"generated_at":(now-timedelta(hours=24)).isoformat(),
               "observations":[
                 {"ticker":"OLD","status":"evaluable_ohlcv",
                  "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION,
                  "observation_checked_at":(now-timedelta(hours=24)).isoformat(),
                  "verified_prebreakout_setup":{"ticker":"OLD","score":99,
                  "strict_base_lineage_revision":mod.STRICT_BASE_LINEAGE_REVISION,
                  "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION}},
                 {"ticker":"FRESH","status":"evaluable_ohlcv",
                  "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION,
                  "observation_checked_at":(now-timedelta(hours=6)).isoformat(),
                  "verified_prebreakout_setup":{"ticker":"FRESH","score":70,
                  "strict_base_lineage_revision":mod.STRICT_BASE_LINEAGE_REVISION,
                  "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION}}]}
        current={"schema":schema,"generated_at":now.isoformat(),
                 "universe_100m_500m_count":3,
                 "observations":[{"ticker":"NEW","status":"evaluable_ohlcv",
                                  "verified_prebreakout_setup":None}]}
        report=mod.merge_slots(current,prior,now,eligible_tickers={"OLD","FRESH","NEW"})
        self.assertEqual({row["ticker"] for row in report["observations"]},{"OLD","FRESH","NEW"})
        self.assertEqual([item["ticker"] for item in report["signals"]],["FRESH"])
        older_setup=prior["observations"][1]["verified_prebreakout_setup"]
        del older_setup["strict_base_lineage_revision"]
        legacy_report=mod.merge_slots(current,prior,now,eligible_tickers={"OLD","FRESH","NEW"})
        self.assertEqual(legacy_report["signals"],[])
        self.assertEqual(legacy_report["evaluable_ohlcv"],3)
        self.assertEqual(next(row for row in legacy_report["observations"] if row["ticker"]=="FRESH")["verified_prebreakout_setup"],older_setup)
        self.assertEqual(report["historical_setups_excluded_as_stale"],1)
        self.assertEqual(report["setup_verification_window_hours"],18)
        self.assertEqual(report["evaluable_ohlcv"],3)
        self.assertEqual(report["universe_coverage_pct"],100.0)

    def test_legacy_observation_timestamp_is_not_renewed_by_republication(self):
        from datetime import timedelta
        now=datetime(2026,11,9,12,tzinfo=timezone.utc)
        schema="vestra_breakout_lab_smallcap_ohlcv_research_v1"
        older=(now-timedelta(hours=6)).isoformat()
        previous={"schema":schema,"generated_at":older,
                  "observations":[{"ticker":"OLD","status":"evaluable_ohlcv",
                                   "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION,
                                   "verified_prebreakout_setup":{"ticker":"OLD","score":80,
                                   "strict_base_lineage_revision":mod.STRICT_BASE_LINEAGE_REVISION,
                  "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION}}]}
        current={"schema":schema,"generated_at":now.isoformat(),
                 "universe_100m_500m_count":2,
                 "observations":[{"ticker":"NEW","status":"no_ohlcv"}]}
        first=mod.merge_slots(current,previous,now,eligible_tickers={"OLD","NEW"})
        observed_old=next(r for r in first["observations"] if r["ticker"]=="OLD")
        self.assertEqual(observed_old["observation_checked_at"],older)
        self.assertEqual([x["ticker"] for x in first["signals"]],["OLD"])
        later=now+timedelta(hours=20)
        next_current={"schema":schema,"generated_at":later.isoformat(),
                      "universe_100m_500m_count":2,
                      "observations":[{"ticker":"NEW","status":"no_ohlcv"}]}
        second=mod.merge_slots(next_current,first,later,eligible_tickers={"OLD","NEW"})
        self.assertEqual(second["signals"],[])
        self.assertEqual({r["ticker"] for r in second["observations"]},{"OLD","NEW"})
        self.assertEqual(second["historical_setups_excluded_as_stale"],1)

    def test_rejected_provider_recheck_cannot_retain_prior_signal(self):
        now=datetime(2026,11,9,12,tzinfo=timezone.utc)
        schema="vestra_breakout_lab_smallcap_ohlcv_research_v1"
        prior={"schema":schema,"generated_at":now.isoformat(),
               "observations":[{"ticker":"A","status":"evaluable_ohlcv",
                                "verified_prebreakout_setup":{"ticker":"A","score":85}}]}
        current={"schema":schema,"generated_at":now.isoformat(),
                 "universe_100m_500m_count":1,
                 "observations":[{"ticker":"A","status":"provider_error"}]}
        report=mod.merge_slots(current,prior,now,eligible_tickers={"A"})
        self.assertEqual(report["signals"],[])
        self.assertEqual(report["evaluable_ohlcv"],0)
        self.assertEqual(report["observations"][0]["status"],"provider_error")

    def test_future_dated_ohlcv_never_inflates_rolling_coverage(self):
        from datetime import timedelta
        now=datetime(2026,11,9,18,tzinfo=timezone.utc)
        schema="vestra_breakout_lab_smallcap_ohlcv_research_v1"
        previous={"schema":schema,"generated_at":now.isoformat(),
                  "observations":[
                      {"ticker":"FUTURE","status":"evaluable_ohlcv",
                       "observation_checked_at":(now+timedelta(minutes=30)).isoformat(),
                       "verified_prebreakout_setup":{"ticker":"FUTURE","score":99}},
                      {"ticker":"VALID","status":"evaluable_ohlcv",
                       "observation_checked_at":(now-timedelta(hours=4)).isoformat(),
                       "verified_prebreakout_setup":None}]}
        current={"schema":schema,"generated_at":now.isoformat(),
                 "universe_100m_500m_count":3,
                 "observations":[{"ticker":"CURRENT","status":"no_ohlcv"}]}
        report=mod.merge_slots(current,previous,now,
                               eligible_tickers={"FUTURE","VALID","CURRENT"})
        self.assertEqual({x["ticker"] for x in report["observations"]},
                         {"VALID","CURRENT"})
        self.assertEqual(report["evaluable_ohlcv"],1)
        self.assertEqual(report["not_observed"],1)
        self.assertEqual(report["distinct_tickers_observed"],2)
        self.assertEqual(report["signals"],[])
        self.assertEqual(report["universe_coverage_pct"],33.33)

    def test_merge_slots_does_not_revive_expired_observations(self):
        from datetime import timedelta
        now=datetime(2026,10,30,18,tzinfo=timezone.utc)
        previous={"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1",
                  "generated_at":(now-timedelta(hours=97)).isoformat(),
                  "observations":[{"ticker":"EXPIRED","status":"evaluable_ohlcv",
                                   "verified_prebreakout_setup":{"ticker":"EXPIRED"}}]}
        current={"schema":previous["schema"],"generated_at":now.isoformat(),
                 "universe_100m_500m_count":4,
                 "observations":[{"ticker":"NEW","status":"no_ohlcv"}]}
        merged=mod.merge_slots(current,previous,now)
        self.assertEqual(merged["signals"],[])
        self.assertEqual([x["ticker"] for x in merged["observations"]],["NEW"])

    def test_merge_slots_excludes_previous_tickers_outside_current_universe(self):
        now=datetime(2026,10,30,18,tzinfo=timezone.utc)
        schema="vestra_breakout_lab_smallcap_ohlcv_research_v1"
        previous={"schema":schema,"generated_at":now.isoformat(),
                  "observations":[{"ticker":"OLD","status":"evaluable_ohlcv",
                                   "verified_prebreakout_setup":{"ticker":"OLD"}},
                                  {"ticker":"A","status":"evaluable_ohlcv",
                                   "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION,
                                   "verified_prebreakout_setup":{"ticker":"A",
                                   "strict_base_lineage_revision":mod.STRICT_BASE_LINEAGE_REVISION,
                  "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION}}]}
        current={"schema":schema,"generated_at":now.isoformat(),
                 "universe_100m_500m_count":2,
                 "observations":[{"ticker":"B","status":"evaluable_ohlcv",
                                  "verified_prebreakout_setup":None}]}
        merged=mod.merge_slots(current,previous,now,eligible_tickers={"A","B"})
        self.assertEqual({x["ticker"] for x in merged["observations"]},{"A","B"})
        self.assertEqual([x["ticker"] for x in merged["signals"]],["A"])
        self.assertEqual(merged["excluded_outside_current_universe"],1)
        self.assertEqual(merged["universe_coverage_pct"],100.0)
        with self.assertRaises(ValueError):
            mod.merge_slots(current,previous,now,eligible_tickers={"A"})
        bad={**current,"observations":[{"ticker":"OLD","status":"evaluable_ohlcv"}]}
        with self.assertRaises(ValueError):
            mod.merge_slots(bad,previous,now,eligible_tickers={"A","B"})

    def test_rejects_invalid_limits(self):
        for slot,budget in ((-1,1),(0,0),(0,97)):
            with self.assertRaises(ValueError):mod.collect([],Provider(),slot,budget)

    def test_bounded_liquid_refresh_displaces_only_structural_zeros(self):
        now=datetime(2026,12,18,8,tzinfo=timezone.utc)
        checked="2026-12-16T08:00:00+00:00"
        def zero(ticker, zeros):
            return {"ticker":ticker,"status":"zero_volume_interrupted_history",
                    "zero_volume_sessions":zeros,"closed_bars":250,"observation_checked_at":checked}
        def liquid(ticker, currency):
            return {"ticker":ticker,"status":"evaluable_ohlcv","currency":currency,
                    "last_session":"2026-12-15","observation_checked_at":checked,
                    "average_dollar_volume_20_usd":2_000_000,"last_adjusted_close":10,
                    "early_setup_policy_version":mod.EARLY_SETUP_POLICY_VERSION,
                    "technical_geometry_shadow":dict.fromkeys(
                        ("prior_width_pct","base_width_pct","w1_pct","w2_pct","w3_pct"),10),
                    "technical_geometry_phase_shadow":{"both_pass_count":1}}
        rows=[zero("A",1),zero("B",True)]+[zero(f"Z{i}",40) for i in range(10)]
        rows += [liquid("L1","USD"),liquid("L2","USD"),liquid("F",None)]
        previous={"schema":"vestra_breakout_lab_smallcap_ohlcv_research_v1","observations":rows}
        names=sorted(["UNSEEN"]+[r["ticker"] for r in rows])
        selected=mod.pick_research_tickers(names,0,8,previous,now)
        self.assertEqual(len(selected),8)
        self.assertEqual(set(selected)&{"A","B","UNSEEN","L1","L2","F"},{"A","B","UNSEEN","L1"})
        self.assertEqual(sum(t.startswith("Z") for t in selected),4)

if __name__=="__main__":unittest.main()
