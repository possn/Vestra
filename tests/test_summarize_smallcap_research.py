import unittest
from scripts.summarize_smallcap_research import summarize

class CompactEvidenceTests(unittest.TestCase):
    def test_legacy_unknown_is_not_zero(self):
        result=summarize({})
        self.assertIsNone(result["accumulation_audit"])
        self.assertIsNone(result["accumulation_forward_descriptive"])
    def test_session_integrity_is_preserved_in_home_summary(self):
        result=summarize({"chart_session_policy":"known_us_core_session_continuity_v1",
             "chart_session_integrity_counts":{"known_us_sessions_incomplete":5},
             "current_action_rows_excluded_missing_known_us_session":354})
        self.assertEqual(result["chart_session_policy"],"known_us_core_session_continuity_v1")
        self.assertEqual(result["chart_session_integrity_counts"],{"known_us_sessions_incomplete":5})
        self.assertEqual(result["current_action_rows_excluded_missing_known_us_session"],354)
        self.assertIsNone(summarize({})["chart_session_policy"])

    def test_matured_only(self):
        result=summarize({"accumulation_audit":{},"accumulation_episodes":[
            {"outcomes":{"5":{"return_pct":6,"excess_return_pct_points":4}}},
            {"outcomes":{}}]})
        self.assertEqual(result["accumulation_forward_descriptive"]["5"]["observed"],0)
        self.assertIsNone(result["accumulation_forward_descriptive"]["5"]["median_excess_return_pct_points"])
        self.assertEqual(result["accumulation_forward_descriptive"]["5"]["reference_close_observed"],1)
        self.assertIsNone(result["accumulation_forward_descriptive"]["5"]["positive_excess_count"])
        self.assertIsNone(result["accumulation_forward_descriptive"]["20"]["median_excess_return_pct_points"])
