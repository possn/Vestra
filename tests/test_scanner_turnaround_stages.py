"""A score change is Watch evidence, not proof of operating improvement."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from scanner import assess


def sample(**changes):
    return {
        "quote_type": "EQUITY", "risk_gate": "watch", "score": 65,
        "confidence_score": 65, "critical_metric_coverage_pct": 75,
        "data_coverage_pct": 75, "score_reliability": "robust", "thesis_direction": "stable",
        **changes,
    }


class ScannerTurnaroundTests(unittest.TestCase):
    def test_operating_recovery_keeps_both_observed_criteria(self):
        real_shape = sample(revenue_yoy_acceleration_pp=5, net_margin_yoy_change_pp=1)
        result = assess(real_shape)["scanner_results"]
        self.assertEqual(result["turnarounds"]["evidence_stage"], "operational")
        self.assertIn("Aceleração receita +5.0 pp", result["turnarounds"]["reasons"])
        self.assertNotIn("turnaround_watch", result)

    def test_score_improvement_cannot_fabricate_revenue_or_margin(self):
        for margin, reason in ((None, "Receita e margem por verificar"),
                               (0, "Margem +0.0 pp"), (-1.1685, "Margem -1.2 pp")):
            with self.subTest(margin=margin):
                inp = sample(thesis_score_delta_30d=19, net_margin_yoy_change_pp=margin)
                result = assess(inp)["scanner_results"]
                self.assertNotIn("turnarounds", result)
                self.assertEqual(result["turnaround_watch"]["evidence_stage"], "score_watch")
                self.assertIn(reason, result["turnaround_watch"]["reasons"])
                self.assertNotIn("Receita a melhorar", result["turnaround_watch"]["reasons"])
                self.assertNotIn("Margens estabilizadas", result["turnaround_watch"]["reasons"])

    def test_existing_risk_gate_and_minimum_delta_remain_required(self):
        for changes in ({"risk_gate": "unknown"}, {"risk_gate": "high"},
                        {"confidence_score": 54}):
            result = assess(sample(thesis_score_delta_30d=10, **changes))["scanner_results"]
            self.assertNotIn("turnarounds", result)
            self.assertNotIn("turnaround_watch", result)
        result = assess(sample(thesis_score_delta_30d=2.99))["scanner_results"]
        self.assertNotIn("turnaround_watch", result)


if __name__ == "__main__":
    unittest.main()
