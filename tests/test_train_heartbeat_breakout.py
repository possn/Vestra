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


if __name__=="__main__":
    unittest.main()
