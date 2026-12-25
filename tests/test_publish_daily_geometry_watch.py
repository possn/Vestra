import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import test_daily_chart_review as fixture_module
mod=fixture_module.mod
from publish_daily_geometry_watch import aggregate, validate_current_index, PURPOSE, SCHEMA, IncompleteChartCoverage


class DailyWatchPublicationTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,22,9,10,tzinfo=timezone.utc)
        self.tickers=["AAA","BBB","CCC","DDD"]
        digest=hashlib.sha256("\n".join(self.tickers).encode()).hexdigest()
        self.parts=[]
        for i,ticker in enumerate(self.tickers):
            stamp=(self.now-timedelta(minutes=4-i)).isoformat()
            self.parts.append({"purpose":PURPOSE,"commit":"a"*40,"universe_sha256":"b"*64,
                "eligible_ticker_set_sha256":digest,"eligible_universe":4,"partition":i,
                "partition_tickers":[ticker],"attempted":1,"with_ohlcv":1,"generated_at":stamp,
                "slot_adjudication":{"daily_chart_evaluable":1},"probability_calibrated":False,
                "heartbeat_geometry_first_watch":{"policy":mod.GEOMETRY_FIRST_WATCH_POLICY,
                    "captured_at":stamp,"scope":"observed_recent_same_day_research_only",
                    "probability_calibrated":False,"identity_checks":0,"fresh_verified_count":0,"rows":[]}})
        fixture=fixture_module.DailyChartReviewTests();fixture.setUp()
        row=mod.heartbeat_geometry_first(fixture._below_intact_base(),fixture.features,fixture.cutoff)
        row.update(ticker="AAA",watch_kind="compression_and_accumulation",verified_at=self.parts[0]["generated_at"],
            ma50_slope5_pct=.3,ma150_slope10_pct=-.1,prior_ma150_slope10_pct=-.3,
            local_turnover20=6000000,usd_turnover20=6000000,cap_group_index_units="mid_large_caps",
            quote_identity_verified=True,liquidity_floor_met=True,source="yahoo:daily_ohlcv",
            canonical_identity={"ticker":"AAA","name":"Issuer AAA","currency":"USD","quote_type":"EQUITY"})
        row["maturity"].update(ma50_rising=True,ma150_improving=True)
        self.parts[0]["heartbeat_geometry_first_watch"].update(rows=[row],identity_checks=1,fresh_verified_count=1)

    def test_full_union_and_fresh_only(self):
        out=aggregate(self.parts,self.now)
        self.assertEqual(out["schema"],SCHEMA)
        self.assertEqual(out["coverage"]["distinct"],4)
        self.assertTrue(out["coverage"]["all_partitions_verified"])
        self.assertEqual(out["heartbeat_geometry_first_watch"]["fresh_verified_count"],1)
        self.assertEqual(out["heartbeat_geometry_first_watch"]["rows"][0]["daily_partition"],0)
        self.assertIsNone(out["heartbeat_geometry_first_watch"]["rows"][0]["probability"])
        self.assertEqual(out["generated_at"],self.parts[3]["generated_at"])
        self.assertEqual(out["partition_captured_at"][0],self.parts[0]["generated_at"])

    def test_new_publication_requires_long_cycle_evidence(self):
        parts=copy.deepcopy(self.parts)
        now=datetime(2026,12,25,9,10,tzinfo=timezone.utc)
        for i,p in enumerate(parts):
            stamp=(now-timedelta(minutes=4-i)).isoformat()
            p["generated_at"]=stamp
            p["chart_session_policy"]="known_us_core_session_continuity_v1"
            p["slot_adjudication"]["chart_session_integrity_counts"]={"calendar_not_verified":1}
            p["heartbeat_geometry_first_watch"]["captured_at"]=stamp
            for row in p["heartbeat_geometry_first_watch"]["rows"]:row["verified_at"]=stamp
        with self.assertRaisesRegex(ValueError,"structural cycle"):aggregate(parts,now)
        for p in parts:
            p["heartbeat_geometry_first_watch"].update(structural_cycle_policy="heartbeat_prior_cycle_v1",
                structural_cycle_check_budget=4,structural_cycle_checks=1)
        with self.assertRaisesRegex(ValueError,"structural cycle"):aggregate(parts,now)
        for p in parts:p["heartbeat_geometry_first_watch"]["structural_cycle_policy"]="heartbeat_prior_cycle_v2"
        with self.assertRaisesRegex(ValueError,"invalid watch row"):aggregate(parts,now)
        row=parts[0]["heartbeat_geometry_first_watch"]["rows"][0]
        row["structural_cycle_context"]={"policy":"heartbeat_prior_cycle_v2","state":"no_elevated_prior_breakout",
            "anchor_verified":True,"anchor_sha256":row["watch_base_evidence"]["closed_bar_sha256"],
            "base_start_session":row["watch_base_evidence"]["base_start_session"],"last_session":row["last_session"],
            "ticker":"AAA","provider_currency":"USD","provider_exchange":"NYQ","provider_instrument_type":"EQUITY",
            "lookback_sessions":252,"prebase_search_sessions":504,"follow_through_sessions":60,"reset_sessions":80,
            "follow_retest_window_sessions":80,
            "context_sessions":756+row["base_sessions"],"context_sha256":"a"*64}
        result=aggregate(parts,now)
        self.assertEqual(result["heartbeat_geometry_first_watch"]["structural_cycle_checks"],4)
        self.assertEqual(result["heartbeat_geometry_first_watch"]["fresh_verified_count"],1)
        row["structural_cycle_context"]["state"]="continuation"
        with self.assertRaisesRegex(ValueError,"invalid watch row"):aggregate(parts,now)

    def test_expanded_universe_requires_all_five_bounded_partitions(self):
        names=[f"T{i:04d}" for i in range(2044)]
        digest=hashlib.sha256("\n".join(names).encode()).hexdigest()
        parts=[]
        for i in range(5):
            item=copy.deepcopy(self.parts[1])
            roster=names[i::5]
            item.update(eligible_universe=len(names),eligible_ticker_set_sha256=digest,
                        partition=i,partition_count=5,partition_tickers=roster,
                        attempted=len(roster),with_ohlcv=len(roster),
                        slot_adjudication={"daily_chart_evaluable":len(roster)})
            parts.append(item)
        out=aggregate(parts,self.now)
        self.assertEqual(out["coverage"]["distinct"],2044)
        self.assertEqual(len(out["partition_captured_at"]),5)
        self.assertEqual(out["heartbeat_geometry_first_watch"]["identity_check_budget"],20)
        self.assertEqual([len(p["partition_tickers"]) for p in parts],[409,409,409,409,408])
        with self.assertRaises(ValueError):aggregate(parts[:4],self.now)
        bad=copy.deepcopy(parts);bad[4]["partition_count"]=4
        with self.assertRaises(ValueError):aggregate(bad,self.now)
        bad=copy.deepcopy(parts);bad[4]["partition_tickers"][0]=names[0]
        with self.assertRaises(ValueError):aggregate(bad,self.now)

    def test_preview_partial_duplicate_mixed_run_and_outage_never_publish(self):
        for change in (
                lambda p:p[0].update(purpose="independent_live_research_not_production_or_backtest"),
                lambda p:p[1].update(partition_tickers=["AAA"]),
                lambda p:p[1].update(commit="c"*40),
                lambda p:p[1].update(universe_sha256="d"*64),
                lambda p:p[1].update(with_ohlcv=0),
                lambda p:p[1].update(slot_adjudication={"daily_chart_evaluable":0}),
        ):
            parts=copy.deepcopy(self.parts);change(parts)
            if parts[1]["slot_adjudication"]["daily_chart_evaluable"]==0:
                parts[2]["slot_adjudication"]["daily_chart_evaluable"]=0
            with self.assertRaises(ValueError):aggregate(parts,self.now)
        with self.assertRaises(ValueError):aggregate(self.parts[:3],self.now)
        with self.assertRaises(ValueError):aggregate(self.parts,self.now+timedelta(hours=1))

    def test_afternoon_partition_requires_policy_and_excludes_missing_session_from_coverage(self):
        parts=copy.deepcopy(self.parts)
        now=datetime(2026,12,23,15,10,tzinfo=timezone.utc)
        for i,p in enumerate(parts):
            stamp=(now-timedelta(minutes=4-i)).isoformat()
            p["generated_at"]=stamp
            p["heartbeat_geometry_first_watch"].update(captured_at=stamp,rows=[],fresh_verified_count=0)
        with self.assertRaisesRegex(ValueError,"chart session policy missing"):aggregate(parts,now)
        for p in parts:
            p["chart_session_policy"]="known_us_core_session_continuity_v1"
            p["slot_adjudication"]["chart_session_integrity_counts"]={"known_us_sessions_incomplete":1}
        with self.assertRaisesRegex(ValueError,"missing US sessions counted"):aggregate(parts,now)
        for p in parts:p["slot_adjudication"]["daily_chart_evaluable"]=0
        with self.assertRaises(IncompleteChartCoverage) as exc:aggregate(parts,now)
        self.assertEqual(exc.exception.status["coverage"]["daily_chart_evaluable"],0)
        self.assertEqual(exc.exception.status["chart_session_integrity_counts"],{"known_us_sessions_incomplete":4})

    def test_incomplete_coverage_has_only_diagnostic_provenance(self):
        parts=copy.deepcopy(self.parts)
        parts[1]["slot_adjudication"]["daily_chart_evaluable"]=0
        parts[2]["slot_adjudication"]["daily_chart_evaluable"]=0
        with self.assertRaises(IncompleteChartCoverage) as exc:
            aggregate(parts,self.now)
        status=exc.exception.status
        self.assertEqual(status["schema"],"vestra_heartbeat_geometry_attempt_v1")
        self.assertEqual(status["coverage"]["daily_chart_evaluable"],2)
        self.assertEqual(status["coverage"]["eligible"],4)
        self.assertNotIn("heartbeat_geometry_first_watch",status)
        self.assertNotIn("daily_transition_archive",status)
        self.assertNotIn("source_index_reverified",status)

    def test_carried_unverified_and_prior_breakout_never_publish(self):
        for patch in ({"verified_at":self.parts[1]["generated_at"]},{"quote_identity_verified":False},
                      {"liquidity_floor_met":False},{"probability":.9},{"usd_turnover20":0},
                      {"same_session_pivot_evidence":{"state":"pivot_touched_or_breached"}}):
            parts=copy.deepcopy(self.parts)
            parts[0]["heartbeat_geometry_first_watch"]["rows"][0].update(patch)
            with self.assertRaises(ValueError):aggregate(parts,self.now)

    def test_publish_reconciles_unrelated_index_writes_but_not_roster_or_identity(self):
        feed=aggregate(self.parts,self.now)
        source={"stocks":[{"ticker":t,"name":"Issuer "+t,"quote_type":"EQUITY",
            "currency":"USD","market_cap":3e9} for t in self.tickers]}
        raw=json.dumps(source).encode()
        feed["source_index_sha256"]=hashlib.sha256(raw).hexdigest()
        current=copy.deepcopy(source)
        current["stocks"][0]["earnings_date"]="2027-01-20"
        published=validate_current_index(feed,raw,json.dumps(current).encode(),self.now)
        self.assertTrue(published["publication_membership_reverified"])
        self.assertNotEqual(published["publication_index_sha256"],feed["source_index_sha256"])
        for patch in ({"currency":"EUR"},{"market_cap":500000000},{"quote_type":"ETF"},
                      {"name":"Different company"}):
            changed=copy.deepcopy(current);changed["stocks"][0].update(patch)
            with self.assertRaises(ValueError):
                validate_current_index(feed,raw,json.dumps(changed).encode(),self.now)
        with self.assertRaises(ValueError):validate_current_index(feed,b"{}",raw,self.now)

    def test_verified_warrant_excluded_from_both_publication_rosters(self):
        feed=aggregate(self.parts,self.now)
        source={"stocks":[{"ticker":t,"name":"Issuer "+t,"quote_type":"EQUITY",
            "currency":"USD","market_cap":3e9} for t in self.tickers]}
        source["stocks"].append({"ticker":"DJTWW","name":"Trump Media & Technology Group ",
            "quote_type":"EQUITY","currency":"USD","region":"United States","market_cap":500e6})
        raw=json.dumps(source).encode()
        feed["source_index_sha256"]=hashlib.sha256(raw).hexdigest()
        self.assertTrue(validate_current_index(feed,raw,raw,self.now)["publication_membership_reverified"])
        current=copy.deepcopy(source)
        current["stocks"][-1]["name"]="Another issuer"
        with self.assertRaisesRegex(ValueError,"eligible roster changed"):
            validate_current_index(feed,raw,json.dumps(current).encode(),self.now)

    def test_daily_watch_rechecked_under_ordinary_budget_not_automatically_revived(self):
        feed=aggregate(self.parts,self.now)
        source={"stocks":[{"ticker":t,"name":"Issuer "+t,"quote_type":"EQUITY",
            "currency":"USD","market_cap":3e9} for t in self.tickers]}
        raw=json.dumps(source).encode()
        feed["source_index_sha256"]=hashlib.sha256(raw).hexdigest()
        feed=validate_current_index(feed,raw,raw,self.now)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"watch.json";path.write_text(json.dumps(feed))
            self.assertEqual(mod.daily_geometry_watch_rechecks(self.now,{},set(self.tickers),path),["AAA"])
            previous={"generated_at":self.now.isoformat(),"research_observations":{"rows":[{"ticker":"AAA","evaluable":False}]}}
            self.assertEqual(mod.daily_geometry_watch_rechecks(self.now,previous,set(self.tickers),path),[])
            self.assertEqual(mod.daily_geometry_watch_rechecks(self.now+timedelta(days=1),{},set(self.tickers),path),[])


if __name__=="__main__":unittest.main()
