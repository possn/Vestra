"""Prospective market-turning archive must never rewrite the future into the past."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from market_turning_prospective_shadow import (
    freeze,matured_shadow_assessment,eligible,freeze_matured_outcomes,prospective_paired_summary,
    forecast_session_timing,PREOPEN,paired_by_model_vintage,MODEL_VERSION,
)

class ProspectiveTurningTests(unittest.TestCase):
    @staticmethod
    def preopen_clock(next_observed):
        return {"created_at":next_observed+"T12:00:00+00:00",
                "freeze_commitment_at":next_observed+"T12:05:00+00:00"}

    @staticmethod
    def paired(anchor, maturity, label, side="bottom", model=0.16, baseline=0.36):
        return {"observation_date":anchor,"matured_asof":maturity,"sides":{side:{
            "observed_event_label":label,"frozen_model_squared_error":model,
            "frozen_baseline_squared_error":baseline,
        }}}

    def test_overlap_preserves_raw_rows_but_not_double_counted_evidence(self):
        rows = [
            self.paired("2026-11-20","2026-12-07",1),
            self.paired("2026-11-23","2026-12-08",0),
            self.paired("2026-12-07","2026-12-21",0),
            self.paired("2026-12-08","2026-12-22",0),
            self.paired("2026-11-23","2026-12-08",0,side="top"),
        ]
        out=prospective_paired_summary(list(reversed(rows)))
        self.assertFalse(out["nonoverlap_proves_independent_episodes"])
        self.assertFalse(out["predictive_validity_established"])
        b=out["sides"]["bottom"]
        self.assertEqual((b["raw_paired_windows"],b["nonoverlapping_paired_windows"]), (4,2))
        self.assertEqual(b["overlapping_windows_excluded"],2)
        self.assertEqual(b["observed_events_nonoverlapping"],1)
        self.assertIsNone(b["model_mean_squared_error_descriptive"])
        self.assertEqual(out["sides"]["top"]["nonoverlapping_paired_windows"],1)

    def test_paired_descriptions_use_the_same_windows_for_each_source(self):
        from datetime import date,timedelta
        start=date(2026,1,1)
        rows=[self.paired((start+timedelta(days=20*i)).isoformat(),
                          (start+timedelta(days=20*i+15)).isoformat(),i%2,
                          model=.12+i*.01,baseline=.45-i*.01) for i in range(8)]
        out=prospective_paired_summary(rows)["sides"]["bottom"]
        self.assertEqual(out["status"],"descriptive_only")
        self.assertEqual(out["observed_events_nonoverlapping"],4)
        self.assertAlmostEqual(out["model_mean_squared_error_descriptive"],.155)
        self.assertAlmostEqual(out["baseline_mean_squared_error_descriptive"],.415)
        short=prospective_paired_summary(rows[:-1])["sides"]["bottom"]
        self.assertEqual(short["status"],"insufficient_nonoverlapping_outcomes")
        self.assertIsNone(short["baseline_mean_squared_error_descriptive"])
        no_events = [self.paired(row["observation_date"],row["matured_asof"],0) for row in rows]
        degenerate = prospective_paired_summary(no_events)["sides"]["bottom"]
        self.assertEqual(degenerate["nonoverlapping_paired_windows"],8)
        self.assertEqual(degenerate["status"],"insufficient_event_diversity")
        self.assertIsNone(degenerate["model_mean_squared_error_descriptive"])

    def test_forecast_feature_versions_never_pool_paired_outcomes(self):
        old=self.paired("2026-11-20","2026-12-07",1)
        new=self.paired("2026-12-08","2026-12-22",0)
        unknown=self.paired("2027-01-04","2027-01-19",1)
        result=paired_by_model_vintage([old,new,unknown],{
            "2026-11-20":"old_v1","2026-12-08":MODEL_VERSION,"2027-01-04":None})
        self.assertEqual(set(result),{"old_v1",MODEL_VERSION})
        self.assertEqual(result["old_v1"]["sides"]["bottom"]["raw_paired_windows"],1)
        self.assertEqual(result[MODEL_VERSION]["sides"]["bottom"]["raw_paired_windows"],1)

    def test_invalid_frozen_loss_fails_closed(self):
        row=self.paired("2026-11-20","2026-12-07",1,model=float("nan"))
        with self.assertRaisesRegex(ValueError,"invalid paired"):
            prospective_paired_summary([row])

    def test_full_forward_session_timing_holiday_and_dst_boundaries(self):
        for anchor, next_day, open_utc in (
            ("2026-11-25","2026-11-27","14:30"),  # Thanksgiving is absent from observed SPY dates
            ("2026-12-23","2026-12-24","14:30"),  # Early close does not change opening
            ("2026-03-06","2026-03-09","13:30"),  # New York switches to daylight saving
        ):
            spy=[{"date":anchor,"close":100.},{"date":next_day,"close":99.}]
            early=next_day+"T11:00:00+00:00"
            boundary=next_day+"T"+open_utc+":00+00:00"
            record={"observation_date":anchor,"created_at":early,"freeze_commitment_at":early}
            self.assertEqual(forecast_session_timing(record,0,spy),PREOPEN)
            self.assertEqual(forecast_session_timing(dict(record,freeze_commitment_at=boundary),0,spy),
                             "frozen_at_or_after_first_forward_session_open")
            self.assertEqual(forecast_session_timing(dict(record,created_at=boundary),0,spy),
                             "started_at_or_after_first_forward_session_open")
            del record["freeze_commitment_at"]
            self.assertEqual(forecast_session_timing(record,0,spy),"legacy_preopen_start_without_freeze_proof")
            self.assertEqual(forecast_session_timing(record,1,spy),"next_observed_spy_session_unavailable")

    def test_missing_first_core_session_cannot_extend_freeze_deadline(self):
        record={"observation_date":"2026-12-14","created_at":"2026-12-16T08:00:00+00:00",
                "freeze_commitment_at":"2026-12-16T08:00:00+00:00"}
        spy=[{"date":"2026-12-14","close":697.43},{"date":"2026-12-16","close":690.}]
        self.assertEqual(forecast_session_timing(record,0,spy),
                         "next_spy_session_disagrees_with_core_calendar")
        spy.insert(1,{"date":"2026-12-15","close":None})
        self.assertEqual(forecast_session_timing(record,0,spy),"next_observed_spy_session_unavailable")
        spy[1]["close"]=688.57
        self.assertEqual(forecast_session_timing(record,0,spy),
                         "started_at_or_after_first_forward_session_open")

    def test_late_legacy_outcome_is_preserved_but_cannot_enter_pair_or_be_recreated(self):
        from datetime import date,timedelta,datetime,timezone
        days=[(date(2026,11,23)+timedelta(days=i)).isoformat() for i in range(20)]
        spy=[{"date":day,"close":100.} for day in days]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            archive,ledger=root/"forecast",root/"outcomes"
            archive.mkdir()
            ledger.mkdir()
            record={
                "schema":"vestra_turning_prospective_shadow_v1",
                "observation_date":days[0],
                "created_at":"2026-11-24T18:56:00.421220+00:00",
                "sides":{"bottom":{"model_output_uncalibrated_not_for_live_display":.47,
                                   "conditional_train_prevalence":.42}}}
            src=json.dumps(record).encode()
            (archive/(days[0]+".json")).write_bytes(src)
            immutable={
                "schema":"vestra_turning_frozen_outcome_v1",
                **self.paired(days[0],days[10],0),
                "frozen_forecast_sha256":hashlib.sha256(src).hexdigest(),
            }
            outcome=ledger/(days[0]+".json")
            old_bytes=json.dumps(immutable).encode()
            outcome.write_bytes(old_bytes)
            as_of=datetime(2026,12,10,tzinfo=timezone.utc)
            result=freeze_matured_outcomes(archive,spy,ledger,as_of)
            self.assertEqual(outcome.read_bytes(),old_bytes)
            self.assertEqual(result["records"],[immutable])
            self.assertEqual(result["timing_eligible_matured_records"],0)
            self.assertEqual(result["timing_excluded_immutable_outcomes"],[
                {"observation_date":days[0],"reason":"started_at_or_after_first_forward_session_open"}])
            self.assertEqual(result["paired_research_summary"]["sides"]["bottom"]["raw_paired_windows"],0)
            outcome.unlink()
            result=freeze_matured_outcomes(archive,spy,ledger,as_of)
            self.assertEqual(result["total_matured_records"],0)
            self.assertFalse(outcome.exists())

    def test_missed_cron_replays_actual_earnings_completion_and_never_backfills(self):
        from datetime import date, datetime
        from market_turning_prospective_shadow import fallback_candidate
        with tempfile.TemporaryDirectory() as tmp:
            archive=Path(tmp)
            # Same-repository Refresh weekly earnings scheduled runs
            # 49500582195 (pre-open) and 49641143025 (after open).
            early=datetime.fromisoformat("2026-12-15T08:48:02+00:00")
            late=datetime.fromisoformat("2026-12-15T20:37:39+00:00")
            self.assertEqual(fallback_candidate(early,archive),date(2026,12,14))
            self.assertIsNone(fallback_candidate(late,archive))
            self.assertIsNone(fallback_candidate(datetime.fromisoformat("2026-12-15T14:30:00+00:00"),archive))
            self.assertIsNone(fallback_candidate(datetime.fromisoformat("2026-03-09T13:30:00+00:00"),archive))
            self.assertEqual(fallback_candidate(datetime.fromisoformat("2026-03-09T13:29:00+00:00"),archive),date(2026,3,6))
            self.assertIsNone(fallback_candidate(datetime.fromisoformat("2026-12-25T13:29:00+00:00"),archive))
            self.assertEqual(fallback_candidate(datetime.fromisoformat("2026-12-28T13:29:00+00:00"),archive),date(2026,12,24))
            (archive/"2026-12-14.json").write_text("{}")
            self.assertIsNone(fallback_candidate(early,archive))

    def test_normal_trigger_stops_before_other_downloads_when_spy_is_unusable(self):
        from datetime import datetime
        from types import SimpleNamespace
        from unittest.mock import patch, Mock
        import market_turning_prospective_shadow as engine
        now=datetime.fromisoformat("2026-12-16T07:35:00+00:00")
        yahoo=SimpleNamespace(download=Mock())
        with (patch.object(engine, "datetime", now=Mock(return_value=now), wraps=datetime),
              patch.dict(sys.modules, {"yfinance":yahoo}),
              patch("refresh_market_turning_feature_lab.normalize_yahoo", return_value=[]),
              patch.object(sys, "argv", ["market_turning_prospective_shadow.py"])):
            with self.assertRaisesRegex(ValueError, "insufficient_historical_spy: 0/1164"):
                engine.main()
        self.assertEqual([call.args[0] for call in yahoo.download.call_args_list], ["SPY"])

    def test_normal_trigger_rejects_stale_long_spy_before_other_downloads(self):
        from datetime import datetime
        from types import SimpleNamespace
        from unittest.mock import patch, Mock
        import market_turning_prospective_shadow as engine
        now=datetime.fromisoformat("2026-12-16T07:35:00+00:00")
        yahoo=SimpleNamespace(download=Mock())
        stale=[{"date":"2026-12-14","close":697.43}]*engine.MINIMUM_SPY_SESSIONS
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(engine,"ARCHIVE",Path(tmp)), \
                patch.object(engine,"datetime",now=Mock(return_value=now),wraps=datetime), \
                patch.dict(sys.modules,{"yfinance":yahoo}), \
                patch.object(engine,"series",return_value=stale), \
                patch("refresh_market_turning_feature_lab.normalize_yahoo",return_value=[]), \
                patch.object(sys,"argv",["market_turning_prospective_shadow.py"]):
            with self.assertRaisesRegex(ValueError, "expected=2026-12-15; last=2026-12-14"):
                engine.main()
            yahoo.download.assert_called_once()
            self.assertEqual(list(Path(tmp).glob("*.json")),[])

    def test_fallback_mismatched_closed_spy_stops_before_other_downloads(self):
        from datetime import datetime
        from types import SimpleNamespace
        from unittest.mock import patch, Mock
        import market_turning_prospective_shadow as engine
        now=datetime.fromisoformat("2026-12-15T08:48:02+00:00")
        yahoo=SimpleNamespace(download=Mock())
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(engine,"ARCHIVE",Path(tmp)), \
                patch.object(engine,"datetime",now=Mock(return_value=now),wraps=datetime), \
                patch.dict(sys.modules,{"yfinance":yahoo}), \
                patch("refresh_market_turning_feature_lab.normalize_yahoo",return_value=[{"date":"2026-12-11","close":1.}]), \
                patch.object(sys,"argv",["shadow","--fallback-observation","2026-12-14"]):
            engine.main()
            yahoo.download.assert_called_once()
            self.assertEqual(yahoo.download.call_args.args,("SPY",))
            self.assertEqual(list(Path(tmp).glob("*.json")),[])

    def test_ineligible_and_missing_data_fail_closed(self):
        from datetime import datetime, timezone
        short={"SPY":[{"date":"2026-11-20","close":100.}]}
        result=freeze(short,datetime(2026,11,21,tzinfo=timezone.utc))
        self.assertFalse(result["available"])

    def test_matured_outcome_is_immutable_under_later_price_revision(self):
        from datetime import date,timedelta,datetime,timezone
        from nyse_arca_core_calendar import core_sessions
        days = core_sessions(date(2026,1,1), date(2026,11,1))[:160]
        spy=[{"date":day.isoformat(), "close":100.-i*.1} for i,day in enumerate(days)]
        day=spy[130]["date"]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            forecast_archive=root/"forecasts"
            outcome_archive=root/"outcomes"
            forecast_archive.mkdir()
            record={
                "schema":"vestra_turning_prospective_shadow_v1",
                "observation_date":day,
                **self.preopen_clock(spy[131]["date"]),
                "sides":{"bottom":{
                    "model_output_uncalibrated_not_for_live_display":.4,
                    "conditional_train_prevalence":.25}},
            }
            (forecast_archive/(day+".json")).write_text(json.dumps(record))
            now=datetime(2026,11,21,tzinfo=timezone.utc)
            first=freeze_matured_outcomes(forecast_archive,spy,outcome_archive,now)
            self.assertEqual(first["total_matured_records"],1)
            immutable=(outcome_archive/(day+".json")).read_bytes()
            revised=[dict(row) for row in spy]
            for row in revised[131:]:
                row["close"]=200.
            later=freeze_matured_outcomes(forecast_archive,revised,outcome_archive,now)
            self.assertEqual((outcome_archive/(day+".json")).read_bytes(),immutable)
            self.assertEqual(first["records"],later["records"])
            self.assertFalse(later["calibrated_probability"])
            self.assertTrue(later["outcomes_append_only"])
            path=forecast_archive/(day+".json")
            path.write_bytes(path.read_bytes()+b" ")
            with self.assertRaisesRegex(ValueError,"frozen_outcome_forecast_hash_mismatch"):
                freeze_matured_outcomes(forecast_archive,revised,outcome_archive,now)
            self.assertEqual((outcome_archive/(day+".json")).read_bytes(),immutable)

    def test_unmatured_forecast_never_creates_outcome(self):
        from datetime import date,timedelta,datetime,timezone
        spy=[{"date":(date(2026,1,1)+timedelta(days=i)).isoformat(),
              "close":100.} for i in range(160)]
        day=spy[155]["date"]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            root.joinpath("forecasts").mkdir()
            rec={"schema":"vestra_turning_prospective_shadow_v1",
                 "observation_date":day,"sides":{}}
            root.joinpath("forecasts",day+".json").write_text(json.dumps(rec))
            out=freeze_matured_outcomes(root/"forecasts",spy,root/"outcomes",
                                       datetime(2026,11,21,tzinfo=timezone.utc))
            self.assertEqual(out["total_matured_records"],0)
            self.assertFalse((root/"outcomes").exists())

    def test_stress_eligibility_uses_only_past(self):
        spy=[{"date":f"2020-01-{i:02d}","close":100.} for i in range(1,27)]
        self.assertFalse(eligible(spy,"bottom"))
        bars=[{"close":100.} for _ in range(125)]+[{"close":91.}]
        self.assertTrue(eligible(bars,"bottom"))
        self.assertFalse(eligible(bars,"top"))
        bars.append({"close":10000.})
        self.assertTrue(eligible(bars[:-1],"bottom"))

    def test_maturation_never_scores_unmatured_or_unfrozen(self):
        from datetime import date
        from nyse_arca_core_calendar import core_sessions
        days = core_sessions(date(2026,1,1), date(2026,11,1))[:160]
        spy=[{"date":day.isoformat(), "close":100.-i*.1} for i,day in enumerate(days)]
        mature_day=spy[130]["date"]
        unmatured_day=spy[155]["date"]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            rec={"schema":"vestra_turning_prospective_shadow_v1",
                 "observation_date":mature_day,
                 **self.preopen_clock(spy[131]["date"]),
                 "sides":{"bottom":{"model_output_uncalibrated_not_for_live_display":.4,
                                    "conditional_train_prevalence":.25}}}
            (root/(mature_day+".json")).write_text(json.dumps(rec))
            latest={"schema":rec["schema"],"observation_date":unmatured_day,
                    **self.preopen_clock(spy[156]["date"]),
                    "sides":rec["sides"]}
            (root/(unmatured_day+".json")).write_text(json.dumps(latest))
            out=matured_shadow_assessment(root,spy)
            self.assertEqual(out["total_matured_records"],1)
            self.assertEqual(out["records"][0]["observation_date"],mature_day)
            self.assertFalse(out["calibrated_probability"])
            omitted = spy[:133] + spy[134:]
            out = matured_shadow_assessment(root,omitted)
            self.assertEqual(out["total_matured_records"],0)
            self.assertEqual(out["forecast_timing_by_observation_date"][mature_day],
                             "outcome_window_disagrees_with_core_calendar")

if __name__=="__main__":
    unittest.main()
