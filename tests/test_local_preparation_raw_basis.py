import copy
from datetime import date,timedelta,datetime,timezone
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from same_response_ohlcv import (adjusted_from_raw_bars,raw_basis_proof,local_preparation_raw_basis_proof,
    valid_local_preparation_basis,compare_local_preparation_basis,POLICY)
from prebreakout_structural_cycle import ignition_anchor

class LocalBasisTests(unittest.TestCase):
    def setUp(self):
        self.raw=[{"date":(date(2025,1,1)+timedelta(days=i)).isoformat(),
                   "close":10.0+i*.002,"high":10.5+i*.002,"low":9.5+i*.002,
                   "volume":100000.0,"reported_adjusted_close":9.0+i*.002} for i in range(260)]
        self.adj,_=adjusted_from_raw_bars(self.raw)
        self.stage={"last_session":self.raw[-1]["date"],"base_start_session":self.raw[0]["date"],
                    "anchor_sessions":260,"anchor_sha256":ignition_anchor(self.adj)}
        self.local={"last_session":self.raw[-1]["date"],"start_session":self.raw[-85]["date"],
                    "span":80,"local_anchor_sessions":85,"stage_anchor_sha256":self.stage["anchor_sha256"],
                    "local_anchor_sha256":ignition_anchor(self.adj[-85:])}
    def proof(self):
        return local_preparation_raw_basis_proof(self.raw,self.adj,self.stage,self.local)
    def test_exact_two_distinct_raw_windows_and_no_old_contract_change(self):
        proof=self.proof();self.assertTrue(valid_local_preparation_basis(proof,self.stage,self.local))
        self.assertEqual(proof["stage"]["raw_basis_proof"]["sessions"],260)
        self.assertEqual(proof["local"]["raw_basis_proof"]["sessions"],85)
        self.assertEqual(set(proof["local"]),{"adjusted_anchor_sha256","raw_basis_proof"})
        selection={"normalization_policy":POLICY,"sessions":85,"first_session":self.raw[-85]["date"],"last_session":self.raw[-1]["date"]}
        self.assertIsNone(raw_basis_proof(self.raw,self.adj,selection))
        report=compare_local_preparation_basis(proof,self.raw,self.adj,self.stage,self.local)
        self.assertEqual(report["stage"]["status"],"exact_raw_and_reported_adjustment_reconciled")
        self.assertEqual(report["local"]["status"],"exact_raw_and_reported_adjustment_reconciled")
    def test_stage_adjustment_change_outside_local_window(self):
        p=self.proof();raw=copy.deepcopy(self.raw);raw[0]["reported_adjusted_close"]+=.01
        adj,_=adjusted_from_raw_bars(raw)
        r=compare_local_preparation_basis(p,raw,adj,self.stage,self.local)
        self.assertEqual(r["stage"]["status"],"raw_ohlcv_reconciled_reported_adjustment_changed")
        self.assertEqual(r["local"]["status"],"exact_raw_and_reported_adjustment_reconciled")
        self.assertIsNone(local_preparation_raw_basis_proof(raw,adj,self.stage,self.local))
    def test_raw_revision_and_missing_date_are_not_adjustment_only(self):
        proof=self.proof();raw=copy.deepcopy(self.raw);raw[-1]["volume"]+=1
        adj,_=adjusted_from_raw_bars(raw)
        report=compare_local_preparation_basis(proof,raw,adj,self.stage,self.local)
        for k in ("stage","local"):
            self.assertEqual(report[k]["status"],"raw_observations_changed")
            self.assertEqual(report[k]["changed_fields"],["volume"])
        self.assertIsNone(local_preparation_raw_basis_proof(self.raw[:-1],self.adj,self.stage,self.local))
    def test_missing_and_changed_proof_not_authorized(self):
        proof=self.proof();invalid=copy.deepcopy(proof);invalid["local"]["adjusted_anchor_sha256"]="a"*64
        self.assertFalse(valid_local_preparation_basis(invalid,self.stage,self.local))
        self.assertEqual(compare_local_preparation_basis(invalid,self.raw,self.adj,self.stage,self.local)["status"],"invalid_capture_proof")
        self.assertEqual(compare_local_preparation_basis(None,self.raw,self.adj,self.stage,self.local),{"status":"not_captured"})
        self.assertIsNone(local_preparation_raw_basis_proof(self.raw,self.adj,self.stage,{**self.local,"local_anchor_sha256":"a"*64}))
    def test_watch_validates_optional_raw_proof_without_rewriting_old_rows(self):
        import json
        from same_response_ohlcv import SOURCE_BASIS_POLICY,LOCAL_PREPARATION_BASIS_POLICY,BASIS_FIELDS
        from prebreakout_structural_cycle import local_base_watch_valid
        row=json.loads((Path(__file__).parent/"fixtures/local-base-watch.json").read_text())
        self.assertTrue(local_base_watch_valid(row))
        stage,local=row["stage_evidence"],row["local_base_evidence"]
        # Shape-only validation of fixture digests; actual generation tested above.
        def entry(n,start,end,anchor):
            return {"adjusted_anchor_sha256":anchor,"raw_basis_proof":{
                "policy":SOURCE_BASIS_POLICY,"sessions":n,"first_session":start,"last_session":end,
                "field_sha256":{k:"b"*64 for k in BASIS_FIELDS}}}
        row["local_preparation_raw_basis"]={"policy":LOCAL_PREPARATION_BASIS_POLICY,
                "stage":entry(stage["anchor_sessions"],stage["base_start_session"],stage["last_session"],stage["anchor_sha256"]),
                "local":entry(local["local_anchor_sessions"],local["start_session"],local["last_session"],local["local_anchor_sha256"])}
        self.assertTrue(local_base_watch_valid(row))
        row["local_preparation_raw_basis"]["local"]["adjusted_anchor_sha256"]="a"*64
        self.assertFalse(local_base_watch_valid(row))
    def test_cache_reuses_existing_long_response_without_request(self):
        from refresh_prebreakout_scanner import cycle_history_observation
        import pandas as pd
        frame=pd.DataFrame([{"Close":r["close"],"High":r["high"],"Low":r["low"],
             "Adj Close":r["reported_adjusted_close"],"Volume":r["volume"]} for r in self.raw],
             index=pd.to_datetime([r["date"] for r in self.raw]))
        calls=[]
        class Instrument:
            def history(self,**kwargs):calls.append(kwargs);return frame
            def get_history_metadata(self):return {"symbol":"T","currency":"USD","instrumentType":"EQUITY","exchangeName":"NMS"}
        class Provider:
            def Ticker(self,t):return Instrument()
        now=datetime(2026,1,1,tzinfo=timezone.utc);cache={}
        obs=cycle_history_observation(Provider(),"T","USD",now,cache)
        self.assertEqual(len(obs["closed_raw"]),260)
        self.assertIs(cycle_history_observation(Provider(),"T","USD",now,cache),obs)
        self.assertEqual(len(calls),1)
        self.assertEqual(local_preparation_raw_basis_proof(obs["closed_raw"],obs["closed"],self.stage,self.local),self.proof())

if __name__=="__main__":unittest.main()
