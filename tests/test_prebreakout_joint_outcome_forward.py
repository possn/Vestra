from datetime import date, timedelta
from pathlib import Path
import json
import tempfile
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_joint_outcome_forward import ACTIVE, assess, match_pairs, report, _spy_identity_verified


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
            out=report(root,selection,{"CAND":b,"CTRL":b},m)
            self.assertEqual(out["matched_pairs_final_jointly_evaluable"],1)
            self.assertEqual(out["pairs"][0]["candidate"]["joint_label"],"no_confirmed_breakout")
            self.assertEqual(out["pairs"][0]["control"]["joint_label"],"no_confirmed_breakout")
            snapshot["research_observations"]["rows"][1]["prebreakout_validation_benchmark_identity"]["quote_currency"]="EUR"
            path.write_text(json.dumps(snapshot))
            out=report(root,selection,{"CAND":b,"CTRL":b},m)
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
