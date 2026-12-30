"""Fresh same-response remeasurement never mutates the original anchor."""
import copy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import refresh_prebreakout_scanner as s
from same_response_ohlcv import adjusted_from_raw_bars, raw_basis_proof, POLICY
from daily_geometry_transition_research import capture, selection_input, validate_rows, raw_basis_envelope_valid
from nyse_arca_core_calendar import core_sessions

class Directory:
    def __init__(self,row):self.row=row
    def lookup(self,ticker):return self.row if ticker==self.row["ticker"] else None

class IndependentGeometryTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,30,15,tzinfo=timezone.utc)
        d=date(2025,12,31);older=[]
        while len(older)<660:
            if d.weekday()<5:older.append(d)
            d-=timedelta(days=1)
        dates=list(reversed(older))+core_sessions(date(2026,1,1),self.now.date())
        self.raw=[{"date":str(d),"close":100.0,"high":101.0,"low":99.0,
                   "volume":100000.0,"reported_adjusted_close":100.0} for d in dates]
        self.raw[-80]["high"]=110.0
        self.original_raw=copy.deepcopy(self.raw)
        self.original_raw[-60]["reported_adjusted_close"]=99.9
        self.old_adj,_=adjusted_from_raw_bars(self.original_raw)
        self.adj,_=adjusted_from_raw_bars(self.raw)
        self.identity={"ticker":"TEST","name":"Example Inc.","currency":"USD","quote_type":"EQUITY"}
        self.quote={"symbol":"TEST","currency":"USD","instrumentType":"EQUITY","exchangeName":"NMS"}
        self.directory=Directory({"policy":"nasdaq_trader_exact_common_stock_at_capture_v1","ticker":"TEST",
            "security_name":"Example Inc. - Common Stock","security_class":"directory_declares_common_stock",
            "exchange":"NMS","directory_non_test_non_etf":True,"source":"nasdaqlisted.txt",
            "source_sha256":"a"*64,"source_created_at":"2026-12-30T14:31:00+00:00"})
        self.original=self.geometry(self.old_adj)
        self.original.update(ticker="TEST",verified_at=self.now.isoformat(),cap_group_index_units="mid_large_caps",
            source="yahoo:daily_ohlcv",local_turnover20=1e7,structural_cycle_context={"state":"unknown",
            "reason":"frozen_base_anchor_mismatch","anchor_raw_basis_diagnostic":{
                "status":"raw_ohlcv_reconciled_reported_adjustment_changed","window_date_count_matches":True}})
        self.selection=selection_input(self.old_adj[-300:],self.original,normalization_policy=POLICY)
        self.basis=raw_basis_proof(self.original_raw,self.old_adj,self.selection)
        self.fresh=self.geometry(self.adj)
        self.observed={"closed":self.adj,"adjusted":self.adj,"closed_raw":self.raw[-320:],"quote":self.quote,
                       "source_read_at":(self.now+timedelta(seconds=30)).isoformat()}

    def geometry(self,bars):
        row={"policy":"heartbeat_geometry_first_research_v1","research_only":True,"probability":None,
             "history_scope":"canonical_220_plus","history_sessions_available":300,"geometry_mode":"narrow_base",
             "base_sessions":100,"pivot":110.0,"close":100.0,"distance_pct":10.0,"base_width_pct":11.12,
             "recent_width_pct":2.1,"last_session":bars[-1]["date"],"unbroken_recent_pivot":True,
             "stage":"fresh_sma150_reclaim","sma150_cross_age_sessions":0,"ma150_distance_pct":1.,
             "maturity":{"fresh_transition":True,"ma50_rising":True,"ma150_rising":True,
                         "volatility_contracting":True,"accumulation":True},
             "same_session_pivot_evidence":{"state":"unverified","session":self.now.date().isoformat()}}
        row["watch_base_evidence"]=s.watch_base_evidence(bars,row,self.now.date())
        self.assertEqual(s.geometry_first_watch_kind(row),"compression_and_accumulation")
        return row

    def recheck(self,observed=None,original=None,fresh=None,charts=None,basis=None):
        # The independent geometry detector itself is tested separately;
        # use its explicit newly measured row shape to test the recheck/
        # archive boundary without fitting a synthetic price path to gates.
        with patch.object(s,"heartbeat_geometry_first",return_value=copy.deepcopy(self.fresh if fresh is None else fresh)) as calc:
            result=s.independent_long_geometry_capture(self.observed if observed is None else observed,
                self.original if original is None else original,self.identity,self.directory,
                {"TEST":self.quote} if charts is None else charts,{},self.now,self.selection,self.basis if basis is None else basis)
            return result,calc

    def test_exact_fresh_row_and_archive_old_unchanged(self):
        original=copy.deepcopy(self.original)
        result,calc=self.recheck();self.assertIsNotNone(result);self.assertEqual(calc.call_count,1)
        new,fields,selection,basis=result
        self.assertEqual(calc.call_args.args[0],self.adj[-300:])
        self.assertEqual(self.original,original)
        self.assertEqual(new["independent_long_geometry"]["prior_anchor_sha256"],original["watch_base_evidence"]["closed_bar_sha256"])
        self.assertEqual(new["structural_cycle_context"]["anchor_sha256"],new["watch_base_evidence"]["closed_bar_sha256"])
        self.assertNotEqual(new["watch_base_evidence"]["closed_bar_sha256"],original["watch_base_evidence"]["closed_bar_sha256"])
        self.assertNotEqual(selection,self.selection)
        self.assertNotEqual(basis,self.basis)
        watch=s.build_geometry_first_watch([new],{},{"TEST"},{"TEST"},{"TEST":self.identity},{"TEST":self.quote},{},self.now,
                                            lambda _:self.fail("extra provider read"),require_structural_cycle=True)
        self.assertEqual(len(watch["rows"]),1)
        cap=capture([new],watch,{"TEST":self.identity},{"TEST":self.quote},{},self.now,lambda _:self.fail("extra quote"),
                    anchor_fields={"TEST":fields},selection_inputs={"TEST":selection},directory_rows={"TEST":self.directory.row},
                    raw_basis_proofs={"TEST":basis})
        self.assertEqual(len(validate_rows(cap,{"TEST"},self.now.isoformat(),watch)),1)
        self.assertTrue(raw_basis_envelope_valid(cap["rows"][0]))
        bad=copy.deepcopy(cap["rows"][0]);bad["initial"]["independent_long_geometry"]["prior_raw_basis_proof"]["field_sha256"]["volume"]="f"*64
        self.assertFalse(raw_basis_envelope_valid(bad))
        bad=copy.deepcopy(cap["rows"][0]);bad["provider_basis_proof"]=None
        self.assertFalse(raw_basis_envelope_valid(bad))

    def test_raw_revision_outside_base_veto(self):
        raw=copy.deepcopy(self.raw);raw[-250]["volume"]+=1
        adj,_=adjusted_from_raw_bars(raw)
        result,calc=self.recheck(observed={**self.observed,"closed_raw":raw[-320:],"closed":adj,"adjusted":adj})
        self.assertIsNone(result);self.assertEqual(calc.call_count,0)

    def test_missing_session_and_identity_veto(self):
        for changed in ({"closed":self.adj[:-2]+self.adj[-1:]},{"quote":{**self.quote,"exchangeName":"NYQ"}},
                        {"source_read_at":(self.now-timedelta(seconds=1)).isoformat()},
                        {"source_read_at":(self.now+timedelta(seconds=901)).isoformat()}):
            result,calc=self.recheck(observed={**self.observed,**changed})
            self.assertIsNone(result);self.assertEqual(calc.call_count,0)
        self.assertIsNone(self.recheck(charts={"TEST":{**self.quote,"exchangeName":"NYQ"}})[0])

    def test_do_not_requalify_different_stage_or_touched_pivot(self):
        for changed in ({"stage":"approaching_sma150"},{"same_session_pivot_evidence":{"state":"pivot_touched_or_breached"}},
                        {"maturity":{**self.fresh["maturity"],"accumulation":False}}):
            self.assertIsNone(self.recheck(fresh={**self.fresh,**changed})[0])

    def test_continuation_does_not_get_promoted(self):
        with patch("prebreakout_structural_cycle.classify_geometry_cycle",return_value={"state":"continuation"}):
            self.assertIsNone(self.recheck()[0])

    def test_no_frozen_proof_or_wrong_diagnostic(self):
        self.assertIsNone(self.recheck(basis={})[0])
        negative=copy.deepcopy(self.original);negative["structural_cycle_context"]["anchor_raw_basis_diagnostic"]["status"]="raw_observations_changed"
        self.assertIsNone(self.recheck(original=negative)[0])

if __name__=="__main__":unittest.main()
