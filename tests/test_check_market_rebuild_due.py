import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_market_rebuild_due import (due, recovery_due, REPO, MARKET_WORKFLOW, MACRO_WORKFLOW, SOURCE_WORKFLOW, SCANNER_WORKFLOW)

class CanonicalRecoveryTests(unittest.TestCase):
    def test_fresh_published_snapshot_does_not_rebuild(self):
        self.assertFalse(due({"generated_at": "2026-10-16T06:33:00Z"}, date(2026, 10, 16)))
    def test_missing_or_prior_day_publication_requests_rebuild(self):
        self.assertTrue(due({"generated_at": "2026-10-15T23:58:00Z"}, date(2026, 10, 16)))
        self.assertTrue(due({"generated_at": "invalid"}, date(2026, 10, 16)))
        self.assertTrue(due({}, date(2026, 10, 16)))
    def test_future_dated_market_snapshot_cannot_suppress_recovery(self):
        self.assertTrue(due(
            {"generated_at": "2026-10-17T03:00:00Z"},
            date(2026, 10, 16)))
        self.assertTrue(due(
            {"generated_at": "2026-10-18T00:01:00+00:00"},
            date(2026, 10, 16)))

    def test_recovery_keeps_daily_fallbacks_and_checks_verified_source(self):
        workflow = (Path(__file__).resolve().parents[1] /
                    ".github/workflows/recover-market-data.yml").read_text()
        self.assertIn('workflows: ["Update macro events", "Expanded discovery chart research", "Refresh prebreakout scanner"]', workflow)
        self.assertIn("cron: '15 10,12,14 * * *'", workflow)
        self.assertIn("github.event.workflow_run.conclusion == 'success'", workflow)
        self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository", workflow)
        self.assertIn("group: canonical-market-recovery", workflow)
        self.assertIn("python scripts/check_market_rebuild_due.py", workflow)
        self.assertIn("gh workflow run update-market-data.yml --ref main", workflow)

    def test_timestamp_needs_timezone(self):
        self.assertTrue(due({"generated_at": "2026-10-16T06:33:00"}, date(2026, 10, 16)))
