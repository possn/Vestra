from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import expanded_discovery_clock as c

NOW = datetime(2026,12,29,8,37,tzinfo=timezone.utc)
def run(id=1,event="schedule",status="completed",conclusion="success",repo=c.REPO,stamp="2026-12-29T04:47:00Z"):
    return {"id":id,"event":event,"status":status,"conclusion":conclusion,"head_branch":"main",
            "repository":{"full_name":repo},"head_repository":{"full_name":repo},
            "path":c.WORKFLOW,"created_at":stamp}

def api(runs=(), names=()):
    def read(path):
        if "/artifacts?" in path:
            return {"total_count":len(names),"artifacts":[{"name":n,"expired":False} for n in names]}
        return {"total_count":len(runs),"workflow_runs":list(runs)}
    return read

FULL={"expanded-discovery-source",*(f"expanded-discovery-chart-{i}" for i in range(6))}
class ClockTests(unittest.TestCase):
    def test_missing_early_clock_and_missed_schedule(self):
        self.assertEqual(c.recovery_due(c.REPO,NOW,api()),(True,"missing_daily_source"))
        self.assertEqual(c.recovery_due(c.REPO,NOW.replace(hour=4,minute=17),api()),(False,"outside_us_recovery_window"))
        self.assertEqual(c.recovery_due(c.REPO,NOW.replace(hour=13,minute=15),api()),(False,"outside_us_recovery_window"))
    def test_holiday_weekend(self):
        for day in (26,27,28):
            self.assertFalse(c.recovery_due(c.REPO,NOW.replace(day=day),api())[0])
    def test_pending_and_complete(self):
        self.assertEqual(c.recovery_due(c.REPO,NOW,api([run(status="queued",conclusion=None)]))[1],"source_already_active")
        self.assertEqual(c.recovery_due(c.REPO,NOW,api([run()],FULL))[1],"source_already_complete")
        self.assertTrue(c.recovery_due(c.REPO,NOW,api([run()],{"expanded-discovery-source"}))[0])
        self.assertTrue(c.recovery_due(c.REPO,NOW,api([run(conclusion="failure")],FULL))[0])
    def test_one_dispatch_even_after_failure(self):
        self.assertEqual(c.recovery_due(c.REPO,NOW,api([run(event="workflow_dispatch",conclusion="failure")]))[1],"daily_dispatch_already_attempted")
    def test_identity_and_date(self):
        self.assertTrue(c.recovery_due(c.REPO,NOW,api([run(repo="fork/Vestra"),run(stamp="2026-12-26T14:03:14Z"),run(event="pull_request")],FULL))[0])
        with self.assertRaises(ValueError):c.recovery_due("fork/Vestra",NOW,api())
        with self.assertRaises(ValueError):c.recovery_due(c.REPO,NOW,lambda _:{"total_count":1,"workflow_runs":[]})
    def test_serialized_late_schedule_and_current_id(self):
        rows=[run(id=2,event="schedule",status="in_progress"),run(id=1,event="workflow_dispatch")]
        self.assertEqual(c.previous_complete(c.REPO,rows,current_id=2,read=api(rows,FULL)),1)
        self.assertIsNone(c.previous_complete(c.REPO,[run()],current_id=1,read=api([run()],FULL)))
        self.assertIsNone(c.previous_complete(c.REPO,[run()],read=api([run()],{c.SKIP_ARTIFACT})))
        self.assertFalse(c.complete_source_names({"expanded-discovery-source","expanded-discovery-chart-1"}))
        self.assertTrue(c.complete_source_names({"expanded-discovery-source","expanded-discovery-chart-0"}))
    def test_intake_selects_prior_real_source_after_late_skip(self):
        import priority_research_intake as intake
        first=run(id=1,event="workflow_dispatch",stamp="2026-12-29T05:30:00Z")
        latest=run(id=2,event="schedule",stamp="2026-12-29T07:30:00Z")
        for r in (first,latest):r["head_sha"]="a"*40
        def read(args):
            path=args[0]
            if "/compare/" in path:
                return {"behind_by":0,"merge_base_commit":{"sha":"a"*40}}
            if "/runs/2/artifacts?" in path:return api(names={c.SKIP_ARTIFACT})(path)
            if "/runs/1/artifacts?" in path:return api(names=FULL)(path)
            return {"workflow_runs":[latest,first]}
        with patch.object(intake,"gh_json",side_effect=read), patch.object(intake.subprocess,"check_output",return_value="a"*40), patch.object(intake.subprocess,"run") as download, patch.object(intake,"review_artifacts",return_value={"status":"observed","requests":[]}) as verify:
            result=intake.fetch_latest(c.REPO,NOW)
            self.assertEqual(result["source_run_id"],1)
            self.assertEqual(download.call_args.args[0][3],"1")
            verify.assert_called_once()
    def test_workflows_authority_and_skip_contract(self):
        root=Path(__file__).resolve().parents[1]
        source=(root/".github/workflows/expanded-discovery-preview.yml").read_text()
        recovery=(root/".github/workflows/recover-expanded-discovery.yml").read_text()
        intake=(root/"scripts/priority_research_intake.py").read_text()
        self.assertIn("cancel-in-progress: ${{ github.event_name == 'pull_request' }}",source)
        self.assertIn("inputs.recover_missing",source)
        self.assertIn("name: expanded-discovery-clock-skip",source)
        self.assertIn("head_repository.full_name == github.repository",recovery)
        self.assertIn("github.event.workflow_run.conclusion == 'success'",recovery)
        self.assertIn("gh workflow run expanded-discovery-preview.yml --ref main -f recover_missing=true",recovery)
        self.assertIn("== {SKIP_ARTIFACT}:\n            continue",intake)
if __name__=="__main__":unittest.main()
