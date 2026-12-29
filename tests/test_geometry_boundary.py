from datetime import date,timedelta
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_structural_cycle import classify,classify_geometry_cycle
import refresh_prebreakout_scanner as scanner
from datetime import datetime, timezone

def series():
 start=date(2022,1,1)
 return [{"date":str(start+timedelta(days=i)),"close":95.0 if i<800 else 112.0,
          "high":100.0 if i<800 else 113.0,"low":94.0 if i<800 else 111.0,"volume":1000.0}
         for i in range(1040)]


class GeometryBoundary(unittest.TestCase):
    def examine(self,b,start):
        return classify_geometry_cycle(b,b[start]["date"],b[-1]["date"])
    def test_before_at_and_inside_base(self):
        b=series()
        for start in (799,800,801):
            q=self.examine(b,start)
            self.assertEqual(q["state"],"continuation")
            self.assertEqual(q["prior_breakout"]["breakout_session"],b[800]["date"])
            self.assertEqual(q["prior_breakout"]["follow_above_sessions"],60)
        self.assertEqual(classify(b,b[800]["date"],b[-1]["date"])["state"],"no_elevated_prior_breakout")
    def test_verified_eighty_session_retest_at_boundary(self):
        bars=series()
        for i in range(810,830):
            bars[i].update(close=95.0,high=100.0,low=94.0)
        result=self.examine(bars,800)
        self.assertEqual(result["state"],"continuation")
        event=result["prior_breakout"]
        self.assertEqual(event["follow_observed_sessions"],80)
        self.assertEqual(event["follow_above_sessions"],60)
        self.assertEqual(len(event["retest_sessions"]),20)
    def test_future_observations_cannot_certify_a_prior_run(self):
        bars=series()
        result=classify_geometry_cycle(bars,bars[800]["date"],bars[-2]["date"])
        self.assertEqual(result["state"],"unknown")
        self.assertEqual(result["reason"],"unmatched_or_unordered_sessions")
    def test_recent_rupture_not_mature(self):
        b=series()
        for i in range(800,1020):b[i].update(close=95.0,high=100.0,low=94.0)
        self.assertEqual(self.examine(b,800)["state"],"no_elevated_prior_breakout")
    def test_completed_reset_inside_vs_new_base_after_reset(self):
        b=series()
        for r in b[861:]:r.update(close=95.0,high=100.0,low=94.0)
        self.assertEqual(self.examine(b,800)["reason"],"geometry_base_spans_completed_reset")
        result=self.examine(b,941)
        self.assertEqual(result["state"],"reset_observed")
        self.assertLess(result["reset_evidence"]["reset_end_session"],b[941]["date"])
    def test_lost_without_completed_reset_is_unknown(self):
        b=series()
        for r in b[-20:]:r.update(close=95.0,high=100.0,low=94.0)
        self.assertEqual(self.examine(b,800)["reason"],"geometry_prior_breakout_lost_reset_unconfirmed")
    def test_invalid_frozen_input_never_positive(self):
        b=series();b[800]["volume"]=None
        self.assertEqual(self.examine(b,800)["state"],"unknown")
    def test_scanner_requires_exact_frozen_base_even_when_continuation_observed(self):
        bars=series();start=800
        proof={"base_start_session":bars[start]["date"],"closed_bar_sha256":"a"*64}
        row={"ticker":"TEST","last_session":bars[-1]["date"],"watch_base_evidence":proof}
        quote={"symbol":"TEST","currency":"USD","exchangeName":"NMS","instrumentType":"EQUITY"}
        now=datetime.combine(date.fromisoformat(row["last_session"])+timedelta(days=1),datetime.min.time(),timezone.utc)
        with patch.object(scanner,"cycle_history_observation",return_value={"closed":bars,"quote":quote}), patch.object(scanner,"watch_base_evidence",return_value=proof):
            result=scanner.observe_structural_cycle(None,row,{"currency":"USD"},now)
            self.assertEqual(result["state"],"continuation")
            self.assertTrue(result["anchor_verified"])
        with patch.object(scanner,"cycle_history_observation",return_value={"closed":bars,"quote":quote}), patch.object(scanner,"watch_base_evidence",return_value={**proof,"closed_bar_sha256":"b"*64}):
            result=scanner.observe_structural_cycle(None,row,{"currency":"USD"},now)
            self.assertEqual(result["state"],"unknown")
            self.assertEqual(result["reason"],"frozen_base_anchor_mismatch")
            self.assertEqual(result["observed_context_state"],"continuation")
            self.assertNotIn("anchor_verified",result)
if __name__=="__main__":unittest.main()
