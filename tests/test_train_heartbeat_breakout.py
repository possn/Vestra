import copy
from datetime import date, timedelta
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import train_heartbeat_breakout as mod


def archived():
    return {"ticker":"TEST","published_at":"2026-10-10T09:00:00+00:00",
            "anchor_status":"reconciled",
            "initial":{"ticker":"TEST","verified_at":"2026-10-10T09:00:00+00:00","last_session":"2026-10-09",
                "score_kind":"heuristic_not_calibrated","breakout_already_observed":False,"probability":None,
                "close":10,"resistance":10.5,"distance_pct":5,"base_width_pct":25,"heartbeat_turns":6,
                "ma150_slope10_pct":.1,"components":{"compression":77,"accumulation":52,"relative_strength":61}},
            "outcomes":{"5":{"status":"observed_sessions_unverified_calendar","exit_session":"2026-10-19",
                "breakout":{"status":"confirmed","horizon_matured":True,"event_date":"2026-10-16"}}}}


class TrainerTests(unittest.TestCase):
    def test_only_mature_causal_labels_and_complete_frozen_features(self):
        rec=archived()
        cutoff=date(2026,10,20)
        self.assertEqual(mod.observation(rec,cutoff)["y"],1)
        with self.assertRaises(ValueError):
            mod.observation(rec,date(2026,10,19))
        for section,key,value in [("initial","breakout_already_observed",True),
                                  ("initial","verified_at","2026-10-10T09:01:00+00:00"),
                                  ("initial","ma150_slope10_pct",float("nan")),
                                  ("outcome","exit_session","2026-10-10"),
                                  ("breakout","horizon_matured",False),
                                  ("breakout","event_date","2026-10-10")]:
            altered=copy.deepcopy(rec)
            slots={"initial":altered["initial"],"outcome":altered["outcomes"]["5"],
                   "breakout":altered["outcomes"]["5"]["breakout"]}
            slots[section][key]=value
            with self.subTest(section=section,key=key),self.assertRaises(ValueError):
                mod.observation(altered,cutoff)

    def test_train_never_uses_unmatured_or_same_ticker_row(self):
        first=date(2026,1,1)
        test=first+timedelta(days=12)
        template=[{"ticker":f"T{i}","day":first,"matured":first+timedelta(days=5),
                   "x":(float(i),)*len(mod.FEATURES),"y":i%3==0} for i in range(60)]
        future={"ticker":"LATE","day":first,"matured":test,"x":template[0]["x"],"y":1}
        probe={**template[0],"day":test,"matured":test+timedelta(days=6)}
        result=mod.walk_forward([*template,future,probe])
        self.assertEqual(result["tested"],1)
        self.assertEqual(result["folds"][0]["train"],59)
        self.assertLess(date.fromisoformat(result["folds"][0]["latest_training_label"]),test)
        self.assertGreater(result["logistic"]["brier"],0)
        self.assertIsNotNone(mod.fitted_digest(template))
        self.assertEqual(mod.fitted_digest(template),mod.fitted_digest(template))

    def test_serialized_report_round_trips_as_one_json_document(self):
        import json
        report={"source_sha256":"a"*64,"publication_allowed":False}
        output=mod.serialize_report(report)
        self.assertTrue(output.endswith(chr(10)))
        self.assertEqual(json.loads(output),report)

    def test_fit_only_for_new_relevant_evidence_and_never_older_cutoff(self):
        src={"price_metadata":{"completed_before_utc_date":"2026-10-20"},
             "heartbeat_forward":{"records":[archived()]}}
        initial=mod.report(src,b"original")
        decorated={**src,"unrelated_publish_timestamp":"different"}
        with patch.object(mod,"fitted_digest",side_effect=AssertionError("unexpected fit")):
            self.assertIsNone(mod.report(decorated,b"rewritten source",previous=initial))
        changed=copy.deepcopy(src)
        changed["heartbeat_forward"]["records"][0]["initial"]["distance_pct"]=4
        revised=mod.report(changed,b"new immutable source",previous=initial)
        self.assertNotEqual(initial["training_input_sha256"],revised["training_input_sha256"])
        self.assertEqual(revised["source_sha256"],mod.sha256(b"new immutable source").hexdigest())
        older=copy.deepcopy(src)
        older["price_metadata"]["completed_before_utc_date"]="2026-10-19"
        with self.assertRaisesRegex(ValueError,"older source cutoff"):
            mod.report(older,b"older",previous=revised)

    def test_duplicate_ticker_excluded_and_no_probability_even_with_legacy_outcome(self):
        rec=archived()
        report=mod.report({"price_metadata":{"completed_before_utc_date":"2026-10-20"},
                           "heartbeat_forward":{"records":[rec,copy.deepcopy(rec)]}},b"source")
        self.assertEqual(report["legacy_population"]["usable"],0)
        self.assertFalse(report["publication_allowed"])
        self.assertFalse(report["probability_calibrated"])
        self.assertIsNone(report["walk_forward"]["logistic"])

    def test_prospective_control_kept_unlabelled_without_actual_price_outcomes(self):
        import json
        import tempfile
        from prebreakout_recovery_setup import HEARTBEAT_SLOT_CAPTURE_POLICY, HEARTBEAT_DEMAND_POLICY
        stamp="2026-12-19T08:13:00+00:00"
        base={"ticker":"X","verified_at":stamp,"breakout_already_observed":False,"probability":None,
              "last_session":"2026-12-18","close":100.0,"resistance":105.0,"distance_pct":5,
              "base_width_pct":25,"base_reference_sessions":100,"ma150_slope10_pct":.1}
        evidence={"stage":"recovery_only","reason":"demand_not_expanding","probability":None,
                  "policy":HEARTBEAT_DEMAND_POLICY,"verified_recent_range_break_count":0,
                  "last_session":"2026-12-18","adjusted_close":100.0,"adjusted_pivot":105.0,
                  "volume_ratio_10_to_30":1.0,"up_session_volume_ratio_10_to_30":1.1,
                  "up_session_volume_share_10":.55}
        snapshot={"schema":"vestra_prebreakout_v1","scan_slot_utc":1,"generated_at":stamp,
                  "heartbeat_same_slot_capture":{"policy":HEARTBEAT_SLOT_CAPTURE_POLICY,
                     "captured_at":stamp,"probability_calibrated":False,"by_cap_group":{"small_caps":[
                        {**base,"pre_pivot_demand":evidence},
                        {**base,"ticker":"BAD","pre_pivot_demand":{**evidence,"verified_recent_range_break_count":1}}
                     ],"mid_large_caps":[]}}}
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"2026"/"slots"/"2026-12-19-slot1.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(snapshot))
            output=mod.prospective_report(Path(root),{},date(2026,12,22))
        self.assertEqual(output["first_frozen_per_ticker"],1)
        self.assertEqual(output["non_expanding_comparators"],1)
        self.assertEqual(output["unknown_or_pending"],1)
        self.assertEqual(output["usable"],0)
        self.assertEqual(output["positive"],0)
        self.assertEqual(output["price_history_coverage"],{"missing":1})

    def test_prospective_event_matures_on_fifth_session_and_reuses_history(self):
        import json
        import tempfile
        from prebreakout_recovery_setup import HEARTBEAT_SLOT_CAPTURE_POLICY, HEARTBEAT_DEMAND_POLICY
        captured="2026-12-19T08:13:00+00:00"
        base={"ticker":"X","verified_at":captured,"last_session":"2026-12-18",
              "breakout_already_observed":False,"probability":None,"close":96.0,
              "resistance":100.0,"distance_pct":4.17,"base_width_pct":18.0,
              "base_reference_sessions":80,"ma150_slope10_pct":.1}
        base["pre_pivot_demand"]={"stage":"watch_before_breakout","probability":None,
              "policy":HEARTBEAT_DEMAND_POLICY,"verified_recent_range_break_count":0,
              "last_session":"2026-12-18","adjusted_close":96.0,"adjusted_pivot":100.0,
              "volume_ratio_10_to_30":1.1,"up_session_volume_ratio_10_to_30":1.2,
              "up_session_volume_share_10":.62}
        snapshot={"schema":"vestra_prebreakout_v1","scan_slot_utc":1,"generated_at":captured,
                  "heartbeat_same_slot_capture":{"policy":HEARTBEAT_SLOT_CAPTURE_POLICY,
                      "captured_at":captured,"probability_calibrated":False,
                      "by_cap_group":{"small_caps":[base],"mid_large_caps":[]}}}
        end=date(2026,12,18)
        days=sorted(end-timedelta(days=i) for i in range(140)
                    if (end-timedelta(days=i)).weekday()<5)
        bars=[{"date":str(d),"close":96.0,"high":100.0 if i<80 else 97.0,
               "low":95.0,"volume":100.0} for i,d in enumerate(days)]
        bars += [{"date":str(d),"close":96.0,"high":97.0,"low":95.0,"volume":100.0}
                 for d in [date(2026,12,k) for k in (21,22,23,24)]]
        bars.append({"date":"2026-12-28","close":103.0,"high":103.1,"low":100.0,"volume":200.0})
        with tempfile.TemporaryDirectory() as root:
            archive=Path(root)
            path=archive/"2026"/"slots"/"2026-12-19-slot1.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(snapshot))
            same_day=mod.prospective_report(archive,{},date(2026,12,28),reuse_series={"X":bars})
            mature=mod.prospective_report(archive,{},date(2026,12,29),reuse_series={"X":bars})
            pending=mod.prospective_report(archive,{},date(2026,12,29),reuse_series={"X":bars[:-1]})
            conflict=copy.deepcopy(bars)
            conflict[99]["close"]=95.5
            blocked=mod.prospective_report(archive,{"X":conflict},date(2026,12,29),reuse_series={"X":bars})
        self.assertEqual((same_day["usable"],pending["usable"],blocked["usable"]),(0,0,0))
        self.assertEqual((mature["usable"],mature["positive"]),(1,1))
        self.assertEqual(mature["price_history_coverage"],{"reused_history":1})
        self.assertEqual(blocked["price_history_coverage"],{"heartbeat":1})

    def test_replay_features_only_see_prefix_and_no_post_breakout_bases(self):
        start=date(2025,1,1)
        bars=[{"date":(start+timedelta(days=i)).isoformat(),"close":10+.01*(i%4),"high":10.2,
               "low":9.8,"volume":100.0} for i in range(255)]
        seen=[]
        def shapes(prefix):
            seen.append(prefix[-1]["day"])
            return [(100,10.5,5,20,2)],{}
        with patch("refresh_prebreakout_scanner.anticipatory_geometry",side_effect=shapes), \
             patch("refresh_prebreakout_scanner.closed_range_breakouts",return_value=[{"break":True}]):
            report=mod.retrospective_report({"X":bars},start+timedelta(days=255))
        self.assertEqual(seen,[start+timedelta(days=i) for i in range(219,250)])
        self.assertEqual(report["counts"]["sampled_decision_points"],31)
        self.assertEqual(report["decision_sampling"],"every_observed_session_with_nonoverlapping_labelled_episodes")
        self.assertEqual(report["usable"],0)
        self.assertFalse(report["point_in_time_universe_verified"])


