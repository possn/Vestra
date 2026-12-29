from datetime import datetime, date, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_session_integrity import POLICY, session_integrity, publication_policy_valid, verified_us_capture_has_latest_session
from nyse_arca_core_calendar import core_sessions
from prebreakout_listing_class import POLICY as DIRECTORY_POLICY, verified_directory_calendar_listing, verified_directory_common_stock_declaration


class Listing:
    def __init__(self,now,exchange="NYQ",ticker="BSX"):
        self.record={"policy":DIRECTORY_POLICY,"ticker":ticker,
                     "security_name":"Boston Scientific Corporation Common Stock",
                     "security_class":"directory_declares_common_stock","exchange":exchange,
                     "source":"otherlisted.txt" if exchange=="NYQ" else "nasdaqlisted.txt",
                     "source_sha256":"a"*64,"source_created_at":now.isoformat()}
    def lookup(self,ticker):
        return self.record if ticker==self.record["ticker"] else None


class USChartSessions(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,23,15,1,tzinfo=timezone.utc)
        self.identity={"ticker":"BSX","currency":"USD","quote_type":"EQUITY"}
        self.bars=[{"date":d.isoformat()} for d in core_sessions(date(2026,7,1),self.now.date())]

    def status(self,bars,now=None,identity=None,exchange="NYQ"):
        now=now or self.now
        return session_integrity(bars,"BSX",identity or self.identity,Listing(now,exchange),now)

    def test_entirely_absent_last_session_is_not_fresh(self):
        self.assertEqual(self.bars[-1]["date"],"2026-12-22")
        self.assertEqual(self.status(self.bars),"known_us_sessions_complete")
        self.assertEqual(self.status(self.bars[:-1]),"known_us_sessions_incomplete")
        self.assertEqual(self.status(self.bars[:-1],exchange="NMS"),"known_us_sessions_incomplete")
        self.assertEqual(self.status(self.bars[:-2]+self.bars[-1:]),"known_us_sessions_incomplete")

    def test_christmas_early_close_and_weekend_not_a_data_gap(self):
        now=datetime(2026,12,28,10,tzinfo=timezone.utc)
        rows=[{"date":d.isoformat()} for d in core_sessions(date(2026,7,1),now.date())]
        self.assertEqual(rows[-1]["date"],"2026-12-24")
        self.assertEqual(self.status(rows,now),"known_us_sessions_complete")
        self.assertEqual(self.status(rows[:-1],now),"known_us_sessions_incomplete")

    def test_non_us_and_unverified_venue_not_assumed(self):
        self.assertEqual(self.status(self.bars[:-1],identity={**self.identity,"currency":"EUR"}),"calendar_not_verified")
        self.assertEqual(self.status(self.bars[:-1],exchange="BTS"),"calendar_not_verified")
        self.assertEqual(session_integrity(self.bars[:-1],"BSX",self.identity,Listing(self.now,ticker="OTHER"),self.now),"calendar_not_verified")

    def test_defective_publication_cannot_be_fresh(self):
        p={"generated_at":self.now.isoformat()}
        self.assertFalse(publication_policy_valid(p))
        self.assertTrue(publication_policy_valid({**p,"chart_session_policy":POLICY}))
        self.assertTrue(publication_policy_valid({"generated_at":"2026-12-22T21:56:33+00:00"}))


    def test_calendar_continuity_independent_from_legal_share_class(self):
        for name,classification in (
            ("HUYA Inc. American depositary shares, each representing one Class A ordinary share","depositary_receipt_or_share"),
            ("Nutrien Ltd. Common Shares","unverified"),
            ("AllianceBernstein Holding L.P. Units","compound_or_other_security")):
            directory=Listing(self.now)
            directory.record.update(security_name=name,security_class=classification,
                                    directory_non_test_non_etf=True)
            self.assertTrue(verified_directory_calendar_listing(directory.record,"BSX","NYQ",self.now))
            self.assertFalse(verified_directory_common_stock_declaration(directory.record,"BSX","NYQ",self.now))
            self.assertEqual(session_integrity(self.bars[:-1],"BSX",self.identity,directory,self.now),
                             "known_us_sessions_incomplete")
            self.assertEqual(session_integrity(self.bars,"BSX",self.identity,directory,self.now),
                             "known_us_sessions_complete")
            capture={"ticker":"BSX","quote_verified":True,"provider_quote":{
                     "symbol":"BSX","currency":"USD","instrumentType":"EQUITY","exchangeName":"NYQ"},
                     "directory_evidence":directory.record,"initial":{
                     "verified_at":self.now.isoformat(),"last_session":"2026-12-21"}}
            self.assertFalse(verified_us_capture_has_latest_session(capture))
            capture["initial"]["last_session"]="2026-12-22"
            self.assertTrue(verified_us_capture_has_latest_session(capture))
            for bad in (False,None,"true",1):
                directory.record["directory_non_test_non_etf"]=bad
                self.assertEqual(session_integrity(self.bars[:-1],"BSX",self.identity,directory,self.now),
                                 "calendar_not_verified")

    def test_non_test_flags_do_not_overrule_listing_source_identity_or_age(self):
        directory=Listing(self.now)
        directory.record["directory_non_test_non_etf"]=True
        for changes in ({"source":"nasdaqlisted.txt"},{"security_class":"unverified"},
                        {"ticker":"OTHER"},{"source_created_at":"2026-12-18T15:00:00+00:00"},
                        {"source_created_at":"2026-12-23T15:02:00+00:00"},
                        {"source_sha256":""}):
            self.assertFalse(verified_directory_calendar_listing({**directory.record,**changes},
                             "BSX","NYQ",self.now))


    def test_exact_cboe_bzx_listing_has_same_core_calendar(self):
        # Actual CBOE primary listing: otherlisted Exchange Z; not Nasdaq.
        now=datetime(2026,12,30,7,0,tzinfo=timezone.utc)
        d=Listing(now,"BTS","CBOE")
        d.record.update(source="otherlisted.txt",
                        security_name="Cboe Global Markets, Inc. Common Stock",
                        directory_non_test_non_etf=True)
        identity={"ticker":"CBOE","currency":"USD","quote_type":"EQUITY"}
        rows=[{"date":x.isoformat()} for x in core_sessions(date(2026,7,1),now.date())]
        self.assertIn({"date":"2026-12-24"},rows)
        self.assertNotIn({"date":"2026-12-25"},rows)
        self.assertEqual(rows[-1]["date"],"2026-12-29")
        self.assertEqual(session_integrity(rows,"CBOE",identity,d,now),"known_us_sessions_complete")
        self.assertEqual(session_integrity(rows[:-1],"CBOE",identity,d,now),"known_us_sessions_incomplete")
        half_day=[r for r in rows if r["date"]!="2026-12-24"]
        self.assertEqual(session_integrity(half_day,"CBOE",identity,d,now),"known_us_sessions_incomplete")
        capture={"ticker":"CBOE","quote_verified":True,
                 "provider_quote":{"symbol":"CBOE","currency":"USD","instrumentType":"EQUITY","exchangeName":"BTS"},
                 "directory_evidence":d.record,"initial":{"verified_at":now.isoformat(),"last_session":"2026-12-28"}}
        self.assertFalse(verified_us_capture_has_latest_session(capture))
        capture["initial"]["last_session"]="2026-12-29"
        self.assertTrue(verified_us_capture_has_latest_session(capture))
        d.record["source"]="nasdaqlisted.txt"
        self.assertEqual(session_integrity(rows[:-1],"CBOE",identity,d,now),"calendar_not_verified")
