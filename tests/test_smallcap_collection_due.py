import json
import sys
from tempfile import TemporaryDirectory
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from smallcap_collection_due import decide, marker_change, read_scanner_clock, slot_for, stamp


def time(hour, minute):
    return stamp(f"2026-12-09T{hour:02}:{minute:02}:00Z")


def canonical(start=time(16, 5), end=time(16, 20), **updates):
    return {"workflow_run": {
        "name": "Update market data", "head_branch": "main",
        "conclusion": "success", "run_started_at": start.isoformat(),
        "updated_at": end.isoformat(), **updates,
    }}


def scanner(start=time(20, 51), end=time(20, 55), **updates):
    return {"repository": {"full_name": "possn/Vestra"}, "workflow_run": {
        "name": "Refresh prebreakout scanner", "head_branch": "main",
        "head_repository": {"full_name": "possn/Vestra"},
        "conclusion": "success", "run_started_at": start.isoformat(),
        "updated_at": end.isoformat(), **updates,
    }}


def scanner_archive(at=time(20, 52), **updates):
    return {"schema": "vestra_prebreakout_v1", "generated_at": at.isoformat(),
            "scan_slot_utc": at.hour // 6, "signals": [], "attempted": 452,
            "scan_slot_telemetry": {"batches_completed": 37}, **updates}


def report(at, digest="previous"):
    return {"generated_at": at.isoformat(), "slot": slot_for(at),
            "universe_source_index_sha256": digest}


