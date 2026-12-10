import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import scanner  # noqa: E402
import postprocess_market  # noqa: E402


# Contract: scanner_best must remain the highest scored scanner strategy.
class ScannerFeaturedOpportunityTests(unittest.TestCase):
    def test_nonfinite_dividend_history_cannot_create_growth_claim(self):
        self.assertIsNone(scanner._dividend_growth({
            "annual_dividend_history": [float("inf"), 1.0],
        }))
        self.assertIsNone(scanner._dividend_growth({
            "annual_dividend_history": [float("nan"), 1.0],
        }))
        self.assertIsNone(scanner._dividend_growth({
            "annual_dividend_history": [1e308, 1e-308],
        }))
        self.assertAlmostEqual(scanner._dividend_growth({
            "annual_dividend_history": [1.2, 1.0],
        }), 0.2)
        self.assertAlmostEqual(scanner._dividend_growth({
            "annual_dividend_history": [float("inf"), 1.2, 1.0],
        }), 0.2)

    def test_positive_revisions_requires_current_analyst_evidence_and_safe_risk_gate(self):
        row = dict(self.base_row(), estimate_signal="improving", estimate_momentum_score=85,
                   analyst_snapshot_age_days=7, analyst_coverage_pct=50,
                   analyst_refresh_state="cached_rotation", estimate_confidence="high")
        passing = scanner.assess(row)
        self.assertIn("positive_revisions", passing["scanner_tags"])
        self.assertEqual(passing["scanner_results"]["positive_revisions"]["score"], 82.5)
        for override in (
            {"risk_gate": None}, {"analyst_snapshot_age_days": 7.01},
            {"analyst_snapshot_age_days": None}, {"analyst_coverage_pct": 49.9},
            {"estimate_confidence": "low"}, {"estimate_confidence": "medium"},
            {"analyst_refresh_state": "cached_after_refresh_failure"},
        ):
            with self.subTest(override=override):
                out = scanner.assess({**row, **override})
                self.assertNotIn("positive_revisions", out["scanner_tags"])
                self.assertNotIn("positive_revisions", out["scanner_results"])
                self.assertNotEqual(out["scanner_best"], "positive_revisions")

    def base_row(self):
        return {
            "ticker": "TEST",
            "quote_type": "EQUITY",
            "score": 70,
            "quality_pct": 60,
            "value_pct": 50,
            "data_coverage_pct": 80,
            "critical_metric_coverage_pct": 70,
            "confidence_score": 80,
            "score_reliability": "robust",
            "risk_gate": "clear",
        }

    def test_discovery_eligible_but_not_featured_is_not_best_opportunity(self):
        overlay = {
            "opportunity_score": 60.0,
            "opportunity_label": "Interessante",
            "opportunity_eligible": True,
            "opportunity_featured": False,
            "opportunity_reasons": ["Discovery elegível"],
            "opportunity_cautions": [],
        }
        with mock.patch.object(scanner, "_structural_overlays", return_value=overlay):
            out = scanner.assess(self.base_row())
        self.assertTrue(out["opportunity_eligible"])
        self.assertFalse(out["opportunity_featured"])
        self.assertNotIn("best_opportunities", out["scanner_results"])
        self.assertNotEqual(out.get("scanner_best"), "best_opportunities")

    def test_featured_candidate_is_exposed_as_best_opportunity(self):
        overlay = {
            "opportunity_score": 72.0,
            "opportunity_label": "Oportunidade forte",
            "opportunity_eligible": True,
            "opportunity_featured": True,
            "opportunity_reasons": ["Discovery forte"],
            "opportunity_cautions": [],
        }
        with mock.patch.object(scanner, "_structural_overlays", return_value=overlay):
            out = scanner.assess(self.base_row())
        self.assertIn("best_opportunities", out["scanner_results"])
        self.assertEqual(out["scanner_results"]["best_opportunities"]["score"], 72.0)
        self.assertEqual(out["scanner_best"], "best_opportunities")
        self.assertEqual(out["scanner_best_score"], 72.0)

    def test_postprocess_publishes_only_canonical_featured_candidates(self):
        def row(ticker, gate):
            return {
                "ticker": ticker, "quote_type": "EQUITY", "risk_gate": gate,
                "scanner_tags": ["best_opportunities", "qarp"],
                "scanner_results": {"best_opportunities": {"score": 99},
                                    "qarp": {"score": 80, "reasons": ["QARP"]}},
                "scanner_best": "best_opportunities", "scanner_best_score": 99,
            }

        def decision(candidate):
            featured = candidate["ticker"] == "CONFIRMED"
            return {
                "opportunity_eligible": True, "opportunity_featured": featured,
                "opportunity_score": 72 if featured else 59,
                "opportunity_reasons": ["Evidência observada"],
                "opportunity_cautions": ["Avaliar contexto"],
            }

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "stocks.json"
            path.write_text(json.dumps({"stocks": [
                row("NO_GATE", "unknown"), row("HIGH_RISK", "high"),
                row("SCORE_ONLY", "clear"), row("CONFIRMED", "watch"),
            ]}))
            with mock.patch.object(postprocess_market, "STOCKS_PATH", str(path)), \
                    mock.patch.object(postprocess_market, "load_fund_aum_history", return_value={}), \
                    mock.patch.object(postprocess_market, "update_fund_aum_history", return_value={}), \
                    mock.patch.object(postprocess_market, "assess_opportunity", side_effect=decision):
                postprocess_market.main()
            rows = {r["ticker"]: r for r in json.loads(path.read_text())["stocks"]}

        for ticker in ("NO_GATE", "HIGH_RISK", "SCORE_ONLY"):
            with self.subTest(ticker=ticker):
                r = rows[ticker]
                self.assertTrue(r["opportunity_eligible"])
                self.assertEqual(r["opportunity_score"], 59)
                self.assertNotIn("best_opportunities", r["scanner_tags"])
                self.assertNotIn("best_opportunities", r["scanner_results"])
                self.assertEqual((r["scanner_best"], r["scanner_best_score"]), ("qarp", 80))
        featured = rows["CONFIRMED"]
        self.assertIn("best_opportunities", featured["scanner_tags"])
        self.assertEqual(featured["scanner_results"]["best_opportunities"]["reasons"],
                         ["Evidência observada", "Atenção: Avaliar contexto"])
        self.assertEqual((featured["scanner_best"], featured["scanner_best_score"]), ("qarp", 80))

    def test_scanner_corrupt_price_bar_does_not_create_52_week_strategy(self):
        row = self.base_row()
        row.update({
            "price_history_1y": [100.0, None, 150.0],
            "current_price": 102.0,
            "low52_status": "opportunity",
            "low52_score": 90,
        })
        self.assertIsNone(scanner._low52(row))
        with mock.patch.object(scanner, "_structural_overlays", return_value={}):
            out = scanner.assess(row)
        self.assertNotIn("lows_intact", out["scanner_results"])
        self.assertNotIn("fallen_angels", out["scanner_results"])

    def test_missing_critical_coverage_never_creates_scanner_signal(self):
        row = self.base_row()
        row.pop("critical_metric_coverage_pct")
        row.update({"estimate_signal": "improving", "estimate_momentum_score": 85})
        with mock.patch.object(scanner, "_structural_overlays") as overlays:
            out = scanner.assess(row)
        overlays.assert_not_called()
        self.assertFalse(out["opportunity_eligible"])
        self.assertEqual(out["scanner_tags"], [])

    def test_unknown_or_insufficient_reliability_fails_closed(self):
        for reliability in (None, "", "unknown", "insufficient_data", "suppressed"):
            with self.subTest(reliability=reliability):
                row = self.base_row()
                row["score_reliability"] = reliability
                with mock.patch.object(scanner, "_structural_overlays") as overlays:
                    out = scanner.assess(row)
                overlays.assert_not_called()
                self.assertFalse(out["opportunity_eligible"])
                self.assertEqual(out["scanner_results"], {})

    def test_short_close_history_cannot_create_52_week_scanner_strategy(self):
        for length in (1, 3, 30, 199):
            with self.subTest(length=length):
                row = self.base_row()
                row.update({"price_history_1y": [100.0] * length,
                            "current_price": 102.0, "low52_status": "opportunity",
                            "low52_score": 90, "quality_pct": 80})
                self.assertIsNone(scanner._low52(row))
                with mock.patch.object(scanner, "_structural_overlays", return_value={}):
                    out = scanner.assess(row)
                self.assertNotIn("fallen_angels", out["scanner_results"])
                self.assertNotIn("lows_intact", out["scanner_results"])

    def test_valid_220_close_history_remains_eligible_for_52_week_overlay(self):
        row = self.base_row()
        row.update({"price_history_1y": [100.0] * 220,
                    "current_price": 102.0, "low52_status": "opportunity",
                    "low52_score": 90, "quality_pct": 80})
        self.assertIsNotNone(scanner._low52(row))
        with mock.patch.object(scanner, "_structural_overlays", return_value={}):
            out = scanner.assess(row)
        self.assertIn("fallen_angels", out["scanner_results"])

    def test_nonfinite_and_boolean_fundamental_evidence_never_promotes(self):
        for field in ("score", "data_coverage_pct", "critical_metric_coverage_pct", "confidence_score"):
            for bad in (float("inf"), float("-inf"), float("nan"), True, False):
                with self.subTest(field=field, bad=bad):
                    row = self.base_row()
                    row[field] = bad
                    with mock.patch.object(scanner, "_structural_overlays") as overlays:
                        out = scanner.assess(row)
                    overlays.assert_not_called()
                    self.assertFalse(out["opportunity_eligible"])
                    self.assertEqual(out["scanner_tags"], [])

    def test_nonfinite_and_boolean_close_history_is_not_a_low52_minimum(self):
        for bad in (True, False, float("inf"), float("-inf"), float("nan")):
            with self.subTest(bad=bad):
                row = self.base_row()
                row["price_history_1y"] = [100.0] * 219 + [bad]
                row["current_price"] = 101.0
                self.assertIsNone(scanner._low52(row))

    def test_valid_finite_numeric_evidence_still_accepted(self):
        row = self.base_row()
        with mock.patch.object(scanner, "_structural_overlays", return_value={}):
            out = scanner.assess(row)
        self.assertFalse(out.get("scanner_suppressed_reason"))

    def test_insider_accumulation_needs_observed_sales_not_implicit_zero(self):
        row = self.base_row()
        row.update({"insider_buy_count_30d": 2, "insider_buy_value_30d": 250000})
        for missing in (None, "", float("nan"), float("inf"), True):
            with self.subTest(missing=missing):
                row["insider_sell_value_30d"] = missing
                with mock.patch.object(scanner, "_structural_overlays", return_value={}):
                    result = scanner.assess(row)
                self.assertNotIn("insider_accumulation", result["scanner_results"])

    def test_insider_accumulation_unknown_risk_gate_does_not_pass(self):
        row = self.base_row()
        row.update({"risk_gate": "unknown", "insider_buy_count_30d": 2,
                    "insider_buy_value_30d": 250000, "insider_sell_value_30d": 0})
        with mock.patch.object(scanner, "_structural_overlays", return_value={}):
            result = scanner.assess(row)
        self.assertNotIn("insider_accumulation", result["scanner_results"])

    def test_insider_accumulation_valid_zero_sales_still_passes(self):
        row = self.base_row()
        row.update({"insider_buy_count_30d": 2, "insider_buy_value_30d": 250000,
                    "insider_sell_value_30d": 0})
        with mock.patch.object(scanner, "_structural_overlays", return_value={}):
            result = scanner.assess(row)
        self.assertIn("insider_accumulation", result["scanner_results"])
        self.assertIn("250,000", result["scanner_results"]["insider_accumulation"]["reasons"][1])

    def test_insider_accumulation_rejects_invalid_negative_notional(self):
        row = self.base_row()
        row.update({"insider_buy_count_30d": 2, "insider_buy_value_30d": 250000,
                    "insider_sell_value_30d": -10})
        with mock.patch.object(scanner, "_structural_overlays", return_value={}):
            result = scanner.assess(row)
        self.assertNotIn("insider_accumulation", result["scanner_results"])

    def test_scanner_best_remains_highest_strategy_score(self):
        row = self.base_row()
        row.update({
            "score": 95,
            "quality_pct": 95,
            "value_pct": 95,
            "valuation_signal": "undervalued",
            "margin_of_safety_pct": 20,
            "confidence_score": 95,
        })
        overlay = {
            "opportunity_score": 72.0,
            "opportunity_label": "Oportunidade forte",
            "opportunity_eligible": True,
            "opportunity_featured": True,
            "opportunity_reasons": ["Discovery forte"],
            "opportunity_cautions": [],
        }
        with mock.patch.object(scanner, "_structural_overlays", return_value=overlay):
            out = scanner.assess(row)
        self.assertIn("best_opportunities", out["scanner_results"])
        self.assertIn("qarp", out["scanner_results"])
        self.assertGreater(out["scanner_results"]["qarp"]["score"], 72.0)
        self.assertEqual(out["scanner_best"], "qarp")
        self.assertEqual(out["scanner_best_score"], out["scanner_results"]["qarp"]["score"])

    def test_suppressed_scanner_payload_explicitly_marks_not_featured(self):
        out = scanner._empty("Sem evidência")
        self.assertFalse(out["opportunity_eligible"])
        self.assertFalse(out["opportunity_featured"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
