import math
import sys
import unittest
from datetime import datetime, date, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from refresh_market_turning_feature_lab import (
    collect, normalize_yahoo, replay_normalized, research_input_manifest, SYMBOLS,
)
from market_turning_feature_lab import lab_report, research_feature_rows
from market_turning_walkforward import evaluate
from market_turning_conditional_ablations import conditional_evaluate
from market_turning_protocol_targets import evaluate_protocol
from unittest.mock import patch


class Frame:
    empty = False
    columns = ("Close", "High", "Low", "Volume")

    def __init__(self, values):
        self.values = values

    def iterrows(self):
        return iter(self.values)


class HistoricalTurningRefreshTests(unittest.TestCase):
    def days(self, amount=800):
        day = date(2020, 1, 1)
        result = []
        while len(result) < amount:
            if day.weekday() < 5:
                i = len(result)
                p = 100 + i * 0.015 + math.sin(i / 10)
                result.append((datetime.combine(day, datetime.min.time()),
                               {"Close": p, "High": p + 1, "Low": p - 1,
                                "Volume": 100000 + i}))
            day += timedelta(days=1)
        return result

    def test_maturity_filter_and_optional_symbol_failure(self):
        rows = self.days()
        day = rows[-2][0].date()
        frame = Frame(rows)
        eligible = normalize_yahoo(frame, day)
        self.assertEqual(eligible[-1]["date"], rows[-3][0].date().isoformat())
        self.assertTrue(all(row["high"] >= row["close"] >= row["low"]
                            for row in eligible))

        def downloader(ticker, **kwargs):
            if ticker == "^COR1M":
                return None
            return frame

        result = collect(downloader, now=datetime(2026, 11, 21,
                                                 tzinfo=timezone.utc))
        self.assertGreater(result["sample"]["rows"], 500)
        self.assertFalse(result["probability_calibrated"])
        self.assertEqual(result["feature_coverage"]["cor1m_percentile_126"]["observed"], 0)
        self.assertEqual(result["source_provenance"]["optional_symbol_failures"]["^COR1M"],
                         "missing_or_invalid_completed_bars")
        self.assertFalse(result["source_provenance"]["point_in_time_original_vintage_verified"])
        self.assertTrue(result["source_provenance"]["never_promote_report_to_live_probability_or_risk_gate"])

    def test_reuses_causal_vectors_without_changing_report_or_benchmark_inputs(self):
        day = date(2026, 11, 21)
        fixture = normalize_yahoo(Frame(self.days()), day)
        market = {"SPY":fixture,"^VIX":fixture,"^VIX3M":fixture,
                  "HYG":fixture,"LQD":fixture,"RSP":fixture,"IWM":fixture}
        features = research_feature_rows(market)
        self.assertEqual(len(features),len(fixture)-125)
        self.assertEqual(lab_report(market),lab_report(market,feature_rows=features))
        self.assertEqual(evaluate(market),evaluate(market,feature_rows=features))
        self.assertEqual(conditional_evaluate(market),conditional_evaluate(market,feature_rows=features))
        self.assertEqual(evaluate_protocol(market),evaluate_protocol(market,feature_rows=features))
        with patch("market_turning_feature_lab.feature_row", wraps=__import__("market_turning_feature_lab").feature_row) as extract:
            collect(lambda ticker, **kwargs: Frame(self.days()),
                    now=datetime(2026, 11, 21, tzinfo=timezone.utc))
        self.assertEqual(extract.call_count,len(fixture)-125)

    def test_replay_preserves_report_and_manifest_without_publishing_inputs(self):
        now = datetime(2026, 12, 12, tzinfo=timezone.utc)
        frame = Frame(self.days())
        original = collect(lambda ticker, **kwargs: frame if ticker != "^COR1M" else None, now=now)
        normalized = {symbol:normalize_yahoo(frame,now.date()) if symbol!="^COR1M" else []
                      for symbol in SYMBOLS}
        recorded = original["normalized_input_manifest"]
        replay = replay_normalized(dict(reversed(list(normalized.items()))),now.date(),
                                   now=now,expected_sha256=recorded["snapshot_sha256"])
        self.assertEqual(replay["normalized_input_manifest"],recorded)
        for key in ("sample","feature_coverage","holdout","protocol_targets","stress_conditioned_ablation"):
            self.assertEqual(original[key],replay[key],key)
        self.assertEqual(replay["source_provenance"]["provider"],"supplied_normalized_replay")
        self.assertFalse(replay["source_provenance"]["adjusted_historical_ohlcv_retrieved_now"])
        self.assertFalse(replay["source_provenance"]["point_in_time_original_vintage_verified"])
        self.assertEqual(recorded["series"]["^COR1M"]["fields"]["close"]["observed"],0)
        self.assertEqual(set(recorded["series"]["SPY"]["fields"]["high"]),
                         {"observed","first","last","sha256"})

    def test_same_size_revision_localized_and_replay_stops_on_wrong_digest(self):
        now = datetime(2026,12,12,tzinfo=timezone.utc)
        normalized = {symbol:[] for symbol in SYMBOLS}
        normalized["SPY"] = normalize_yahoo(Frame(self.days(12)),now.date())
        old = research_input_manifest(normalized)
        normalized["SPY"][5]["high"] += 0.1
        new = research_input_manifest(normalized)
        self.assertNotEqual(old["snapshot_sha256"],new["snapshot_sha256"])
        self.assertEqual(old["series"]["SPY"]["sessions"],new["series"]["SPY"]["sessions"])
        self.assertEqual(old["series"]["SPY"]["fields"]["close"],new["series"]["SPY"]["fields"]["close"])
        self.assertNotEqual(old["series"]["SPY"]["fields"]["high"]["sha256"],
                            new["series"]["SPY"]["fields"]["high"]["sha256"])
        self.assertEqual(old["series"]["SPY"]["fields"]["high"]["observed"],
                         new["series"]["SPY"]["fields"]["high"]["observed"])
        with self.assertRaisesRegex(ValueError,"SHA-256 mismatch"):
            replay_normalized(normalized,now.date(),now=now,expected_sha256=old["snapshot_sha256"])
        normalized["SPY"][-1]["date"] = now.date().isoformat()
        with self.assertRaisesRegex(ValueError,"not completed"):
            replay_normalized(normalized,now.date(),now=now)

    def test_missing_spy_is_not_a_zero_probability(self):
        with self.assertRaises(ValueError):
            collect(lambda ticker, **kwargs: None,
                    now=datetime(2026, 11, 21, tzinfo=timezone.utc))

    def test_duplicate_or_invalid_completed_history_is_discarded(self):
        rows = self.days(20)
        repeated = Frame([rows[0], rows[0]] + rows[1:])
        self.assertEqual(normalize_yahoo(repeated, date(2026, 11, 21)), [])


if __name__ == "__main__":
    unittest.main()
