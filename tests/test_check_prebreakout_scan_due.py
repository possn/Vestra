import importlib.util
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
spec=importlib.util.spec_from_file_location("due", ROOT/"scripts/check_prebreakout_scan_due.py")
mod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class DueContract(unittest.TestCase):
    def at(self,hour,minute=35,day=15):
        return datetime(2026,10,day,hour,minute,tzinfo=timezone.utc)

    def test_real_retry_only_after_scheduled_slot(self):
        with tempfile.TemporaryDirectory() as directory:
            archive=Path(directory)
            self.assertFalse(mod.should_scan(self.at(20,9),archive))
            self.assertTrue(mod.should_scan(self.at(20,10),archive))
            self.assertTrue(mod.should_scan(self.at(21),archive))
            self.assertTrue(mod.should_scan(self.at(23),archive))
            self.assertFalse(mod.should_scan(self.at(18),archive))
            self.assertFalse(mod.should_scan(self.at(0),archive))

    def test_immutable_slot_never_republished(self):
        with tempfile.TemporaryDirectory() as directory:
            archive=Path(directory)
            path=archive/"2026"/"slots"/"2026-10-15-slot3.json"
            path.parent.mkdir(parents=True)
            path.write_text("{}")
            self.assertFalse(mod.should_scan(self.at(21),archive))
            self.assertFalse(mod.should_scan(self.at(23),archive))

    def test_saturday_catchup_publishes_friday_complete_close_only(self):
        with tempfile.TemporaryDirectory() as directory:
            archive=Path(directory)
            self.assertFalse(mod.should_scan(self.at(2,9,day=17),archive))
            self.assertTrue(mod.should_scan(self.at(2,10,day=17),archive))
            self.assertTrue(mod.should_scan(self.at(5,day=17),archive))
            self.assertTrue(mod.should_scan(self.at(8,10,day=17),archive))
            self.assertFalse(mod.should_scan(self.at(12,day=17),archive))
            self.assertFalse(mod.should_scan(self.at(2,day=18),archive))
            done=archive/'2026'/'slots'/'2026-10-17-slot0.json'
            done.parent.mkdir(parents=True)
            done.write_text('{}')
            self.assertFalse(mod.should_scan(self.at(3,day=17),archive))

    def test_weekend_waits_for_confirmed_provider_availability_in_two_slots(self):
        def at(day,hour,minute=35):
            return datetime(2026,12,day,hour,minute,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            archive=Path(directory)
            # Old Saturday snapshots are still valid for their original weeks.
            self.assertTrue(mod.should_scan(at(12,2),archive))
            self.assertFalse(mod.should_scan(at(12,14),archive))
            # New Saturday schedule: two slots, no same-slot repeats.
            self.assertFalse(mod.should_scan(at(19,2),archive))
            self.assertFalse(mod.should_scan(at(19,8,9),archive))
            self.assertTrue(mod.should_scan(at(19,8,10),archive))
            self.assertFalse(mod.should_scan(at(19,14,9),archive))
            self.assertTrue(mod.should_scan(at(19,14,10),archive))
            self.assertFalse(mod.should_scan(at(19,20),archive))
            path=archive/'2026'/'slots'/'2026-12-19-slot2.json'
            path.parent.mkdir(parents=True)
            path.write_text('{}')
            self.assertFalse(mod.should_scan(at(19,16),archive))
            self.assertTrue(mod.should_scan(at(18,15),archive))
            self.assertFalse(mod.should_scan(at(20,15),archive))

    def test_code_push_can_start_a_scheduled_slot_early_but_not_add_one(self):
        with tempfile.TemporaryDirectory() as directory:
            archive=Path(directory)
            thursday=self.at(19,44)
            self.assertFalse(mod.should_scan(thursday,archive))
            self.assertTrue(mod.should_scan(thursday,archive,force_current_slot=True))
            path=archive/'2026'/'slots'/'2026-10-15-slot3.json'
            path.parent.mkdir(parents=True)
            path.write_text('{}')
            self.assertFalse(mod.should_scan(thursday,archive,force_current_slot=True))
            # The prior Saturday calendar ended after its first two windows;
            # a deploy now must not add another download for that Saturday.
            for instant in (
                datetime(2026,12,12,13,51,tzinfo=timezone.utc),
                datetime(2026,12,19,3,51,tzinfo=timezone.utc),
                datetime(2026,12,20,13,51,tzinfo=timezone.utc),
            ):
                self.assertFalse(mod.should_scan(instant,archive,force_current_slot=True))
            new_window=datetime(2026,12,19,13,51,tzinfo=timezone.utc)
            self.assertFalse(mod.should_scan(new_window,archive))
            self.assertTrue(mod.should_scan(new_window,archive,force_current_slot=True))

    def test_naive_clock_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                mod.should_scan(datetime(2026,10,15,21,35),Path(directory))

if __name__=="__main__":
    unittest.main()
