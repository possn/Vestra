import sys
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.heartbeat_same_session_carry import certify,retained,POLICY
from scripts.prebreakout_recovery_setup import HEARTBEAT_PRE_CROSS_POLICY
from scripts.summarize_smallcap_research import compact_heartbeat_carry


def dt(s):return datetime.fromisoformat(s)
class CarryTests(unittest.TestCase):
    def setUp(self):
        self.stamp=dt("2026-12-22T02:11:00+00:00")
        self.now=dt("2026-12-22T08:57:00+00:00")
        self.canonical={"ticker":"AAPL","name":"Apple Inc.","currency":"USD","quote_type":"EQUITY"}
        self.chart={"symbol":"AAPL","currency":"USD","instrumentType":"EQUITY","exchangeName":"NMS"}
        self.listing={"policy":"nasdaq_trader_exact_common_stock_at_capture_v1","ticker":"AAPL",
            "exchange":"NMS","security_class":"directory_declares_common_stock","security_name":"Apple Inc. - Common Stock",
            "source":"nasdaqlisted.txt","source_sha256":"a"*64,"source_created_at":"2026-12-21T23:01:00+00:00"}
        self.directory=SimpleNamespace(_rows={"AAPL":self.listing},lookup=lambda *args: self.fail("no lookup"))
        self.row={"ticker":"AAPL","policy":HEARTBEAT_PRE_CROSS_POLICY,"last_session":"2026-12-21",
                  "verified_at":self.stamp.isoformat()}
        self.row["same_session_listing"]=certify(self.row,self.chart,self.directory,self.stamp,self.canonical)
        self.old={"generated_at":self.stamp.isoformat(),"heartbeat_sma150_transition":{
            "policy":HEARTBEAT_PRE_CROSS_POLICY,"captured_at":self.stamp.isoformat(),
            "probability_calibrated":False,"rows":[self.row]}}
    def carry(self,previous=None,now=None,attempted=("MSFT",),canonical=None,charts=None,directory=None):
        now=now or self.now
        return retained(now.isoformat(),previous or self.old,attempted,{"AAPL"},now,
                        {"AAPL":canonical or self.canonical},charts,directory)
    def test_disjoint_empty_slot_retains_original_then_expires(self):
        carry=self.carry()
        self.assertEqual(len(carry["rows"]),1)
        self.assertEqual(carry["rows"][0]["verified_at"],self.stamp.isoformat())
        self.assertEqual(carry["rows"][0]["carry_expires_at"],"2026-12-22T17:00:00+00:00")
        later={"generated_at":self.now.isoformat(),"heartbeat_sma150_transition":{
            "policy":HEARTBEAT_PRE_CROSS_POLICY,"captured_at":self.now.isoformat(),"probability_calibrated":False,"rows":[]},
            "heartbeat_sma150_same_session_carry":carry}
        self.assertEqual(self.carry(previous=later,now=dt("2026-12-22T15:51:00+00:00"))["rows"],carry["rows"])
        self.assertEqual(self.carry(previous=later,now=dt("2026-12-22T17:00:00+00:00"))["rows"],[])
        self.assertEqual(self.carry(now=dt("2026-12-23T02:11:00+00:00"))["rows"],[])
        self.assertEqual(compact_heartbeat_carry(later),carry)
    def test_new_attempt_or_conflict_never_revives_old(self):
        self.assertEqual(self.carry(attempted=("AAPL",))["rows"],[])
        self.assertEqual(self.carry(canonical={**self.canonical,"name":"Other"})["rows"],[])
        self.assertEqual(self.carry(charts={"AAPL":None})["rows"],[])
        self.assertEqual(self.carry(directory=SimpleNamespace(_rows={"AAPL":None}))["rows"],[])
    def test_unknown_listing_or_stale_session_cannot_carry(self):
        self.assertIsNone(certify(self.row,self.chart,SimpleNamespace(_rows=None),self.stamp,self.canonical))
        self.assertIsNone(certify({**self.row,"last_session":"2026-12-18"},self.chart,self.directory,self.stamp,self.canonical))
        self.row["same_session_listing"]=None
        self.assertEqual(self.carry()["rows"],[])
if __name__=="__main__":unittest.main()