class ProductionLineageAuditTest(unittest.TestCase):
    def test_vetoed_rows_never_enter_labels_and_controls_are_same_session(self):
        from heartbeat_production_lineage_audit import audit_production_lineage
        def row(ticker, kind, day="2026-12-18"):
            return {"ticker":ticker,"usd_turnover20":2_000_000,"last_session":day,
                    "distance_pct":3,"base_width_pct":18,"kind":kind}
        anchors = [("small_caps",row("P","expanding"),True),
                   ("small_caps",row("Q","nonexpanding","2026-12-17"),True),
                   ("small_caps",row("R","nonexpanding"),True),
                   ("small_caps",row("B","prior_closed_range_break"),False)]
        captures = [("2026-12-19T08:13:00+00:00",
                     {"small_caps":{"prior_closed_range_break":2}}, anchors)]
        def inspection(record, *_args):
            return record["kind"], ({"in_base":1,"in_approach":0,"before_window_in_reference":2}
                                     if record["ticker"] == "B" else None)
        with patch("heartbeat_production_lineage_audit.exact_anchors", return_value=captures), \
             patch("heartbeat_production_lineage_audit.inspect_anchor", side_effect=inspection), \
             patch("prebreakout_heartbeat_forward.evaluate", return_value={}) as evaluator, \
             patch("train_heartbeat_breakout.prospective_h5", side_effect=[{"y":1},{"y":0}]):
            j = audit_production_lineage(None, {"P": [],"R": []}, date(2026,12,30))
        self.assertEqual([call.args[0]["ticker"] for call in evaluator.call_args_list], ["P","R"])
        self.assertEqual(j["full_capture_adjudications"]["prior_closed_range_break"],2)
        self.assertEqual(j["counts"]["accessible_prior_break_anchors"],1)
        self.assertEqual(j["counts"]["matched_mature_pairs"],1)
        self.assertEqual(j["prior_break_adjudications_not_exposed_in_accessible_rankings"],1)
        self.assertFalse(j["can_estimate_lift"])
        self.assertFalse(j["new_or_independent_holdout"])
        self.assertEqual(j["reconciled_distinct_ticker_breaks"]["in_base"],1)
        self.assertFalse(j["publication_allowed"])
        self.assertFalse(j["probability_calibrated"])


