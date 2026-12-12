import unittest
from datetime import datetime, timedelta, timezone
from research.prebreakout.smallcap_accumulation_forward import candidate, candidate_rejection, reconcile_accumulation, experimental_distance_band

class AccumulationTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,11,27,tzinfo=timezone.utc)
        self.row={"ticker":"ABC","status":"evaluable_ohlcv","currency":"USD",
            "last_session":"2026-11-26","average_dollar_volume_20_usd":2_000_000,
            "technical_evidence_shadow":{"atr14_to_prior46":.7,"normalized_obv_change20":.2,
                "chaikin_money_flow20":.1,"relative_return_20_vs_spy_pct":2},
            "technical_prebreakout_lineage":{"unbroken_prebreakout_position":True,
                "prior_confirmed_breakouts_in_base":0,"distance_to_pivot_pct":5,
                "prebase_impulse_pct":10,"prior_confirmed_breakouts_before_base":0,
                "prebase_volume_lineage_complete":True},
            "technical_base_anchor":{"session":"2026-11-26","adjusted_close":100,
                "adjusted_pivot_high":105,"observed_last_high":104}}
    def test_candidate_requires_all_evidence_and_unbroken_pivot(self):
        self.assertTrue(candidate(self.row,self.now))
        self.row["technical_base_anchor"]["observed_last_high"]=106
        self.assertFalse(candidate(self.row,self.now))
        self.row["technical_base_anchor"]["observed_last_high"]=104
        self.row["technical_evidence_shadow"]["chaikin_money_flow20"]=None
        self.assertFalse(candidate(self.row,self.now))
    def test_previous_breakout_and_unknown_lineage_rejected(self):
        lineage=self.row["technical_prebreakout_lineage"]
        lineage["prior_confirmed_breakouts_before_base"]=1
        self.assertFalse(candidate(self.row,self.now))
        lineage["prior_confirmed_breakouts_before_base"]=0
        lineage["prebase_impulse_pct"]=25
        self.assertFalse(candidate(self.row,self.now))
        lineage["prebase_impulse_pct"]=10
        lineage["prebase_volume_lineage_complete"]=False
        self.assertFalse(candidate(self.row,self.now))
    def test_anchor_frozen_and_later_outcome_observed(self):
        current={"observations":[self.row]}
        history={"ABC":[["2026-11-26",100]]}
        spy={"2026-11-26":200}
        first=reconcile_accumulation({},current,history,spy,self.now)
        self.assertEqual(len(first["accumulation_episodes"]),1)
        self.assertEqual(first["accumulation_episodes"][0]["outcomes"],{})
        duplicate=reconcile_accumulation(first,current,history,spy,self.now+timedelta(hours=4))
        self.assertEqual(len(duplicate["accumulation_episodes"]),1)
        dates=["2026-11-27","2026-11-30","2026-12-01","2026-12-02","2026-12-03"]
        history["ABC"] += [[d,101+i] for i,d in enumerate(dates)]
        spy.update({d:201+i for i,d in enumerate(dates)})
        later=reconcile_accumulation(first,{"observations":[]},history,spy,datetime(2026,12,4,tzinfo=timezone.utc))
        self.assertEqual(later["accumulation_audit"]["matured_by_horizon"]["5"],1)
        self.assertEqual(first["accumulation_episodes"][0]["outcomes"],{})
    def test_no_new_anchor_from_retained_observation(self):
        result=reconcile_accumulation({},{"observations":[self.row]}, {},{"2026-11-26":200},self.now)
        self.assertEqual(result["accumulation_episodes"],[])

    def test_fresh_funnel_and_anchor_conservation(self):
        from copy import deepcopy
        bad=deepcopy(self.row)
        bad["ticker"]="DEF"
        bad["technical_evidence_shadow"]["atr14_to_prior46"]=.9
        self.assertEqual(candidate_rejection(bad,self.now),"atr_compression")
        result=reconcile_accumulation({},{"observations":[self.row,bad,{"status":"provider_error"}]},
                                      {},{},self.now)["accumulation_audit"]
        self.assertEqual(result["fresh_rows_evaluated"],3)
        self.assertEqual(result["first_rejection_counts"],
                         {"passed":1,"atr_compression":1,"ohlcv_not_evaluable":1})
        self.assertEqual(result["anchor_disposition_counts"],{"fresh_history_missing":1})
        self.assertEqual(result["episodes"],0)

    def test_composite_pivot_rejection_is_explained_without_relaxation(self):
        from copy import deepcopy
        for close,high,reason in ((90,91,"below_pivot_but_too_distant"),
                                  (106,107,"close_at_or_above_pivot"),
                                  (100,106,"intraday_pivot_touched"),
                                  (100,104,"unbroken_position_not_established")):
            row=deepcopy(self.row)
            row["technical_prebreakout_lineage"]["unbroken_prebreakout_position"]=False
            row["technical_base_anchor"].update(adjusted_close=close,observed_last_high=high)
            self.assertEqual(candidate_rejection(row,self.now),reason)
            self.assertFalse(candidate(row,self.now))

    def test_experimental_distance_bands_keep_other_gates(self):
        from copy import deepcopy
        self.assertEqual(experimental_distance_band(self.row,self.now),"near_0_8")
        for pivot,band in ((110,"early_8_15"),(120,"emerging_15_25"),(126,None)):
            row=deepcopy(self.row)
            row["technical_base_anchor"]["adjusted_pivot_high"]=pivot
            row["technical_prebreakout_lineage"].update(
                unbroken_prebreakout_position=False,distance_to_pivot_pct=pivot-100)
            self.assertEqual(experimental_distance_band(row,self.now),band)
            self.assertFalse(candidate(row,self.now))
            row["technical_evidence_shadow"]["chaikin_money_flow20"]=0
            self.assertIsNone(experimental_distance_band(row,self.now))
        row=deepcopy(self.row)
        row["technical_base_anchor"].update(adjusted_pivot_high=120,observed_last_high=120)
        row["technical_prebreakout_lineage"].update(
            unbroken_prebreakout_position=False,distance_to_pivot_pct=20)
        self.assertIsNone(experimental_distance_band(row,self.now))

    def test_distance_cohort_is_separate_and_first_band_frozen(self):
        from copy import deepcopy
        row=deepcopy(self.row)
        row["technical_base_anchor"]["adjusted_pivot_high"]=120
        row["technical_prebreakout_lineage"].update(unbroken_prebreakout_position=False,distance_to_pivot_pct=20)
        history={"ABC":[["2026-11-26",100]]}
        spy={"2026-11-26":200}
        first=reconcile_accumulation({},{"observations":[row]},history,spy,self.now)
        self.assertEqual(first["accumulation_episodes"],[])
        self.assertEqual(len(first["distance_band_episodes"]),1)
        self.assertEqual(first["distance_band_episodes"][0]["anchor_band"],"emerging_15_25")
        later=reconcile_accumulation(first,{"observations":[self.row]},history,spy,self.now+timedelta(hours=1))
        self.assertEqual(len(later["distance_band_episodes"]),1)
        self.assertEqual(later["distance_band_episodes"][0]["anchor_band"],"emerging_15_25")
        self.assertEqual(len(later["accumulation_episodes"]),1)
        dates=["2026-11-27","2026-11-30","2026-12-01","2026-12-02","2026-12-03"]
        history["ABC"] += [[d,101+i] for i,d in enumerate(dates)]
        spy.update({d:201+i for i,d in enumerate(dates)})
        mature=reconcile_accumulation(later,{"observations":[]},history,spy,datetime(2026,12,4,tzinfo=timezone.utc))
        report=mature["accumulation_audit"]["distance_band_experiment"]["prospective"]["by_band"]
        self.assertEqual(report["emerging_15_25"]["horizons"]["5"]["reference_close_observed"],1)
        self.assertEqual(report["near_0_8"]["episodes"],0)
        self.assertEqual(first["distance_band_episodes"][0]["outcomes"],{})

    def test_noncontracting_comparator_is_separate_and_keeps_other_gates(self):
        from copy import deepcopy
        from research.prebreakout.smallcap_accumulation_forward import atr_comparator_band
        row=deepcopy(self.row)
        row["technical_evidence_shadow"]["atr14_to_prior46"]=1.2
        self.assertEqual(atr_comparator_band(row,self.now),"near_0_8")
        self.assertFalse(candidate(row,self.now))
        result=reconcile_accumulation({},{"observations":[row]},
            {"ABC":[["2026-11-26",100]]},{"2026-11-26":200},self.now)
        self.assertEqual(result["accumulation_episodes"],[])
        self.assertEqual(result["incremental_atr_episodes"],[])
        self.assertEqual(len(result["atr_comparator_episodes"]),1)
        row["technical_evidence_shadow"]["chaikin_money_flow20"]=0
        self.assertIsNone(atr_comparator_band(row,self.now))
        row["technical_evidence_shadow"]["chaikin_money_flow20"]=.1
        row["technical_evidence_shadow"]["atr14_to_prior46"]=2.0
        self.assertIsNone(atr_comparator_band(row,self.now))

    def test_paired_atr_experiment_changes_only_compression(self):
        from copy import deepcopy
        row=deepcopy(self.row)
        row["technical_evidence_shadow"]["atr14_to_prior46"]=.9
        self.assertIsNone(experimental_distance_band(row,self.now))
        self.assertEqual(experimental_distance_band(row,self.now,atr_limit=1.0),"near_0_8")
        row["technical_base_anchor"]["adjusted_pivot_high"]=120
        row["technical_prebreakout_lineage"].update(unbroken_prebreakout_position=False,distance_to_pivot_pct=20)
        result=reconcile_accumulation({},{"observations":[row]},{},{},self.now)
        audit=result["accumulation_audit"]["distance_band_experiment"]
        self.assertEqual(audit["paired_atr_experiment"]["counts_by_limit"]["1.0"]["emerging_15_25"],1)
        self.assertEqual(audit["paired_atr_experiment"]["counts_by_limit"]["0.8"]["emerging_15_25"],0)
        self.assertEqual(audit["extended_distance_first_rejections"],{"atr_compression":1})
        self.assertEqual(result["distance_band_episodes"],[])
        row["technical_evidence_shadow"]["chaikin_money_flow20"]=0
        self.assertIsNone(experimental_distance_band(row,self.now,atr_limit=1.0))
        row["technical_evidence_shadow"]["chaikin_money_flow20"]=.1
        row["technical_base_anchor"]["observed_last_high"]=120
        self.assertIsNone(experimental_distance_band(row,self.now,atr_limit=1.0))

    def test_incremental_atr_archive_keeps_strict_cohort_separate(self):
        from copy import deepcopy
        row=deepcopy(self.row)
        row["technical_evidence_shadow"]["atr14_to_prior46"]=.9
        row["technical_base_anchor"]["adjusted_pivot_high"]=110
        row["technical_prebreakout_lineage"].update(unbroken_prebreakout_position=False,distance_to_pivot_pct=10)
        history={"ABC":[["2026-11-26",100]]}
        spy={"2026-11-26":200}
        first=reconcile_accumulation({},{"observations":[row]},history,spy,self.now)
        self.assertEqual(first["distance_band_episodes"],[])
        self.assertEqual(first["accumulation_episodes"],[])
        self.assertEqual(len(first["incremental_atr_episodes"]),1)
        self.assertEqual(first["incremental_atr_episodes"][0]["anchor_band"],"early_8_15")
        self.assertEqual(first["incremental_atr_episodes"][0]["anchor_atr_limit"],1.0)
        audit=first["accumulation_audit"]["distance_band_experiment"]["paired_atr_experiment"]
        self.assertEqual(audit["incremental_examples"][0]["ticker"],"ABC")
        later=reconcile_accumulation(first,{"observations":[self.row]},history,spy,self.now+timedelta(hours=1))
        self.assertEqual(len(later["incremental_atr_episodes"]),1)
        self.assertEqual(len(later["distance_band_episodes"]),1)
        self.assertEqual(later["incremental_atr_episodes"][0]["anchor_band"],"early_8_15")
        dates=["2026-11-27","2026-11-30","2026-12-01","2026-12-02","2026-12-03"]
        history["ABC"] += [[d,101+i] for i,d in enumerate(dates)]
        spy.update({d:201+i for i,d in enumerate(dates)})
        mature=reconcile_accumulation(later,{"observations":[]},history,spy,datetime(2026,12,4,tzinfo=timezone.utc))
        report=mature["accumulation_audit"]["distance_band_experiment"]["paired_atr_experiment"]["incremental_prospective"]["by_band"]
        self.assertEqual(report["early_8_15"]["horizons"]["5"]["reference_close_observed"],1)
        self.assertEqual(report["early_8_15"]["horizons"]["5"]["median_max_drawdown_pct"],0)
        self.assertEqual(first["incremental_atr_episodes"][0]["outcomes"],{})
