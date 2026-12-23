"""Official exact listing evidence is prospective and does not change screen criteria."""
from datetime import datetime
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_listing_class import FILES, ListingDirectory, verified_directory_calendar_listing
from prebreakout_joint_outcome_forward import _spy_identity_verified
from refresh_prebreakout_scanner import prospective_spy_identity, geometry_watch_benchmark_identity

NOW=datetime.fromisoformat("2026-12-12T20:07:00+00:00")
START=datetime.fromisoformat("2026-12-10T20:52:00+00:00")
DIGEST="a"*64


def nasdaq(rows,footer="1211202618:01"):
    return ('|'.join(FILES["nasdaqlisted.txt"])+"\r\n" + "\r\n".join(rows)
            +"\r\nFile Creation Time: "+footer+"|||||||\r\n").encode()


def other(rows,footer="1211202618:01"):
    return ('|'.join(FILES["otherlisted.txt"])+"\r\n" + "\r\n".join(rows)
            +"\r\nFile Creation Time: "+footer+"||||||\r\n").encode()


STOCKS=[
    "UDR|UDR, Inc. Common Stock|N|UDR|N|100|N|UDR",
    "UL|Unilever PLC American Depositary Shares (each representing One Ordinary Share)|N|UL|N|100|N|UL",
    "IFN|Aberdeen India Fund, Inc. Common Stock|N|IFN|N|100|N|IFN",
    "HMC|Honda Motor Company, Ltd. Common Stock|N|HMC|N|100|N|HMC",
    "COPR.W|Idaho Copper Corporation Common Stock Purchase Warrant|A|COPR.WS|N|100|N|COPR+",
    "NWAX.U|New America Acquisition I Corp. Units, each consisting of one share of Class A Common Stock and one-half of one redeemable warrant|N|NWAX.U|N|100|N|NWAX=",
    "UNKNOWN|Unreviewed Corporation Common Stock|N|UNKNOWN|N|100|N|UNKNOWN",
]
APPLE="AAPL|Apple Inc. - Common Stock|Q|N|N|40|N|N"


def canon(ticker):
    return {"ticker":ticker,"quote_type":"EQUITY","region":"United States","currency":"USD",
            "name":"India Fund, Inc. (The)" if ticker=="IFN" else None}


def chart(ticker,exchange):
    return {"symbol":ticker,"currency":"USD","instrumentType":"EQUITY","exchangeName":exchange}


