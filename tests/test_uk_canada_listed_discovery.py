import sys
import unittest
from datetime import datetime,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import uk_canada_listed_discovery as m
import expanded_discovery_preview as preview

NOW=datetime(2026,12,25,tzinfo=timezone.utc)
FX={"reference_date":"2026-12-24","cad_per_usd":1.4339,"usd_per_gbp":1.2794476602273521,
    "source":"Bank of Canada Valet FXUSDCAD and FXGBPCAD same date"}

def q(ticker="TEST.L",exchange="LSE",currency="GBp",cap=500_000_000,price=200,shares=250_000_000,name="Test Plc"):
    return {"symbol":ticker,"exchange":exchange,"currency":currency,"marketCap":cap,
            "regularMarketPrice":price,"sharesOutstanding":shares,"longName":name,"quoteType":"EQUITY"}

class UKCATests(unittest.TestCase):
    def test_pence_cap_usd_and_no_100x_error(self):
        row=m.observed_cap(q(),FX,"LSE")
        self.assertAlmostEqual(row["observed_cap_usd"],500_000_000*FX["usd_per_gbp"])
        self.assertEqual(row["cap_currency"],"GBP")
        self.assertIsNone(m.observed_cap(q(cap=50_000_000_000),FX,"LSE"))
        self.assertIsNone(m.observed_cap(q(currency="GBP"),FX,"LSE"))
    def test_canada_cap_and_lower_bound(self):
        row=m.observed_cap(q(ticker="TEST.TO",exchange="TOR",currency="CAD",cap=500_000_000,price=2),FX,"TOR")
        self.assertAlmostEqual(row["observed_cap_usd"],500_000_000/1.4339)
        self.assertIsNone(m.observed_cap(q(ticker="TEST.TO",exchange="TOR",currency="CAD",cap=400_000_000,price=1.6),FX,"TOR"))
    def test_exact_issuer_and_venue(self):
        official={"TEST":{"symbol":"TEST","official_issuer":"TEST PLC","listing_venue":"LSE"}}
        self.assertEqual(len(m.match_source([q()],official,FX,"LSE")),1)
        self.assertFalse(m.match_source([q(name="Different Plc")],official,FX,"LSE"))
        self.assertFalse(m.match_source([q(),q()],official,FX,"LSE"))
        self.assertFalse(m.match_source([q(exchange="IOB")],official,FX,"LSE"))
    def test_same_dated_fx_and_stale_rejected(self):
        raw={"observations":[{"d":"2026-12-24","FXUSDCAD":{"v":"1.4339"},"FXGBPCAD":{"v":"1.8346"}}]}
        self.assertAlmostEqual(m.dated_fx(raw,NOW)["usd_per_gbp"],FX["usd_per_gbp"])
        raw["observations"][0]["d"]="2026-12-10"
        with self.assertRaises(ValueError):m.dated_fx(raw,NOW)
    def test_preview_uses_verified_usd_not_native_without_mutating_canonical(self):
        row=m.match_source([q()],{"TEST":{"symbol":"TEST","official_issuer":"TEST PLC","listing_venue":"LSE"}},FX,"LSE")[0]
        src={"policy":m.POLICY+"_uk","fx":FX,"rows":[row]};existing={"stocks":[]}
        out=preview.research_index(existing,[src],NOW)
        self.assertEqual(len(out["stocks"]),1)
        self.assertEqual(out["stocks"][0]["research_cap_basis"],"verified_source_quote_cap_usd")
        self.assertAlmostEqual(out["stocks"][0]["market_cap"],500_000_000*FX["usd_per_gbp"])
        row["source_quote"]["observed_cap_usd"]*=100
        self.assertFalse(preview.research_index(existing,[src],NOW)["stocks"])
        self.assertEqual(existing,{"stocks":[]})
if __name__=="__main__":unittest.main()
