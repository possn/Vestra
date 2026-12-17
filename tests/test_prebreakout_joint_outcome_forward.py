from datetime import date, timedelta
from pathlib import Path
import hashlib
import json
import tempfile
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_joint_outcome_forward import ACTIVE, assess, match_pairs, report, _spy_identity_verified
from prebreakout_ma_geometry_forward import select
from refresh_prebreakout_scanner import strict_liquidity_diagnostics
from build_prebreakout_forward_cohorts import build


def fixture():
    days = []
    end = date(2026,1,1)
    while len(days) < 52:
        if end.weekday() < 5:
            days.append(end.isoformat())
        end += timedelta(days=1)
    bars = [{"date":day,"close":100.,"high":101.,"low":99.,"volume":100.} for day in days]
    benchmark = [{"date":day,"close":100.} for day in days]
    case = {"ticker":"CAND","observed_at":days[24]+"T23:11:33+00:00",
            "signal_session":days[24],"signalClose":100.,"resistance":105.,
            "unbroken_at_capture":True,"activity_quality_at_capture":ACTIVE,
            "canonical_quality_at_capture":"canonical_structural_gates_passed"}
    return case, bars, benchmark


def breakout(bars):
    bars[28].update(close=107.,high=108.,low=104.,volume=200.)
    for i in range(29,len(bars)):
        close=107.+(i-28)*.2
        bars[i].update(close=close,high=close+1,low=close-1)


