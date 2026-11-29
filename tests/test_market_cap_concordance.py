import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_market_cap_concordance import audit_row, audit


class MarketCapConcordanceTests(unittest.TestCase):
    def row(self, **kw):
        return dict(dict(ticker="TEST.L", quote_type="EQUITY",
                         market_cap=2000000, market_cap_reported_shares=1000000,
                         market_cap_reported_price=200,
                         market_cap_quote_currency="GBp",
                         market_cap_source="yahoo_info_marketCap"), **kw)

    def test_pence_quote_pound_cap(self):
        result = audit_row(self.row())
        self.assertEqual(result["matches"], ["GBP"])
        self.assertFalse(result["verified"])
        self.assertEqual(result["relative_errors"]["GBP"], 0)

    def test_pence_cap_hypothesis(self):
        self.assertEqual(audit_row(self.row(market_cap=200000000))["matches"], ["GBp"])

    def test_discordance_and_missing(self):
        self.assertEqual(audit_row(self.row(market_cap=20000000))["status"], "discordant")
        self.assertEqual(audit_row(self.row(market_cap_reported_shares=None))["status"], "missing_same_response_inputs")
        self.assertEqual(audit_row(self.row(market_cap=True))["status"], "missing_cap")
        self.assertEqual(audit_row(self.row(market_cap_source="yahoo_fast_info"))["status"], "missing_same_response_inputs")

    def test_audit_preserves_input_and_excludes_funds(self):
        rows = [self.row(), self.row(quote_type="ETF")]
        result = audit({"stocks": rows})
        self.assertEqual(result["equity_rows"], 1)
        self.assertEqual(result["input_rows"], 2)
        self.assertEqual(rows[0]["market_cap"], 2000000)
        self.assertFalse(result["production_ranking_changed"])
        self.assertFalse(result["independent_verification"])

    def test_rejects_incomplete_payload_shape(self):
        with self.assertRaises(ValueError):
            audit({"stocks": None})


if __name__ == "__main__":
    unittest.main()
