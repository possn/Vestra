"""Prospective exact SEC source exclusions, not name or trust heuristics."""
import sys,unittest,json
from pathlib import Path
from datetime import date
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import equity_fund_identity as m
class SourceFundTests(unittest.TestCase):
    def test_exact_name_and_quote_venue_from_source(self):
        for ticker,entry in m._source_sec_reviews().items():
            row={'ticker':ticker,'region':'United States','currency':'USD','quote_type':'EQUITY','name':entry['source_name'],'source_quote':{'ticker':ticker,'currency':'USD','quote_type':'EQUITY','exchange':'NYQ','name':entry['source_name']}}
            self.assertTrue(m.verified_fund_identity(ticker,row,date(2026,12,26)))
            self.assertFalse(m.verified_fund_identity(ticker,row,date(2026,12,25)))
            self.assertFalse(m.verified_fund_identity(ticker,row,date.fromisoformat(entry['review_by'])))
            self.assertFalse(m.verified_fund_identity(ticker,row|{'name':'Different company'},date(2026,12,26)))
            self.assertFalse(m.verified_fund_identity(ticker,row|{'exchange':'NMS'},date(2026,12,26)))
            self.assertFalse(m.verified_fund_identity(ticker,row|{'source_quote':row['source_quote']|{'exchange':'NMS'}},date(2026,12,26)))
    def test_unreviewed_operating_reit_not_excluded(self):
        self.assertFalse(m.verified_fund_identity('AAT',{'ticker':'AAT','name':'American Assets Trust, Inc.','region':'United States','currency':'USD','quote_type':'EQUITY'},date(2026,12,26)))
if __name__=='__main__':unittest.main()
