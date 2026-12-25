import copy
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import test_daily_chart_review as chart_fixture
mod=chart_fixture.mod
from daily_geometry_transition_research import capture, validate_rows, make_archive, select, evaluate, report, matches, field_digests, selection_input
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
                       selection_inputs={t:selection_input(self.bars,self.watch) for t in self.canonical},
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
    def test_reclaim_age_zero_cannot_match_a_later_reclaim(self):
        a,c=self.capture()["rows"]
        a["displayed"]=True
        for row in (a,c):
            row["initial"].update(stage="fresh_sma150_reclaim",sma150_cross_age_sessions=0)
        self.assertTrue(matches(a,c))
        c["initial"]["sma150_cross_age_sessions"]=3
        self.assertFalse(matches(a,c))
        a["initial"]["sma150_cross_age_sessions"]=3
        self.assertTrue(matches(a,c))
        c["initial"].pop("sma150_cross_age_sessions")
        self.assertFalse(matches(a,c))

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
        self.assertEqual(result["selection_input_status"],"exact_full_selection_input_reconciled")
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
        self.assertEqual(summary["horizons"]["5"]["displayed_watch_full_selection_input_mature"],1)
    def test_new_normalization_policy_keeps_exact_hashes_and_legacy_archive(self):
        from same_response_ohlcv import POLICY
        row=self.capture()["rows"][0]
        case={**row,"published_at":self.now.isoformat(),"displayed":True}
        legacy=copy.deepcopy(case)
        case["selection_input"]=selection_input(self.bars,case["initial"],normalization_policy=POLICY)
        self.assertNotIn("normalization_policy",legacy["selection_input"])
        self.assertEqual(case["selection_input"]["field_sha256"],legacy["selection_input"]["field_sha256"])
        self.assertEqual(evaluate(case,self.bars)["selection_input_status"],"exact_full_selection_input_reconciled")
        changed=copy.deepcopy(self.bars);changed[0]["close"]+=.01
        self.assertEqual(evaluate(case,changed)["selection_input_status"],"frozen_selection_input_mismatch")
        bad=copy.deepcopy(case);bad["selection_input"]["normalization_policy"]="unknown"
        self.assertEqual(evaluate(bad,self.bars)["selection_input_status"],"invalid_captured_selection_input")
        self.assertEqual(evaluate(legacy,self.bars)["selection_input_status"],"exact_full_selection_input_reconciled")

    def test_raw_basis_diagnostic_never_overrides_adjusted_hash_mismatch(self):
        from same_response_ohlcv import POLICY,raw_basis_proof,adjusted_from_raw_bars
        row=self.capture()["rows"][0]
        case={**row,"published_at":self.now.isoformat(),"displayed":True}
        initial=case["initial"]
        raw=[{**r,"reported_adjusted_close":r["close"]} for r in self.bars]
        case["selection_input"]=selection_input(self.bars,initial,normalization_policy=POLICY)
        proof=raw_basis_proof(raw,self.bars,case["selection_input"])
        self.assertIsNotNone(proof)
        case["provider_basis_proof"]=proof
        self.assertEqual(evaluate(case,self.bars,replay_basis=proof)["provider_basis_comparison"]["status"],
                         "exact_raw_and_reported_adjustment_reconciled")
        revised=copy.deepcopy(raw);revised[0]["reported_adjusted_close"]*=1.001
        adjusted,_=adjusted_from_raw_bars(revised)
        replay=raw_basis_proof(revised,adjusted,case["selection_input"])
        r=evaluate(case,adjusted,replay_basis=replay)
        self.assertEqual(r["provider_basis_comparison"]["status"],"raw_ohlcv_reconciled_reported_adjustment_changed")
        self.assertEqual(r["selection_input_status"],"frozen_selection_input_mismatch")
        self.assertTrue(all(o["status"]=="unknown" for o in r["outcomes"].values()))
        # A supplied malformed proof cannot be published, but legacy rows
        # without the diagnostic stay compatible.
        capture_block=self.capture()
        bad=copy.deepcopy(capture_block);bad["rows"][0]["provider_basis_proof"]={**proof,"sessions":1}
        with self.assertRaises(ValueError):validate_rows(bad,list(self.canonical),self.now.isoformat(),self.watch_block)

    def test_change_outside_selected_base_cannot_validate_transition(self):
        row=self.capture()["rows"][0]
        case={**row,"published_at":self.now.isoformat(),"displayed":True}
        span=row["initial"]["base_sessions"]
        self.assertGreater(len(self.bars),span+41)
        revised=copy.deepcopy(self.bars)
        revised[0]["close"]+=.01
        # The old selected-base hash is unchanged, but competitive geometry
        # and potentially SMA inputs are no longer provably the same.
        self.assertEqual(field_digests(revised,span),field_digests(self.bars,span))
        r=evaluate(case,revised)
        self.assertEqual(r["anchor_status"],"exact_frozen_ohlcv_reconciled")
        self.assertEqual(r["selection_input_status"],"frozen_selection_input_mismatch")
        self.assertEqual(r["changed_selection_input_fields"],["close"])
        self.assertTrue(all(out["status"]=="unknown" for out in r["outcomes"].values()))
        short=evaluate(case,self.bars[-(span+41):])
        self.assertEqual(short["selection_input_status"],"incomplete_selection_input_history")
        legacy=copy.deepcopy(case);legacy.pop("selection_input")
        old=evaluate(legacy,revised)
        self.assertEqual(old["selection_input_status"],"legacy_selection_input_not_captured")
        self.assertEqual(old["anchor_status"],"exact_frozen_ohlcv_reconciled")
        self.assertEqual(old["outcomes"]["5"]["status"],"observational_only")

    def test_publisher_requires_complete_selection_input_and_dates(self):
        block=self.capture()
        for patch in (None,{"sessions":1},{"first_session":"2026-12-20"},{"last_session":"2026-12-20"}):
            bad=copy.deepcopy(block)
            if patch is None:bad["rows"][0].pop("selection_input")
            else:bad["rows"][0]["selection_input"].update(patch)
            with self.assertRaises(ValueError):
                validate_rows(bad,list(self.canonical),self.now.isoformat(),self.watch_block)

    def test_aggregate_requires_full_same_slot_stage_counts_and_preserves_original(self):
        f=publish_fixture.DailyWatchPublicationTests();f.setUp()
        parts=f.parts
        for p in parts:
            p["heartbeat_geometry_first_research"]={"stage_counts":{}}
            watch=p["heartbeat_geometry_first_watch"]
            r=watch["rows"]
            if r:
                a=r[0];t=a["ticker"];p["heartbeat_geometry_first_research"]["stage_counts"]={a["stage"]:1}
                c=capture(r,watch,{t:a["canonical_identity"]},{t:self.quote(t)},{},datetime.fromisoformat(p["generated_at"]),lambda t:None,anchor_fields={t:{k:"d"*64 for k in ("date","close","high","low","volume")}},
                          selection_inputs={t:selection_input(self.bars,a)})
            else:
                c=capture([],watch,{}, {},{},datetime.fromisoformat(p["generated_at"]),lambda t:None,anchor_fields={},selection_inputs={})
            p["daily_geometry_transition_capture"]=c
        result=aggregate(parts,f.now,require_research=True)
        research=result["daily_transition_archive"]
        self.assertEqual(len(research["rows"]),1)
        self.assertTrue(research["rows"][0]["displayed"])
        parts[0]["heartbeat_geometry_first_research"]["stage_counts"]["approaching_sma150"]=2
        with self.assertRaises(ValueError):aggregate(parts,f.now,require_research=True)
    def test_leftover_budget_is_only_for_fully_evidenced_unmatched_controls(self):
        controls=[{**copy.deepcopy(self.control),"ticker":t} for t in ("BBB","CCC","DDD")]
        # Prevent pairing without changing the controls' eligibility.
        for r in controls:
            r["ma150_distance_pct"]-=3
        self.watch_block={"identity_checks":1,"rows":[self.watch]}
        rows=self.capture([self.watch]+controls)["rows"]
        by={r["ticker"]:r for r in rows}
        by["CCC"]["directory_evidence"]=None
        by["DDD"]["selection_input"]=None
        feed={"heartbeat_geometry_first_watch":{"rows":[self.watch]},"generated_at":self.now.isoformat(),
              "source_commit":"a"*40,"source_index_sha256":"b"*64,"eligible_ticker_set_sha256":"c"*64,
              "coverage":{"all_partitions_verified":True},"partition_captured_at":[self.now.isoformat()]}
        data=make_archive(feed,rows)
        data.update(publication_membership_reverified=True,publication_index_sha256="b"*64)
        # Legacy archive permitted missing full proof; new unmatched arm never does.
        data.pop("selection_input_policy")
        from prebreakout_session_integrity import POLICY as CHART_SESSION_POLICY
        data["chart_session_policy"]=CHART_SESSION_POLICY
        with TemporaryDirectory() as d:
            (Path(d)/"2026-12-22.json").write_text(json.dumps(data))
            cases,pairs,counts=select(Path(d),date(2026,12,23))
            self.assertEqual(pairs,[])
            self.assertEqual([r["ticker"] for r in cases],["AAA","BBB"])
            self.assertEqual(counts["first_controls"],3)
            self.assertEqual(counts["fully_evidenced_unmatched_controls"],1)
            self.assertEqual(counts["selected_unmatched_observational_controls"],1)
            self.assertTrue(cases[1]["unmatched_observational_control"])
            capped,_,_=select(Path(d),date(2026,12,23),limit=1)
            self.assertEqual([r["ticker"] for r in capped],["AAA"])
            data.pop("chart_session_policy")
            (Path(d)/"2026-12-22.json").write_text(json.dumps(data))
            legacy,_,_=select(Path(d),date(2026,12,23))
            self.assertEqual([r["ticker"] for r in legacy],["AAA"])

    def test_unmatched_maturity_is_descriptive_and_never_paired(self):
        row=self.capture()["rows"][1]
        a=row["initial"]
        a.update(ma50_slope5_pct=-.1,prior_ma50_slope5_pct=-.5)
        case={**row,"published_at":self.now.isoformat(),"displayed":False,
              "unmatched_observational_control":True}
        pivot=a["pivot"]
        future=[{"date":f"2026-12-{day}","close":pivot*.98,"high":pivot*.99,
                 "low":pivot*.97,"volume":200000.} for day in (23,24,28,29,30)]
        summary=report([case],[],{},{"BBB":self.bars+future})["horizons"]["5"]
        self.assertEqual(summary["unmatched_control_observed_mature"],1)
        self.assertEqual(summary["unmatched_control_observed_confirmed"],0)
        self.assertEqual(summary["unmatched_control_observed_by_timing_and_ma50"]["approach"]["negative_improving"],{"mature":1,"confirmed":0})
        self.assertEqual(summary["paired_observed_mature"],0)
        self.assertEqual(summary["certified_paired_mature"],0)
        self.assertEqual(report([case],[],{}, {})["horizons"]["5"]["unmatched_control_observed_mature"],0)
        from daily_geometry_transition_research import ma50_slope_state
        self.assertEqual(ma50_slope_state({"ma50_slope5_pct":-.1,"prior_ma50_slope5_pct":-.10001}),"unknown")
        self.assertEqual(ma50_slope_state({"ma50_slope5_pct":0,"prior_ma50_slope5_pct":-.1}),"unknown")

    def test_later_first_raw_proof_is_diagnostic_not_replacement(self):
        from daily_geometry_transition_research import select_basis_diagnostics,basis_diagnostic_report
        from same_response_ohlcv import POLICY,raw_basis_proof
        from prebreakout_session_integrity import POLICY as CHART_SESSION_POLICY
        rows=self.capture()["rows"]
        feed={"heartbeat_geometry_first_watch":{"rows":[self.watch]},"generated_at":self.now.isoformat(),
              "source_commit":"a"*40,"source_index_sha256":"b"*64,"eligible_ticker_set_sha256":"c"*64,
              "coverage":{"all_partitions_verified":True},"partition_captured_at":[self.now.isoformat()]}
        data=make_archive(feed,rows);data.update(publication_membership_reverified=True,publication_index_sha256="b"*64)
        raw=[{**r,"reported_adjusted_close":r["close"]} for r in self.bars]
        later=copy.deepcopy(data);later.update(generated_at="2026-12-24T11:00:00+00:00",
            source_commit="d"*40,chart_session_policy=CHART_SESSION_POLICY)
        later["partition_captured_at"]=[later["generated_at"]]
        for r in later["rows"]:
            r["initial"]["verified_at"]=later["generated_at"]
            r["initial"]["same_session_pivot_evidence"]["session"]="2026-12-24"
            r["directory_evidence"]["source_created_at"]=later["generated_at"]
            r["selection_input"]=selection_input(self.bars,r["initial"],normalization_policy=POLICY)
            r["provider_basis_proof"]=raw_basis_proof(raw,self.bars,r["selection_input"])
            self.assertIsNotNone(r["provider_basis_proof"])
        newest=copy.deepcopy(later);newest.update(generated_at="2026-12-25T10:00:00+00:00",source_commit="e"*40)
        newest["partition_captured_at"]=[newest["generated_at"]]
        for r in newest["rows"]:
            r["initial"]["verified_at"]=newest["generated_at"]
            r["initial"]["same_session_pivot_evidence"]["session"]="2026-12-25"
            r["directory_evidence"]["source_created_at"]=newest["generated_at"]
        with TemporaryDirectory() as d:
            for day,snap in (("2026-12-22",data),("2026-12-24",later),("2026-12-25",newest)):
                (Path(d)/(day+".json")).write_text(json.dumps(snap))
            asof=date(2026,12,25)
            original=select(Path(d),asof)
            basis={}
            primary,pairs,counts=select(Path(d),asof,basis_candidates=basis)
            self.assertEqual((primary,pairs,counts),original)
            self.assertEqual({r["capture_date"] for r in primary},{"2026-12-22"})
            self.assertEqual(set(basis),{"AAA","BBB"})
            self.assertEqual({r["capture_date"] for r in basis.values()},{"2026-12-24"})
            diag,total=select_basis_diagnostics(basis,primary,asof)
            self.assertEqual(total,2);self.assertEqual(len(diag),2)
            self.assertEqual(select_basis_diagnostics(basis,primary,asof,limit=2),([],2))
            one,total=select_basis_diagnostics(basis,primary,asof,limit=3)
            self.assertEqual(len(one),1);self.assertEqual(total,2)
            active=[basis["AAA"],primary[1]]
            picked,total=select_basis_diagnostics(basis,active,asof)
            self.assertEqual([r["ticker"] for r in picked],["BBB"])
            summary=basis_diagnostic_report(diag,{r["ticker"]:self.bars for r in diag},
                {r["ticker"]:r["provider_basis_proof"] for r in diag},{},
                primary_count=len(primary),available=2)
            self.assertEqual(summary["total_request_slots"],4)
            self.assertTrue(summary["not_an_outcome_cohort"])
            self.assertEqual(summary["comparison_counts"],{"exact_raw_and_reported_adjustment_reconciled":2})
            self.assertTrue(all(r["adjusted_selection_status"]=="exact" and "outcomes" not in r for r in summary["records"]))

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
