"""Fresh Geometry Watch bases never hide a previous breakout in their warm-up."""
from datetime import date, timedelta
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import refresh_prebreakout_scanner as scanner
from prebreakout_anticipatory_forward import _watch_matches_frozen_geometry, evaluate


class GeometryWatchResetTests(unittest.TestCase):
    def bars(self, breakout):
        start=date(2025,1,1)
        bars=[{"date":(start+timedelta(days=i)).isoformat(),
               "close":100.0,"low":99.0,"high":101.0,"volume":1000} for i in range(281)]
        bars[breakout].update({"high":110.0,"close":109.0,"low":100.0,"volume":2000})
        bars[120]["high"]=105.0
        return bars

    def select(self, bars, **override):
        watch={"base_sessions":240,"pivot":110.0,"close":100.0,
               "last_session":bars[-1]["date"],"eligible_windows":[180,220,240],**override}
        choices=[(180,105.0,5.0,6.06,2.02),(220,105.0,5.0,6.06,2.02),
                 (240,110.0,10.0,11.12,2.02)]
        cutoff=date.fromisoformat(bars[-1]["date"])+timedelta(days=1)
        with patch.object(scanner,"anticipatory_geometry",return_value=(choices,{})):
            candidate,proof=scanner.select_geometry_watch_base(bars,watch,cutoff)
        return watch,{**candidate,"watch_base_evidence":proof},proof

    def test_select_longest_genuine_reset_not_one_of_two_overlapping_windows(self):
        bars=self.bars(59)
        original,new,proof=self.select(bars)
        self.assertEqual(new["base_sessions"],180)
        self.assertEqual(new["pivot"],105.0)
        self.assertEqual(proof["state"],"verified_pre_pivot")
        reset=new["new_base_after_confirmed_breakout"]
        self.assertEqual(reset["reset_start_session"],bars[60]["date"])
        self.assertEqual(reset["original_longer_base_evidence"]["confirmed_breakout_sessions"],[bars[59]["date"]])
        self.assertTrue(_watch_matches_frozen_geometry(new,original))
        self.assertFalse(_watch_matches_frozen_geometry({**new,"eligible_windows":[240]},
                                                        {**original,"eligible_windows":[220,240]}))
        self.assertFalse(_watch_matches_frozen_geometry({**new,
            "new_base_after_confirmed_breakout":{**reset,"reset_start_session":bars[59]["date"]}},original))
        case={"ticker":"TEST","initial":new,"published_at":bars[-1]["date"]+"T22:00:00+00:00",
              "capture_type":"usd_liquidity_gated_verified_pre_pivot_geometry_watch"}
        self.assertEqual(evaluate(case,bars)["anchor_status"],"reconciled")
        self.assertEqual(evaluate(case,bars[:60]+bars[61:])["anchor_status"],"unverified")

    def test_retains_prior_breakout_veto_when_only_40_clean_reset_bars(self):
        _,new,proof=self.select(self.bars(60))
        self.assertEqual(proof["state"],"confirmed_prior_breakout")
        self.assertEqual(new["base_sessions"],240)
        self.assertNotIn("new_base_after_confirmed_breakout",new)

    def test_no_fallback_with_incomplete_reference_or_conflicting_pivot(self):
        bars=self.bars(59)
        bars[0]["volume"]=None
        _,new,proof=self.select(bars)
        self.assertFalse(proof["prior_breakout_history_complete"])
        self.assertNotIn("new_base_after_confirmed_breakout",new)
        _,new,proof=self.select(self.bars(59),pivot=111.0)
        self.assertEqual(proof["state"],"anchor_conflict")
        self.assertNotIn("new_base_after_confirmed_breakout",new)

if __name__=="__main__":
    unittest.main()
