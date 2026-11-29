import sys
import unittest
from pathlib import Path
from datetime import date,timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_heartbeat_forward import evaluate,width_stratum,HORIZONS

class HeartbeatForwardTests(unittest.TestCase):
    def test_width_boundaries(self):
        self.assertEqual([width_stratum(x) for x in (30,50,70,71)],["<=30","30-50","50-70",">70"])
    def fixture(self):
        start=date(2026,1,1)
        bars=[{"date":str(start+timedelta(days=i)),"close":9.,"high":10. if i<80 else 9.5,
               "low":8.,"volume":100.} for i in range(170)]
        case={"ticker":"TEST","published_at":bars[100]["date"]+"T20:00:00+00:00",
              "initial":{"last_session":bars[99]["date"],"close":9.,"resistance":10.,"base_reference_sessions":80}}
        return case,bars
    def test_all_horizons_and_causal_entry(self):
        c,b=self.fixture()
        r=evaluate(c,b)
        self.assertEqual(r["anchor_status"],"reconciled")
        for h in HORIZONS:
            v=r["outcomes"][str(h)]
            self.assertEqual(v["status"],"observed_sessions_unverified_calendar")
            self.assertEqual(v["entry_session"],b[101]["date"])
            self.assertEqual(v["exit_session"],b[101+h]["date"])
            self.assertEqual(v["return_pct"],0.)
    def test_adjusted_pivot_conflict_abstains(self):
        c,b=self.fixture()
        b[99]["close"]=8.8
        r=evaluate(c,b)
        self.assertEqual(r["anchor_status"],"price_basis_or_resistance_conflict")
        self.assertEqual(r["outcomes"]["5"]["status"],"unknown")
    def test_anchor_diagnostics_distinguish_conflicts_without_admitting_them(self):
        for index, field, value, expected in (
            (99, "close", 8.8, "close_mismatch"),
            (0, "high", 10.1, "resistance_mismatch"),
            (99, "high", 10., "prior_resistance_touch"),
        ):
            with self.subTest(expected=expected):
                case,bars=self.fixture()
                bars[index][field]=value
                result=evaluate(case,bars)
                self.assertEqual(result["anchor_status"],"price_basis_or_resistance_conflict")
                self.assertEqual(result["anchor_evidence"]["failure_reasons"],[expected])
                self.assertFalse(result["anchor_evidence"]["adjustment_factor_inferred"])
                self.assertTrue(all(result["outcomes"][str(h)]["status"]=="unknown" for h in HORIZONS))

    def test_immature_is_not_negative(self):
        c,b=self.fixture()
        r=evaluate(c,b[:104])
        self.assertEqual(r["outcomes"]["5"]["status"],"pending")
        self.assertIsNone(r["outcomes"]["5"]["return_pct"])

if __name__=="__main__":
    unittest.main()
