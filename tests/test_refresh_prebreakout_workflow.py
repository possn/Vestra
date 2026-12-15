from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
WORKFLOW=ROOT/".github/workflows/refresh-prebreakout-scanner.yml"

class RecoveryWorkflowContractTests(unittest.TestCase):
    def test_heartbeat_engine_changes_trigger_scanner_validation_and_push_scan(self):
        text=WORKFLOW.read_text()
        self.assertIn("scripts/prebreakout_recovery_setup.py",text)
        self.assertIn("python tests/test_prebreakout_recovery_setup.py",text)
        self.assertIn("workflow_dispatch:",text)
        self.assertIn("expected_slot:",text)
        self.assertIn("--force-current-slot",text)
        self.assertIn('GITHUB_EVENT_NAME',text)

if __name__=="__main__":
    unittest.main()
