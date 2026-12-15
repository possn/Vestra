#!/usr/bin/env python3
"""Recovery from a separate workflow must retain due and immutable-slot guards."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
RECOVERY=ROOT/".github/workflows/recover-prebreakout-independent.yml"
SCANNER=ROOT/".github/workflows/refresh-prebreakout-scanner.yml"
sys.path.insert(0,str(ROOT/"scripts"))
from check_prebreakout_scan_due import should_scan, earnings_clock_in_current_slot, utc_slot_key

class IndependentRecoveryContract(unittest.TestCase):
    def test_dispatch_from_unrelated_dashboard_workflow(self):
        s=RECOVERY.read_text(encoding="utf-8")
        self.assertIn('workflows: ["Update dashboard news", "Update macro events", "Production smoke", "Refresh weekly earnings"]',s)
        self.assertIn("types: [completed]",s)
        self.assertIn("github.event.workflow_run.event == 'schedule'",s)
        self.assertIn("actions: write",s)
        self.assertNotIn("refresh-prebreakout-scanner",s.split("jobs:",1)[0])

    def test_production_smoke_requires_scheduled_success_on_main_inside_same_repository(self):
        source=RECOVERY.read_text(encoding="utf-8")
        gate=source.split("    if: >-\n",1)[1].split("    runs-on:",1)[0]
        self.assertEqual(" ".join(gate.split()),
            "github.event_name == 'workflow_dispatch' || github.event_name == 'push' || "
            "(github.event_name == 'workflow_run' && github.event.workflow_run.event == 'schedule' && "
            "((github.event.workflow_run.name != 'Production smoke' && "
            "github.event.workflow_run.name != 'Refresh weekly earnings') || "
            "(github.event.workflow_run.conclusion == 'success' && "
            "github.event.workflow_run.head_branch == 'main' && "
            "github.event.workflow_run.head_repository.full_name == github.repository)))")

    def test_exact_earnings_run_recovers_only_its_original_due_slot(self):
        started = "2026-12-15T08:45:45Z"
        completed = "2026-12-15T08:48:02Z"
        now = datetime.fromisoformat("2026-12-15T08:49:00+00:00")
        self.assertTrue(earnings_clock_in_current_slot(now, started, completed))
        self.assertEqual(utc_slot_key(now), "2026-12-15-slot1")
        self.assertIn('EXPECTED_SCANNER_SLOT: ${{ inputs.expected_slot }}', SCANNER.read_text())
        self.assertIn('-f expected_slot="$EXPECTED_SCANNER_SLOT"', RECOVERY.read_text())
        with TemporaryDirectory() as folder:
            root = Path(folder)
            slots = root / "2026" / "slots"
            slots.mkdir(parents=True)
            (slots / "2026-12-15-slot0.json").write_text("{}")
            self.assertTrue(should_scan(now, root))
            (slots / "2026-12-15-slot1.json").write_text("{}")
            self.assertFalse(should_scan(now, root))
        self.assertFalse(earnings_clock_in_current_slot(
            datetime.fromisoformat("2026-12-15T14:10:00+00:00"), started, completed))
        self.assertFalse(earnings_clock_in_current_slot(
            now, "2026-12-15T05:59:00Z", completed))
        self.assertFalse(earnings_clock_in_current_slot(now, None, completed))
        self.assertFalse(earnings_clock_in_current_slot(now, started, "2026-12-15T09:00:00Z"))

    def test_real_smoke_clock_replay_recovers_only_unpublished_slot(self):
        # Workflow run 48813135598 completed successfully at this time. The
        # published tree 489bdd5 has slots 0 and 1, but no 2026-12-11 slot 2.
        now=datetime.fromisoformat("2026-12-11T15:25:44+00:00")
        with TemporaryDirectory() as folder:
            root=Path(folder)
            slots=root/"2026"/"slots"
            slots.mkdir(parents=True)
            for i in (0,1):
                (slots/f"2026-12-11-slot{i}.json").write_text("{}")
            self.assertTrue(should_scan(now,root))
            # Never collect again after the canonical path wrote the slot.
            (slots/"2026-12-11-slot2.json").write_text("{}")
            self.assertFalse(should_scan(now,root))

    def test_code_push_retries_only_when_slot_is_due(self):
        s=RECOVERY.read_text(encoding="utf-8")
        self.assertIn("push:\n    branches: [main]",s)
        self.assertIn("'.github/workflows/recover-prebreakout-independent.yml'",s)
        self.assertIn("github.event_name == 'push'",s)
        self.assertLess(s.index("python scripts/check_prebreakout_scan_due.py"),
                        s.index("gh workflow run refresh-prebreakout-scanner.yml --ref main"))

    def test_due_check_precedes_canonical_dispatch(self):
        s=RECOVERY.read_text(encoding="utf-8")
        check="python scripts/check_prebreakout_scan_due.py"
        dispatch="gh workflow run refresh-prebreakout-scanner.yml --ref main"
        self.assertIn("ref: main",s)
        self.assertLess(s.index(check),s.index(dispatch))
        self.assertIn("if: steps.scan_due.outputs.scan == 'true'",s)
        self.assertIn("cancel-in-progress: false",s)
        self.assertIn("group: refresh-prebreakout-scanner",SCANNER.read_text(encoding="utf-8"))

if __name__=="__main__":
    unittest.main()
