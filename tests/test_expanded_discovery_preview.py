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
if __name__=="__main__":unittest.main()
