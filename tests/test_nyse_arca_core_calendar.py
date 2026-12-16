from datetime import date, datetime
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from nyse_arca_core_calendar import core_sessions, last_completed_core_end


class NyseArcaCalendarTests(unittest.TestCase):
    def test_christmas_early_close_and_new_year(self):
        self.assertEqual(core_sessions(date(2026,12,24),date(2027,1,5)), [
            date(2026,12,24),date(2026,12,28),date(2026,12,29),date(2026,12,30),
            date(2026,12,31),date(2027,1,4)])
        self.assertEqual(last_completed_core_end(datetime.fromisoformat("2026-12-24T17:59:59+00:00")),date(2026,12,24))
        self.assertEqual(last_completed_core_end(datetime.fromisoformat("2026-12-24T18:00:00+00:00")),date(2026,12,25))

    def test_dst_and_unknown_coverage(self):
        self.assertEqual(last_completed_core_end(datetime.fromisoformat("2026-03-06T20:01:00+00:00")),date(2026,3,6))
        self.assertEqual(last_completed_core_end(datetime.fromisoformat("2026-03-09T20:01:00+00:00")),date(2026,3,10))
        with self.assertRaisesRegex(ValueError,"uncovered range"):
            core_sessions(date(2025,12,31),date(2026,1,2))


if __name__=="__main__":
    unittest.main()
