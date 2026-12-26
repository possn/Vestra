from datetime import datetime, timezone
from pathlib import Path
import sys, unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import listed_equity_discovery as m
from prebreakout_listing_class import verified_directory_common_stock_declaration
from test_nasdaq_common_shares_discovery import proof, quote, NOW

class OtherEquityShareTests(unittest.TestCase):
    def test_exact_frozen_observations(self):
        for t,issuer,label,cap,price,shares,expected in (
            ("CIGI","Colliers International Group Inc.","Subordinate Voting Shares",4840042496,94.71,49778127,"subordinate_voting_share"),
            ("SHOP","Shopify Inc.","Class A Subordinate Voting Shares",231561101312,179.99,1208456928,"subordinate_voting_share"),
            ("LOGI","Logitech International S.A.","Registered Shares",14069108736,99.205,141818544,"registered_share")):
            p=proof(t,issuer,label); q={**quote(t,issuer),"marketCap":cap,"regularMarketPrice":price,"sharesOutstanding":shares}
            self.assertEqual(m.verified_nasdaq_other_equity_share_quote(p,q,NOW)["directory_security_class"],expected+"_label_not_legal_operating_proof")
            self.assertFalse(verified_directory_common_stock_declaration(p,t,"NMS",NOW))
    def test_no_inferred_classes_or_cap(self):
        for label in ("Subordinate Voting Shares and Variable Voting Shares","Depositary Registered Shares","Registered Shares Warrants","Preferred Registered Shares","Units","New York Registry Shares","Common Shares","Class A Shares"):
            self.assertIsNone(m.verified_nasdaq_other_equity_share_quote(proof(label=label),quote(),NOW))
        for bad in ({"longName":"Unknown"},{"currency":"CAD"},{"quoteType":"ETF"},{"sharesOutstanding":42},{"exchange":"NYQ"}):
            self.assertIsNone(m.verified_nasdaq_other_equity_share_quote(proof(label="Registered Shares"),{**quote(),**bad},NOW))
    def test_no_new_request_or_class_broadening(self):
        class Dir:
            def lookup(self,t):return proof(label="Registered Shares") if t=="CSIQ" else None
        class Provider:
            EquityQuery=staticmethod(lambda *a:a)
            calls=0
            @classmethod
            def screen(cls,*a,**kw):
                cls.calls+=1;return {"total":1,"start":0,"quotes":[quote()]}
        with patch.object(m,"BANDS",((300_000_000,2_000_000_000),)):
            r=m.collect(Provider,NOW,Dir())
        self.assertEqual(Provider.calls,1)
        self.assertEqual(r["rows"][0]["directory_share_label"],"registered_share")
if __name__=="__main__":unittest.main()
