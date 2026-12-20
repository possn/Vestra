import hashlib
import json
import unittest
from reconcile_audited_daily_panel import reconcile

CUTOFF = "2026-11-27T18:05:00Z"


class SyntheticReconciliation(unittest.TestCase):
    def packet(self, mutate=lambda r:None, daily_rows=None, adjusted=False, checksum=True):
        known=dict(known_at="2026-11-27T18:03:00Z",recorded_at=CUTOFF)
        ident=dict(symbol="FAKE",venue="XNYS",listing_id="synthetic-listing")
        common=dict(ident, **known, session="2026-11-27",event_kind="trade",
                    eligible_open_close=True,eligible_high_low=True,eligible_volume=True)
        rows=[dict(common,event_id="second",sequence=2,event_at="2026-11-27T14:30:00Z",
                   phase="regular",price="11",size="0.2"),
              dict(common,event_id="first",sequence=1,event_at="2026-11-27T14:30:00Z",
                   phase="regular",price="10",size="0.1"),
              dict(common,event_id="auction",sequence=3,event_at="2026-11-27T18:00:00Z",
                   phase="eligible_closing_auction",price="12",size="0.3")]
        mutate(rows)
        raw=json.dumps(dict(trades=rows)).encode()
        record="synthetic-listing,XNYS,2026-11-27,10,12,10,12,0.6\n"
        daily=("listing_id,venue,session,open,high,low,close,volume\n"+
               (record if daily_rows is None else daily_rows)).encode()
        e=dict(raw_sha256=hashlib.sha256(raw).hexdigest(),
               daily_sha256=hashlib.sha256(daily).hexdigest() if checksum else "invalid",
               adjustment_basis="unadjusted", daily_price_basis="adjusted" if adjusted else "unadjusted",
               applied_corporate_actions=[],
               expected_daily_keys=[dict(ident,session="2026-11-27")],
               listings=[dict(ident,**known,valid_from="2026-11-26",valid_until_exclusive="2026-12-01")],
               sessions=[dict(known,venue="XNYS", session="2026-11-27",
                              open_at="2026-11-27T14:30:00Z", close_at="2026-11-27T18:00:00Z")])
        return reconcile(e,raw,daily,evaluation_utc=CUTOFF)

    def test_exact_decimal_order_and_auction(self):
        self.assertEqual(self.packet()["status"],"UNADJUSTED_PANEL_RECONCILED_NOT_PIT_CERTIFIED")

    def test_checksum_and_mismatch(self):
        self.assertIn("daily_checksum_mismatch", self.packet(checksum=False)["failures"])
        row="synthetic-listing,XNYS,2026-11-27,10,12,10,12,0.6000000000000000001\n"
        self.assertIn("ohlcv_mismatch",self.packet(daily_rows=row)["failures"])

    def test_adjusted_rejected(self):
        self.assertIn("unadjusted_panel_required",self.packet(adjusted=True)["failures"])

    def test_missing_extra_duplicate(self):
        self.assertIn("missing_daily_keys",self.packet(daily_rows="")["failures"])
        row="other,XNYS,2026-11-27,10,12,10,12,0.6\n"
        result=self.packet(daily_rows=row+row)["failures"]
        for reason in ("extra_daily_keys","missing_daily_keys","duplicate_daily_key"):
            self.assertIn(reason,result)

    def test_ambiguity_and_ineligible_empty(self):
        self.assertIn("ambiguous_or_nonfinal_trade_event",
                      self.packet(lambda rows: rows[0].update(sequence=1))["failures"])
        self.assertIn("ambiguous_or_nonfinal_trade_event",
                      self.packet(lambda rows: rows[0].update(revision_of="first"))["failures"])
        self.assertIn("no_complete_qualified_session",
                      self.packet(lambda rows: [r.update(eligible_volume=False) for r in rows])["failures"])
        self.assertEqual(self.packet(lambda rows:rows.clear())["status"],"REJECTED_INPUT")


if __name__ == "__main__":
    unittest.main()
