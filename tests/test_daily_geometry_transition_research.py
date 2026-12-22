import copy
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import test_daily_chart_review as chart_fixture
mod=chart_fixture.mod
from daily_geometry_transition_research import capture, validate_rows, make_archive, select, evaluate, report, matches, field_digests
import test_publish_daily_geometry_watch as publish_fixture
from publish_daily_geometry_watch import aggregate, validate_current_index


class DailyResearchTests(unittest.TestCase):
    def setUp(self):
        fixture=chart_fixture.DailyChartReviewTests();fixture.setUp()
        self.now=datetime(2026,12,22,12,tzinfo=timezone.utc)
        self.bars=fixture._below_intact_base()
        row=mod.heartbeat_geometry_first(self.bars,fixture.features,fixture.cutoff)
        row.update(verified_at=self.now.isoformat(),local_turnover20=6000000,
                   cap_group_index_units="mid_large_caps",source="yahoo:daily_ohlcv",
                   same_session_pivot_evidence={"state":"observed_below_pivot","session":"2026-12-22",
                                               "adjusted_close":row["close"],"adjusted_high":row["close"]+.1})
        self.control={**copy.deepcopy(row),"ticker":"BBB"}
        self.watch={**copy.deepcopy(row),"ticker":"AAA"}
        self.watch["maturity"].update(ma50_rising=True,ma150_improving=True)
        self.watch["watch_kind"]="compression_and_accumulation"
        self.canonical={x:{"ticker":x,"name":"Issuer "+x,"currency":"USD","quote_type":"EQUITY"} for x in ("AAA","BBB","CCC","DDD","EEE","FFF")}
        self.watch.update(canonical_identity=self.canonical["AAA"],quote_identity_verified=True,
                          liquidity_floor_met=True,usd_turnover20=6000000)
        self.charts={"AAA":self.quote("AAA")}
        self.watch_block={"identity_checks":1,"rows":[self.watch]}
        self.check_calls=[]
        from prebreakout_listing_class import POLICY
        self.directory={t:{"ticker":t,"policy":POLICY,"exchange":"NYQ","security_class":"directory_declares_common_stock",
                           "security_name":"Issuer "+t+" Common Stock","source":"otherlisted.txt",
                           "source_sha256":"a"*64,"source_created_at":self.now.isoformat()} for t in self.canonical}
    def quote(self,t):
        return {"symbol":t,"currency":"USD","instrumentType":"EQUITY","exchangeName":"NYQ"}
    def lookup(self,t):
        self.check_calls.append(t);self.charts[t]=self.quote(t)
    def capture(self,cases=None):
        return capture(cases or [self.watch,self.control],self.watch_block,self.canonical,self.charts,{},self.now,self.lookup,
                       anchor_fields={t:field_digests(self.bars,self.watch["base_sessions"]) for t in self.canonical},
                       directory_rows=self.directory)
    def test_exact_capture_and_matching(self):
        b=self.capture()
        self.assertEqual(self.check_calls,["BBB"])
        self.assertEqual(b["additional_control_checks"],1)
        rows=validate_rows(b,["AAA","BBB"],self.now.isoformat(),self.watch_block)
        a,c=rows
        self.assertEqual([a["arm"],c["arm"]],["watch","control"])
        a["displayed"]=True
        self.assertTrue(matches(a,c))
        missing=copy.deepcopy(c);missing["directory_evidence"]=None
        self.assertFalse(matches(a,missing))
        bad=copy.deepcopy(c);bad["provider_quote"]["exchangeName"]="NMS"
        self.assertFalse(matches(a,bad))
        bad=copy.deepcopy(c);bad["initial"]["last_session"]="2026-12-20"
        self.assertFalse(matches(a,bad))
    def test_unknown_not_control_and_budget_reused(self):
        cases=[self.watch,self.control]+[{**copy.deepcopy(self.control),"ticker":t} for t in ("CCC","DDD","EEE","FFF")]
        cases[-1]["maturity"]["volatility_contracting"]=None
        b=self.capture(cases)
        self.assertEqual(len(self.check_calls),3)
        self.assertEqual(b["watch_identity_checks"]+b["additional_control_checks"],4)
        self.assertEqual({r["ticker"]:r["arm"] for r in b["rows"]}["FFF"],"unverified")
        self.assertEqual(sum(r["arm"]=="control" for r in b["rows"]),3)
        for key,value in (("verified_at","2026-12-21T12:00:00+00:00"),("probability",.9)):
            bad=copy.deepcopy(b);bad["rows"][0]["initial"][key]=value
            with self.assertRaises(ValueError):validate_rows(bad,list(self.canonical),self.now.isoformat(),self.watch_block)
    def test_anchor_replay_exact_not_adjusted_and_publication_day_excluded(self):
        row=self.capture()["rows"][0]
        case={**row,"published_at":self.now.isoformat(),"displayed":True}
        future=[]
        pivot=row["initial"]["pivot"]
        for day in (22,23,24,28,29,30):
            # Strong close on publication day must not count.
            close=pivot*1.02 if day==22 else pivot*.98
            future.append({"date":f"2026-12-{day}","close":close,"high":close+.1,"low":close-.2,"volume":200000.})
        result=evaluate(case,self.bars+future)
        self.assertEqual(result["anchor_status"],"exact_frozen_ohlcv_reconciled")
        self.assertEqual(result["outcomes"]["5"]["event"]["status"],"not_confirmed")
        self.assertTrue(result["outcomes"]["5"]["observed_windows_match_nyse_core_calendar"])
        self.assertFalse(result["endpoint_listing_continuity_verified"])
        changed=copy.deepcopy(self.bars);changed[-2]["volume"]+=1
        conflict=evaluate(case,changed+future)
        self.assertEqual(conflict["anchor_status"],"frozen_ohlcv_hash_mismatch")
        self.assertEqual(conflict["changed_anchor_fields"],["volume"])
        summary=report([case],[],{},{"AAA":self.bars+future})
        self.assertEqual(summary["horizons"]["5"]["certified_paired_mature"],0)
        self.assertEqual(summary["horizons"]["5"]["displayed_watch_observed_mature"],1)
    def test_aggregate_requires_full_same_slot_stage_counts_and_preserves_original(self):
        f=publish_fixture.DailyWatchPublicationTests();f.setUp()
        parts=f.parts
        for p in parts:
            p["heartbeat_geometry_first_research"]={"stage_counts":{}}
            watch=p["heartbeat_geometry_first_watch"]
            r=watch["rows"]
            if r:
                a=r[0];t=a["ticker"];p["heartbeat_geometry_first_research"]["stage_counts"]={a["stage"]:1}
                c=capture(r,watch,{t:a["canonical_identity"]},{t:self.quote(t)},{},datetime.fromisoformat(p["generated_at"]),lambda t:None,anchor_fields={t:{k:"d"*64 for k in ("date","close","high","low","volume")}})
            else:
                c=capture([],watch,{}, {},{},datetime.fromisoformat(p["generated_at"]),lambda t:None,anchor_fields={})
            p["daily_geometry_transition_capture"]=c
        result=aggregate(parts,f.now,require_research=True)
        research=result["daily_transition_archive"]
        self.assertEqual(len(research["rows"]),1)
        self.assertTrue(research["rows"][0]["displayed"])
        parts[0]["heartbeat_geometry_first_research"]["stage_counts"]["approaching_sma150"]=2
        with self.assertRaises(ValueError):aggregate(parts,f.now,require_research=True)
    def test_first_eligible_ticker_and_no_relabel(self):
        row=self.capture()["rows"]
        feed={"heartbeat_geometry_first_watch":{"rows":[self.watch]},"generated_at":self.now.isoformat(),
              "source_commit":"a"*40,"source_index_sha256":"b"*64,"eligible_ticker_set_sha256":"c"*64,
              "coverage":{"all_partitions_verified":True},"partition_captured_at":[self.now.isoformat()]}
        data=make_archive(feed,row);data.update(publication_membership_reverified=True,publication_index_sha256="b"*64)
        with TemporaryDirectory() as d:
            p=Path(d)/"2026-12-22.json";p.write_text(json.dumps(data))
            second=copy.deepcopy(data);second["generated_at"]="2026-12-23T12:00:00+00:00"
            second["partition_captured_at"]=[second["generated_at"]]
            for r in second["rows"]:r["initial"]["verified_at"]=second["generated_at"]
            (Path(d)/"2026-12-23.json").write_text(json.dumps(second))
            cases,pairs,counts=select(Path(d),date(2026,12,23))
            self.assertEqual(pairs,[("AAA","BBB")]);self.assertEqual(len(cases),2)
            self.assertEqual(counts["unique_first_eligible_observations"],2)
            self.assertTrue(all(c["capture_date"]=="2026-12-22" for c in cases))

if __name__=="__main__":unittest.main()
