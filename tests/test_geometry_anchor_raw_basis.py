import copy
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from same_response_ohlcv import adjusted_from_raw_bars, geometry_anchor_raw_basis, compare_geometry_anchor_basis
from refresh_prebreakout_scanner import watch_base_evidence, observe_structural_cycle

class GeometryAnchorBasisTest(unittest.TestCase):
    def setUp(self):
        day=date(2026,1,1)
        self.raw=[{"date":(day+timedelta(days=i)).isoformat(),"close":100.0,"high":101.0 if i<180 else 100.5,
                   "low":99.0,"volume":1000,"reported_adjusted_close":100.0} for i in range(200)]
        self.adj,_=adjusted_from_raw_bars(self.raw)
        self.now=datetime(2026,12,30,8,tzinfo=timezone.utc)
        self.watch={"ticker":"TEST","base_sessions":100,"last_session":self.adj[-1]["date"],"close":100.0,"pivot":101.0}
        self.watch["watch_base_evidence"]=watch_base_evidence(self.adj,self.watch,self.now.date())
        self.assertEqual(self.watch["watch_base_evidence"]["state"],"verified_pre_pivot")
        self.proof=geometry_anchor_raw_basis(self.raw,self.adj,self.watch)
        self.assertIsNotNone(self.proof)
        self.assertEqual(self.proof["selection"]["sessions"],141)
        self.assertEqual(self.proof["selection"]["first_session"],self.raw[59]["date"])

    def compare(self,raw):
        adj,_=adjusted_from_raw_bars(raw)
        return compare_geometry_anchor_basis(self.proof,raw,adj,self.watch)

    def test_exact_anchor_ignores_outside_window(self):
        raw=copy.deepcopy(self.raw);raw[0]["volume"]=500
        self.assertEqual(self.compare(raw)["status"],"exact_raw_and_reported_adjustment_reconciled")

    def test_volume_only_revision(self):
        raw=copy.deepcopy(self.raw);raw[60]["volume"]=500
        r=self.compare(raw)
        self.assertEqual((r["status"],r["changed_fields"]),("raw_observations_changed",["volume"]))

    def test_adjustment_only_revision(self):
        raw=copy.deepcopy(self.raw);raw[60]["reported_adjusted_close"]=99.0
        r=self.compare(raw)
        self.assertEqual(r["status"],"raw_ohlcv_reconciled_reported_adjustment_changed")
        self.assertEqual(set(r["changed_fields"]),{"reported_adjusted_close","adjustment_ratio"})

    def test_missing_day_is_unavailable_not_repaired(self):
        raw=copy.deepcopy(self.raw);del raw[60]
        r=self.compare(raw)
        self.assertEqual(r["status"],"unavailable")
        self.assertFalse(r["window_date_count_matches"])

    def test_mixed_and_tampered_anchor(self):
        raw=copy.deepcopy(self.raw);raw[60]["low"]=98.0;raw[60]["volume"]=500;raw[60]["reported_adjusted_close"]=99.0
        r=self.compare(raw)
        self.assertEqual(set(r["changed_fields"]),{"low","volume","reported_adjusted_close","adjustment_ratio"})
        watch=copy.deepcopy(self.watch);watch["watch_base_evidence"]["closed_bar_sha256"]="0"*64
        self.assertIsNone(geometry_anchor_raw_basis(self.raw,self.adj,watch))
        self.assertEqual(compare_geometry_anchor_basis(self.proof,raw,self.adj,watch)["status"],"invalid_capture_proof")

    def test_gate_abstains_even_if_separate_context_suggests_reset(self):
        raw=copy.deepcopy(self.raw);raw[60]["volume"]=500
        adj,_=adjusted_from_raw_bars(raw)
        observed={"closed":adj,"closed_raw":raw,"quote":{"symbol":"TEST","currency":"USD","exchangeName":"NMS","instrumentType":"EQUITY"}}
        with patch("refresh_prebreakout_scanner.cycle_history_observation",return_value=observed) as read, patch("prebreakout_structural_cycle.classify_geometry_cycle",return_value={"state":"reset_observed"}):
            result=observe_structural_cycle(None,self.watch,{"currency":"USD"},self.now,anchor_basis=self.proof)
        self.assertEqual(read.call_count,1)
        self.assertEqual(result["state"],"unknown")
        self.assertEqual(result["reason"],"frozen_base_anchor_mismatch")
        self.assertEqual(result["observed_context_state"],"reset_observed")
        self.assertEqual(result["anchor_raw_basis_diagnostic"]["changed_fields"],["volume"])

if __name__=="__main__":unittest.main()
