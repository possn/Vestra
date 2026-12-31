from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import hashlib
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from daily_geometry_watch_due import due,partition_count,plan_partitions


class DailyWatchDueTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.watch=self.root/"data/heartbeat-geometry-watch.json"
        self.archive=self.root/"data/heartbeat-daily-research/2026-12-23.json"
        self.archive.parent.mkdir(parents=True)
        self.now=datetime(2026,12,23,11,tzinfo=timezone.utc)

    def publication(self, schema, stamp="2026-12-23T09:30:00+00:00"):
        payload={"schema":schema,"generated_at":stamp,
            "source_commit":"a"*40,"source_index_sha256":"b"*64,
            "eligible_ticker_set_sha256":"c"*64,"publication_index_sha256":"d"*64,
            "publication_membership_reverified":True,"partition_captured_at":[stamp]*4,
            "coverage":{"eligible":1922,"attempted":1922,"distinct":1922,"with_ohlcv":1920,
                        "daily_chart_evaluable":1790,"all_partitions_verified":True}}
        if schema=="vestra_heartbeat_geometry_watch_daily_v1":
            payload["heartbeat_geometry_first_watch"]={"policy":"heartbeat_geometry_first_watch_v1",
                "captured_at":stamp,"probability_calibrated":False,"rows":[]}
        else:
            payload.update(scope="complete_same_daily_run_near_transition_cases",
                           selection_input_policy="complete_geometry_selection_input_v1",
                           research_only=True,probability_calibrated=False,rows=[])
        return payload

    def publish(self):
        self.watch.write_text(json.dumps(self.publication("vestra_heartbeat_geometry_watch_daily_v1")))
        self.archive.write_text(json.dumps(self.publication("vestra_daily_geometry_transition_archive_v1")))

    def test_partition_plan_and_dedupe_expand_with_actual_roster(self):
        for n,k in [(4,4),(1999,4),(2000,4),(2001,5),(2044,5),(4000,8)]:
            self.assertEqual(partition_count(n),k)
        for n in (0,4001,None,True):
            with self.assertRaises(ValueError):partition_count(n)
        index=self.root/"data/stocks-index.json"
        index.write_text(json.dumps({"stocks":[{"ticker":f"T{i:04d}","market_cap":3e9,"quote_type":"EQUITY"} for i in range(2044)]}))
        self.assertEqual(plan_partitions(index,self.now.date()),list(range(5)))
        self.publish()
        for path in (self.watch,self.archive):
            j=json.loads(path.read_text())
            j["coverage"].update(eligible=2044,attempted=2044,distinct=2044,with_ohlcv=2044)
            j["partition_captured_at"].append(j["generated_at"])
            j["eligible_ticker_set_sha256"]=hashlib.sha256("\n".join(f"T{i:04d}" for i in range(2044)).encode()).hexdigest()
            path.write_text(json.dumps(j))
        self.assertFalse(due(self.root,"workflow_run",self.now))
        j=json.loads(self.watch.read_text());j["partition_captured_at"].pop()
        self.watch.write_text(json.dumps(j))
        self.assertTrue(due(self.root,"workflow_run",self.now))

    def test_current_membership_change_after_valid_publication(self):
        self.publish()
        index=self.root/"data/stocks-index.json"
        rows=[{"ticker":f"T{i:04d}","market_cap":3e9,"quote_type":"EQUITY"} for i in range(1922)]
        initial=hashlib.sha256("\n".join(r["ticker"] for r in rows).encode()).hexdigest()
        for path in (self.watch,self.archive):
            value=json.loads(path.read_text());value["eligible_ticker_set_sha256"]=initial;path.write_text(json.dumps(value))
        index.write_text(json.dumps({"stocks":rows}))
        self.assertFalse(due(self.root,"workflow_run",self.now))
        rows[0]["current_price"]=17
        index.write_text(json.dumps({"stocks":rows}))
        self.assertFalse(due(self.root,"workflow_run",self.now))
        rows[0]["ticker"]="ZNEW"
        index.write_text(json.dumps({"stocks":rows}))
        self.assertTrue(due(self.root,"workflow_run",self.now))
        rows[0]["ticker"]="T0000"
        rows.append({"ticker":"NEW","market_cap":3e9,"quote_type":"EQUITY"})
        index.write_text(json.dumps({"stocks":rows}))
        self.assertTrue(due(self.root,"workflow_run",self.now))
        current_hash=hashlib.sha256("\n".join(sorted(r["ticker"] for r in rows)).encode()).hexdigest()
        value=json.loads(self.watch.read_text());value["eligible_ticker_set_sha256"]=current_hash
        value["coverage"].update(eligible=1923,attempted=1923,distinct=1923,with_ohlcv=1921)
        self.watch.write_text(json.dumps(value))
        self.assertFalse(due(self.root,"workflow_run",self.now))
        self.assertNotEqual(json.loads(self.archive.read_text())["eligible_ticker_set_sha256"],current_hash)
        index.write_text("{bad")
        self.assertFalse(due(self.root,"workflow_run",self.now))

    def test_primary_and_recovery_boundaries_and_weekend(self):
        dt=lambda h,m: self.now.replace(hour=h,minute=m)
        self.assertFalse(due(self.root,"schedule",dt(7,46)))
        self.assertTrue(due(self.root,"schedule",dt(7,47)))
        self.assertFalse(due(self.root,"workflow_run",dt(7,46)))
        self.assertTrue(due(self.root,"workflow_run",dt(7,47)))
        self.assertTrue(due(self.root,"workflow_run",dt(8,14)))
        self.assertTrue(due(self.root,"workflow_run",dt(8,17)))
        self.assertTrue(due(self.root,"workflow_run",dt(9,1)))
        self.assertTrue(due(self.root,"workflow_run",dt(10,6)))
        self.assertFalse(due(self.root,"workflow_run",self.now.replace(day=26)))
        self.assertFalse(due(self.root,"schedule",self.now.replace(day=27)))
        with self.assertRaises(ValueError):due(self.root,"workflow_dispatch",self.now)

    def test_dec31_earnings_clock_recovers_missing_primary_without_duplicate(self):
        now=datetime(2026,12,31,8,14,45,tzinfo=timezone.utc)
        self.now=now
        self.archive=self.archive.with_name("2026-12-31.json")
        schema="vestra_heartbeat_geometry_watch_daily_v1"
        self.watch.write_text(json.dumps({**self.publication(schema,"2026-12-30T20:03:48+00:00"),"chart_session_policy":"known_us_core_session_continuity_v1"}))
        self.assertTrue(due(self.root,"workflow_run",now))
        stamp="2026-12-31T08:13:00+00:00"
        self.watch.write_text(json.dumps({**self.publication(schema,stamp),"chart_session_policy":"known_us_core_session_continuity_v1"}))
        self.archive.write_text(json.dumps({**self.publication("vestra_daily_geometry_transition_archive_v1",stamp),"chart_session_policy":"known_us_core_session_continuity_v1"}))
        self.assertFalse(due(self.root,"workflow_run",now))
        attempt=self.publication(schema,stamp)
        attempt.update(schema="vestra_heartbeat_geometry_attempt_v1",status="incomplete_chart_coverage",source_index_reverified=True,chart_session_policy="known_us_core_session_continuity_v1")
        attempt["coverage"]["daily_chart_evaluable"]=660
        (self.root/"data/heartbeat-geometry-attempt.json").write_text(json.dumps(attempt))
        self.archive.unlink()
        self.assertFalse(due(self.root,"workflow_run",now))

    def test_verified_pair_suppresses_duplicate_but_not_missing_archive(self):
        self.publish()
        for event in ("schedule","workflow_run"):
            self.assertFalse(due(self.root,event,self.now))
        self.archive.unlink()
        self.assertTrue(due(self.root,"workflow_run",self.now))

    def test_corrupt_old_future_or_incomplete_feed_does_not_suppress_recovery(self):
        self.publish()
        schema="vestra_heartbeat_geometry_watch_daily_v1"
        for changes in ({"publication_membership_reverified":False},
                        {"generated_at":"2026-12-22T09:30:00+00:00"},
                        {"generated_at":"2026-12-23T12:00:00+00:00"},
                        {"coverage":{**self.publication(schema)["coverage"],"daily_chart_evaluable":100}},
                        {"partition_captured_at":[]}, {"schema":"wrong"}):
            self.watch.write_text(json.dumps({**self.publication(schema),**changes}))
            self.assertTrue(due(self.root,"workflow_run",self.now))
        self.watch.write_text("{bad")
        self.assertTrue(due(self.root,"workflow_run",self.now))

    def test_bad_afternoon_publication_does_not_block_session_verified_recapture(self):
        stamp="2026-12-23T15:01:44+00:00"
        now=self.now.replace(hour=15,minute=15)
        watch=self.publication("vestra_heartbeat_geometry_watch_daily_v1",stamp)
        archive=self.publication("vestra_daily_geometry_transition_archive_v1",stamp)
        self.watch.write_text(json.dumps(watch))
        self.archive.write_text(json.dumps(archive))
        self.assertTrue(due(self.root,"workflow_run",now))
        watch["chart_session_policy"]="known_us_core_session_continuity_v1"
        self.watch.write_text(json.dumps(watch))
        self.assertTrue(due(self.root,"workflow_run",now))
        archive["chart_session_policy"]="known_us_core_session_continuity_v1"
        self.archive.with_name("2026-12-23-session-verified.json").write_text(json.dumps(archive))
        self.assertFalse(due(self.root,"workflow_run",now))
        self.assertNotIn("chart_session_policy",json.loads(self.archive.read_text()))

    def test_partial_attempt_has_cooldown_without_claiming_publication(self):
        path=self.root/"data/heartbeat-geometry-attempt.json"
        payload=self.publication("vestra_heartbeat_geometry_watch_daily_v1")
        payload.update(schema="vestra_heartbeat_geometry_attempt_v1",status="incomplete_chart_coverage",source_index_reverified=True)
        payload["coverage"]["daily_chart_evaluable"]=665
        path.write_text(json.dumps(payload))
        for event in ("schedule","workflow_run","push"):
            self.assertFalse(due(self.root,event,self.now))
            self.assertTrue(due(self.root,event,self.now.replace(hour=11,minute=30)))
        payload["source_index_reverified"]=False
        path.write_text(json.dumps(payload))
        self.assertTrue(due(self.root,"workflow_run",self.now))

    def test_early_degraded_same_source_scan_recovers_once(self):
        def immutable(payload):
            raw=json.dumps(payload).encode(); stamp=datetime.fromisoformat(payload["generated_at"])
            path=self.root/"data/heartbeat-local-preparation-research"/stamp.date().isoformat()/(stamp.strftime("%Y%m%dT%H%M%S%fZ")+"-"+hashlib.sha256(raw).hexdigest()+".json")
            path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw);return raw,path
        schema="vestra_heartbeat_geometry_watch_daily_v1"
        prior=self.publication(schema,"2026-12-22T23:10:00+00:00")
        prior["coverage"]["daily_chart_evaluable"]=1830
        _,prior_path=immutable(prior)
        def publish(stamp,charts,index="b"*64):
            watch=self.publication(schema,stamp);archive=self.publication("vestra_daily_geometry_transition_archive_v1",stamp)
            for payload in (watch,archive):
                payload["coverage"]["daily_chart_evaluable"]=charts
                payload["source_index_sha256"]=index
            raw,path=immutable(watch);self.watch.write_bytes(raw);self.archive.write_text(json.dumps(archive));return path
        early="2026-12-23T00:10:00+00:00"
        path=publish(early,1570)
        self.assertFalse(due(self.root,"schedule",self.now.replace(hour=7,minute=46)))
        self.assertTrue(due(self.root,"schedule",self.now.replace(hour=7,minute=47)))
        self.assertTrue(due(self.root,"workflow_run",self.now))
        path.unlink();self.assertFalse(due(self.root,"workflow_run",self.now))
        publish(early,1740);self.assertFalse(due(self.root,"workflow_run",self.now))
        publish(early,1670);self.assertFalse(due(self.root,"workflow_run",self.now))
        publish(early,1570,"e"*64);self.assertFalse(due(self.root,"workflow_run",self.now))
        publish(early,1570);prior_path.write_bytes(b"corrupt")
        self.assertFalse(due(self.root,"workflow_run",self.now))
        immutable(prior)
        # A verified failed morning retry cannot cause a second special retry.
        attempt=self.publication(schema,"2026-12-23T08:30:00+00:00")
        attempt.update(schema="vestra_heartbeat_geometry_attempt_v1",status="incomplete_chart_coverage",source_index_reverified=True)
        attempt["coverage"]["daily_chart_evaluable"]=1000
        (self.root/"data/heartbeat-geometry-attempt.json").write_text(json.dumps(attempt))
        self.assertFalse(due(self.root,"workflow_run",self.now))
        # A morning publication consumes the exception even when degraded.
        publish("2026-12-23T09:30:00+00:00",1570)
        self.assertFalse(due(self.root,"workflow_run",self.now))

    def test_workflow_uses_same_lock_and_pinned_plan_for_recovery(self):
        s=(ROOT/".github/workflows/prebreakout-live-preview.yml").read_text()
        self.assertIn("cron: '47 7 * * 1-5'",s)
        self.assertIn("cron: '12 9 * * 1-5'",s)
        self.assertIn("workflows: ['Small Caps pre-breakout research', 'Update dashboard news', 'Recover stale smallcap publication', 'Update AAII sentiment', 'Update market data', 'Refresh weekly earnings', 'Refresh prebreakout scanner']",s)
        self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository",s)
        self.assertIn("github.event.workflow_run.head_branch == 'main'",s)
        self.assertIn("github.event.workflow_run.conclusion == 'success'",s)
        self.assertIn("group: prebreakout-live-preview-${{ github.event.pull_request.number || github.ref }}",s)
        self.assertIn('if: needs.plan.outputs.due == \'true\'',s)
        self.assertIn('ref: ${{ needs.plan.outputs.source }}',s)
        self.assertIn('SOURCE_SHA: ${{ needs.plan.outputs.source }}',s)
        self.assertIn('assert json.loads(p.read_text())["source_commit"]==os.environ["SOURCE_SHA"]',s)
        self.assertIn('git show "$SOURCE_SHA:data/stocks-index.json"',s)


if __name__=="__main__":
    unittest.main()
