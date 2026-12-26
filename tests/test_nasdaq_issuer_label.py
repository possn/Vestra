from datetime import datetime,timezone
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_listing_class import FILES,ListingDirectory,verified_directory_calendar_listing,verified_directory_common_stock_declaration
from listed_equity_discovery import collect

BEFORE=datetime(2026,12,26,16,39,tzinfo=timezone.utc)
NOW=datetime(2026,12,26,16,42,tzinfo=timezone.utc)
def file(src,rows):
    return ("|".join(FILES[src])+"\n"+"\n".join(rows)+"\nFile Creation Time: 1224202618:01"+("|"* (len(FILES[src])-1))+"\n").encode()
ROWS=[
    "PFBC|Preferred Bank - Common Stock|Q|N|N|100|N|N",
    "OBAI|Our Bond, Inc. - Common Stock|S|N|N|100|N|N",
    "PREF|Preferred Bank - Preferred Stock|Q|N|N|100|N|N",
    "UNIT|Issuer - Units, each consisting of one share of Class A Common Stock|Q|N|N|100|N|N",
    "ADR|Issuer - American Depositary Shares representing Common Stock|Q|N|N|100|N|N",
    "TEST|Preferred Bank - Common Stock|Q|Y|N|100|N|N",
    "ETF|Preferred Bank - Common Stock|Q|N|N|100|Y|N",
]
def directory(now):
    f={"nasdaqlisted.txt":file("nasdaqlisted.txt",ROWS),"otherlisted.txt":file("otherlisted.txt",["PREF2|Preferred Bank - Common Stock|N|PREF2|N|100|N|PREF2"])}
    return ListingDirectory(now,f.__getitem__)
class Provider:
    EquityQuery=staticmethod(lambda op,args:(op,args))
    def screen(self,q,**kwargs):
        lo=q[1][1][1][1]
        rows=[{"symbol":"PFBC","marketCap":1058168256,"quoteType":"EQUITY","currency":"USD","exchange":"NMS"}] if lo==300_000_000 else []
        return {"total":len(rows),"start":kwargs["offset"],"quotes":rows}
class NasdaqIssuerLabelTests(unittest.TestCase):
    def test_exact_common_class_without_confusing_issuer_names(self):
        d=directory(NOW)
        for ticker,exchange in (("PFBC","NMS"),("OBAI","NCM")):
            proof=d.lookup(ticker)
            self.assertTrue(verified_directory_common_stock_declaration(proof,ticker,exchange,NOW))
            self.assertFalse(verified_directory_common_stock_declaration(proof,ticker,exchange,BEFORE))
        for ticker,exchange in (("PREF","NMS"),("UNIT","NMS"),("ADR","NMS"),("TEST","NMS"),("ETF","NMS"),("PREF2","NYQ")):
            self.assertFalse(verified_directory_common_stock_declaration(d.lookup(ticker),ticker,exchange,NOW))
    def test_legacy_calendar_proof_not_promoted(self):
        old=directory(BEFORE).lookup("PFBC")
        self.assertEqual(old["security_class"],"compound_or_other_security")
        self.assertTrue(verified_directory_calendar_listing(old,"PFBC","NMS",NOW))
        self.assertFalse(verified_directory_common_stock_declaration(old,"PFBC","NMS",NOW))
    def test_discovery_recovers_preferred_bank(self):
        result=collect(Provider(),NOW,directory(NOW))
        self.assertEqual([x["ticker"] for x in result["rows"]],["PFBC"])
        self.assertEqual(result["rows"][0]["source_quote"]["observed_cap"],1058168256)
if __name__=="__main__":unittest.main()
