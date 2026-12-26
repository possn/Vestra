from datetime import datetime,timezone
from pathlib import Path
import sys,unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import listed_equity_discovery as m
from prebreakout_listing_class import POLICY,verified_directory_common_stock_declaration
NOW=datetime(2026,12,26,18,56,tzinfo=timezone.utc)
def proof(t="CSIQ",issuer="Canadian Solar Inc.",label="Common Shares"):
    return {"ticker":t,"policy":POLICY,"exchange":"NMS","source":"nasdaqlisted.txt",
            "source_sha256":"a"*64,"source_created_at":"2026-12-24T23:01:00+00:00",
            "security_name":issuer+" - "+label,"security_class":"unverified","directory_non_test_non_etf":True}
def quote(t="CSIQ",name="Canadian Solar Inc."):
    return {"symbol":t,"exchange":"NMS","quoteType":"EQUITY","currency":"USD","longName":name,
            "marketCap":310967104,"regularMarketPrice":4.58,"sharesOutstanding":67896749}
class CommonSharesTests(unittest.TestCase):
    def test_exact_common_share_with_real_source_fixture(self):
        for label in ("Common Shares","Common Share","Class A Common Shares"):
            p=proof(label=label);r=m.verified_nasdaq_common_shares_quote(p,quote(),NOW)
            self.assertEqual(r["directory_security_class"],"common_share_label_not_legal_operating_proof")
            self.assertFalse(verified_directory_common_stock_declaration(p,"CSIQ","NMS",NOW))
            self.assertIsNone(m.verified_nasdaq_ordinary_quote(p,quote(),NOW))
    def test_reject_other_classes_mismatched_names_and_cap(self):
        for label in ("Common Shares of Beneficial Interest","American Depositary Shares","Preferred Common Shares","Units each representing Common Shares","Ordinary Shares","Common Stock","Common Shares Warrant"):
            self.assertIsNone(m.verified_nasdaq_common_shares_quote(proof(label=label),quote(),NOW))
        for bad in [{"longName":"Other"},{"sharesOutstanding":1000000},{"currency":"EUR"},{"exchange":"NYQ"},{"quoteType":"ETF"}]:
            self.assertIsNone(m.verified_nasdaq_common_shares_quote(proof(),{**quote(),**bad},NOW))
        self.assertIsNone(m.verified_nasdaq_common_shares_quote({**proof(),"directory_non_test_non_etf":False},quote(),NOW))
    def test_same_screener_no_extra_requests(self):
        class Dir:
            def lookup(self,t):return proof() if t=="CSIQ" else None
        class Provider:
            EquityQuery=staticmethod(lambda *a:a)
            calls=0
            @classmethod
            def screen(cls,*args,**kwargs):
                cls.calls+=1;return {"total":1,"start":0,"quotes":[quote()]}
        with patch.object(m,"BANDS",((300_000_000,2_000_000_000),)):
            result=m.collect(Provider,NOW,Dir())
        self.assertEqual(Provider.calls,1)
        self.assertEqual(result["rows"][0]["directory_share_label"],"common_share")
        self.assertEqual(result["rows"][0]["ticker"],"CSIQ")
if __name__=="__main__":unittest.main()
