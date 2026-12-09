import importlib.util
import math
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("prebreakout_roundoff", ROOT / "scripts/refresh_prebreakout_scanner.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class OHLCRoundoffRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 9)
        self.raw = []
        self.batch = []
        for offset in range(252, 0, -1):
            day = (self.today - timedelta(days=offset)).isoformat()
            self.raw.append({"date": day, "close": 0.3, "high": 0.6, "low": 0.3,
                             "reported_adjusted_close": 0.7, "volume": 21})
            self.batch.append({"date": day, "close": 0.7, "high": 0.6 * (0.7 / 0.3),
                               "low": 0.3 * (0.7 / 0.3), "volume": 21})

    def test_exact_raw_endpoint_equality_preserves_original_evidence_and_recovers(self):
        self.assertEqual(self.batch[0]["low"], math.nextafter(0.7, math.inf))
        self.assertFalse(mod.evaluable_recheck(self.batch, self.today))
        audit = {}
        repaired = mod.verified_ohlc_roundoff_recovery(self.batch, self.raw, self.today, audit)
        self.assertTrue(mod.evaluable_recheck(repaired, self.today))
        self.assertEqual(repaired[0], {**self.batch[0], "low": 0.7})
        self.assertEqual(audit["changed_fields"][0], {
            "date": self.batch[0]["date"], "endpoint": "low",
            "batch_original": math.nextafter(0.7, math.inf), "raw_endpoint": 0.3,
            "raw_close": 0.3, "provider_adjusted_close": 0.7,
        })
        self.assertEqual(len(audit["changed_fields"]), 252)
        self.assertEqual(self.batch[0]["low"], math.nextafter(0.7, math.inf))

    def test_zero_or_genuine_crossing_cannot_enter_recheck(self):
        for value in (0.0, math.nan, 0.701):
            with self.subTest(value=value):
                bad = [*self.batch[:-1], {**self.batch[-1], "low": value}]
                self.assertEqual(mod.ohlc_roundoff_candidates(bad), [])

    def test_refuses_missing_session_actual_raw_conflict_scale_or_volume(self):
        replacements = (
            (self.raw[1:], "raw_sessions_do_not_match"),
            ([{**self.raw[0], "low": 0.31}, *self.raw[1:]], "invalid_raw_ohlcv_or_adjusted_close"),
            ([{**self.raw[0], "reported_adjusted_close": 0.0}, *self.raw[1:]],
             "invalid_raw_ohlcv_or_adjusted_close"),
            ([{**self.raw[0], "reported_adjusted_close": 0.71}, *self.raw[1:]], "price_scale_or_volume_conflict"),
            ([{**self.raw[0], "volume": 20}, *self.raw[1:]], "price_scale_or_volume_conflict"),
        )
        for raw, reason in replacements:
            with self.subTest(reason=reason):
                audit = {}
                self.assertIsNone(mod.verified_ohlc_roundoff_recovery(self.batch, raw, self.today, audit))
                self.assertEqual(audit["status"], reason)

    def test_provider_must_confirm_same_exact_symbol_type_and_quote_unit(self):
        provider = Mock()
        instrument = provider.Ticker.return_value
        for metadata in (
            {"symbol": "OTHER", "currency": "USD", "instrumentType": "EQUITY"},
            {"symbol": "TEST", "currency": "CAD", "instrumentType": "EQUITY"},
            {"symbol": "TEST", "currency": "USD", "instrumentType": "ETF"},
        ):
            instrument.get_history_metadata.return_value = metadata
            audit = {}
            self.assertIsNone(mod.recover_ohlc_adjustment_roundoff(provider, "TEST", "USD",
                                                                  self.batch, self.today, audit))
            self.assertEqual(audit["status"], "provider_identity_type_or_quote_currency_conflict")
        instrument.get_history_metadata.return_value = {"symbol": "TEST", "currency": "USD", "instrumentType": "EQUITY"}
        with patch.object(mod, "dataframe_bars", return_value=self.raw):
            result = mod.recover_ohlc_adjustment_roundoff(provider, "TEST", "USD",
                                                         self.batch, self.today, {})
        self.assertTrue(result)
        instrument.history.assert_called_with(period="18mo", interval="1d", auto_adjust=False,
                                              repair=False, timeout=10)
