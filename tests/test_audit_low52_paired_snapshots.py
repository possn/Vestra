import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_low52_paired_snapshots import audit, index, zone

def row(ticker, distance=5, risk="unknown", status="insufficient"):
    return dict(ticker=ticker, low52_above_low_pct=distance,
                capital_structure_risk=risk, low52_status=status)

class PairedLow52Tests(unittest.TestCase):
    def test_recovery_is_paired_and_not_necessarily_clear(self):
        result = audit({"stocks":[row("A"),row("B"),row("C",10),row("D",12)]},
                       {"stocks":[row("A",5,"high","structural_risk"),row("C",9,"clear"),row("D"),row("E",4,"clear")]})
        self.assertEqual(result["common_count"],3)
        self.assertEqual(result["entered"],["E"])
        self.assertEqual(result["exited"],["B"])
        self.assertEqual(result["priority_baseline_count"],2)
        self.assertEqual(result["priority_missing_after"],["B"])
        self.assertEqual(result["priority_recovered_count"],1)
        self.assertEqual(result["priority_risk_outcomes"],{"high":1})

    def test_ambiguous_or_invalid_distance(self):
        self.assertEqual(zone(row("A",10)),"boundary")
        self.assertEqual(zone(row("A",True)),"unknown")
        self.assertEqual(zone(row("A",float("nan"))),"unknown")

    def test_duplicate_ticker_fails_closed(self):
        with self.assertRaises(ValueError):
            index({"stocks":[row("A"),row("a")]})

if __name__ == "__main__":
    unittest.main()
