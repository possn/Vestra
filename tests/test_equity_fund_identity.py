"""Both breakout universes use a single exact listing-identity registry."""
from datetime import date
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))

from scripts.equity_fund_identity import exclude_verified_funds, verified_fund_identity
from research.prebreakout.smallcap_ohlcv_collector import cohort
from scripts.refresh_prebreakout_scanner import eligible_universe_tickers, candidates


class EquityFundIdentityTests(unittest.TestCase):
    def setUp(self):
        self.as_of=date(2026,12,12)
        self.rows=[
            {"ticker":"IFN","name":"India Fund, Inc. (The)","quote_type":"EQUITY","market_cap":493_725_152},
            {"ticker":"HQL","name":"TeklaLife Sciences Investors","quote_type":"EQUITY","market_cap":524_842_912},
            {"ticker":"ASGI","name":"abrdn Global Infrastructure Inc","quote_type":"EQUITY","market_cap":615_028_480},
            {"ticker":"AAPL","name":"Apple Inc.","quote_type":"EQUITY","market_cap":3e12},
            {"ticker":"FUND","name":"Fund Services Corporation","quote_type":"EQUITY","market_cap":900e6},
        ]

    def test_exact_funds_do_not_consume_slots_in_either_collector(self):
        filtered,removed=exclude_verified_funds(self.rows,self.as_of)
        self.assertEqual(set(removed),{"IFN","HQL","ASGI"})
        self.assertTrue(all(source.startswith("https://www.sec.gov/") for source in removed.values()))
        self.assertEqual(eligible_universe_tickers(filtered),{"AAPL","FUND"})
        self.assertEqual(set(candidates(filtered,self.as_of)),{"AAPL","FUND"})
        self.assertEqual(cohort(self.rows,as_of=self.as_of),["FUND"])
        self.assertEqual(len(self.rows),5)

    def test_latest_watch_funds_match_exact_reviewed_names_in_both_collectors(self):
        names={"ACP":"Aberdeen Income Credit Strategi","CPZ":"Calamos Long/Short Equity & Dyn","DHF":"Dreyfus High Yield Strategies F",
               "EIC":"Eagle Point Income Company Inc.","FPF":"First Trust Intermediate Durati"}
        rows=[{"ticker":ticker,"name":name,"quote_type":"EQUITY","market_cap":500e6}
              for ticker,name in names.items()]
        filtered,removed=exclude_verified_funds(rows,self.as_of)
        self.assertEqual(filtered,[])
        self.assertEqual(set(removed),set(names))
        self.assertEqual(cohort(rows,as_of=self.as_of),[])
        for row in rows:
            ticker=row["ticker"]
            self.assertFalse(verified_fund_identity(ticker,row,date(2026,12,11)))
            self.assertFalse(verified_fund_identity(ticker,row,date(2027,3,10)))
            changed={**row,"name":row["name"]+" Other Issuer"}
            self.assertFalse(verified_fund_identity(ticker,changed,self.as_of))
            self.assertEqual(cohort([changed],as_of=self.as_of),[ticker])

    def test_name_conflict_and_registry_expiry_cannot_exclude_operating_company(self):
        different={"ticker":"IFN","name":"Other Issuer","quote_type":"EQUITY","market_cap":500e6}
        filtered,removed=exclude_verified_funds([self.rows[0],different],self.as_of)
        self.assertEqual(filtered,[self.rows[0],different])
        self.assertEqual(removed,{})
        self.assertFalse(verified_fund_identity("IFN",different,self.as_of))
        self.assertFalse(verified_fund_identity("IFN",self.rows[0],date(2027,3,10)))
        self.assertFalse(verified_fund_identity("IFN",self.rows[0],date(2026,12,11)))


if __name__=="__main__":
    unittest.main()
