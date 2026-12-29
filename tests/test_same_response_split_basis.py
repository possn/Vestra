"""Known action event must not authorize an inconsistent price scale."""
import copy
import unittest
from datetime import date
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from same_response_ohlcv import split_basis_conflicts,adjusted_from_raw_bars
from refresh_prebreakout_scanner import dataframe_bars,fetch_ohlcv_batch

def bar(day,low,high,close,split=0,adj=None):
    return {"date":day,"low":low,"high":high,"close":close,
            "reported_adjusted_close":close if adj is None else adj,
            "volume":100000,"stock_splits":split}
class SplitBasis(unittest.TestCase):
    def test_explicit_four_for_one_conflict_and_no_price_rewrite(self):
        rows=[bar("2026-11-13",77.93,79.08,78.73,adj=78.62651824951172),
              bar("2026-11-16",18.66,19.80,18.77,4,18.755862)]
        original=copy.deepcopy(rows)
        self.assertEqual(split_basis_conflicts(rows)[0]["reason"],"reported_split_range_basis_conflict")
        self.assertEqual(rows,original)
        self.assertEqual(adjusted_from_raw_bars(rows)[0][0]["close"],78.62651824951172)
    def test_same_split_already_adjusted_is_not_flagged(self):
        rows=[bar("2026-11-13",19.4825,19.77,19.6825,adj=19.65662956237793),
              bar("2026-11-16",18.66,19.80,18.77,4,18.755862)]
        self.assertEqual(split_basis_conflicts(rows),[])
    def test_reverse_split_conflict(self):
        self.assertEqual(split_basis_conflicts([bar("2026-01-02",1.9,2.1,2),bar("2026-01-05",18,22,20,.1)])[0]["reason"],"reported_split_range_basis_conflict")
    def test_missing_action_or_ordinary_gap_not_split_evidence(self):
        a,b=bar("2026-01-02",90,110,100),bar("2026-01-05",20,30,25)
        b.pop("stock_splits")
        self.assertEqual(split_basis_conflicts([a,b]),[])
        b["stock_splits"]=4
        self.assertEqual(split_basis_conflicts([a,{**b,"low":5,"high":10,"close":8,"reported_adjusted_close":8}]),[])
    def test_split_session_missing_price(self):
        rows=[bar("2026-11-13",77.93,79.08,78.73),bar("2026-11-16",None,None,None,4)]
        self.assertEqual(split_basis_conflicts(rows)[0]["reason"],"split_adjacent_price_unavailable")
    def test_action_column_transient_and_no_extra_batch_request(self):
        import pandas as pd
        frame=pd.DataFrame({"Open":[5.0],"Close":[5.0],"High":[5.0],"Low":[5.0],"Adj Close":[5.0],
                            "Volume":[1000],"Stock Splits":[2.0]},index=pd.to_datetime(["2026-01-02"]))
        self.assertEqual(dataframe_bars(frame,include_reported_adjusted_close=True)[0]["stock_splits"],2.0)
        self.assertNotIn("stock_splits",dataframe_bars(frame)[0])
        calls=[]
        class Provider:
            def download(self,*args,**kwargs):
                calls.append(kwargs)
                return frame
        self.assertEqual(fetch_ohlcv_batch(Provider(),["T"],same_response_exact=True)[1],0)
        self.assertEqual(len(calls),1)
        self.assertIs(calls[0]["actions"],True)
        self.assertIs(calls[0]["auto_adjust"],False)
        self.assertIs(calls[0]["repair"],False)
    def test_long_context_fails_closed_and_caches_one_response(self):
        import pandas as pd
        from datetime import datetime,timezone
        from refresh_prebreakout_scanner import cycle_history_observation
        frame=pd.DataFrame({"Close":[78.73,18.77],"High":[79.08,19.8],"Low":[77.93,18.66],
                    "Adj Close":[78.62651824951172,18.755862],"Volume":[1000,4000],"Stock Splits":[0,4]},
                    index=pd.to_datetime(["2026-11-13","2026-11-16"]))
        calls=[]
        class Instrument:
            def history(self,**kwargs):calls.append(kwargs);return frame
            def get_history_metadata(self):return dict(symbol="T",currency="USD",instrumentType="EQUITY",exchangeName="NMS")
        class Provider:
            def Ticker(self,t):return Instrument()
        now=datetime(2026,12,29,tzinfo=timezone.utc);cache={}
        result=cycle_history_observation(Provider(),"T","USD",now,cache)
        self.assertEqual(result["reason"],"explicit_split_basis_conflict")
        self.assertNotIn("closed",result)
        self.assertEqual(cycle_history_observation(Provider(),"T","USD",now,cache),result)
        self.assertEqual(len(calls),1)
    def test_independent_recovery_does_not_splice_split_conflict(self):
        import pandas as pd
        from refresh_prebreakout_scanner import recover_independent_history
        frame=pd.DataFrame({"Close":[78.73,18.77],"High":[79.08,19.8],"Low":[77.93,18.66],
                    "Adj Close":[78.62651824951172,18.755862],"Volume":[1000,4000],"Stock Splits":[0,4]},
                    index=pd.to_datetime(["2026-11-13","2026-11-16"]))
        calls=[]
        class Provider:
            def download(self,*args,**kwargs):calls.append(kwargs);return frame
        audit={}
        self.assertIsNone(recover_independent_history(Provider(),"T",[],date(2026,12,29),audit,same_response_exact=True))
        self.assertEqual(audit["rejection_reason"],"explicit_split_basis_conflict")
        self.assertEqual(len(calls),1)

if __name__=="__main__":unittest.main()
