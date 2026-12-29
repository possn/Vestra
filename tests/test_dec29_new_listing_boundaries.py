"""Prospective exact issuer proof; no predecessor interpolation or relaxed gate."""
import sys
import unittest
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_listing_class import (
    reviewed_history_boundary, reviewed_quote_history_boundary, at_or_after_history_boundary,
)

class NewListingBoundaries(unittest.TestCase):
    def row(self,ticker,name,venue):
        return dict(ticker=ticker,name=name,currency="USD",quote_type="EQUITY",
                    region="United States",source_quote=dict(ticker=ticker,currency="USD",
                    quote_type="EQUITY",exchange=venue))
    def test_exact_regular_way_and_combined_issuer(self):
        for ticker,name,venue,first in (
            ("TRAX","First Tracks Biotherapeutics, Inc.","NMS","2026-04-20"),
            ("TLWR","Talawar Tx Inc.","NCM","2026-12-09"),
        ):
            row=self.row(ticker,name,venue)
            self.assertIsNone(reviewed_history_boundary(ticker,row,date(2026,12,29)))
            proof=reviewed_history_boundary(ticker,row,date(2026,12,30))
            self.assertEqual(proof["first_session"],first)
            self.assertTrue(proof["source"].startswith("https://www.sec.gov/"))
            candles=[{"date":"2026-04-15","volume":0},{"date":first,"volume":123},{"date":"2026-12-28","volume":456}]
            self.assertEqual(at_or_after_history_boundary(candles,proof),candles[1:])
            self.assertEqual(at_or_after_history_boundary(candles,None),candles)
            quote=dict(symbol=ticker,currency="USD",instrumentType="EQUITY",exchangeName=venue,longName=name)
            self.assertEqual(reviewed_quote_history_boundary(ticker,quote,date(2026,12,30)),proof)
            self.assertIsNone(reviewed_quote_history_boundary(ticker,{**quote,"exchangeName":"NYQ"},date(2026,12,30)))
    def test_conflicting_identity_retains_original_history(self):
        row=self.row("TRAX","First Tracks Biotherapeutics, Inc.","NMS")
        for changed in ({"ticker":"TRAXV"},{"name":"Different issuer"},{"currency":"CAD"},{"quote_type":"ETF"},
                        {"region":"Canada"},{"source_quote":{**row["source_quote"],"exchange":"NGM"}}):
            self.assertIsNone(reviewed_history_boundary("TRAX",{**row,**changed},date(2026,12,30)))
    def test_existing_merger_boundary_unchanged(self):
        row=self.row("PSQL","Pasqal Holding SA","NGM")
        self.assertEqual(reviewed_history_boundary("PSQL",row,date(2026,12,29))["first_session"],"2026-08-28")

if __name__=="__main__":
    unittest.main()