class JointOutcomeTests(unittest.TestCase):
    def test_selects_first_qualified_capture_and_contemporaneous_control_before_prices(self):
        digest = "a"*64
        def row(ticker, day, *, passed, identity=False, pivot=104.0):
            return {
                "ticker":ticker,"evaluable":True,"last_session":day,
                "first_rejection":"passed_structural_gates" if passed else "sequential_vcp_contractions",
                "geometry_shadow":{"base_width_pass":passed,"contractions_pass":passed},
                "research_prebreakout_lineage":{"unbroken_prebreakout_position":True},
                "technical_evidence_shadow":{"status":"measured","atr14_pct":2.0,"volume9_to_prior40":1.1},
                "ma_structure_shadow":{"status":"measured","all_pass":True,"price_order_pass":True,
                                       "three_slopes_rising":True,"research_only_no_eligibility_or_score_effect":True},
                "asof_base_price_anchor":{"schema":"vestra_prebreakout_asof_base_anchor_v1",
                    "session":day,"adjusted_close":100.0,"adjusted_pivot_high":pivot,
                    "window_bars":40,"reference_bars":39,"historical_adjustment_factor_verified":False,
                    "research_only_no_eligibility_or_score_effect":True},
                **({"prebreakout_validation_benchmark_identity":{
                    "policy":"geometry_watch_us_usd_broad_market_v1","ticker":ticker,
                    "benchmark":"SPY","quote_currency":"USD","canonical_region":"United States",
                    "quote_type":"EQUITY","provider_chart_listing_exchange":"NMS",
                    "price_basis":"yahoo_auto_adjusted_daily_close","source_index_sha256":digest}}
                    if identity else {}),
            }
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp)
            slots = archive/"2026"/"slots"
            slots.mkdir(parents=True)
            def capture(day, rows):
                (slots/f"{day}-slot3.json").write_text(json.dumps({
                    "schema":"vestra_prebreakout_v1","scan_slot_utc":3,"generated_at":day+"T22:00:00Z",
                    "universe_provenance_audit":{"source_index_sha256":digest},
                    "research_observations":{"point_in_time_capture_not_historical_reconstruction":True,
                                             "rows":rows}}))
            early, first, last = "2026-11-24", "2026-11-25", "2026-11-26"
            capture(early,[row("CAND",early,passed=False),row("NEAR",early,passed=False),
                           *[row(f"OLD{i}",early,passed=False) for i in range(40)]])
            capture(first,[row("CAND",first,passed=True),row("NEAR",first,passed=False),
                           row("ALT",first,passed=False,identity=True,pivot=104.5)])
            capture(last,[row("CAND",last,passed=True,identity=True),
                          row("NEAR",last,passed=True,identity=True)])
            classic = select(archive,per_group=32,at_risk_only=True)
            self.assertEqual(classic["groups"]["geometry_pass_ma_pass"],[])
            cohort = select(archive,per_group=32,at_risk_only=True,joint_only=True)
            self.assertEqual([(r["ticker"],r["signal_session"]) for r in cohort["groups"]["geometry_pass_ma_pass"]],
                             [("CAND",first),("NEAR",last)])
            self.assertEqual({r["ticker"] for r in cohort["groups"]["geometry_fail_ma_pass"]},{"NEAR","ALT"})

            # Only the alternate control has prices available in the existing
            # download budget. Never add requests or replace the frozen match.
            _, bars, benchmark = fixture()
            output = build(archive,{},benchmark,event_prices={"ALT":bars})["pre_pivot_joint_outcome_forward"]
            self.assertEqual(output["matched_pairs_before_outcomes"],1)
            self.assertEqual(output["matched_pairs_final_jointly_evaluable"],0)
            pair=output["pairs"][0]
            self.assertEqual((pair["candidate"]["ticker"],pair["control"]["ticker"]),("CAND","NEAR"))
            self.assertEqual(pair["control"]["signal_session"],first)
            self.assertEqual(pair["control"]["reason"],"missing_asset_ohlcv")
            candidates=output["candidate_records"]
            self.assertEqual([x["signal_session"] for x in candidates],[first,last])
            self.assertFalse(candidates[0]["verified_us_usd_benchmark"])
            self.assertTrue(candidates[1]["verified_us_usd_benchmark"])
            self.assertEqual(output["selected_candidates_missing_frozen_benchmark_identity"],1)

    def test_prospective_certified_cohort_never_rewrites_earlier_control_or_uses_future_prices(self):
        from datetime import datetime
        from prebreakout_listing_class import ISSUER_CLASS, POLICY, issuer_filing_evidence
        digest="a"*64
        def row(ticker, day, passed, certified=True, pivot=104.0):
            r={"ticker":ticker,"evaluable":True,"last_session":day,
               "first_rejection":"passed_structural_gates" if passed else "sequential_vcp_contractions",
               "geometry_shadow":{"base_width_pass":passed,"contractions_pass":passed},
               "research_prebreakout_lineage":{"unbroken_prebreakout_position":True},
               "technical_evidence_shadow":{"status":"measured","atr14_pct":2.0,"volume9_to_prior40":1.1},
               "ma_structure_shadow":{"status":"measured","all_pass":True,"price_order_pass":True,
                   "three_slopes_rising":True,"research_only_no_eligibility_or_score_effect":True},
               "asof_base_price_anchor":{"schema":"vestra_prebreakout_asof_base_anchor_v1",
                   "session":day,"adjusted_close":100.0,"adjusted_pivot_high":pivot,
                   "window_bars":40,"reference_bars":39,"historical_adjustment_factor_verified":False,
                   "research_only_no_eligibility_or_score_effect":True}}
            if certified:
                listing={"ticker":ticker,"exchange":"NMS","security_name":ISSUER_CLASS[ticker][1],
                         "security_class":"directory_declares_common_stock","source":"nasdaqlisted.txt",
                         "source_created_at":day+"T20:00:00+00:00","source_sha256":digest,"policy":POLICY}
                filing=issuer_filing_evidence(listing,ticker,datetime.fromisoformat(day+"T22:00:00+00:00"))
                listing.update(issuer_filing_evidence=filing,listing_class_consistency="directory_and_issuer_agree")
                r["prebreakout_validation_benchmark_identity_status"]="verified_same_slot"
                r["prebreakout_validation_benchmark_identity"]={
                    "policy":"geometry_watch_us_usd_broad_market_v2","ticker":ticker,"benchmark":"SPY",
                    "quote_currency":"USD","canonical_region":"United States","quote_type":"EQUITY",
                    "provider_chart_listing_exchange":"NMS","price_basis":"yahoo_auto_adjusted_daily_close",
                    "source_index_sha256":digest,"issuer_domicile_verified":False,"listing_class_evidence":listing}
            return r
        with tempfile.TemporaryDirectory() as d:
            archive=Path(d)
            slots=archive/"2026"/"slots"
            slots.mkdir(parents=True)
            def capture(day, rows, publications=None):
                publications=publications or {}
                signals=[]
                for r in rows:
                    if r["first_rejection"]=="passed_structural_gates":
                        t=r["ticker"]
                        signals.append({"ticker":t,"date":day,"scanner_verified_at":day+"T22:00:00Z",
                            "source":"yahoo:daily_ohlcv","stage":"pré-breakout","vcpConfirmed":True,
                            "quantitativeDiagnostics":strict_liquidity_diagnostics(
                                5_000_000,"USD",None,date.fromisoformat(day)),**publications.get(t,{})})
                (slots/f"{day}-slot3.json").write_text(json.dumps({
                    "signals":signals,
                    "schema":"vestra_prebreakout_v1","scan_slot_utc":3,"generated_at":day+"T22:00:00Z",
                    "universe_provenance_audit":{"source_index_sha256":digest},
                    "research_observations":{"point_in_time_capture_not_historical_reconstruction":True,
                                             "benchmark_listing_identity_policy":POLICY,"rows":rows}}))
            pre, unmatched, live, later="2026-12-17","2026-12-18","2026-12-21","2026-12-22"
            capture(pre,[row("AAPL",pre,True),row("GILD",pre,False,certified=False)])
            # Structural pass and an exact identity are insufficient: a retained
            # signal or one that failed final USD turnover is not a new candidate.
            shadow="2026-12-19"
            capture(shadow,[row("AAPL",shadow,True),row("MAR",shadow,True),row("GILD",shadow,False),
                            row("ABNB",shadow,False)],publications={
                "AAPL":{"scanner_verified_at":"2026-12-18T22:00:00Z"},
                "MAR":{"quantitativeDiagnostics":{"quoteCurrency":"USD","averageDollarVolume20":4_999_999,
                                                "liquidityCurrencySource":"yahoo_fast_info"}}})
            capture(unmatched,[row("AAPL",unmatched,True),row("GILD",unmatched,False,certified=False)])
            capture(live,[row("AAPL",live,True),row("GILD",live,False),row("ABNB",live,False,pivot=104.8)])
            capture(later,[row("AAPL",later,True),row("ABNB",later,False)])
            legacy=select(archive,per_group=32,at_risk_only=True,joint_only=True)
            self.assertEqual(legacy["groups"]["geometry_pass_ma_pass"][0]["signal_session"],pre)
            selection=select(archive,per_group=8,at_risk_only=True,joint_only=True,certified_joint=True)
            self.assertEqual(selection["excluded_reasons"]["no_unused_certified_same_slot_control"],1)
            self.assertEqual(selection["excluded_reasons"]["candidate_lacks_fresh_published_liquidity_verified_signal"],2)
            _,bars,bench=fixture()
            new=report(archive,selection,{"ABNB":bars},bench)
            self.assertEqual(new["matched_pairs_before_outcomes"],1)
            pair=new["pairs"][0]
            self.assertEqual((pair["candidate"]["ticker"],pair["control"]["ticker"]),("AAPL","GILD"))
            self.assertEqual(pair["candidate"]["signal_session"],live)
            self.assertEqual(pair["control"]["reason"],"missing_asset_ohlcv")
            self.assertTrue(pair["control"]["verified_us_usd_benchmark"])
            self.assertFalse(pair["pair_jointly_evaluable"])

            # AAPL matches first alphabetically and reserves closer GILD.
            # The hashed one-candidate budget retains MAR, not AAPL.
            capture(live,[row("AAPL",live,True),row("MAR",live,True),
                          row("GILD",live,False),row("ABNB",live,False,pivot=104.8)])
            one=select(archive,per_group=1,at_risk_only=True,joint_only=True,certified_joint=True)
            bounded=report(archive,one,{"GILD":bars},bench)
            pair=bounded["pairs"][0]
            self.assertEqual((pair["candidate"]["ticker"],pair["control"]["ticker"]),("MAR","ABNB"))
            self.assertEqual(pair["control"]["reason"],"missing_asset_ohlcv")

    def test_immature_pair_can_report_verified_trigger_prefix_not_an_outcome(self):
        c,b,m=fixture()
        prefix=assess(c,b[:29],m[:29],True)
        self.assertEqual(prefix["reason"],"reference_window_immature")
        self.assertIsNone(prefix["joint_label"])
        self.assertIsNone(prefix["technical_label"])
        self.assertEqual(prefix["trigger_observation"],{
            "status":"no_confirmation_in_observed_prefix","reference_sessions_available":4,
            "observed_trigger_sessions":4,"event_date":None,"counts_as_final_outcome":False})
        full_trigger=assess(c,b[:35],m[:35],True)
        self.assertEqual(full_trigger["trigger_observation"]["status"],"full_trigger_window_no_confirmation")
        self.assertIsNone(full_trigger["joint_label"])
        breakout(b)
        early=assess(c,b[:29],m[:29],True)
        self.assertIsNone(early["joint_label"])
        self.assertIsNone(early["technical_label"])
        self.assertEqual(early["trigger_observation"]["status"],"confirmed_trigger_observed")
        self.assertEqual(early["trigger_observation"]["event_date"],b[28]["date"])
        self.assertFalse(early["trigger_observation"]["counts_as_final_outcome"])
        control={**c,"ticker":"CTRL","resistance":104.0}
        selection={"groups":{"geometry_pass_ma_pass":[c],"geometry_fail_ma_pass":[control]}}
        with tempfile.TemporaryDirectory() as d:
            result=report(Path(d),selection,{"CAND":b[:29],"CTRL":b[:29]},m[:29])
        self.assertEqual(result["matched_pairs_before_outcomes"],1)
        self.assertEqual(result["matched_pairs_final_jointly_evaluable"],0)
        self.assertEqual(result["candidate_technical_observation_counts"],{"abstain":1})

    def test_interim_prefix_still_requires_exact_session_basis_and_positive_volume(self):
        c,b,m=fixture()
        bad_volume=[dict(r) for r in b[:29]]
        bad_volume[28]["volume"]=0.
        for obs,reason in (
            (assess(c,b[:26]+b[27:29],m[:29],True),"asset_reference_sessions_missing_or_mismatched"),
            (assess({**c,"signalClose":99.9},b[:29],m[:29],True),"price_basis_unverified"),
            (assess(c,bad_volume,m[:29],True),"invalid_or_unreconciled_forward_observations"),
        ):
            with self.subTest(reason=reason):
                self.assertEqual(obs["reason"],"reference_window_immature")
                self.assertEqual(obs["trigger_observation"]["status"],"unverified_prefix")
                self.assertEqual(obs["trigger_observation"]["reason"],reason)
                self.assertIsNone(obs["trigger_observation"]["observed_trigger_sessions"])
                self.assertIsNone(obs["joint_label"])

    def test_sustained_requires_absolute_rise_relative_at_both_dates_and_pivot_hold(self):
        c,b,m=fixture()
        breakout(b)
        grade=assess(c,b,m,True)
        self.assertEqual(grade["joint_label"],"confirmed_and_sustained_relative_gain")
        self.assertEqual(grade["event_date"],b[28]["date"])
        self.assertGreater(grade["spy_relative_5_session"],0)
        self.assertGreater(grade["spy_relative_10_session"],0)
        m[33]["close"]=200.
        self.assertEqual(assess(c,b,m,True)["joint_label"],"confirmed_pivot_held_without_sustained_relative_gain")

    def test_false_breakout_is_separate_from_no_event(self):
        c,b,m=fixture()
        self.assertEqual(assess(c,b,m,True)["joint_label"],"no_confirmed_breakout")
        breakout(b)
        b[31].update(close=104.,high=105.,low=103.)
        self.assertEqual(assess(c,b,m,True)["joint_label"],"false_breakout_lost_pivot")

    def test_unknown_is_not_a_non_breakout(self):
        c,b,m=fixture()
        breakout(b)
        for out, reason in (
            (assess(c,b[:38],m[:38],True),"reference_window_immature"),
            (assess(c,b[:35]+b[36:],m,True),"asset_reference_sessions_missing_or_mismatched"),
            (assess(c,b[:20]+b[21:],m,True),"prior_volume_sessions_missing_or_mismatched"),
            (assess({**c,"signalClose":99.},b,m,True),"price_basis_unverified"),
        ):
            self.assertIsNone(out["joint_label"])
            self.assertEqual(out["reason"],reason)
        no_id=assess(c,b,m)
        self.assertEqual(no_id["technical_label"],"pivot_held_positive_10")
        self.assertIsNone(no_id["joint_label"])
        self.assertEqual(no_id["reason"],"benchmark_instrument_identity_unverified")

    def test_fixed_window_excludes_late_triggers_and_anchor_is_not_already_broken(self):
        c,b,m=fixture()
        b[36].update(close=107.,high=108.,low=104.,volume=300.)
        self.assertEqual(assess(c,b,m,True)["joint_label"],"no_confirmed_breakout")
        c["observed_at"]=m[25]["date"]+"T23:11:33+00:00"
        b[25].update(close=108.,high=109.,low=103.,volume=400.)
        self.assertEqual(assess(c,b,m,True)["reason"],"not_pre_pivot_at_publication")

    def test_match_deterministic_before_grading_and_never_uses_wrong_slot_or_distance(self):
        c,b,m=fixture()
        c2={**c,"ticker":"TWO"}
        wrong_slot={**c,"ticker":"WRONG_SLOT","observed_at":c["signal_session"]+"T11:00:00+00:00"}
        wrong_distance={**c,"ticker":"WRONG_DISTANCE","resistance":114.}
        control={**c,"ticker":"CTRL","resistance":104.}
        selection={"groups":{"geometry_pass_ma_pass":[c2,c],
                    "geometry_fail_ma_pass":[wrong_slot,wrong_distance,control]}}
        candidates,pairs=match_pairs(selection)
        self.assertEqual(len(candidates),2)
        self.assertEqual([(a["ticker"],x["ticker"]) for a,x in pairs],[("CAND","CTRL")])
        with tempfile.TemporaryDirectory() as d:
            result=report(Path(d),selection,{"CAND":b,"CTRL":b},m)
        self.assertEqual(result["matched_pairs_before_outcomes"],1)
        self.assertEqual(result["matched_pairs_final_jointly_evaluable"],0)
        self.assertEqual(result["unmatched_candidates"],1)
        self.assertFalse(result["predictive_validity_established"])

    def test_report_uses_exact_frozen_capture_identity_on_both_arms(self):
        c,b,m=fixture()
        control={**c,"ticker":"CTRL","resistance":104.}
        earlier=[]
        day=date.fromisoformat(b[0]["date"])
        while len(earlier)<15:
            day-=timedelta(days=1)
            if day.weekday()<5:
                earlier.insert(0,dict(b[0],date=day.isoformat()))
        b=earlier+b
        m=[{"date":row["date"],"close":100.} for row in b]
        ctrl=[dict(row) for row in b]
        def freeze(case, prices):
            prices[0]["high"]=case["resistance"]
            compact=[[r["date"],r["close"],r["high"],r["low"],r["volume"]] for r in prices[:40]]
            case["frozen_base_window"]={
                "basis":"yahoo_auto_adjusted_daily_ohlcv_at_capture",
                "base_start_session":compact[0][0],"observed_last_high":compact[-1][2],
                "closed_bar_snapshot_sha256":hashlib.sha256(
                    json.dumps(compact,separators=(",",":")).encode()).hexdigest()}
        freeze(c,b)
        freeze(control,ctrl)
        digest="a"*64
        def row(ticker):
            return {"ticker":ticker,"last_session":c["signal_session"],
                    "prebreakout_validation_benchmark_identity":{
                      "policy":"geometry_watch_us_usd_broad_market_v1","ticker":ticker,
                      "benchmark":"SPY","quote_currency":"USD","canonical_region":"United States",
                      "quote_type":"EQUITY","provider_chart_listing_exchange":"NMS",
                      "price_basis":"yahoo_auto_adjusted_daily_close","source_index_sha256":digest}}
        selection={"groups":{"geometry_pass_ma_pass":[c],"geometry_fail_ma_pass":[control]}}
        snapshot={"schema":"vestra_prebreakout_v1","generated_at":c["observed_at"],"scan_slot_utc":3,
                  "universe_provenance_audit":{"source_index_sha256":digest},
                  "research_observations":{"point_in_time_capture_not_historical_reconstruction":True,
                                           "rows":[row("CAND"),row("CTRL")]}}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            path=root/"2026"/"slots"/(c["signal_session"]+"-slot3.json")
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(snapshot))
            out=report(root,selection,{"CAND":b,"CTRL":ctrl},m)
            self.assertEqual(out["matched_pairs_final_jointly_evaluable"],1)
            self.assertEqual(out["pairs"][0]["candidate"]["joint_label"],"no_confirmed_breakout")
            self.assertEqual(out["pairs"][0]["control"]["joint_label"],"no_confirmed_breakout")
            self.assertEqual(out["pairs"][0]["control"]["frozen_base_window_status"],"frozen_base_dates_and_highs_reconciled")
            self.assertEqual(out["pairs"][0]["control"]["frozen_base_ohlcv_digest_status"],"exact_match")
            for field,value,index in (("volume",101.0,0),("high",102.0,1)):
                changed=[dict(row) for row in ctrl]
                changed[index][field]=value  # neither changes the maximizing prior high
                partial=report(root,selection,{"CAND":b,"CTRL":changed},m)
                self.assertEqual(partial["matched_pairs_final_jointly_evaluable"],1)
                record=partial["pairs"][0]["control"]
                self.assertEqual(record["frozen_base_window_status"],"frozen_base_dates_and_highs_reconciled")
                self.assertEqual(record["frozen_base_ohlcv_digest_status"],"mismatch")
            for mutated,reason in (
                (ctrl[:5]+ctrl[6:],"frozen_base_sessions_mismatched"),
                ([dict(ctrl[0],high=106.)]+ctrl[1:],"frozen_base_highs_mismatched"),
                (ctrl[:39]+[dict(ctrl[39],high=103.)]+ctrl[40:],"frozen_base_highs_mismatched"),
            ):
                invalid=report(root,selection,{"CAND":b,"CTRL":mutated},m)
                self.assertEqual(invalid["matched_pairs_before_outcomes"],1)
                self.assertEqual(invalid["matched_pairs_final_jointly_evaluable"],0)
                self.assertEqual(invalid["pairs"][0]["control"]["reason"],reason)
                self.assertEqual(invalid["pairs"][0]["control"]["frozen_base_ohlcv_digest_status"],"not_compared")
            snapshot["research_observations"]["rows"][1]["prebreakout_validation_benchmark_identity"]["quote_currency"]="EUR"
            path.write_text(json.dumps(snapshot))
            out=report(root,selection,{"CAND":b,"CTRL":ctrl},m)
            self.assertEqual(out["matched_pairs_before_outcomes"],1)
            self.assertEqual(out["matched_pairs_final_jointly_evaluable"],0)
            self.assertIsNone(out["pairs"][0]["control"]["joint_label"])
            self.assertEqual(out["pairs"][0]["control"]["technical_label"],"no_confirmed_breakout")

    def test_benchmark_identity_requires_pinned_us_usd_equity_metadata(self):
        digest="a"*64
        identity={"policy":"geometry_watch_us_usd_broad_market_v1","ticker":"CAND","benchmark":"SPY",
                  "quote_currency":"USD","canonical_region":"United States","quote_type":"EQUITY",
                  "provider_chart_listing_exchange":"NMS","price_basis":"yahoo_auto_adjusted_daily_close",
                  "source_index_sha256":digest}
        self.assertTrue(_spy_identity_verified(identity,"CAND",digest))
        self.assertFalse(_spy_identity_verified(identity,"OTHER",digest))
        self.assertFalse(_spy_identity_verified(identity,"CAND","b"*64))
        self.assertFalse(_spy_identity_verified({**identity,"quote_currency":"CAD"},"CAND",digest))


if __name__=="__main__":
    unittest.main()
