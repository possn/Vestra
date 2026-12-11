import sys
import unittest
from datetime import date,timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from prebreakout_forward_events import breakout_event,reconcile_pivot,price_basis_diagnostic

class ForwardBreakoutEventTests(unittest.TestCase):
    def snapshot(self):
        return {"schema":"vestra_prebreakout_v1","generated_at":"2026-10-22T23:00:00Z",
                "signals":[{"ticker":"TEST","date":"2026-10-22","resistance":100,"signalClose":98.0,"signalPriceBasis":"yahoo_auto_adjusted_asof_publication"}]}
    def test_unknown_price_basis_refuses_classification(self):
        original=self.snapshot()
        del original["signals"][0]["signalClose"]
        row=breakout_event(original,"TEST",self.bars(),horizon=5)
        self.assertEqual(row["status"],"price_basis_unverified")
        self.assertIsNone(row["event_date"])

    def bars(self):
        start=date(2026,9,15)
        return [{"date":(start+timedelta(days=i)).isoformat(),
            "close":98.0,"high":99.0,"low":97.0,"volume":1000.0} for i in range(55)]
    def test_price_basis_adjustment_is_not_accepted_without_provenance(self):
        rows=self.bars()
        self.assertEqual(reconcile_pivot(self.snapshot()["signals"][0],rows),100)
        for row in rows:
            row["close"]*=0.5
            row["high"]*=0.5
            row["low"]*=0.5
        self.assertEqual(breakout_event(self.snapshot(),"TEST",rows)["status"],"price_basis_unverified")

    def test_price_basis_failure_reasons_are_explicit_and_fail_closed(self):
        sample=self.snapshot()
        rows=self.bars()
        self.assertEqual(price_basis_diagnostic(sample["signals"][0],rows),"reconciled")
        sample["signals"][0].pop("signalClose")
        self.assertEqual(breakout_event(sample,"TEST",rows)["price_basis_diagnostic"],
                         "invalid_or_missing_archived_anchor")
        sample=self.snapshot()
        rows=[r for r in rows if r["date"]!="2026-10-22"]
        self.assertEqual(breakout_event(sample,"TEST",rows)["price_basis_diagnostic"],
                         "missing_or_duplicated_anchor_session")
        rows=self.bars()
        for row in rows:
            row["close"]*=0.9995
        self.assertEqual(breakout_event(sample,"TEST",rows)["price_basis_diagnostic"],
                         "adjusted_price_revision_without_verified_factor")

    def test_small_dividend_like_revision_does_not_pass_rounding_guard(self):
        rows=self.bars()
        for row in rows:
            row["close"]*=0.9995
            row["high"]*=0.9995
            row["low"]*=0.9995
        self.assertIsNone(reconcile_pivot(self.snapshot()["signals"][0],rows))
        self.assertEqual(breakout_event(self.snapshot(),"TEST",rows)["status"],"price_basis_unverified")

    def test_rounded_adjusted_close_reconciles(self):
        rows=self.bars()
        signal=self.snapshot()["signals"][0]
        signal["signalClose"]=98.00001
        self.assertAlmostEqual(reconcile_pivot(signal,rows),100,places=3)

    def test_confirmed_strong_breakout_after_publication(self):
        rows=self.bars()
        item=next(row for row in rows if row["date"]=="2026-10-24")
        item.update(close=102.0,high=102.5,low=99.5,volume=2000.0)
        out=breakout_event(self.snapshot(),"TEST",rows,horizon=5)
        self.assertEqual(out["status"],"confirmed")
        self.assertEqual(out["event_date"],"2026-10-24")
        self.assertTrue(out["horizon_matured"])
    def test_confirmed_before_window_maturity_not_full_horizon(self):
        rows=self.bars()[:41]
        next(row for row in rows if row["date"]=="2026-10-24").update(
            close=102.0,high=102.5,low=99.5,volume=2000.0)
        out=breakout_event(self.snapshot(),"TEST",rows,horizon=20)
        self.assertEqual(out["status"],"confirmed")
        self.assertFalse(out["horizon_matured"])

    def test_durability_fails_pivot_after_confirmed_breakout(self):
        rows=self.bars()
        breakout=next(row for row in rows if row["date"]=="2026-10-24")
        breakout.update(close=102.0,high=102.5,low=99.5,volume=2000.0)
        result=breakout_event(self.snapshot(),"TEST",rows[:46],horizon=5)
        self.assertEqual(result["status"],"confirmed")
        self.assertTrue(result["durability"]["3"]["status"]=="observed")
        self.assertFalse(result["durability"]["3"]["held_pivot"])
        self.assertFalse(result["durability"]["5"]["held_pivot"])
        self.assertTrue(result["durability"]["10"]["status"]=="pending")

    def test_twenty_session_followthrough_only_when_complete(self):
        rows=self.bars()
        from datetime import timedelta
        start=date(2026,9,15)
        rows.extend({"date":(start+timedelta(days=i)).isoformat(),
            "close":98.0,"high":99.0,"low":97.0,"volume":1000.0}
            for i in range(55,70))
        next(row for row in rows if row["date"]=="2026-10-24").update(
            close=102.0,high=102.5,low=99.5,volume=2000.0)
        pending=breakout_event(self.snapshot(),"TEST",rows[:54],horizon=5)
        self.assertEqual(pending["durability"]["20"]["status"],"pending")
        self.assertGreater(pending["durability"]["20"]["remaining_sessions"],0)
        complete=breakout_event(self.snapshot(),"TEST",rows,horizon=5)
        self.assertEqual(complete["durability"]["20"]["status"],"observed")
        self.assertIsInstance(complete["durability"]["20"]["held_pivot"],bool)
        self.assertIsInstance(complete["durability"]["20"]["end_return_from_breakout"],float)

    def test_prepublication_move_does_not_count(self):
        rows=self.bars()
        item=next(row for row in rows if row["date"]=="2026-10-21")
        item.update(close=102.0,high=102.5,low=99.5,volume=2000.0)
        self.assertNotEqual(breakout_event(self.snapshot(),"TEST",rows,horizon=5)["status"],"confirmed")
    def test_unconfirmed_requires_complete_horizon(self):
        rows=self.bars()
        self.assertEqual(breakout_event(self.snapshot(),"TEST",rows[:40],horizon=20)["status"],"pending")
        self.assertEqual(breakout_event(self.snapshot(),"TEST",rows,horizon=5)["status"],"not_confirmed")
    def test_sparse_forward_history_cannot_be_called_no_breakout(self):
        rows=self.bars()
        sparse=[r for r in rows if not ("2026-10-26"<=r["date"]<="2026-11-05")]
        result=breakout_event(self.snapshot(),"TEST",sparse,horizon=5)
        self.assertEqual(result["status"],"gapped_ohlcv")
        self.assertFalse(result["horizon_matured"])

    def test_later_gap_cannot_rewrite_mature_short_horizon_or_fake_durability(self):
        rows=self.bars()
        next(row for row in rows if row["date"]=="2026-10-24").update(
            close=102.0,high=102.5,low=99.5,volume=2000.0)
        sparse=[r for r in rows if not ("2026-10-30"<=r["date"]<="2026-11-06")]
        short=breakout_event(self.snapshot(),"TEST",sparse,horizon=5)
        self.assertEqual(short["status"],"confirmed")
        self.assertTrue(short["horizon_matured"])
        self.assertEqual(short["durability"]["5"]["status"],"observed")
        self.assertEqual(short["durability"]["10"],{"status":"gapped_ohlcv"})
        long=breakout_event(self.snapshot(),"TEST",sparse,horizon=10)
        self.assertEqual(long["status"],"gapped_ohlcv")
        self.assertFalse(long["horizon_matured"])

    def test_weak_close_or_missing_volume_rejected(self):
        rows=self.bars()
        item=next(row for row in rows if row["date"]=="2026-10-24")
        item.update(close=101.0,high=104.0,low=98.0,volume=2000.0)
        self.assertNotEqual(breakout_event(self.snapshot(),"TEST",rows,horizon=5)["status"],"confirmed")
        item["volume"]=float("nan")
        with self.assertRaises(ValueError):
            breakout_event(self.snapshot(),"TEST",rows)

if __name__=="__main__":
    unittest.main()
