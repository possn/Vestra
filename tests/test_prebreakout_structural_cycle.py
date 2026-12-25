import sys
import unittest
from datetime import date,timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_structural_cycle import classify,verified_initial_context
from refresh_prebreakout_scanner import watch_base_evidence,observe_structural_cycle

class StructuralCycleTests(unittest.TestCase):
    def series(self, mode):
        first=date(2022,1,1)
        bars=[]
        for i in range(1000):
            p=100.0
            if mode in ("continuation","reset") and i>=700:p=112.0
            if mode=="reset" and 770<=i<865:p=95.0
            bars.append({"date":(first+timedelta(days=i)).isoformat(),
                         "close":p,"low":p-.5,"high":p+.5,"volume":100000.0})
        return bars

    def test_elevated_base_is_not_initial_cycle(self):
        bars=self.series("continuation")
        p=classify(bars,bars[880]["date"],bars[-1]["date"])
        self.assertEqual(p["state"],"continuation")
        self.assertEqual(p["prior_breakout"]["breakout_session"],bars[700]["date"])
        self.assertEqual(p["prior_breakout"]["adjusted_prior_cap"],100.5)
        self.assertEqual(p["prior_breakout"]["follow_through_end"],bars[760]["date"])
        # An unrelated older invalidity cannot erase a complete positive event.
        bars[300]["high"]=None
        self.assertEqual(classify(bars,bars[880]["date"],bars[-1]["date"])["state"],"continuation")

    def test_new_independent_base_after_verified_reset(self):
        bars=self.series("reset")
        p=classify(bars,bars[880]["date"],bars[-1]["date"])
        self.assertEqual(p["state"],"reset_observed")
        self.assertEqual(p["reset_evidence"]["reset_end_session"],bars[849]["date"])
        clear= self.series("flat")
        self.assertEqual(classify(clear,clear[880]["date"],clear[-1]["date"])["state"],"no_elevated_prior_breakout")

    def test_incomplete_or_future_history_is_not_clear(self):
        bars=self.series("flat")
        self.assertEqual(classify(bars[-300:],bars[880]["date"],bars[-1]["date"])["state"],"unknown")
        self.assertEqual(classify(bars,bars[880]["date"],bars[-2]["date"])["state"],"unknown")
        bars[400]["high"]=None
        self.assertEqual(classify(bars,bars[880]["date"],bars[-1]["date"])["state"],"unknown")

    def test_positive_context_binds_original_selection_and_identity(self):
        bars=self.series("flat")
        p=classify(bars,bars[880]["date"],bars[-1]["date"])
        row={"ticker":"TEST","base_sessions":120,"last_session":bars[-1]["date"],
             "canonical_identity":{"currency":"USD"},
             "watch_base_evidence":{"closed_bar_sha256":"a"*64,"base_start_session":bars[880]["date"]},
             "structural_cycle_context":{**p,"ticker":"TEST","provider_currency":"USD","provider_exchange":"NYQ",
                "provider_instrument_type":"EQUITY","anchor_verified":True,"anchor_sha256":"a"*64}}
        self.assertTrue(verified_initial_context(row))
        for changed in ({"state":"continuation"},{"anchor_verified":False},{"provider_currency":"EUR"},
                        {"anchor_sha256":"b"*64},{"context_sessions":300}):
            self.assertFalse(verified_initial_context({**row,"structural_cycle_context":{**row["structural_cycle_context"],**changed}}))

if __name__=="__main__":unittest.main()
