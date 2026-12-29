"""Calendar recovery only from a new complete exact raw response."""
import copy
from datetime import datetime, date, timezone
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import refresh_prebreakout_scanner as scanner
from nyse_arca_core_calendar import core_sessions
from same_response_ohlcv import raw_basis_proof

NOW=datetime(2026,12,29,12,tzinfo=timezone.utc)
IDENTITY={"ticker":"TEST","currency":"USD","quote_type":"EQUITY"}
QUOTE={"symbol":"TEST","currency":"USD","instrumentType":"EQUITY","exchangeName":"NMS"}
DIRECTORY=SimpleNamespace(lookup=lambda _:{"policy":"nasdaq_trader_exact_common_stock_at_capture_v1",
    "ticker":"TEST","exchange":"NMS","security_name":"Test Corp. - Common Stock","security_class":"directory_declares_common_stock",
    "directory_non_test_non_etf":True,"source":"nasdaqlisted.txt","source_sha256":"a"*64,"source_created_at":"2026-12-29T08:01:00+00:00"})
def rows():
    return [{"date":str(d),"open":99.0,"high":101.0,"low":98.0,"close":100.0,
             "reported_adjusted_close":99.0,"volume":100000.0}
            for d in core_sessions(date(2026,1,1),NOW.date())]
class Provider:
    def __init__(self,source,quote=QUOTE):
        self.source=source
        self.history_metadata=quote
        self.calls=0
    def Ticker(self,ticker):
        self.calls+=1
        return self
    def history(self,**kwargs):
        self.kwargs=kwargs
        return pd.DataFrame([{"Open":r["open"],"High":r["high"],"Low":r["low"],"Close":r["close"],
                             "Adj Close":r["reported_adjusted_close"],"Volume":r["volume"]} for r in self.source],
                            index=pd.to_datetime([r["date"] for r in self.source]))
class CalendarRecovery(unittest.TestCase):
    def test_exact_terminal_and_interior_recovered_from_whole_new_response(self):
        r=rows()
        for original in (r[:-1],r[:100]+r[101:]):
            p=Provider(r);a={}
            result=scanner.recover_known_us_calendar(p,"TEST",IDENTITY,DIRECTORY,original,NOW,a)
            self.assertIsNotNone(result,a)
            raw,adjusted,_,_,_=result
            self.assertEqual(raw[-1]["date"],"2026-12-28")
            self.assertEqual(len(adjusted),len(r));self.assertEqual(p.calls,1)
            self.assertEqual(a["raw_overlap_sessions"],len(original));self.assertTrue(a["verified"])
            self.assertIsNotNone(raw_basis_proof(raw,adjusted,{"sessions":len(r),"first_session":r[0]["date"],"last_session":r[-1]["date"],"normalization_policy":"same_response_exact_endpoint_v1"}))
    def test_no_repricing_or_partial_original(self):
        r=rows()
        for field in ("reported_adjusted_close","volume","open","high"):
            revised=copy.deepcopy(r);revised[-2][field]+=1
            a={};self.assertIsNone(scanner.recover_known_us_calendar(Provider(revised),"TEST",IDENTITY,DIRECTORY,r[:-1],NOW,a));self.assertEqual(a["reason"],"raw_price_volume_or_adjustment_conflict")
        original=copy.deepcopy(r[:-1]);original[-2]["open"]=None
        a={};self.assertFalse(scanner.exact_raw_calendar_overlap(original,r,a))
    def test_wrong_venue_and_missing_new_session_remain_unknown(self):
        r=rows();a={}
        self.assertIsNone(scanner.recover_known_us_calendar(Provider(r,{**QUOTE,"exchangeName":"NYQ"}),"TEST",IDENTITY,DIRECTORY,r[:-1],NOW,a))
        self.assertEqual(a["reason"],"provider_identity_conflict")
        a={};self.assertIsNone(scanner.recover_known_us_calendar(Provider(r[:-1]),"TEST",IDENTITY,DIRECTORY,r[:-2],NOW,a))
        self.assertEqual(a["reason"],"replacement_incomplete_known_us_sessions")
    def test_no_duplicate_dates_or_too_little_overlap(self):
        r=rows()
        for original in (r[:100],r[:226]+[r[225]],r):
            self.assertFalse(scanner.exact_raw_calendar_overlap(original,r,{}))
    def test_read_only_preview_exercises_daily_basis_without_publication(self):
        workflow=(Path(scanner.__file__).resolve().parents[1]/".github/workflows/prebreakout-live-preview.yml").read_text()
        self.assertIn("DAILY_BASIS_PREVIEW: ${{ github.event_name == 'pull_request' && github.event.pull_request.head.repo.full_name == github.repository",workflow)
        self.assertIn('scanner.main(capture_daily_transition_research=(os.environ.get("PRODUCTION_WATCH") == "true" or os.environ.get("DAILY_BASIS_PREVIEW") == "true"))',workflow)
        self.assertIn('known_us_calendar_recovery_audit',workflow)
        self.assertIn("github.ref == 'refs/heads/main'",workflow)
    def test_allocation_uses_original_daily_ceiling(self):
        source=Path(scanner.__file__).read_text()
        self.assertIn("min(6,18-reserved_full_gaps-remaining_partial_close_budget) if capture_daily_transition_research else 0",source)
        self.assertIn("venue not in {\"NMS\",\"NGM\",\"NCM\"}",source)
        for needed in range(25):
            reserved=min(12,needed);partial=min(12-reserved,18-reserved-scanner.exact_roundoff_retry_budget(needed))
            new=min(6,18-reserved-partial)
            self.assertLessEqual(reserved+partial+new,18)
if __name__=="__main__":unittest.main()
