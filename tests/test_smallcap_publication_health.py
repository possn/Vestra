import importlib.util
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("smallcap_health", ROOT / "scripts/check_smallcap_publication.py")
health = importlib.util.module_from_spec(spec)
spec.loader.exec_module(health)


class SmallcapPublishedHealthTests(unittest.TestCase):
    def test_recent_publication_without_session_policy_is_not_healthy(self):
        now=datetime(2026,12,23,20,35,tzinfo=timezone.utc)
        old={**self.report,"generated_at":"2026-12-23T17:21:04.526613+00:00"}
        self.assertEqual(health.assess_publication(old,now),
                         {"status":"invalid","reason":"missing_chart_session_policy"})
        claimed={**old,"chart_session_policy":health.CHART_SESSION_POLICY}
        self.assertEqual(health.assess_publication(claimed,now)["reason"],
                         "unreconciled_chart_session_integrity")
        valid={**claimed,"provider_tickers_attempted":2,
               "provider_attempt_status_counts":{"known_us_sessions_incomplete":1,"invalid_ohlcv":1},
               "chart_session_integrity_counts":{"known_us_sessions_incomplete":1,"chart_not_evaluable_before_calendar":1}}
        self.assertEqual(health.assess_publication(valid,now)["status"],"healthy")
        # A fully reconciled failed provider cycle is a truthful publication,
        # not a reason to run unbounded repeated provider requests.
        self.assertEqual(health.assess_publication({**old,"generated_at":"2026-12-23T14:59:59+00:00"} ,now)["status"],"healthy")

    def test_calendar_census_must_reconcile_with_fresh_attempts(self):
        valid={**self.report,"provider_tickers_attempted":2,
               "provider_attempt_status_counts":{"evaluable_ohlcv":1,"known_us_sessions_incomplete":1},
               "chart_session_policy":"known_us_core_session_continuity_v1",
               "chart_session_integrity_counts":{"known_us_sessions_complete":1,"known_us_sessions_incomplete":1}}
        self.assertEqual(health.assess_publication(valid,self.now)["status"],"healthy")
        for counts in ({"known_us_sessions_complete":2},
                       {"known_us_sessions_complete":1,"known_us_sessions_incomplete":2},
                       {"known_us_sessions_incomplete":1,"chart_not_evaluable_before_calendar":1}):
            self.assertEqual(health.assess_publication({**valid,"chart_session_integrity_counts":counts},
                    self.now)["reason"],"unreconciled_chart_session_integrity")

    def test_independent_vcp_geometry_must_match_observations(self):
        valid = {**self.report,
                 "independent_geometry_audit": {
                     "scope": "evaluable_liquid_series_including_ma_rejections",
                     "liquid_evaluable_rows": 1, "geometry_diagnosed_rows": 1,
                     "base_width_pass": 1, "contractions_pass": 1, "both_pass": 1,
                     "not_eligibility_or_success_probability": True},
                 "observations": [
                     {"ticker": "A", "status": "evaluable_ohlcv",
                      "technical_geometry_shadow": {"base_width_pass": True,
                                                    "contractions_pass": True,
                                                    "both_pass": True}},
                     {"ticker": "B", "status": "invalid_ohlcv"}]}
        self.assertEqual(health.assess_publication(valid, self.now)["status"], "healthy")
        for field, wrong in [("liquid_evaluable_rows", 0),
                             ("geometry_diagnosed_rows", 0),
                             ("base_width_pass", 0),
                             ("contractions_pass", 0),
                             ("both_pass", 0),
                             ("not_eligibility_or_success_probability", False)]:
            with self.subTest(field=field):
                audit = {**valid["independent_geometry_audit"], field: wrong}
                verdict = health.assess_publication(
                    {**valid, "independent_geometry_audit": audit}, self.now)
                self.assertEqual(verdict["reason"], "unreconciled_vcp_geometry")
        inconsistent = [{**valid["observations"][0],
                         "technical_geometry_shadow": {"base_width_pass": False,
                                                       "contractions_pass": True,
                                                       "both_pass": True}},
                        valid["observations"][1]]
        self.assertEqual(health.assess_publication(
            {**valid, "observations": inconsistent,
             "independent_geometry_audit": {
                 **valid["independent_geometry_audit"], "base_width_pass": 0}},
            self.now)["reason"], "inconsistent_vcp_geometry_flags")

    def test_continuous_geometry_measurement_coverage_reconciles(self):
        values = {key: 12.5 for key in
                  ("prior_width_pct", "base_width_pct", "w1_pct", "w2_pct", "w3_pct")}
        row = {"ticker": "A", "status": "evaluable_ohlcv",
               "technical_geometry_shadow": {"base_width_pass": False,
                   "contractions_pass": False, "both_pass": False, **values}}
        audit = {"scope": "evaluable_liquid_series_including_ma_rejections",
                 "liquid_evaluable_rows": 1, "geometry_diagnosed_rows": 1,
                 "continuous_geometry_measurement_rows": 1,
                 "legacy_boolean_only_geometry_rows": 0,
                 "base_width_pass": 0, "contractions_pass": 0, "both_pass": 0,
                 "not_eligibility_or_success_probability": True}
        valid = {**self.report, "observations": [row, self.report["observations"][1]],
                 "independent_geometry_audit": audit}
        self.assertEqual(health.assess_publication(valid, self.now)["status"], "healthy")
        for key, wrong in [("continuous_geometry_measurement_rows", 0),
                           ("legacy_boolean_only_geometry_rows", 1)]:
            with self.subTest(key=key):
                invalid = {**valid, "independent_geometry_audit": {**audit, key: wrong}}
                self.assertEqual(health.assess_publication(invalid, self.now)["reason"],
                                 "unreconciled_vcp_geometry_measurement_coverage")
        missing_measure = {**row, "technical_geometry_shadow": {
            **row["technical_geometry_shadow"], "w3_pct": None}}
        legacy = {**valid, "observations": [missing_measure, self.report["observations"][1]],
                  "independent_geometry_audit": {**audit,
                      "continuous_geometry_measurement_rows": 0,
                      "legacy_boolean_only_geometry_rows": 1}}
        self.assertEqual(health.assess_publication(legacy, self.now)["status"], "healthy")

    def test_ma_detail_rollup_must_reconcile(self):
        row={"ticker":"A","status":"evaluable_ohlcv",
             "technical_first_rejection":"moving_average_structure",
             "technical_failed_ma_checks":["ma50_rising_10"]}
        valid={**self.report,"observations":[row,self.report["observations"][1]],
               "technical_structure_audit":{"ma_rejected_rows":1,
                   "diagnosed_ma_rejected_rows":1,
                   "nonexclusive_failed_check_counts":{"ma50_rising_10":1},
                   "not_independent_pass_rates":True}}
        self.assertEqual(health.assess_publication(valid,self.now)["status"],"healthy")
        invalid={**valid,"technical_structure_audit":{
            **valid["technical_structure_audit"],"diagnosed_ma_rejected_rows":0}}
        self.assertEqual(health.assess_publication(invalid,self.now)["reason"],
                         "unreconciled_ma_diagnostics")

    def test_technical_gate_rollup_must_match_per_ticker_evidence(self):
        valid={**self.report,
               "technical_first_rejection_counts":{"not_recorded_legacy":1}}
        self.assertEqual(health.assess_publication(valid,self.now)["status"],"healthy")
        invalid={**valid,"technical_first_rejection_counts":{"passed_structural_gates":1}}
        self.assertEqual(health.assess_publication(invalid,self.now)["reason"],
                         "unreconciled_technical_gate_counts")

    def setUp(self):
        self.now = datetime(2026, 11, 9, 21, 40, tzinfo=timezone.utc)
        self.report = {
            "schema": "vestra_breakout_lab_smallcap_ohlcv_research_v1",
            "generated_at": (self.now - timedelta(hours=7)).isoformat(),
            "universe_100m_500m_count": 3,
            "evaluable_ohlcv": 1,
            "distinct_tickers_observed": 2,
            "not_observed": 1,
            "observations": [
                {"ticker": "A", "status": "evaluable_ohlcv"},
                {"ticker": "B", "status": "invalid_ohlcv"},
            ],
        }

    def test_healthy_and_exact_age_limit(self):
        self.assertEqual(health.assess_publication(self.report, self.now)["status"], "healthy")
        self.report["generated_at"] = (self.now - timedelta(hours=8)).isoformat()
        self.assertEqual(health.assess_publication(self.report, self.now)["status"], "healthy")

    def test_stale_and_future_publications_fail_closed(self):
        self.report["generated_at"] = (self.now - timedelta(hours=8, seconds=1)).isoformat()
        self.assertEqual(health.assess_publication(self.report, self.now)["reason"],
                         "publication_age_exceeded")
        self.report["generated_at"] = (self.now + timedelta(minutes=6)).isoformat()
        self.assertEqual(health.assess_publication(self.report, self.now)["reason"],
                         "future_generated_at")
        self.report["generated_at"] = "2026-11-09T21:40:00"
        self.assertEqual(health.assess_publication(self.report, self.now)["reason"],
                         "naive_generated_at")

    def test_rollup_counters_and_unique_tickers_are_verified(self):
        cases = [
            ("evaluable_ohlcv", 2, "unreconciled_evaluable_count"),
            ("not_observed", 0, "unreconciled_unobserved_count"),
            ("distinct_tickers_observed", 1, "invalid_coverage_counts"),
            ("universe_100m_500m_count", 1, "invalid_coverage_counts"),
        ]
        for field, value, expected in cases:
            with self.subTest(field=field):
                report = {**self.report, field: value}
                self.assertEqual(health.assess_publication(report, self.now)["reason"], expected)
        report = {**self.report, "observations": [
            {"ticker": "A", "status": "evaluable_ohlcv"},
            {"ticker": "A", "status": "invalid_ohlcv"},
        ]}
        self.assertEqual(health.assess_publication(report, self.now)["reason"],
                         "duplicate_or_missing_ticker")

    def test_modern_rolling_observations_must_be_individually_recent(self):
        valid = {**self.report, "coverage_window_hours": 96,
                 "observations": [
                     {"ticker": "A", "status": "evaluable_ohlcv",
                      "observation_checked_at": self.report["generated_at"]},
                     {"ticker": "B", "status": "invalid_ohlcv",
                      "observation_checked_at": self.report["generated_at"]},
                 ]}
        self.assertEqual(health.assess_publication(valid, self.now)["status"], "healthy")
        checked = datetime.fromisoformat(valid["generated_at"])
        for raw, reason in [
            ((checked - timedelta(hours=96, seconds=1)).isoformat(),
             "out_of_window_rolling_observation"),
            ((checked + timedelta(seconds=1)).isoformat(),
             "out_of_window_rolling_observation"),
            ("bad", "invalid_rolling_observation_timestamp"),
            ("2026-11-09T00:00:00", "invalid_rolling_observation_timestamp"),
            (None, "missing_rolling_observation_timestamp"),
        ]:
            with self.subTest(raw=raw):
                rows = [*valid["observations"]]
                rows[0] = {**rows[0], "observation_checked_at": raw}
                outcome = health.assess_publication({**valid, "observations": rows}, self.now)
                self.assertEqual(outcome["reason"], reason)
        for hours in (0, -1, 169, True, "96"):
            with self.subTest(window=hours):
                self.assertEqual(
                    health.assess_publication({**valid, "coverage_window_hours": hours}, self.now)["reason"],
                    "invalid_rolling_window_hours")
        # Legacy artifacts without a declared rolling window retain their old contract.
        self.assertEqual(health.assess_publication(self.report, self.now)["status"], "healthy")

    def test_optional_published_rollups_must_reconcile(self):
        valid = {**self.report, "observed_incomplete": 1, "universe_coverage_pct": 33.33}
        self.assertEqual(health.assess_publication(valid, self.now)["status"], "healthy")
        for field, value, reason in [
            ("observed_incomplete", 0, "unreconciled_incomplete_count"),
            ("observed_incomplete", True, "unreconciled_incomplete_count"),
            ("universe_coverage_pct", 66.67, "unreconciled_coverage_percentage"),
            ("universe_coverage_pct", True, "unreconciled_coverage_percentage"),
        ]:
            with self.subTest(field=field, value=value):
                self.assertEqual(health.assess_publication({**valid, field: value}, self.now)["reason"], reason)

    def test_fresh_provider_diagnostics_reconcile_without_confusing_rolling_window(self):
        valid = {**self.report,
                 "provider_tickers_attempted": 1,
                 "provider_attempt_status_counts": {"provider_error": 1},
                 "provider_error_type_counts": {"TimeoutError": 1}}
        # Fresh attempts can differ from rolling observed OHLCV.
        self.assertEqual(health.assess_publication(valid, self.now)["status"], "healthy")
        for changes, reason in [
            ({"provider_tickers_attempted": 2}, "unreconciled_provider_attempt_counts"),
            ({"provider_attempt_status_counts": {"provider_error": True}},
             "unreconciled_provider_attempt_counts"),
            ({"provider_attempt_status_counts": {"provider_error": -1}},
             "unreconciled_provider_attempt_counts"),
            ({"provider_attempt_status_counts": {"provider_error": 4},
              "provider_tickers_attempted": 4}, "unreconciled_provider_attempt_counts"),
            ({"provider_error_type_counts": {"TimeoutError": 2}},
             "unreconciled_provider_error_types"),
            ({"provider_error_type_counts": {"TimeoutError": True}},
             "unreconciled_provider_error_types"),
        ]:
            with self.subTest(changes=changes):
                self.assertEqual(health.assess_publication({**valid, **changes}, self.now)["reason"], reason)

    def test_schema_is_not_assumed_current(self):
        report = {**self.report, "schema": "unknown"}
        self.assertEqual(health.assess_publication(report, self.now)["reason"], "invalid_schema")

    def test_watchdog_runs_independently_every_day(self):
        workflow = (ROOT / ".github/workflows/smallcap-publication-health.yml").read_text()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("40 9,15,17,21 * * *", workflow)
        self.assertIn("ref: main", workflow)
        self.assertIn("scripts/check_smallcap_publication.py --max-age-hours 8", workflow)
        self.assertIn("if: always()", workflow)
        self.assertNotIn("yfinance", workflow)
        self.assertNotIn("contents: write", workflow)

    def test_recovery_only_dispatches_after_failed_health_and_caps_provider_budget(self):
        recovery = (ROOT / ".github/workflows/recover-smallcap-publication.yml").read_text()
        self.assertIn('workflows: ["Smallcap published-data health"]', recovery)
        self.assertIn("github.event.workflow_run.conclusion == 'failure'", recovery)
        self.assertIn('actions: write', recovery)
        self.assertIn('contents: read', recovery)
        self.assertIn('smallcap-prebreakout-research.yml --repo "$GITHUB_REPOSITORY" --ref main -f budget=64', recovery)
        self.assertIn('status=="in_progress"', recovery)
        self.assertNotIn('yfinance', recovery)


if __name__ == "__main__":
    unittest.main()