class ProductionLineageDiagnosticsTest(unittest.TestCase):
    def test_same_day_is_diagnostics_only_and_mismatches_are_opaque(self):
        from heartbeat_production_lineage_audit import audit_production_lineage
        def row(ticker, kind):
            return {"ticker":ticker,"usd_turnover20":2_000_000,"last_session":"2026-12-18",
                    "distance_pct":3,"base_width_pct":18,"kind":kind}
        anchors = [("small_caps",row("P","expanding"),True),
                   ("small_caps",row("R","nonexpanding"),True),
                   ("small_caps",row("B","frozen_window_or_price_mismatch"),False)]
        captures = [("2026-12-19T08:13:00+00:00",
                     {"small_caps":{"prior_closed_range_break":1}}, anchors)]
        def archives(_archive, _cutoff, *, diagnostics_asof=None):
            return captures if diagnostics_asof is not None else []
        def inspection(record, *_args):
            return record["kind"], ({"mismatch":["resistance"],"input_prefix_sha256":"a"*64}
                                     if record["ticker"] == "B" else None)
        with patch("heartbeat_production_lineage_audit.exact_anchors", side_effect=archives), \
             patch("heartbeat_production_lineage_audit.inspect_anchor", side_effect=inspection), \
             patch("prebreakout_heartbeat_forward.evaluate") as evaluator:
            j = audit_production_lineage(None, {"P": [],"R": []}, date(2026,12,19),
                                         evaluated_at="2026-12-19T13:00:00+00:00")
        evaluator.assert_not_called()
        self.assertEqual(j["full_capture_adjudications"],{})
        self.assertFalse(j["same_day_diagnostics_only"]["included_in_H5"])
        self.assertEqual(j["same_day_diagnostics_only"]["adjudications"],{"prior_closed_range_break":1})
        self.assertEqual(j["exact_mismatch_component_counts"],{"same_day_diagnostic:resistance":1})
        self.assertEqual(len(j["bounded_mismatch_details"][0]["anchor_id"]),64)
        self.assertNotIn("ticker",j["bounded_mismatch_details"][0])


if __name__=="__main__":
    unittest.main()