class SmallCapCollectionDueTests(unittest.TestCase):
    def judge(self, event, payload=None, previous=None, index_time=time(16, 15),
              now=time(16, 25), marker=False, digest="current", clock=None):
        return decide(event, payload or {}, previous or {}, digest, index_time, now, marker, clock)

    def test_push_with_marker_waits_for_canonical_but_ordinary_push_still_runs(self):
        payload = {"head_commit": {"timestamp": time(16, 10).isoformat()}}
        stale = self.judge("push", payload, index_time=time(15, 46), marker=True)
        self.assertEqual(stale.reason, "await-canonical-rebuild-after-marker")
        self.assertFalse(stale.collect)
        self.assertTrue(self.judge("push", payload, index_time=time(15, 46)).collect)
        self.assertFalse(self.judge("push", payload, marker=True).collect)
        self.assertFalse(self.judge("push", payload, marker=None).collect)

    def test_canonical_completion_overrides_age_for_exact_new_input_in_unused_slot(self):
        previous = report(time(15, 45))
        result = self.judge("workflow_run", canonical(), previous)
        self.assertEqual(result.reason, "new-canonical-index-unused-slot")
        self.assertTrue(result.collect)
        self.assertFalse(self.judge("workflow_run", canonical(), previous, digest="previous").collect)

    def test_same_slot_after_old_collection_preserves_one_ordinary_provider_budget(self):
        previous = report(time(16, 17))
        result = self.judge("workflow_run", canonical(), previous, index_time=time(16, 19))
        self.assertEqual(result.reason, "current-slot-already-published")
        self.assertFalse(result.collect)
        self.assertTrue(self.judge("schedule", previous=previous, now=time(20, 23)).collect)

    def test_failed_or_nonpublishing_build_cannot_claim_old_index(self):
        payloads = (canonical(conclusion="failure"), canonical(head_branch="dev"),
                    canonical(start=time(16, 16)), canonical(end=time(16, 14)))
        for payload in payloads:
            with self.subTest(payload=payload):
                self.assertEqual(self.judge("workflow_run", payload).reason,
                                 "no-new-canonical-input-from-trigger")
        self.assertTrue(self.judge("schedule", index_time=time(15, 46)).collect)

    def test_earnings_only_hash_change_does_not_count_as_new_canonical_vintage(self):
        result = self.judge("workflow_run", canonical(), report(time(15, 59)),
                            index_time=time(15, 46))
        self.assertEqual(result.reason, "no-new-canonical-input-from-trigger")
        self.assertFalse(result.collect)

    def test_missing_legacy_hash_requires_timestamp_proof_and_unused_slot(self):
        old = report(time(15, 45))
        del old["universe_source_index_sha256"]
        self.assertTrue(self.judge("workflow_run", canonical(), old).collect)
        self.assertFalse(self.judge("workflow_run", canonical(start=time(15, 10)), old,
                                    index_time=time(15, 20)).collect)
        old["generated_at"] = time(16, 17).isoformat()
        del old["slot"]
        self.assertFalse(self.judge("workflow_run", canonical(), old).collect)

    def test_marker_detection_compares_event_shas_not_current_main(self):
        old, new = "a"*40, "b"*40
        with patch("smallcap_collection_due._marker_blob", side_effect=["same", "same"]) as blob:
            self.assertFalse(marker_change({"before": old, "after": new}))
            self.assertEqual([x.args[0] for x in blob.call_args_list], [old, new])
        with patch("smallcap_collection_due._marker_blob", side_effect=["first", "second"]):
            self.assertTrue(marker_change({"before": old, "after": new}))
        with patch("smallcap_collection_due._marker_blob", side_effect=[None, "second"]):
            self.assertIsNone(marker_change({"before": old, "after": new}))
        self.assertIsNone(marker_change({"before": "0"*40, "after": new}))

    def test_dispatcher_completion_has_no_freshness_override(self):
        recovery = canonical(name="Recover missing canonical market publication")
        self.assertFalse(self.judge("workflow_run", recovery, report(time(15, 45))).collect)

    def test_scanner_clock_is_redundant_only_when_ordinary_budget_is_due(self):
        def judge(previous):
            return self.judge("workflow_run", scanner(), previous, now=time(20, 56),
                              clock=scanner_archive())
        self.assertEqual(judge(report(time(12, 20))).reason, "ordinary-refresh-due-after-scanner-publication")
        self.assertTrue(judge(report(time(12, 20))).collect)
        self.assertEqual(judge(report(time(18, 30))).reason, "ordinary-refresh-not-due")
        self.assertEqual(judge(report(time(20, 23))).reason, "current-slot-already-published")

    def test_green_archive_only_or_deferred_scanner_cannot_wake_budget(self):
        for clock in (None, scanner_archive(time(20, 18)), scanner_archive(time(20, 57)),
                      scanner_archive(attempted=0), scanner_archive(attempted=True),
                      scanner_archive(scan_slot_telemetry={"batches_completed": 0}),
                      scanner_archive(scan_slot_utc=2), scanner_archive(schema="other")):
            with self.subTest(clock=clock):
                result = self.judge("workflow_run", scanner(), report(time(12, 20)),
                                    now=time(20, 56), clock=clock)
                self.assertEqual(result.reason, "no-fresh-immutable-scanner-clock")
                self.assertFalse(result.collect)

    def test_scanner_clock_must_be_fresh_and_same_repository_main(self):
        for payload, now in (
            (scanner(conclusion="failure"), time(20, 56)),
            (scanner(head_branch="dev"), time(20, 56)),
            (scanner(head_repository={"full_name": "another/Vestra"}), time(20, 56)),
            (scanner(head_repository=None), time(20, 56)),
            (scanner(run_started_at=None), time(20, 56)),
            (scanner(updated_at=None), time(20, 56)),
            (scanner(), time(21, 56)),
            (scanner(start=time(19, 58), end=time(20, 2)), time(20, 3)),
        ):
            clock = scanner_archive(time(19, 59)) if now == time(20, 3) else scanner_archive()
            with self.subTest(payload=payload, now=now):
                self.assertFalse(self.judge("workflow_run", payload, report(time(12, 20)),
                                            now=now, clock=clock).collect)

    def test_scanner_clock_reads_exact_current_archive_without_falling_back(self):
        with TemporaryDirectory() as temp:
            slots = Path(temp) / "2026" / "slots"
            slots.mkdir(parents=True)
            clock = scanner_archive()
            (slots / "2026-12-09-slot2.json").write_text(json.dumps(clock))
            self.assertIsNone(read_scanner_clock(time(20, 56), Path(temp)))
            current = slots / "2026-12-09-slot3.json"
            current.write_text("invalid json")
            self.assertIsNone(read_scanner_clock(time(20, 56), Path(temp)))
            current.write_text(json.dumps(clock))
            self.assertEqual(read_scanner_clock(time(20, 56), Path(temp)), clock)

    def test_invalid_index_cannot_collect_and_manual_remains_explicit(self):
        self.assertFalse(self.judge("schedule", index_time=None).collect)
        self.assertFalse(self.judge("schedule", index_time=time(17, 0)).collect)
        self.assertTrue(self.judge("workflow_dispatch", previous=report(time(16, 17))).collect)


if __name__ == "__main__":
    unittest.main()
