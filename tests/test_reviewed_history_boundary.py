from datetime import date
from collections import UserDict
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_listing_class import reviewed_history_boundary,reviewed_quote_history_boundary,at_or_after_history_boundary
from refresh_prebreakout_scanner import evaluable_recheck
from extended_cash_calendar import exact_quote_calendar
ASOF=date(2026,12,26)

def row(ticker,name,exchange):
    return {"ticker":ticker,"name":name,"region":"United States","currency":"USD","quote_type":"EQUITY",
            "source_quote":{"ticker":ticker,"exchange":exchange,"currency":"USD","quote_type":"EQUITY"}}

class ListingEpochTests(unittest.TestCase):
    def test_exact_identity_prospective_only(self):
        r=row("AOMC","American Ocean Minerals Corpora","NCM")
        b=reviewed_history_boundary("AOMC",r,ASOF)
        self.assertEqual(b["first_session"],"2026-12-10")
        self.assertIsNone(reviewed_history_boundary("AOMC",r,date(2026,12,25)))
        for bad in [{**r,"name":"Other"}, {**r,"ticker":"OMEX"}, {**r,"region":"Canada"}, {**r,"currency":"CAD"},{**r,"source_quote":{**r["source_quote"],"exchange":"NMS"}}]:
            self.assertIsNone(reviewed_history_boundary("AOMC",bad,ASOF))
        self.assertEqual(reviewed_history_boundary("CASK",row("CASK","Sempreon, Inc.","NMS"),ASOF)["first_session"],"2026-11-02")
        self.assertIsNone(reviewed_history_boundary("CASK",row("CASK","Heritage Distilling","NCM"),ASOF))
    def test_quote_evidence(self):
        q={"symbol":"AOMC","currency":"USD","instrumentType":"EQUITY","exchangeName":"NCM","shortName":"American Ocean Minerals Corpora"}
        self.assertEqual(reviewed_quote_history_boundary("AOMC",q,ASOF)["first_session"],"2026-12-10")
        self.assertEqual(reviewed_quote_history_boundary("AOMC",UserDict(q),ASOF)["first_session"],"2026-12-10")
        self.assertIsNone(reviewed_quote_history_boundary("AOMC",{**q,"symbol":"OMEX"},ASOF))
    def test_provider_mapping_calendar(self):
        quote=UserDict({"instrumentType":"EQUITY","exchangeName":"EBS","currency":"CHF"})
        bars=[{"date":"2026-12-21"},{"date":"2026-12-22"},{"date":"2026-12-23"}]
        self.assertEqual(exact_quote_calendar(bars,quote,date(2026,12,25))["state"],"known_swiss_sessions_complete")
    def test_no_predecessor_candle_even_after_recovery(self):
        b=reviewed_history_boundary("AOMC",row("AOMC","American Ocean Minerals Corpora","NCM"),ASOF)
        bars=[{"date":"2026-12-09","close":10},{"date":"2026-12-10","close":11},{"date":"2026-12-24","close":12}]
        kept=at_or_after_history_boundary(bars,b)
        self.assertEqual(kept,bars[1:]);self.assertEqual(len(bars),3)
        self.assertFalse(evaluable_recheck(kept,ASOF))
        self.assertEqual(at_or_after_history_boundary([bars[0],*kept],b),kept)
        self.assertIs(at_or_after_history_boundary(bars,None),bars)
if __name__=="__main__":unittest.main()
