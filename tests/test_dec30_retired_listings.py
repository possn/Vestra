"""Reviewed SEC retirement and successor boundaries, prospective scanner only."""
import sys
import unittest
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_listing_class import (
    _RETIRED_LISTINGS, reviewed_retired_listing, exclude_reviewed_retired_listings,
    reviewed_history_boundary, reviewed_quote_history_boundary, at_or_after_history_boundary,
)

DAY=date(2026,12,31)
def row(ticker,name,**extra):
    return dict(ticker=ticker,name=name,region="United States",currency="USD",
                quote_type="EQUITY",**extra)

class RetirementTests(unittest.TestCase):
    def test_exact_prospective_retirement(self):
        rows=[row(t,name) for t,(name,_,_,_) in _RETIRED_LISTINGS.items()]
        for day in (date(2026,12,30),date(2027,3,31)):
            self.assertEqual(exclude_reviewed_retired_listings(rows,day),(rows,{}))
        kept,removed=exclude_reviewed_retired_listings(rows,DAY)
        self.assertEqual(kept,[])
        self.assertEqual(set(removed),set(_RETIRED_LISTINGS))
        self.assertEqual(len(rows),7)
        self.assertTrue(all(x["source"].startswith("https://www.sec.gov/") for x in removed.values()))

    def test_reused_symbol_conflicts_are_retained(self):
        old=row("ATKR","Atkore Inc.")
        for fields in ({"name":"New issuer"},{"currency":"CAD"},{"quote_type":"ETF"},
                       {"region":"Canada"},{"exchange":"NMS"},{"exchange":[]},
                       {"source_quote":{"ticker":"ATKR","currency":"USD","quote_type":"EQUITY","exchange":"NMS"}}):
            revised={**old,**fields}
            self.assertIsNone(reviewed_retired_listing("ATKR",revised,DAY))
            self.assertEqual(exclude_reviewed_retired_listings([old,revised],DAY),([old,revised],{}))
        live=row("SKYD","Skydance Corporation")
        self.assertEqual(exclude_reviewed_retired_listings([old,live],DAY)[0],[live])

    def test_new_company_does_not_inherit_predecessor_chart(self):
        for ticker,name,first in (("HZN","Bright Horizon Energy Corporation","2026-11-16"),
                                  ("SKYD","Skydance Corporation","2026-10-06")):
            r=row(ticker,name,source_quote=dict(ticker=ticker,currency="USD",quote_type="EQUITY",exchange="NYQ"))
            self.assertIsNone(reviewed_history_boundary(ticker,r,date(2026,12,30)))
            proof=reviewed_history_boundary(ticker,r,DAY)
            self.assertEqual(proof["first_session"],first)
            bars=[{"date":"2026-01-03","close":10},{"date":first,"close":20},{"date":"2026-12-29","close":24}]
            self.assertEqual(at_or_after_history_boundary(bars,proof),bars[1:])
            self.assertEqual(len(bars),3)
            quote=dict(symbol=ticker,longName=name,instrumentType="EQUITY",currency="USD",exchangeName="NYQ")
            self.assertEqual(reviewed_quote_history_boundary(ticker,quote,DAY),proof)
            self.assertIsNone(reviewed_quote_history_boundary(ticker,{**quote,"exchangeName":"NMS"},DAY))

if __name__=="__main__":unittest.main()
