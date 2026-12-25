import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import expanded_discovery_preview as m

def record(t,exchange="NYQ",currency="USD",cap=3e9):
    return {"ticker":t,"exchange":exchange,"source_quote":{"ticker":t,"exchange":exchange,
        "currency":currency,"observed_cap":cap,"quote_type":"EQUITY","name":"Example "+t}}

class ExpandedPreviewTests(unittest.TestCase):
    def test_only_new_observed_source_metadata_no_canonical_mutation(self):
        existing={"stocks":[{"ticker":"OLD","score":83}]}
        source={"policy":"test_source","rows":[record("OLD"),record("NEW"),record("LOW",cap=100),
            record("EG7.IR",exchange="ISE",currency="EUR"),record("WRONG",currency="GBp"),record("WRONG_VENUE",exchange="NMS",currency="EUR"),
            {"ticker":"MISSING","exchange":"NYQ"}]}
        result=m.research_index(existing,[source],datetime(2026,12,25,tzinfo=timezone.utc))
        self.assertEqual(existing,{"stocks":[{"ticker":"OLD","score":83}]})
        self.assertEqual([r["ticker"] for r in result["stocks"]],["EG7.IR","NEW"])
        self.assertEqual(result["stocks"][0]["region"],"Ireland")
        self.assertTrue(all(r["discovery_only"] and r["score"] is None for r in result["stocks"]))
        self.assertTrue(result["research_only"] and result["no_eligibility_effect"])
    def test_schedule_only_after_new_completed_market_session(self):
        def utc(y,month,day):
            return datetime(y,month,day,7,7,tzinfo=timezone.utc)
        self.assertFalse(m.scheduled_due(utc(2026,12,26))) # Christmas
        self.assertFalse(m.scheduled_due(utc(2027,3,27))) # Good Friday
        self.assertFalse(m.scheduled_due(utc(2026,12,28))) # Sunday
        self.assertTrue(m.scheduled_due(utc(2026,12,25))) # Dec 24 half-day
        self.assertTrue(m.scheduled_due(utc(2026,12,29))) # Dec 28 some venues open
        self.assertTrue(m.scheduled_due(utc(2027,12,25))) # US closed but Europe half-day
        self.assertTrue(m.scheduled_due(utc(2027,3,30))) # EU Easter Monday, US open
        with self.assertRaises(ValueError):
            m.scheduled_due(utc(2028,1,3))

    def test_scheduled_holiday_skips_provider_before_import(self):
        import json
        import tempfile
        from unittest.mock import patch
        class HolidayClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026,12,26,7,7,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as dest, patch.object(m,"datetime",HolidayClock), patch.object(m,"collect_us",side_effect=AssertionError("provider must not run")), patch.object(m,"collect_eu",side_effect=AssertionError("provider must not run")):
            out=Path(dest)
            self.assertEqual(m.plan(out,scheduled=True),[])
            self.assertEqual(json.loads((out/"status.json").read_text())["status"],"no_new_completed_market_session")

if __name__=="__main__":unittest.main()
