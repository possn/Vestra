import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_prebreakout_slots import missing_closed_slots, slot_publication_summary, actions_step_summary

class MissedSlotAuditTests(unittest.TestCase):
    def test_never_marks_open_or_future_slots_missing(self):
        with tempfile.TemporaryDirectory() as td:
            now = datetime(2026, 10, 16, 4, 0, tzinfo=timezone.utc)
            found = missing_closed_slots(now, Path(td), 0)
            self.assertEqual(found, [])

    def test_detects_closed_missing_slot_and_respects_archive(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            now = datetime(2026, 10, 16, 6, 0, tzinfo=timezone.utc)
            self.assertEqual([(x["date"], x["slot"]) for x in missing_closed_slots(now, root, 0)],
                             [("2026-10-16", 0)])
            slot = root / "2026" / "slots" / "2026-10-16-slot0.json"
            slot.parent.mkdir(parents=True)
            slot.write_text("{}")
            self.assertEqual(missing_closed_slots(now, root, 0), [])

    def test_saturday_morning_slots_are_audited_but_afternoon_is_not(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Saturday has two scheduled windows; 02:10 closes at 05:35,
            # 08:10 closes at 11:35. Never require afternoon Saturday slots.
            at_7 = datetime(2026, 10, 24, 7, 0, tzinfo=timezone.utc)
            self.assertEqual([(x["date"], x["slot"]) for x in missing_closed_slots(at_7, root, 0)],
                             [("2026-10-24", 0)])
            at_12 = datetime(2026, 10, 24, 12, 0, tzinfo=timezone.utc)
            self.assertEqual([(x["date"], x["slot"]) for x in missing_closed_slots(at_12, root, 0)],
                             [("2026-10-24", 0), ("2026-10-24", 1)])
            for slot in (0, 1):
                path = root / "2026" / "slots" / f"2026-10-24-slot{slot}.json"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}")
            self.assertEqual(missing_closed_slots(at_12, root, 0), [])

    def test_publication_ledger_counts_closed_slots_without_claiming_execution(self):
        with tempfile.TemporaryDirectory() as td:
            archive = Path(td)
            now = datetime(2026, 10, 24, 12, 0, tzinfo=timezone.utc)
            before = slot_publication_summary(now, archive, 0)
            self.assertEqual(before["closed_expected_slots"], 2)
            self.assertEqual(before["missing_archive_slots"], 2)
            self.assertEqual(before["published_archive_slots"], 0)
            self.assertEqual(before["execution_status"], "not_observed")
            slot = archive / "2026" / "slots" / "2026-10-24-slot0.json"
            slot.parent.mkdir(parents=True)
            slot.write_text("{}")
            after = slot_publication_summary(now, archive, 0)
            self.assertEqual(after["published_archive_slots"], 1)
            self.assertEqual(after["missing_archive_slots"], 1)
            self.assertEqual(after["archive_publication_pct"], 50.0)

    def test_publication_ledger_excludes_open_windows_and_sundays(self):
        with tempfile.TemporaryDirectory() as td:
            archive = Path(td)
            friday = slot_publication_summary(datetime(2026, 10, 23, 3, 0, tzinfo=timezone.utc), archive, 0)
            sunday = slot_publication_summary(datetime(2026, 10, 25, 23, 0, tzinfo=timezone.utc), archive, 0)
            self.assertEqual(friday["closed_expected_slots"], 0)
            self.assertIsNone(friday["archive_publication_pct"])
            self.assertEqual(sunday["closed_expected_slots"], 0)

    def test_audit_shares_real_weekend_policy_and_preserves_earlier_saturdays(self):
        with tempfile.TemporaryDirectory() as td:
            archive=Path(td)
            # At 18:00 both new Saturday slots have closed. Archive one
            # actual slot and a historical off-schedule forced slot.
            slots=archive/'2026'/'slots'
            slots.mkdir(parents=True)
            for name in ('2026-12-19-slot0.json','2026-12-19-slot1.json'):
                (slots/name).write_text('{}')
            for day, expected, missing in ((12,2,[0,1]),(18,3,[0,1,2]),(19,2,[2]),(20,0,[])):
                now=datetime(2026,12,day,18,tzinfo=timezone.utc)
                stats=slot_publication_summary(now,archive,0)
                self.assertEqual(stats['closed_expected_slots'],expected)
                self.assertEqual([x['slot'] for x in stats['missing_closed_slots']],missing)

    def test_actions_step_summary_is_explicit_about_unknown_execution(self):
        data = {
            "closed_expected_slots": 2,
            "published_archive_slots": 1,
            "missing_archive_slots": 1,
            "archive_publication_pct": 50.0,
            "missing_closed_slots": [{"date": "2026-10-24", "slot": 1,
                                     "scheduled_utc": "2026-10-24T08:10:00+00:00"}],
        }
        report = actions_step_summary(data)
        self.assertIn("50.00%", report)
        self.assertIn("slot 1", report)
        self.assertIn("não demonstra", report)
        self.assertIn("publicação adiada", report)

    def test_weekend_skipped_and_timezone_required(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertEqual(missing_closed_slots(datetime(2026, 10, 18, 23, 0, tzinfo=timezone.utc), root, 0), [])
            with self.assertRaises(ValueError):
                missing_closed_slots(datetime(2026, 10, 16, 6, 0), root)
if __name__ == "__main__":
    unittest.main()
