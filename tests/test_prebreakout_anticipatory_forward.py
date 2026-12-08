import sys
import unittest
from pathlib import Path
from datetime import date,timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_anticipatory_forward import evaluate,report

class AnticipatoryForwardTests(unittest.TestCase):
    def test_frozen_pivot_and_pending_horizon(self):
        bars=[{"date":str(date(2026,1,1)+timedelta(days=i)),"close":100.0,"high":105.0 if i<60 else 101.0,"low":99.0,"volume":100000} for i in range(80)]
        a={"close":100.0,"pivot":105.0,"last_session":bars[-1]["date"],"base_sessions":80}
        case={"ticker":"TEST","initial":a,"published_at":a["last_session"]+"T22:00:00+00:00"}
        r=evaluate(case,bars)
        self.assertEqual(r["anchor_status"],"reconciled")
        self.assertEqual(r["outcomes"]["5"]["event"]["status"],"pending")
        self.assertEqual(report([case],1,{"TEST":bars})["horizons"]["5"]["unknown_or_pending"],1)
        bars[0]["high"]=106
        self.assertEqual(evaluate(case,bars)["anchor_status"],"unverified")
