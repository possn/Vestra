from datetime import datetime, date, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_session_integrity import POLICY, session_integrity, publication_policy_valid
from nyse_arca_core_calendar import core_sessions
from prebreakout_listing_class import POLICY as DIRECTORY_POLICY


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
