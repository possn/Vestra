"""Offline compilation uses compact synthetic sources; shipped facts are pinned separately."""
from copy import deepcopy
from datetime import date
import gzip
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.build_sec_cef_review import generate, parse_filing
from scripts.prebreakout_listing_class import FILES
from scripts.equity_fund_identity import exclude_verified_funds
from research.prebreakout.smallcap_ohlcv_collector import collect, cohort

ROOT=Path(__file__).resolve().parents[1]
SOURCES=ROOT/"research/prebreakout/fixtures/sec_cef_review_20261213"


class SecCefReviewTests(unittest.TestCase):
    def setUp(self):
        self.manifest=json.loads((SOURCES/"manifest.json").read_text())
        self.rows=[{
            "ticker":r["ticker"], "name":r["canonical_name"],
            "business_summary":r["canonical_summary"], "region":"United States",
            "currency":"USD", "quote_type":"EQUITY", "market_cap":550_000_000,
        } for r in self.manifest["filings"]]
        self.orc={**self.rows[0],"ticker":"ORC","name":"Orchid Island Capital, Inc.",
                  "business_summary":None}
        self.as_of=date(2026,12,14)

    def _local_sources(self):
        names={r["ticker"]:r["directory_name"] for r in self.manifest["filings"]}
        stamp="File Creation Time: 1211202618:01"
        nasdaq="|".join(FILES["nasdaqlisted.txt"])+"\nTST|Testing Corp. - Common Stock|Q|N|N|100|N|N\n"+stamp+"|||||||\n"
        other="|".join(FILES["otherlisted.txt"])+"\n"+"".join(
            f"{ticker}|{name}|N|{ticker}|N|100|N|{ticker}\n" for ticker,name in names.items()
        )+stamp+"||||||\n"
        raws={"nasdaqlisted.txt":nasdaq.encode(),"otherlisted.txt":other.encode()}
        for entry in self.manifest["filings"]:
            ticker,cik=entry["ticker"],entry["cik"]
            name={"IGR":"CBRE Global Real Estate Income Fund","KF":"KOREA FUND INC"}[ticker]
            raws[entry["accession"]+".xml"]=self._xml(ticker,cik,name)
        return raws

    @staticmethod
    def _xml(ticker,cik,name):
        return f"""
        <edgarSubmission xmlns="http://www.sec.gov/edgar/ncen">
          <headerData><submissionType>N-CEN</submissionType><filerInfo>
            <liveTestFlag>LIVE</liveTestFlag><filer><issuerCredentials><cik>{cik}</cik></issuerCredentials>
            <fileNumber>811-12345</fileNumber></filer><investmentCompanyType>N-2</investmentCompanyType>
          </filerInfo></headerData>
          <formData><generalInfo reportEndingPeriod="2025-12-31"/><registrantInfo>
            <registrantCik>{cik}</registrantCik><investmentCompFileNo>811-12345</investmentCompFileNo>
            <registrantFullName>{name}</registrantFullName></registrantInfo>
            <closedEndManagementInvestment><securityRelatedItems><securityRelatedItem>
              <description>Common stock</description><securityClassTitle>{name}</securityClassTitle>
              <commonStocks><commonStock commonStockExchange="XNYS" commonStockTickerSymbol="{ticker}"/></commonStocks>
            </securityRelatedItem></securityRelatedItems></closedEndManagementInvestment>
            <signature registrantSignedName="{name}" signedDate="2026-03-04"/>
          </formData>
        </edgarSubmission>""".encode()

    def build(self, manifest=None, rows=None, mutate=None):
        manifest=deepcopy(self.manifest if manifest is None else manifest)
        raws=self._local_sources()
        if mutate:
            mutate(raws)
        data=json.dumps({"stocks":self.rows if rows is None else rows}).encode()
        manifest["canonical_index_sha256"]=sha256(data).hexdigest()
        manifest["directory_sha256"]={f:sha256(raws[f]).hexdigest() for f in FILES}
        for entry in manifest["filings"]:
            entry["xml_sha256"]=sha256(raws[entry["accession"]+".xml"]).hexdigest()
        with TemporaryDirectory() as path:
            for filename,raw in raws.items():
                (Path(path)/(filename+".gz")).write_bytes(gzip.compress(raw,mtime=0))
            return generate(manifest,Path(path),data)

    def test_exact_filing_directory_join_reproduces_shipped_identity(self):
        actual=self.build()
        shipped=json.loads((ROOT/"scripts/sec_cef_reviewed.json").read_text())
        self.assertEqual(self.build(),actual)
        for ticker,cik in (("IGR","0001268884"),("KF","0000748691")):
            row=actual["entries"][ticker]
            for key in ("ticker","cik","accession","canonical_name","legal_name","mic","effective_on"):
                self.assertEqual(row[key],shipped["entries"][ticker][key])
            primary=next(e for e in self.manifest["filings"] if e["ticker"]==ticker)
            self.assertEqual(primary["xml_sha256"],shipped["entries"][ticker]["xml_sha256"])
            self.assertEqual(row["cik"],cik)
            self.assertEqual(row["mic"],"XNYS")
            self.assertEqual(row["effective_on"],"2026-12-14")

    def test_reject_stale_snapshot_duplicate_or_conflicting_canonical(self):
        later={**self.manifest,"reviewed_at":"2026-12-20T22:06:00+00:00"}
        with self.assertRaises(ValueError):
            self.build(later)
        with self.assertRaises(ValueError):
            self.build(rows=[*self.rows,{"ticker":"IGR","name":"Unknown issuer"}])
        with self.assertRaises(ValueError):
            self.build(rows=[self.rows[0],{**self.rows[1],"name":"Other Korea Fund"}])
        unbound=deepcopy(self.manifest)
        unbound["filings"][0]["issuer_binding_url"]=None
        with self.assertRaises(ValueError):
            self.build(unbound)
        def duplicate(raws):
            d=raws["otherlisted.txt"]
            igr=next(line for line in d.splitlines() if line.startswith(b"IGR|"))
            raws["otherlisted.txt"]=d.replace(igr,igr+b"\n"+igr,1)
        with self.assertRaises(ValueError):
            self.build(mutate=duplicate)

    def test_non_n2_type_and_missing_d1_common_listings_are_not_proof(self):
        raw=self._xml("IGR","0001268884","CBRE Global Real Estate Income Fund")
        with self.assertRaises(ValueError):
            parse_filing(raw.replace(b"Type>N-2<",b"Type>N-1A<"))
        with self.assertRaises(ValueError):
            parse_filing(raw.replace(b"closedEndManagementInvestment",b"otherInvestment"))
        with self.assertRaises(ValueError):
            parse_filing(b'<!DOCTYPE test []><test />')

    def test_bundled_review_is_prospective_and_fails_closed_for_name_conflicts(self):
        self.assertEqual(set(cohort([*self.rows,self.orc],as_of=date(2026,12,13))),{"IGR","KF","ORC"})
        self.assertEqual(cohort([*self.rows,self.orc],as_of=self.as_of),["ORC"])
        self.assertEqual(set(exclude_verified_funds([*self.rows,self.orc],self.as_of)[1]),{"IGR","KF"})
        for row in self.rows:
            impostor={**row,"name":"Other issuer"}
            self.assertIsNone(exclude_verified_funds([row,impostor],self.as_of)[1].get(row["ticker"]))
        self.assertEqual(set(cohort([*self.rows,self.orc],as_of=date(2027,4,1))),{"IGR","KF","ORC"})

    def test_actual_collection_entry_point_never_queries_reviewed_funds(self):
        from datetime import datetime, timezone

        class RecordingProvider:
            def __init__(self):
                self.seen=[]
            def Ticker(self, ticker):
                self.seen.append(ticker)
                return type("Metadata", (), {"fast_info":{"currency":"USD"}})()
            def download(self, ticker, **kwargs):
                return None

        provider=RecordingProvider()
        outcome=collect([*self.rows,self.orc],provider,budget=2,
                         checked_at=datetime(2026,12,14,0,20,tzinfo=timezone.utc))
        self.assertEqual(outcome["universe_tickers"],["ORC"])
        self.assertEqual(outcome["provider_tickers_attempted"],1)
        self.assertEqual(provider.seen,["ORC"])


if __name__=="__main__":
    unittest.main()
