from datetime import datetime,timezone,date
from pathlib import Path
import sys,unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import listed_equity_discovery as m
from listed_equity_discovery import verified_nasdaq_ordinary_quote,collect
from prebreakout_listing_class import POLICY,verified_directory_common_stock_declaration,reviewed_history_boundary
NOW=datetime(2026,12,26,2,tzinfo=timezone.utc)
def proof(t="ALKS",issuer="Alkermes plc",venue="NMS"):
    return {"ticker":t,"policy":POLICY,"exchange":venue,"source":"nasdaqlisted.txt",
            "source_sha256":"a"*64,"source_created_at":"2026-12-24T23:01:00+00:00",
            "security_name":issuer+" - Ordinary Shares","security_class":"unverified","directory_non_test_non_etf":True}
def quote(t="ALKS",name="Alkermes plc",venue="NMS"):
    return {"symbol":t,"exchange":venue,"quoteType":"EQUITY","currency":"USD","longName":name,
            "marketCap":600e6,"regularMarketPrice":30,"sharesOutstanding":20e6}
class OrdinaryTests(unittest.TestCase):
    def test_exact_ordinary_is_not_common_benchmark(self):
        p=proof();q=quote()
        found=verified_nasdaq_ordinary_quote(p,q,NOW)
        self.assertEqual(found["ticker"],"ALKS");self.assertEqual(found["cap_unit_ratio"],1)
        self.assertFalse(verified_directory_common_stock_declaration(p,"ALKS","NMS",NOW))
    def test_wrong_issuer_units_venue_flags_and_depositary(self):
        p=proof();q=quote()
        for bad in [{**q,"longName":"Other"}, {**q,"sharesOutstanding":2e6}, {**q,"currency":"EUR"},{**q,"exchange":"NYQ"}]:
            self.assertIsNone(verified_nasdaq_ordinary_quote(p,bad,NOW))
        for bad in [{**p,"directory_non_test_non_etf":False},{**p,"security_name":"Alkermes plc - ADS Ordinary Shares"},
                    {**p,"security_name":"Alkermes plc - Preferred Ordinary Shares"}]:
            self.assertIsNone(verified_nasdaq_ordinary_quote(bad,q,NOW))
    def test_dated_exact_shell_exclusion(self):
        p=proof("GUAC","Berto Acquisition Corp. II","NGM");q=quote("GUAC","Berto Acquisition Corp. II","NGM")
        self.assertIsNone(verified_nasdaq_ordinary_quote(p,q,NOW));self.assertIsNotNone(verified_nasdaq_ordinary_quote(p,q,datetime(2026,12,25,22,tzinfo=timezone.utc)))
    def test_existing_common_and_ordinary_use_same_screener(self):
        ordinary=proof()
        common={**proof("AAA","Example"),"security_name":"Example - Common Stock","security_class":"directory_declares_common_stock"}
        class Dir:
            def lookup(self,t):return {"ALKS":ordinary,"AAA":common}.get(t)
        class Provider:
            EquityQuery=staticmethod(lambda *a: a)
            calls=0
            @classmethod
            def screen(cls,*args,**kwargs):
                cls.calls+=1
                return {"total":2,"start":0,"quotes":[quote(),{"symbol":"AAA","exchange":"NMS","currency":"USD","quoteType":"EQUITY","marketCap":700e6,"longName":"Example"}]}
        with patch.object(m,"BANDS",((300_000_000,2_000_000_000),)):
            result=collect(Provider,NOW,Dir())
        self.assertEqual(Provider.calls,1)
        self.assertEqual([r["ticker"] for r in result["rows"]],["AAA","ALKS"])
        self.assertNotIn("directory_share_label",result["rows"][0])
        self.assertEqual(result["rows"][1]["directory_share_label"],"ordinary_share")
    def test_offset_drift_restarts_with_bounded_single_page_ranges(self):
        rows=[{**quote(t=str(i)), "marketCap":i*100_000_000} for i in range(3,10)]
        class Provider:
            EquityQuery=staticmethod(lambda *a:a)
            calls=0
            @classmethod
            def screen(cls,query,**kw):
                cls.calls+=1
                lo,hi=query[1][1][1][1:]
                data=[r for r in rows if lo<=r["marketCap"]<=hi]
                off=kw["offset"];size=kw["size"]
                if off:return {"total":len(data)-1,"start":off,"quotes":data[off:off+size]}
                return {"total":len(data),"start":off,"quotes":data[:size]}
        with patch.object(m,"PAGE",3):
            budget=[20]
            actual,route,diag=m._screen_band(Provider,300_000_000,900_000_000,budget)
            self.assertEqual(route,"bounded_single_page_recovery");self.assertEqual(diag["quarantined_symbols"],[])
            self.assertEqual({r["symbol"] for r in actual},{r["symbol"] for r in rows})
            self.assertLess(Provider.calls,15)
            with self.assertRaises(m.ScreenerPageDrift):m._screen_band(Provider,300_000_000,900_000_000,[0])
    def test_complete_recovery_keeps_raw_outside_filter_observations_for_parent_gate(self):
        rows=[{**quote(t="OUT"),"marketCap":700e6},{**quote(t="NOCAP"),"marketCap":None}]
        class Provider:
            EquityQuery=staticmethod(lambda *a:a)
            calls=0
            @classmethod
            def screen(cls,query,**kw):
                cls.calls+=1
                if cls.calls==1:return {"total":3,"start":99,"quotes":[]}
                return {"total":2,"start":0,"quotes":rows}
        actual,route,d=m._screen_band(Provider,300e6,600e6,[2])
        self.assertEqual(len(actual),2);self.assertEqual(d["leaf_exposed_cap_conflicts"],2)
        # Both are rejected individually by collect's original cap gate.
        self.assertFalse(any(m._number(r.get("marketCap")) and 300e6<=r["marketCap"]<=600e6 for r in actual))
    def test_pasqal_current_identity(self):
        r={"ticker":"PSQL","name":"Pasqal Holding SA","currency":"USD","region":"United States","quote_type":"EQUITY","source_quote":{"ticker":"PSQL","currency":"USD","quote_type":"EQUITY","exchange":"NGM"}}
        self.assertEqual(reviewed_history_boundary("PSQL",r,NOW.date())["first_session"],"2026-08-28")
        self.assertIsNone(reviewed_history_boundary("PSQL",{**r,"name":"Other"},NOW.date()))
if __name__=="__main__":unittest.main()