class ActualClockRegression(unittest.TestCase):
    now=datetime(2026,12,29,12,50,tzinfo=timezone.utc)
    stale={"generated_at":"2026-12-28T17:01:54Z"}
    def run_row(self,id,path,event,created,updated,**overrides):
        return {"id":id,"path":path,"event":event,"created_at":created,"updated_at":updated,
                "repository":{"full_name":REPO},"head_repository":{"full_name":REPO},
                "head_branch":"main","status":"completed","conclusion":"success",**overrides}
    def setUp(self):
        # Actual Dec29 run IDs/timing and source artifact names, minimal metadata.
        self.market=[self.run_row(52418257397,MARKET_WORKFLOW,"push","2026-12-29T00:36:30Z",
                                  "2026-12-29T00:54:40Z",conclusion="failure")]
        self.source=self.run_row(52503530164,SOURCE_WORKFLOW,"workflow_dispatch","2026-12-29T10:43:19Z",
                                 "2026-12-29T10:49:08Z")
        self.macro=self.run_row(123,MACRO_WORKFLOW,"schedule","2026-12-29T09:38:00Z","2026-12-29T09:39:05Z")
        self.names=["expanded-discovery-source"]+[f"expanded-discovery-chart-{i}" for i in range(4)]
        self.incomplete=False
    def read(self,path):
        if "/update-market-data.yml/runs?" in path:return {"workflow_runs":self.market,"total_count":len(self.market)+int(self.incomplete)}
        if "/expanded-discovery-preview.yml/runs?" in path:return {"workflow_runs":[self.source],"total_count":1}
        if path.endswith(f"/runs/{self.source['id']}/artifacts?per_page=100"):
            return {"artifacts":[{"name":n,"expired":False} for n in self.names],"total_count":len(self.names)}
        if path.endswith(f"/runs/{self.source['id']}"):return self.source
        if path.endswith("/runs/123"):return self.macro
        raise AssertionError(path)
    def evaluate(self,event="workflow_run",upstream=None,payload=None,now=None):
        return recovery_due(self.stale if payload is None else payload,REPO,now or self.now,event,
                            upstream or {"id":self.source["id"]},self.read)
    def test_actual_missed_clock_is_recoverable_without_duplicate(self):
        self.assertEqual(self.evaluate(),(True,"missing_current_publication"))
        self.assertEqual(self.evaluate("push"),(True,"missing_current_publication"))
        self.assertEqual(self.evaluate(upstream={"id":123}),(False,"clock_not_authorized_or_outside_window"))
        self.assertEqual(self.evaluate("schedule"),(True,"missing_current_publication"))
    def test_active_recent_and_repeated_dispatch_guard(self):
        retry=self.run_row(2,MARKET_WORKFLOW,"workflow_dispatch","2026-12-29T12:15:00Z","2026-12-29T12:39:00Z",
                           status="in_progress",conclusion=None)
        self.market.append(retry)
        self.assertEqual(self.evaluate(),(False,"canonical_rebuild_active"))
        retry.update(status="completed",conclusion="failure")
        self.assertEqual(self.evaluate(),(False,"recent_canonical_rebuild_attempt"))
        retry.update(created_at="2026-12-29T10:15:00Z",updated_at="2026-12-29T10:40:00Z")
        self.market+= [{**retry,"id":3},{**retry,"id":4}]
        self.assertEqual(self.evaluate(),(False,"daily_recovery_dispatch_limit"))
    def test_only_verified_same_day_main_source(self):
        for changed in ({"head_branch":"research/foo"},{"head_repository":{"full_name":"another/repo"}},
                        {"event":"pull_request"},{"conclusion":"failure"},{"created_at":"2026-12-28T10:43:19Z"}):
            original=self.source.copy();self.source.update(changed)
            self.assertFalse(self.evaluate()[0]);self.source=original
        self.names=["expanded-discovery-clock-skip"]
        self.assertFalse(self.evaluate()[0]);self.assertFalse(self.evaluate("push")[0])
    def test_freshness_or_incomplete_inventory_fails_closed(self):
        self.assertEqual(self.evaluate(payload={"generated_at":"2026-12-29T09:00:00Z"}),(False,"publication_already_current"))
        self.incomplete=True
        with self.assertRaises(ValueError):self.evaluate()
        self.assertFalse(self.evaluate(now=datetime(2026,12,29,15,0,tzinfo=timezone.utc))[0])
    def test_early_source_completion_and_scanner_clock_after_rerun(self):
        # Actual Dec30: source dispatched 06:33, attempt 2 complete at 08:20,
        # ordinary scanner scheduled 09:23 and completed at 09:26.
        self.market=[]
        self.source=self.run_row(52695540201,SOURCE_WORKFLOW,"workflow_dispatch",
            "2026-12-29T06:33:06Z","2026-12-29T08:20:18Z")
        self.names=["expanded-discovery-source"]+[f"expanded-discovery-chart-{i}" for i in range(5)]
        early=datetime(2026,12,29,8,21,tzinfo=timezone.utc)
        self.assertEqual(self.evaluate(now=early),(True,"missing_current_publication"))
        self.macro=self.run_row(52720553994,SCANNER_WORKFLOW,"schedule",
            "2026-12-29T09:23:41Z","2026-12-29T09:26:51Z")
        original_read=self.read
        def read(path):
            if path.endswith("/runs/52720553994"):return self.macro
            return original_read(path)
        self.read=read
        now=datetime(2026,12,29,9,27,tzinfo=timezone.utc)
        self.assertEqual(self.evaluate(upstream={"id":52720553994},now=now),(True,"missing_current_publication"))
        self.source["conclusion"]="failure"
        self.assertFalse(self.evaluate(upstream={"id":52720553994},now=now)[0])
        self.source["conclusion"]="success"
        self.names=["expanded-discovery-clock-skip"]
        self.assertFalse(self.evaluate(upstream={"id":52720553994},now=now)[0])
        self.names=["expanded-discovery-source","expanded-discovery-chart-0"]
        self.macro["event"]="workflow_dispatch"
        self.assertFalse(self.evaluate(upstream={"id":52720553994},now=now)[0])
        self.macro["event"]="schedule"
        self.market=[self.run_row(99,MARKET_WORKFLOW,"schedule",
            "2026-12-29T09:20:00Z","2026-12-29T09:25:00Z",status="in_progress")]
        self.assertEqual(self.evaluate(upstream={"id":52720553994},now=now),(False,"canonical_rebuild_active"))
    def test_macro_late_window_still_works(self):
        self.macro["created_at"]="2026-12-29T10:30:00Z"
        self.assertTrue(self.evaluate(upstream={"id":123})[0])

if __name__ == "__main__":
    unittest.main()