class ProspectiveListingClassTests(unittest.TestCase):
    def directory(self,now=NOW,listing=None,other_exchange=None):
        calls=[]
        data={"nasdaqlisted.txt":listing or nasdaq([APPLE]),"otherlisted.txt":other_exchange or other(STOCKS)}
        def fetch(name):
            calls.append(name)
            return data[name]
        return ListingDirectory(now,fetch),calls

    def test_exact_common_vs_adr_with_two_lazy_fetches_and_no_fund_reentry(self):
        directory,calls=self.directory()
        self.assertEqual(calls,[])
        a,raw=prospective_spy_identity("UDR",canon("UDR"),"USD",DIGEST,chart("UDR","NYQ"),directory,NOW)
        self.assertEqual(raw["source_created_at"],"2026-12-11T23:01:00+00:00")
        self.assertEqual(a["policy"],"geometry_watch_us_usd_broad_market_v2")
        self.assertTrue(_spy_identity_verified(a,"UDR",DIGEST,observed_at=NOW,require_listing_class=True))
        self.assertFalse(_spy_identity_verified(a,"UDR",DIGEST,observed_at=START,require_listing_class=True))
        rejected,diagnostic=prospective_spy_identity("UL",canon("UL"),"USD",DIGEST,chart("UL","NYQ"),directory,NOW)
        self.assertIsNone(rejected)
        self.assertEqual(diagnostic["security_class"],"depositary_receipt_or_share")
        self.assertEqual(prospective_spy_identity("IFN",canon("IFN"),"USD",DIGEST,chart("IFN","NYQ"),
                                                   directory,NOW),(None,None))
        self.assertIsNone(prospective_spy_identity("AAPL",canon("AAPL"),"USD",DIGEST,chart("AAPL","NYQ"),
                                                   directory,NOW)[0])
        self.assertIsNone(prospective_spy_identity("AAPL",canon("AAPL"),None,DIGEST,None,directory,NOW)[0])
        self.assertEqual(calls,["nasdaqlisted.txt","otherlisted.txt"])

    def test_issuer_conflict_and_compound_instruments_never_make_v2_identity(self):
        directory,_=self.directory()
        for ticker,exchange in (("HMC","NYQ"),("COPR.W","ASE"),("NWAX.U","NYQ"),("UNKNOWN","NYQ")):
            identity,listing=prospective_spy_identity(
                ticker,canon(ticker),"USD",DIGEST,chart(ticker,exchange),directory,NOW)
            self.assertIsNone(identity)
            if ticker=="HMC":
                self.assertEqual(listing["security_class"],"directory_declares_common_stock")
                self.assertEqual(listing["listing_class_consistency"],"directory_issuer_conflict")
                self.assertEqual(listing["issuer_filing_evidence"]["security_class"],"depositary_share")
            elif ticker!="UNKNOWN":
                self.assertEqual(listing["security_class"],"compound_or_other_security")
        proof,_=prospective_spy_identity("AAPL",canon("AAPL"),"USD",DIGEST,chart("AAPL","NMS"),directory,NOW)
        self.assertTrue(_spy_identity_verified(proof,"AAPL",DIGEST,observed_at=NOW,require_listing_class=True))
        listing=dict(proof["listing_class_evidence"])
        del listing["issuer_filing_evidence"]
        self.assertFalse(_spy_identity_verified({**proof,"listing_class_evidence":listing},
            "AAPL",DIGEST,observed_at=NOW,require_listing_class=True))

    def test_exact_marriott_and_airbnb_share_classes_are_prospective_only(self):
        rows=[
            "MAR|Marriott International - Class A Common Stock|Q|N|N|40|N|N",
            "ABNB|Airbnb, Inc. - Class A Common Stock|Q|N|N|100|N|N",
        ]
        for stamp, allowed in (("2026-12-15T23:00:00+00:00",False),
                               ("2026-12-16T07:11:00+00:00",True)):
            now=datetime.fromisoformat(stamp)
            footer="1215202617:31"
            directory,calls=self.directory(now, nasdaq(rows,footer),other(STOCKS,footer))
            for ticker in ("MAR","ABNB"):
                proof,_=prospective_spy_identity(
                    ticker,canon(ticker),"USD",DIGEST,chart(ticker,"NMS"),directory,now)
                self.assertEqual(_spy_identity_verified(proof,ticker,DIGEST,
                    observed_at=now,require_listing_class=True),allowed)
                if allowed:
                    self.assertEqual(proof["listing_class_evidence"]["issuer_filing_evidence"]["reviewed_on"],
                                     "2026-12-16")
                    self.assertFalse(_spy_identity_verified(proof,ticker,DIGEST,
                        observed_at=datetime.fromisoformat("2026-12-14T14:34:33+00:00"),
                        require_listing_class=True))
                else:
                    self.assertIsNone(proof)
                self.assertIsNone(prospective_spy_identity(
                    ticker,canon(ticker),"USD",DIGEST,chart(ticker,"NGM"),directory,now)[0])
            self.assertEqual(calls,["nasdaqlisted.txt","otherlisted.txt"])

    def test_december_expansion_never_backdates_or_transfers_an_issuer_class(self):
        footer="1217202607:00"
        nasdaq_rows=["CTAS|Cintas Corporation - Common Stock|Q|N|N|100|N|N"]
        other_rows=[
            "RSG|Republic Services, Inc. Common Stock|N|RSG|N|100|N|RSG",
            "WELL|Welltower Inc. Common Stock|N|WELL|N|100|N|WELL",
            "WELL/28|Welltower OP LLC Notes|N|WELL/28|N|100|N|WELL/28",
        ]
        before=datetime.fromisoformat("2026-12-17T23:59:59+00:00")
        after=datetime.fromisoformat("2026-12-18T00:00:00+00:00")
        for now in (before,after):
            directory,calls=self.directory(now,nasdaq(nasdaq_rows,footer),other(other_rows,footer))
            for ticker,exchange in (("CTAS","NMS"),("RSG","NYQ"),("WELL","NYQ")):
                proof,_=prospective_spy_identity(
                    ticker,canon(ticker),"USD",DIGEST,chart(ticker,exchange),directory,now)
                if now==before:
                    self.assertIsNone(proof)
                else:
                    self.assertTrue(_spy_identity_verified(proof,ticker,DIGEST,
                        observed_at=now,require_listing_class=True))
                    self.assertFalse(_spy_identity_verified(proof,ticker,DIGEST,
                        observed_at=before,require_listing_class=True))
                    self.assertFalse(_spy_identity_verified(proof,ticker,"b"*64,
                        observed_at=now,require_listing_class=True))
                mismatched="NMS" if exchange=="NYQ" else "NYQ"
                self.assertIsNone(prospective_spy_identity(
                    ticker,canon(ticker),"USD",DIGEST,chart(ticker,mismatched),directory,now)[0])
            self.assertIsNone(prospective_spy_identity("WELL/28",canon("WELL/28"),"USD",
                DIGEST,chart("WELL/28","NYQ"),directory,now)[0])
            self.assertEqual(calls,["nasdaqlisted.txt","otherlisted.txt"])
        renamed,_=self.directory(after,nasdaq(nasdaq_rows,footer),other([
            other_rows[1].replace("Inc. Common Stock","Inc. Class B Common Stock")],footer))
        self.assertIsNone(prospective_spy_identity(
            "WELL",canon("WELL"),"USD",DIGEST,chart("WELL","NYQ"),renamed,after)[0])

    def test_missing_stale_future_or_conflicting_directory_rows_stay_unknown(self):
        directory,calls=self.directory(now=START)
        self.assertIsNone(directory.lookup("UDR"))
        self.assertEqual(calls,["nasdaqlisted.txt"])
        directory,_=self.directory(now=datetime.fromisoformat("2026-12-15T00:00:00+00:00"))
        self.assertIsNone(directory.lookup("UDR"))
        directory,_=self.directory(other_exchange=other(STOCKS,footer="1211202618:02"))
        self.assertIsNone(directory.lookup("UDR"))
        directory,_=self.directory(listing=nasdaq([APPLE,APPLE]),
                                   other_exchange=other(STOCKS+[
                                       "AAPL|Apple Inc. Common Stock|N|AAPL|N|100|N|AAPL"]))
        self.assertIsNone(directory.lookup("AAPL"))
        directory,_=self.directory(listing=b"partial")
        self.assertIsNone(directory.lookup("UDR"))

    def test_calendar_listing_retains_explicit_non_test_non_etf_source_flags(self):
        rows=STOCKS+[
            "TEST|Test Common Stock|N|TEST|N|100|Y|TEST",
            "ETF|Fund Common Stock|N|ETF|Y|100|N|ETF",
            "NTR|Nutrien Ltd. Common Shares|N|NTR|N|100|N|NTR"]
        directory,_=self.directory(other_exchange=other(rows))
        for t in ("UDR","UL","NTR","NWAX.U"):
            proof=directory.lookup(t)
            self.assertTrue(proof["directory_non_test_non_etf"])
            self.assertTrue(verified_directory_calendar_listing(proof,t,"NYQ",NOW))
        for t in ("TEST","ETF"):
            proof=directory.lookup(t)
            self.assertFalse(proof["directory_non_test_non_etf"])
            self.assertFalse(verified_directory_calendar_listing(proof,t,"NYQ",NOW))

    def test_v1_reader_is_only_for_archive_without_current_capture_policy(self):
        historic=geometry_watch_benchmark_identity("UDR",canon("UDR"),"USD",DIGEST,chart("UDR","NYQ"))
        self.assertTrue(_spy_identity_verified(historic,"UDR",DIGEST,observed_at=START))
        self.assertFalse(_spy_identity_verified(historic,"UDR",DIGEST,observed_at=NOW,require_listing_class=True))


if __name__=="__main__":
    unittest.main()
