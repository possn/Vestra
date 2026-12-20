import hashlib
import json
import unittest
from audited_panel_preflight import preflight

CUT = "2026-11-27T18:05:00Z"


class SyntheticPacket(unittest.TestCase):
    def packet(self, trade=None, action=None, listing=None, digest=None, evaluation=CUT):
        time = {"known_at": "2026-11-27T18:02:00Z", "recorded_at": CUT}
        ref = {"known_at": "2026-08-17T14:00:00Z", "recorded_at":"2026-08-17T14:01:00Z"}
        ident = {"symbol":"FIX","venue":"XNYS","listing_id":"synthetic-new"}
        base = dict(ident, **time, session="2026-11-27", event_id="fake-1",
                    event_at="2026-11-27T18:00:00Z", phase="eligible_closing_auction")
        base.update(trade or {})
        listing_ref = dict(ident, **ref, valid_from="2026-08-17", valid_until_exclusive="2027-01-01")
        listing_ref.update(listing or {})
        # NYSE calendar: https://www.nyse.com/trade/hours-calendars
        session = dict(ref, venue="XNYS", session="2026-11-27",
                       open_at="2026-11-27T14:30:00Z", close_at="2026-11-27T18:00:00Z")
        raw = json.dumps({"trades":[base]}).encode()
        evidence = dict(raw_sha256=digest or hashlib.sha256(raw).hexdigest(),
                        listings=[listing_ref], sessions=[session],
                        adjustment_basis="asof_actions" if action else "unadjusted",
                        applied_corporate_actions=[dict(ident, **action)] if action else [])
        return preflight(evidence,raw,evaluation_utc=evaluation)

    def test_half_day_auction(self):
        self.assertEqual(self.packet()["status"],"EVIDENCE_SHAPE_PASSED_NOT_PIT_CERTIFIED")

    def test_after_hours_and_unclassified_close(self):
        for updates in (dict(event_at="2026-11-27T18:01:00Z",phase="extended_hours"),dict(phase="regular")):
            self.assertIn("trade_outside_regular_session",self.packet(trade=updates)["failures"])

    def test_wrong_identity_no_stitch(self):
        self.assertIn("listing_identity_missing_ambiguous_or_mismatched",
                      self.packet(trade=dict(listing_id="synthetic-old"))["failures"])

    def test_later_split(self):
        action = dict(effective_session="2026-11-26",known_at="2026-11-28T15:00:00Z",
                      recorded_at="2026-11-28T15:01:00Z")
        self.assertIn("corporate_action_unavailable_at_cutoff",self.packet(action=action)["failures"])

    def test_late_price_revision_and_tamper(self):
        self.assertIn("trade_unavailable_at_cutoff",
                      self.packet(trade=dict(recorded_at="2026-11-28T15:01:00Z"))["failures"])
        self.assertIn("raw_checksum_mismatch",self.packet(digest="wrong")["failures"])


if __name__ == "__main__":
    unittest.main()
