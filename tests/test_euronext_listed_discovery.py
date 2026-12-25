import sys
import tempfile
import unittest
from datetime import datetime,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import euronext_listed_discovery as m
NOW=datetime(2026,12,25,17,tzinfo=timezone.utc)
def export(*rows,day="25 Dec 2026"):
    return ("Name;ISIN;Symbol;Market;Currency\nEuropean Equities\n"+day+"\nAll datapoints provided as of end of last active trading day.\n"+"\n".join(rows)+"\n").encode()
def quote(t,ex="PAR",currency="EUR",typ="EQUITY",cap=400e6):
    return {"symbol":t,"exchange":ex,"currency":currency,"quoteType":typ,"marketCap":cap}
class Provider:
    EquityQuery=staticmethod(lambda op,args:(op,args))
    def __init__(self,rows):self.rows=rows
    def screen(self,q,**kwargs):
        rows=self.rows.get(q[1][0][1][1],[]);off=kwargs["offset"]
        return {"total":len(rows),"start":off,"quotes":rows[off:off+kwargs["size"]]}
class EuronextDiscoveryTests(unittest.TestCase):
    def test_exact_market_currency_symbol_and_isin(self):
        data=export("Example;FR0013341781;ONE;Euronext Paris;EUR",
                    "Cross listing;FR0013341781;CROSS;Euronext Global Equity Market;EUR",
                    "Multi;FR0013341781;MULTI;Euronext Paris, Amsterdam;EUR",
                    "Duplicate;FR0013341781;DUP;Euronext Paris;EUR",
                    "Duplicate;FR0013341781;DUP;Euronext Paris;EUR",
                    "Wrong ISIN;FR0013341780;BAD;Euronext Paris;EUR")
        p=Provider({"fr":[quote("ONE.PA"),quote("CROSS.PA"),quote("MULTI.PA"),quote("DUP.PA"),
            quote("BAD.PA"),quote("ONE.AS"),quote("ONE.PA",currency="USD")]})
        # Same ticker with a contradictory quote identity isn't a valid result.
        with self.assertRaises(ValueError):m.collect(p,NOW,lambda:data)
        p.rows["fr"].pop()
        s=m.collect(p,NOW,lambda:data)
        self.assertEqual([r["ticker"] for r in s["rows"]],["ONE.PA"])
        self.assertEqual(s["rows"][0]["isin"],"FR0013341781")
        self.assertNotIn("market_cap",s["rows"][0])
    def test_stale_export_and_wrong_schema_rejected(self):
        for data in (export("Example;FR0013341781;ONE;Euronext Paris;EUR",day="19 Dec 2026"),b"html"):
            with self.assertRaises(ValueError):m.parse_export(data,NOW)
    def test_export_header_uses_paris_date_not_utc(self):
        row="Example;FR0013341781;ONE;Euronext Paris;EUR"
        winter=datetime(2026,12,25,23,7,tzinfo=timezone.utc)
        summer=datetime(2026,7,10,22,10,tzinfo=timezone.utc)
        for now,label in ((winter,"26 Dec 2026"),(summer,"11 Jul 2026")):
            data=export(row,day=label)
            self.assertEqual(m.parse_export(data,now)[1],now.astimezone(m.ZoneInfo("Europe/Paris")).date().isoformat())
            with self.assertRaises(ValueError):m.parse_export(data,now.replace(hour=21))
            with self.assertRaises(ValueError):m.parse_export(data,now.replace(tzinfo=None))
        with self.assertRaises(ValueError):m.parse_export(export(row,day="27 Dec 2026"),winter)
        with self.assertRaises(ValueError):m.parse_export(export(row,day="21 Dec 2026"),winter)
    def test_provider_failure_keeps_complete_cache(self):
        data=export("Example;FR0013341781;ONE;Euronext Paris;EUR")
        p=Provider({"fr":[quote("ONE.PA")]})
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"roster.json"
            self.assertEqual(m.listed_euronext_equities(p,now=NOW,path=path,fetch=lambda:data),["ONE.PA"])
            prior=path.read_bytes()
            self.assertEqual(m.listed_euronext_equities(p,now=NOW,path=path,fetch=lambda:b"not csv"),["ONE.PA"])
            self.assertEqual(path.read_bytes(),prior)
if __name__=="__main__":unittest.main()
