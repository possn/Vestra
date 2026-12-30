import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from equity_fund_identity import exclude_verified_funds, verified_fund_identity, _DEC30_CEF_IDENTITIES
from prebreakout_blank_check_identity import verified_blank_check_identity, verified_blank_check_listing, exclude_verified_blank_checks

class Dec30ExactScannerIdentities(unittest.TestCase):
    def setUp(self):
        self.day=date(2026,12,31)
        self.rows=[dict(ticker=s,name=n,business_summary=summary,region="United States",currency="USD",
                        quote_type="EQUITY",venue=venue)
                   for s,(n,summary,venue,source) in _DEC30_CEF_IDENTITIES.items()]
        self.shell=dict(ticker="CRAQ",name="Cal Redwood Acquisition Corp.",business_summary=None,
                        industry="Shell Companies",region="United States",currency="USD",quote_type="EQUITY",venue="NGM")

    def test_exact_funds_prospective_and_bdc_unchanged(self):
        self.assertEqual(len(self.rows),3)
        bdc=dict(ticker="CGBD",name="Carlyle Secured Lending, Inc.",business_summary=None,
                 region="United States",currency="USD",quote_type="EQUITY")
        retained,excluded=exclude_verified_funds(self.rows+[bdc],self.day)
        self.assertEqual(retained,[bdc])
        self.assertEqual(set(excluded),{"CHI","CHY","CLM"})
        self.assertEqual(exclude_verified_funds(self.rows,date(2026,12,30))[1],{})
        self.assertEqual(exclude_verified_funds(self.rows,date(2027,3,10))[1],{})

    def test_conflicting_fund_identity_not_excluded(self):
        for row in self.rows:
            for field,value in (("name","Another company"),("venue","XLON"),("currency","CAD"),("business_summary","other asset")):
                bad={**row,field:value}
                self.assertFalse(verified_fund_identity(row["ticker"],bad,self.day))
                self.assertEqual(exclude_verified_funds([row,bad],self.day)[1],{})

    def test_exact_shell_only(self):
        self.assertTrue(verified_blank_check_identity("CRAQ",self.shell,self.day))
        self.assertFalse(verified_blank_check_identity("CRAQ",self.shell,date(2026,12,30)))
        self.assertFalse(verified_blank_check_identity("CRAQ",self.shell,date(2027,1,31)))
        self.assertEqual(set(exclude_verified_blank_checks([self.shell],self.day)[1]),{"CRAQ"})
        self.assertEqual(exclude_verified_blank_checks([self.shell,{**self.shell,"industry":"Software"}],self.day)[1],{})
        record=dict(ticker="CRAQ",security_name="Cal Redwood Acquisition Corp. - Class A Ordinary Shares",
                    exchange="NGM",directory_source="nasdaqlisted.txt")
        quote=dict(ticker="CRAQ",exchange="NGM",currency="USD",quote_type="EQUITY")
        self.assertTrue(verified_blank_check_listing("CRAQ",record,quote,self.day))
        self.assertFalse(verified_blank_check_listing("CRAQ",{**record,"security_name":"Other issuer"},quote,self.day))

if __name__=="__main__":
    unittest.main()
