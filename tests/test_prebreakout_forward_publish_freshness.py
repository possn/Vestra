"""Forward publisher checks previous genuine evaluation, not newly generated output."""
import datetime
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.defer_main_publish_if_code_pr import forward_publication_overdue
UTC = datetime.timezone.utc


class ForwardPublishFreshnessTests(unittest.TestCase):
    def old_report(self, date):
        return {
            "schema": "vestra_prebreakout_forward_cohorts_v1",
            "price_metadata": {"completed_before_utc_date": date},
        }

    def test_report_fresh_enough_to_respect_open_code_pr(self):
        self.assertFalse(forward_publication_overdue(
            self.old_report("2026-11-07"),
            datetime.datetime(2026, 11, 8, 11, tzinfo=UTC), 48))

    def test_overdue_real_report_unblocks_validated_forward_publication(self):
        self.assertTrue(forward_publication_overdue(
            self.old_report("2026-11-07"),
            datetime.datetime(2026, 11, 9, 1, tzinfo=UTC), 48))

    def test_missing_invalid_future_provenance_does_not_suppress_publication(self):
        now = datetime.datetime(2026, 11, 8, 11, tzinfo=UTC)
        for report in ({}, {"schema": "wrong"},
                       self.old_report("not-a-date"),
                       self.old_report("2026-11-10")):
            with self.subTest(report=report):
                self.assertTrue(forward_publication_overdue(report, now, 48))

    def test_invalid_parameters(self):
        with self.assertRaises(ValueError):
            forward_publication_overdue({}, datetime.datetime(2026, 11, 8), 48)
        with self.assertRaises(ValueError):
            forward_publication_overdue({}, datetime.datetime(2026, 11, 8, tzinfo=UTC), 0)

    def test_forward_refresh_follows_successful_main_scanner_workflow(self):
        workflow = (ROOT / ".github/workflows/refresh-prebreakout-forward-evidence.yml").read_text()
        self.assertIn("workflow_run:", workflow)
        self.assertIn("workflows: ['Refresh prebreakout scanner']", workflow)
        self.assertIn("types: [completed]", workflow)
        self.assertIn("branches: [main]", workflow)
        self.assertIn("github.event.workflow_run.conclusion == 'success'", workflow)
        self.assertIn("ref: main", workflow)

    def test_skipped_scanner_cannot_displace_pending_or_cancel_running_evidence(self):
        workflow = (ROOT / ".github/workflows/refresh-prebreakout-forward-evidence.yml").read_text()
        # Dec 12: 49022281613 was skipped but displaced valid run 49022134193.
        header, jobs = workflow.split("\njobs:\n", 1)
        self.assertNotIn("\nconcurrency:", header)
        admission, _steps = jobs.split("    steps:\n", 1)
        self.assertIn("  evaluate:\n", admission)
        self.assertIn("    if: github.event_name != 'workflow_run' || github.event.workflow_run.conclusion == 'success'", admission)
        self.assertIn("    concurrency:\n      group: refresh-prebreakout-forward-evidence\n      cancel-in-progress: false", admission)

    def test_independent_refresh_runs_after_utc_rollover_without_extra_slots(self):
        workflow = (ROOT / ".github/workflows/refresh-prebreakout-forward-evidence.yml").read_text()
        schedule = workflow.split("  schedule:\n", 1)[1].split("  workflow_dispatch:", 1)[0]
        self.assertEqual([line.strip() for line in schedule.splitlines()
                          if line.strip().startswith("- cron:")],
                         ["- cron: '25 7 * * 2-6'"])

    def test_joint_evaluator_changes_trigger_main_and_tests_gate_publication(self):
        workflow = (ROOT / ".github/workflows/refresh-prebreakout-forward-evidence.yml").read_text()
        push = workflow.split("\n  push:\n", 1)[1].split("\npermissions:", 1)[0]
        self.assertIn("branches: [main]", push)
        dependencies = (
            "scripts/build_prebreakout_forward_cohorts.py",
            "scripts/prebreakout_forward_events.py",
            "scripts/prebreakout_joint_outcome_forward.py",
        )
        test_paths = (
            "tests/test_build_prebreakout_forward_cohorts.py",
            "tests/test_prebreakout_forward_events.py",
            "tests/test_prebreakout_joint_outcome_forward.py",
            "tests/test_prebreakout_joint_identity_capture.py",
        )
        for path in (*dependencies, *test_paths):
            with self.subTest(path=path):
                self.assertIn(f"      - '{path}'", push)
        gate = workflow.split("      - name: Test point-in-time evaluation\n", 1)[1].split("\n      - name:", 1)[0]
        for path in test_paths:
            with self.subTest(path=path):
                self.assertIn(f"python {path}", gate)
        self.assertLess(workflow.index("Test point-in-time evaluation"),
                        workflow.index("Read independently adjusted daily prices"))
        self.assertLess(workflow.index("Test point-in-time evaluation"),
                        workflow.index("Publish matured forward evidence"))

    def test_workflow_snapshots_previous_file_before_evaluation_and_guards_publication(self):
        workflow = (ROOT / ".github/workflows/refresh-prebreakout-forward-evidence.yml").read_text()
        self.assertLess(workflow.index("git show HEAD:data/prebreakout-forward-evidence.json"),
                        workflow.index("python scripts/refresh_prebreakout_forward_evidence.py"))
        self.assertIn("VESTRA_FORWARD_PREVIOUS: /tmp/vestra-prebreakout-forward-previous.json", workflow)
        self.assertIn("--forward-max-staleness-hours 48", workflow)
        self.assertIn("steps.publish_window.outputs.defer != 'true'", workflow)

    def test_benchmark_outage_publishes_only_separate_daily_evidence(self):
        workflow=(ROOT/".github/workflows/refresh-prebreakout-forward-evidence.yml").read_text()
        self.assertIn("id: evaluate_prices",workflow)
        self.assertIn("FULL_EVALUATION: ${{ steps.evaluate_prices.outputs.full_evaluation }}",workflow)
        publish=workflow.split("    - name: Publish matured forward evidence and matching research model",1)[1]
        self.assertLess(publish.index("git add data/heartbeat-daily-transition-forward.json"),
                        publish.index('if [[ "$FULL_EVALUATION" == "true" ]]'))
        gate=publish.split('if [[ "$FULL_EVALUATION" == "true" ]]',1)[1].split('elif',1)[0]
        self.assertIn("python scripts/train_heartbeat_breakout.py",gate)
        self.assertIn("git add data/prebreakout-forward-evidence.json data/prebreakout-transitions.json data/heartbeat-model-evidence.json",gate)

    def test_heartbeat_model_fallback_shares_the_forward_writer_lock(self):
        workflows=ROOT / ".github/workflows"
        forward=(workflows / "refresh-prebreakout-forward-evidence.yml").read_text()
        fallback=(workflows / "train-heartbeat-breakout.yml").read_text()
        trigger=fallback.split("\npermissions:",1)[0]
        self.assertIn("  schedule:",trigger)
        self.assertIn("  workflow_dispatch:",trigger)
        self.assertNotIn("\n  push:",trigger)
        for workflow in (forward,fallback):
            jobs=workflow.split("\njobs:\n",1)[1]
            self.assertIn("    concurrency:\n      group: refresh-prebreakout-forward-evidence\n      cancel-in-progress: false",jobs)
        publish=forward.split("    - name: Publish matured forward evidence and matching research model",1)[1]
        self.assertIn("python scripts/train_heartbeat_breakout.py",publish)
        self.assertIn("git add data/prebreakout-forward-evidence.json data/prebreakout-transitions.json data/heartbeat-model-evidence.json",publish)


if __name__ == "__main__":
    unittest.main()
