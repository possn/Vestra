from datetime import date, datetime, timezone
import json
import hashlib
from pathlib import Path
import tempfile
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/"scripts"))
from prebreakout_blank_check_identity import (
    _IDENTITIES, exclude_verified_blank_checks, verified_blank_check_identity,
    verified_blank_check_listing, REVIEWED, REVIEW_BY)
from equity_fund_identity import verified_fund_identity
from daily_geometry_watch_due import eligible_tickers
from research.prebreakout.smallcap_ohlcv_collector import cohort


def row(ticker):
    name, summary, *_ = _IDENTITIES[ticker]
    return {"ticker":ticker,"name":name,"business_summary":summary,
            "industry":"Shell Companies","region":"United States","currency":"USD",
            "quote_type":"EQUITY","market_cap":500_000_000}


class BlankCheckIdentityTests(unittest.TestCase):
    def test_exact_dated_separate_from_funds(self):
        for ticker in _IDENTITIES:
            r=row(ticker)
            self.assertTrue(verified_blank_check_identity(ticker,r,REVIEWED))
            self.assertFalse(verified_fund_identity(ticker,r,REVIEWED))
            self.assertFalse(verified_blank_check_identity(ticker,r,date(2026,12,27)))
            self.assertFalse(verified_blank_check_identity(ticker,r,REVIEW_BY))

    def test_conflicts_and_operating_company_not_removed(self):
        r=row("BIXI")
        for changed in ({"name":"Different issuer"},{"region":"Canada"},{"industry":"Software"},
                        {"business_summary":"Operating business"},{"currency":"CAD"},{"quote_type":"ETF"},
                        {"exchange":"NYQ"},{"ticker":"NEW"},{"mic":[]}):
            self.assertFalse(verified_blank_check_identity("BIXI",{**r,**changed},REVIEWED))
        conflict={**r,"name":"New operating issuer"}
        operating={**row("BRTM"),"ticker":"VYLR","name":"Vylor Inc."}
        kept,removed=exclude_verified_blank_checks([r,conflict,operating],REVIEWED)
        self.assertEqual(kept,[r,conflict,operating]);self.assertEqual(removed,{})

    def test_canonical_general_and_smallcap_same_roster(self):
        rows=[row(t) for t in _IDENTITIES]+[{"ticker":"REAL","name":"Real name",
              "market_cap":500_000_000,"quote_type":"EQUITY"}]
        kept,removed=exclude_verified_blank_checks(rows,REVIEWED)
        self.assertEqual(len(removed),16)
        self.assertEqual([r["ticker"] for r in kept],["REAL"])
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"index.json";p.write_text(json.dumps({"stocks":rows}))
            self.assertEqual(eligible_tickers(p,REVIEWED),["REAL"])
            self.assertEqual(cohort(rows,as_of=REVIEWED),["REAL"])
            self.assertEqual(len(eligible_tickers(p,date(2026,12,27))),17)
            self.assertEqual(len(cohort(rows,as_of=REVIEW_BY)),17)

    def test_source_exact_security_and_review_expiry(self):
        for t,(_,_,label,venue,_) in _IDENTITIES.items():
            r={"ticker":t,"security_name":label,"exchange":venue,
               "directory_source":"nasdaqlisted.txt" if venue=="NGM" else "otherlisted.txt"}
            q={"ticker":t,"exchange":venue,"currency":"USD","quote_type":"EQUITY"}
            self.assertTrue(verified_blank_check_listing(t,r,q,REVIEWED))
            self.assertFalse(verified_blank_check_listing(t,{**r,"security_name":"New issuer"},q,REVIEWED))
            self.assertFalse(verified_blank_check_listing(t,r,{**q,"quote_type":"ETF"},REVIEWED))
            self.assertFalse(verified_blank_check_listing(t,r,q,REVIEW_BY))

    def test_publication_revalidates_exact_shell_membership(self):
        from publish_daily_geometry_watch import validate_current_index, SCHEMA
        from prebreakout_session_integrity import POLICY
        stamp=datetime(2026,12,28,8,tzinfo=timezone.utc)
        stocks=[row("BIXI"),{"ticker":"REAL","quote_type":"EQUITY","market_cap":500_000_000}]
        raw=json.dumps({"stocks":stocks}).encode()
        feed={"schema":SCHEMA,"chart_session_policy":POLICY,"generated_at":stamp.isoformat(),
              "source_index_sha256":hashlib.sha256(raw).hexdigest(),
              "eligible_ticker_set_sha256":hashlib.sha256(b"REAL").hexdigest(),
              "coverage":{"eligible":1},"heartbeat_geometry_first_watch":{"rows":[]}}
        self.assertTrue(validate_current_index(feed,raw,raw,stamp)["publication_membership_reverified"])
        stocks[0]["industry"]="Software"
        with self.assertRaisesRegex(ValueError,"eligible roster changed"):
            validate_current_index(feed,raw,json.dumps({"stocks":stocks}).encode(),stamp)

    def test_research_intake_exact_directory_exclusion(self):
        from expanded_discovery_preview import research_index
        now=datetime(2026,12,28,8,tzinfo=timezone.utc)
        t="BIXI";name,_,label,venue,_=_IDENTITIES[t]
        record={"ticker":t,"security_name":label,"exchange":venue,"directory_source":"nasdaqlisted.txt",
                "source_quote":{"ticker":t,"currency":"USD","quote_type":"EQUITY","exchange":venue,
                                "observed_cap":500_000_000,"name":name}}
        source={"policy":"us_listed_common_stock_discovery_v1","rows":[record]}
        self.assertEqual(research_index({"stocks":[]},[source],now)["stocks"],[])
        record["security_name"]="Different issuer - Class A Ordinary Shares"
        self.assertEqual([r["ticker"] for r in research_index({"stocks":[]},[source],now)["stocks"]],[t])
