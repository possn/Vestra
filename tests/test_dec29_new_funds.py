"""Prospective review of exact Dec29 canonical closed-end fund identities."""
import sys
import unittest
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from equity_fund_identity import exclude_verified_funds,verified_fund_identity
from refresh_prebreakout_scanner import eligible_universe_tickers
from prebreakout_blank_check_identity import exclude_verified_blank_checks, verified_blank_check_listing

ROWS=[{'ticker': 'DNP', 'name': 'DNP Select Income Fund, Inc.', 'business_summary': None, 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'market_cap': 3770683904.0}, {'ticker': 'DSL', 'name': 'DoubleLine Income Solutions Fun', 'business_summary': 'DoubleLine Funds - DoubleLine Income Solutions Fund is a closed end fixed income mutual fund launched…', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'market_cap': 1078113536.0}, {'ticker': 'DXYZ', 'name': 'Destiny Tech100 Inc.', 'business_summary': 'Destiny 100 Exchange Listed Fund is a venture capital fund, and it is based in United States.', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'market_cap': 1182378496.0}, {'ticker': 'ECC', 'name': 'Eagle Point Credit Company', 'business_summary': 'Eagle Point Credit Company is a closed ended fund launched and managed by Eagle Point Credit…', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'market_cap': 337464032.0}, {'ticker': 'STK', 'name': 'Columbia Seligman Premium Technology Growth Fund', 'business_summary': 'Columbia Seligman Premium Technology Growth Fund is a closed ended equity mutual fund launched and…', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'market_cap': 679667648.0}]
class NewlyPublishedFunds(unittest.TestCase):
    def test_exact_five_and_no_historical_rewrite(self):
        self.assertEqual(len(eligible_universe_tickers(ROWS)),5)
        self.assertEqual(exclude_verified_funds(ROWS,date(2026,12,29))[1],{})
        after,removed=exclude_verified_funds(ROWS,date(2026,12,30))
        self.assertEqual(set(removed),{r["ticker"] for r in ROWS})
        self.assertEqual(after,[])
        self.assertEqual(exclude_verified_funds(ROWS,date(2027,3,10))[1],{})
    def test_conflicting_listing_retained(self):
        now=date(2026,12,30)
        for row in ROWS:
            self.assertTrue(verified_fund_identity(row["ticker"],{**row,"exchange":"NYQ"},now))
            for variant in ({"name":"Different issuer"},{"business_summary":"Different summary"},
                            {"currency":"CAD"},{"quote_type":"ETF"},{"region":"Canada"},{"exchange":"NMS"}):
                other={**row,**variant}
                self.assertFalse(verified_fund_identity(row["ticker"],other,now))
                self.assertEqual(exclude_verified_funds([row,other],now)[1],{})
    def test_numeric_only_name_not_inserted_and_company_control(self):
        rows=[{"ticker":"EAD","name":"238549","region":"United States","currency":"USD","quote_type":"EQUITY"},
              {"ticker":"CZR","name":"Caesars Entertainment, Inc.","region":"United States","currency":"USD","quote_type":"EQUITY"}]
        self.assertEqual(exclude_verified_funds(rows,date(2026,12,30))[1],{})
    def test_numeric_ead_now_bound_to_exact_metadata(self):
        row={"ticker":"EAD","name":"238549","business_summary":"Wells Fargo Advantage Funds - Allspring Income Opportunities Fund is a closed-ended fixed income…",
             "region":"United States","currency":"USD","quote_type":"EQUITY","market_cap":347462944}
        self.assertEqual(exclude_verified_funds([row],date(2026,12,29))[1],{})
        now=date(2026,12,30)
        self.assertEqual(set(exclude_verified_funds([row],now)[1]),{"EAD"})
        self.assertTrue(verified_fund_identity("EAD",{**row,"exchange":"ASE"},now))
        for variant in ({"name":"Different issuer"},{"business_summary":None},{"business_summary":"Different summary"},
                        {"exchange":"NYQ"},{"currency":"CAD"},{"quote_type":"ETF"},{"region":"Canada"}):
            other={**row,**variant}
            self.assertFalse(verified_fund_identity("EAD",other,now))
            self.assertEqual(exclude_verified_funds([row,other],now)[1],{})
    def test_exact_two_sec_shells_prospective_and_source_listing(self):
        names=[("CXII","Churchill Capital Corp XII","Churchill Capital Corp XII focuses on effecting a merger, amalgamation, share exchange, asset…","Churchill Capital Corp XII - Class A Ordinary Shares"),
               ("DRDB","Roman DBDR Acquisition Corp. II","Roman DBDR Acquisition Corp.","Roman DBDR Acquisition Corp. II - Ordinary shares")]
        rows=[dict(ticker=t,name=n,business_summary=s,region="United States",currency="USD",quote_type="EQUITY",industry="Shell Companies") for t,n,s,l in names]
        self.assertEqual(exclude_verified_blank_checks(rows,date(2026,12,29))[1],{})
        now=date(2026,12,30)
        self.assertEqual(set(exclude_verified_blank_checks(rows,now)[1]),{"CXII","DRDB"})
        self.assertEqual(exclude_verified_blank_checks(rows,date(2027,1,30))[1],{})
        for row,(_,_,_,label) in zip(rows,names):
            t=row["ticker"]
            self.assertTrue(verified_blank_check_listing(t,dict(ticker=t,security_name=label,exchange="NGM",directory_source="nasdaqlisted.txt"),dict(ticker=t,exchange="NGM",currency="USD",quote_type="EQUITY"),now))
            self.assertEqual(exclude_verified_blank_checks([row,{**row,"name":"Other issuer"}],now)[1],{})
            self.assertEqual(exclude_verified_blank_checks([{**row,"industry":"Software"}],now)[1],{})
if __name__=="__main__":unittest.main()
