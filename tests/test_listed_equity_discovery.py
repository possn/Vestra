import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import listed_equity_discovery as m
from prebreakout_listing_class import POLICY
NOW=datetime(2026,12,25,17,tzinfo=timezone.utc)

def quote(symbol,cap,exchange="NYQ",kind="EQUITY",currency="USD"):
    return {"symbol":symbol,"marketCap":cap,"quoteType":kind,"currency":currency,"exchange":exchange}

class Directory:
    def lookup(self,t):
        if t=="UNKNOWN":return None
        name="Example Inc. Common Stock" if t!="NONCOMMON" else "Example preferred stock"
        return {"ticker":t,"policy":POLICY,"exchange":"NYQ","security_name":name,
                "security_class":"directory_declares_common_stock" if t!="NONCOMMON" else "compound_or_other_security",
                "directory_non_test_non_etf":t!="ETF",
                "source":"otherlisted.txt","source_sha256":"a"*64,"source_created_at":(NOW-timedelta(hours=1)).isoformat()}

class Provider:
    EquityQuery=staticmethod(lambda op,args:(op,args))
    def __init__(self,rows):
        self.rows=rows
        self.calls=[]
    def screen(self,q,**kwargs):
        self.calls.append((q,kwargs))
        lo,hi=q[1][1][1][1:]
        data=self.rows.get(lo,[])
        offset=kwargs["offset"]
        return {"total":len(data),"start":offset,"quotes":data[offset:offset+kwargs["size"]]}

class ListedDiscoveryTests(unittest.TestCase):
    def test_exact_common_stock_additive_source_no_intraday_volume(self):
        p=Provider({300_000_000:[quote("GOOD",400e6),quote("ETF",400e6),quote("NONCOMMON",400e6),
            quote("UNKNOWN",400e6),quote("MISMATCH",400e6,exchange="NMS"),
            quote("WRONGTYPE",400e6,kind="ETF"),quote("FX",400e6,currency="CAD"),
            quote("BADCAP",200e6)],2_000_000_000:[quote("MIDDLE",3e9)],10_000_000_000:[quote("LARGE",12e9)]})
        output=m.collect(p,NOW,Directory())
        self.assertEqual([x["ticker"] for x in output["rows"]],["GOOD","LARGE","MIDDLE"])
        self.assertTrue(all("dayvolume" not in repr(x[0]) for x in p.calls))
        self.assertTrue(all(x[1]["sortAsc"] for x in p.calls))
        self.assertNotIn("market_cap",output["rows"][0])
        self.assertIn("discovery_only",output["scope"])

    def test_pagination_not_first_250_and_duplicate_counted(self):
        p=Provider({300_000_000:[quote(f"T{i}",300e6+i) for i in range(250)]
                     +[quote("T249",300e6+249),quote("LAST",500e6)]})
        output=m.collect(p,NOW,Directory())
        self.assertEqual(output["bands"][0]["duplicate_rows"],1)
        self.assertEqual(output["bands"][0]["provider_distinct_symbols"],251)
        self.assertEqual(len(output["rows"]),251)
        self.assertIn("LAST",[r["ticker"] for r in output["rows"]])
        self.assertEqual([c[1]["offset"] for c in p.calls[:2]],[0,250])

    def test_incomplete_page_preserves_previous_snapshot(self):
        p=Provider({300_000_000:[quote("GOOD",500e6)]})
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"roster.json"
            self.assertEqual(m.listed_us_equities(p,now=NOW,path=path,directory=Directory()),["GOOD"])
            before=path.read_bytes()
            with patch.object(p,"screen",return_value={"total":250,"start":0,"quotes":[]}):
                self.assertEqual(m.listed_us_equities(p,now=NOW,path=path,directory=Directory()),["GOOD"])
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(m._load_cache(path,NOW+timedelta(days=8)),[])

    def test_conflicting_duplicates_fail_closed(self):
        p=Provider({300_000_000:[quote("GOOD",400e6),quote("GOOD",400e6,exchange="NMS")]})
        with self.assertRaises(ValueError):m.collect(p,NOW,Directory())

    def test_directory_stale_not_accepted(self):
        d=Directory()
        original=d.lookup
        d.lookup=lambda t:{**original(t),"source_created_at":(NOW-timedelta(days=4)).isoformat()}
        with self.assertRaises(ValueError):
            m.collect(Provider({300_000_000:[quote("GOOD",400e6)]}),NOW,d)

if __name__=="__main__":unittest.main()
