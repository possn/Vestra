"""Actual observed endpoint case, strict raw contradictions and forward parity."""
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock
import sys
import math
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from same_response_ohlcv import adjusted_from_raw_bars, POLICY, raw_basis_proof, valid_raw_basis_proof, compare_raw_basis
from refresh_prebreakout_scanner import fetch_ohlcv_batch, evaluable_recheck
from refresh_prebreakout_forward_evidence import geometry_history

class RawFrame:
    def __init__(self, rows):
        self.rows=rows
        self.empty=not rows
        self.columns=["Open","High","Low","Close","Adj Close","Volume"]
    def iterrows(self):
        for row in self.rows:
            yield datetime.fromisoformat(row["date"]),{
                "Open":row.get("open"),"High":row.get("high"),"Low":row.get("low"),
                "Close":row.get("close"),"Adj Close":row.get("reported_adjusted_close"),
                "Volume":row.get("volume")}
    def __getitem__(self,key):
        return [r.get("reported_adjusted_close" if key=="Adj Close" else key.lower()) for r in self.rows]

class SameResponseTests(unittest.TestCase):
    def setUp(self):
        # Exact VTRS raw response observed 24 December, 2026-08-18 candle.
        self.raw={"date":"2026-08-18","close":16.170000076293945,
                  "low":16.170000076293945,"high":16.520000457763672,
                  "volume":9048900.0,"reported_adjusted_close":15.951516151428223,"open":16.2}
    def test_exact_record_recovery_no_other_change(self):
        raw=dict(self.raw)
        ratio=raw["reported_adjusted_close"]/raw["close"]
        self.assertEqual(raw["low"]*ratio,math.nextafter(raw["reported_adjusted_close"],math.inf))
        bars,proof=adjusted_from_raw_bars([raw])
        self.assertEqual(proof,[{"date":raw["date"],"field":"low"}])
        self.assertEqual(bars,[{"date":raw["date"],"close":raw["reported_adjusted_close"],
            "low":raw["reported_adjusted_close"],"high":raw["high"]*ratio,"volume":raw["volume"],
            "open":raw["open"]*ratio,"_close_is_missing":False}])
        self.assertEqual(raw,self.raw)
    def test_high_endpoint_only_exact_raw_equality(self):
        bar={"date":"2026-08-18","close":.1,"high":.1,"low":.09,
             "reported_adjusted_close":15.95,"volume":100.}
        rows,proof=adjusted_from_raw_bars([bar])
        self.assertEqual(proof,[{"date":bar["date"],"field":"high"}])
        self.assertEqual(rows[0]["high"],15.95)
        self.assertEqual(rows[0]["low"],.09*(15.95/.1))

    def test_no_repair_genuine_inconsistency_or_missing(self):
        for change in ({"low":17.0},{"high":15.0},{"close":None},{"reported_adjusted_close":None},
                       {"low":math.nextafter(self.raw["close"],math.inf)},{"low":True},
                       {"reported_adjusted_close":True}):
            bars,proof=adjusted_from_raw_bars([{**self.raw,**change}])
            self.assertEqual(proof,[])
            row=bars[0];c,h,l=(row[k] for k in ("close","high","low"))
            self.assertFalse(all(type(v) in (float,int) and math.isfinite(v) for v in (c,h,l)) and 0<l<=c<=h)
        # Actual III.L raw contradiction cannot be adjustment-roundoff.
        raw={"date":"2026-12-21","close":3111.75,"low":2610.7880859375,"high":2644.0,
             "reported_adjusted_close":3111.75,"volume":1052629.0}
        b,e=adjusted_from_raw_bars([raw])
        self.assertEqual(e,[]);self.assertGreater(b[0]["close"],b[0]["high"])
    def test_valid_unrelated_price_and_null_gap_unchanged(self):
        raw={**self.raw,"low":15.0}
        b,e=adjusted_from_raw_bars([raw,{"date":"2026-08-19","volume":None}])
        self.assertEqual(e,[])
        ratio=raw["reported_adjusted_close"]/raw["close"]
        self.assertEqual(b[0]["low"],15.0*ratio)
        self.assertEqual(b[1],{"date":"2026-08-19","close":None,"high":None,"low":None,"volume":None})
    def test_new_same_response_route_one_call_and_no_missing_adj_as_success(self):
        provider=Mock();f=RawFrame([self.raw]);provider.download.return_value=f
        v,retries=fetch_ohlcv_batch(provider,["VTRS"],same_response_exact=True)
        self.assertIs(v,f);self.assertEqual(retries,0);self.assertEqual(provider.download.call_count,1)
        self.assertFalse(provider.download.call_args.kwargs["auto_adjust"])
        provider=Mock();provider.download.return_value=RawFrame([{**self.raw,"reported_adjusted_close":None}])
        with self.assertRaises(RuntimeError):fetch_ohlcv_batch(provider,["VTRS"],same_response_exact=True)
        self.assertEqual(provider.download.call_count,2)
    def test_source_basis_hashes_complete_same_response_and_classify_revision(self):
        raw=[{"date":(date(2026,1,1)+timedelta(days=i)).isoformat(),
              "close":10.0,"high":10.5,"low":9.5,"volume":100.0,
              "reported_adjusted_close":9.0} for i in range(160)]
        bars,_=adjusted_from_raw_bars(raw)
        selection={"normalization_policy":POLICY,"sessions":160,
                   "first_session":raw[0]["date"],"last_session":raw[-1]["date"]}
        proof=raw_basis_proof(raw,bars,selection)
        self.assertTrue(valid_raw_basis_proof(proof,selection))
        self.assertEqual(compare_raw_basis(proof,proof,selection)["status"],"exact_raw_and_reported_adjustment_reconciled")
        revised=[dict(r) for r in raw];revised[0]["reported_adjusted_close"]=9.001
        new,_=adjusted_from_raw_bars(revised)
        report=compare_raw_basis(proof,raw_basis_proof(revised,new,selection),selection)
        self.assertEqual(report,{"status":"raw_ohlcv_reconciled_reported_adjustment_changed",
                                 "changed_fields":["reported_adjusted_close","adjustment_ratio"]})
        revised[0]["volume"]+=1
        new,_=adjusted_from_raw_bars(revised)
        report=compare_raw_basis(proof,raw_basis_proof(revised,new,selection),selection)
        self.assertEqual(report["status"],"raw_observations_changed")
        self.assertIn("volume",report["changed_fields"])
        self.assertIsNone(raw_basis_proof(raw[1:],bars,selection))
        self.assertIsNone(raw_basis_proof(revised,bars,selection))
        invalid={**proof,"sessions":159}
        self.assertFalse(valid_raw_basis_proof(invalid,selection))
        self.assertEqual(compare_raw_basis(proof,None,selection)["status"],"unavailable")
        self.assertEqual(compare_raw_basis(None,proof,selection)["status"],"not_captured")
        self.assertEqual(compare_raw_basis(invalid,proof,selection)["status"],"invalid_capture_proof")

    def test_forward_basis_uses_existing_raw_history_even_if_future_incomplete(self):
        raw=[{"date":(date(2026,1,1)+timedelta(days=i)).isoformat(),
              "close":10.0,"high":10.5,"low":9.5,"volume":100.0,
              "reported_adjusted_close":9.0} for i in range(160)]
        bars,_=adjusted_from_raw_bars(raw)
        selection={"normalization_policy":POLICY,"sessions":160,
                   "first_session":raw[0]["date"],"last_session":raw[-1]["date"]}
        proof=raw_basis_proof(raw,bars,selection)
        case={"ticker":"TEST","initial":{"last_session":raw[-1]["date"]},
              "selection_input":selection,"provider_basis_proof":proof}
        future={**raw[-1],"date":(date.fromisoformat(raw[-1]["date"])+timedelta(days=1)).isoformat(),
                "reported_adjusted_close":None}
        provider=Mock(return_value=RawFrame([*raw,future]));cache={};replay={}
        rows,errors=geometry_history([case],provider,date(2026,12,24),"2026-12-25",cache,full_selection=True,replay_basis=replay)
        self.assertEqual(rows,{})
        self.assertEqual(errors,{"TEST":"incomplete_adjusted_ohlcv"})
        self.assertEqual(replay,{"TEST":proof})
        self.assertEqual(provider.call_count,1)
        replay2={}
        geometry_history([case],provider,date(2026,12,24),"2026-12-25",cache,full_selection=True,replay_basis=replay2)
        self.assertEqual(replay2,replay);self.assertEqual(provider.call_count,1)

    def test_full_selection_route_separate_cache_and_forward_exact_endpoint(self):
        case={"ticker":"VTRS","initial":{"last_session":"2026-08-18"},"selection_input":{
            "first_session":"2026-08-18","normalization_policy":POLICY}}
        f=RawFrame([self.raw]);provider=Mock(return_value=f);cache={}
        old_key=("VTRS",date(2026,8,18),"2026-08-18");cache[old_key]=([],None)
        rows,errors=geometry_history([case],provider,date(2026,12,24),"2026-12-25",cache,full_selection=True)
        self.assertEqual(errors,{})
        self.assertEqual(rows["VTRS"][0]["low"],self.raw["reported_adjusted_close"])
        self.assertFalse(provider.call_args.kwargs["auto_adjust"])
        self.assertEqual(cache[old_key],([],None))
        self.assertEqual(len(cache),2)
        geometry_history([case],provider,date(2026,12,24),"2026-12-25",cache,full_selection=True)
        self.assertEqual(provider.call_count,1)
        # No contaminated cache reuse even on a separate attempt.
        bad=Mock(return_value=RawFrame([{**self.raw,"high":9.0}]))
        rows,errors=geometry_history([case],bad,date(2026,12,24),"2026-12-25",{},full_selection=True)
        self.assertEqual(rows,{});self.assertEqual(errors,{"VTRS":"incomplete_adjusted_ohlcv"})

if __name__=="__main__":unittest.main()
