"""Recover a single absent close only from a separately observed candle."""
import unittest
from collections import UserDict
from datetime import date
from unittest.mock import Mock, patch

from test_prebreakout_leading_padding import rows, scanner


class IsolatedCloseRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 11, 12)
        self.complete = [{**bar, "open": bar["close"] - 0.1} for bar in rows()]
        self.batch = [dict(bar) for bar in self.complete]
        self.batch[-1].update(close=None,_close_is_missing=True)
        self.provider = Mock()
        self.instrument = self.provider.Ticker.return_value
        self.instrument.get_history_metadata.return_value = {
            "symbol":"TEST", "currency":"USD", "instrumentType":"EQUITY"
        }

    def recheck(self, batch=None, replacement=None, currency="USD"):
        audit = {}
        with patch.object(scanner, "dataframe_bars", return_value=(
                self.complete if replacement is None else replacement)):
            outcome = scanner.recover_isolated_close(
                self.provider, "TEST", currency,
                self.batch if batch is None else batch, self.today, audit,
            )
        return outcome, audit

    def test_exact_terminal_or_interior_close_only_is_recovered(self):
        for i in (-1, 120):
            with self.subTest(i=i):
                batch = [dict(bar) for bar in self.complete]
                batch[i].update(close=None,_close_is_missing=True)
                self.assertFalse(scanner.evaluable_recheck(batch, self.today))
                recovered, audit = self.recheck(batch=batch)
                self.assertEqual([{k:v for k,v in row.items() if k!="_close_is_missing"}
                                  for row in recovered], self.complete)
                self.assertTrue(scanner.evaluable_recheck(recovered, self.today))
                self.assertIsNone(batch[i]["close"])
                self.assertEqual(audit["verified_close"]["date"], batch[i]["date"])
                self.assertEqual(audit["verified_close"]["volume"], batch[i]["volume"])
        self.assertEqual(self.instrument.history.call_count, 2)
        self.instrument.history.assert_called_with(
            period="18mo",interval="1d",auto_adjust=True,repair=False,timeout=10)

    def test_mapping_metadata_preserves_exact_close_recovery_and_identity_veto(self):
        meta=UserDict(self.instrument.get_history_metadata.return_value)
        self.instrument.get_history_metadata.return_value=meta
        recovered,_=self.recheck()
        self.assertIsNotNone(recovered)
        self.assertTrue(scanner.evaluable_recheck(recovered,self.today))
        meta["symbol"]="OTHER"
        self.assertIsNone(self.recheck()[0])

    def test_adjusted_pence_not_interchangeable_with_pounds(self):
        self.instrument.get_history_metadata.return_value["currency"] = "GBP"
        recovered, audit = self.recheck(currency="GBp")
        self.assertIsNone(recovered)
        self.assertEqual(audit["rejection_reason"], "partial_close_identity_type_or_currency_conflict")

    def test_wrong_ticker_cannot_repair(self):
        self.instrument.get_history_metadata.return_value["symbol"] = "TEST.L"
        self.assertIsNone(self.recheck()[0])

    def test_partial_price_with_open_above_high_is_not_requeried(self):
        # The PKE failure shape: a missing close and a contradictory bar.
        self.batch[-1].update(open=25.20, high=25.09, low=24.99, volume=182316)
        self.assertIsNone(self.recheck()[0])
        self.provider.Ticker.assert_not_called()

    def test_no_retry_for_missing_open_or_zero_volume_or_multiple_closes(self):
        for key, value in (("open",None), ("volume",0), ("volume",True)):
            batch = [dict(bar) for bar in self.batch]
            batch[-1][key] = value
            self.assertIsNone(self.recheck(batch=batch)[0])
        self.batch[-2].update(close=None,_close_is_missing=True)
        self.assertIsNone(self.recheck()[0])
        self.provider.Ticker.assert_not_called()

    def test_any_observed_affected_row_conflict_is_fatal(self):
        for field in ("open","low","high","volume"):
            with self.subTest(field=field):
                other = [dict(bar) for bar in self.complete]
                other[-1][field] += 0.01
                recovered, audit = self.recheck(replacement=other)
                self.assertIsNone(recovered)
                self.assertEqual(audit["rejection_reason"], "partial_close_observed_candle_conflict")

    def test_missing_session_or_source_close_cannot_be_inferred(self):
        self.assertIsNone(self.recheck(replacement=self.complete[:-1])[0])
        self.assertIsNone(self.recheck(replacement=self.batch)[0])

    def test_cannot_override_a_conflict_elsewhere_or_add_a_session(self):
        other = [dict(bar) for bar in self.complete]
        other[-2]["volume"] += 1
        self.assertIsNone(self.recheck(replacement=other)[0])
        additional = {**self.complete[-1], "date":"2026-11-11"}
        recovered, audit = self.recheck(replacement=[*self.complete, additional])
        self.assertIsNone(recovered)
        self.assertNotIn("verified", audit)
        self.assertEqual(audit["rejection_reason"], "partial_close_session_sequence_conflict")

    def test_provider_specific_transport_error_is_local_to_ticker(self):
        class ProviderTransportError(Exception):
            pass

        self.instrument.history.side_effect = ProviderTransportError
        recovered, audit = self.recheck()
        self.assertIsNone(recovered)
        self.assertEqual(audit["rejection_reason"],
                         "partial_close_provider_exception_ProviderTransportError")
        self.instrument.get_history_metadata.assert_not_called()

    def test_yahoo_flat_and_multi_index_frames_preserve_open_for_recovery(self):
        try:
            import pandas as pd
        except ImportError:
            self.skipTest("pandas unavailable in standalone test environment")
        source = pd.DataFrame(
            {"Open": [24.99], "High":[25.09], "Low":[24.98],
             "Close":[float("nan")], "Volume":[182316.0]},
            index=pd.DatetimeIndex(["2026-11-11"]),
        )
        other = source.assign(Open=30.0)
        grouped = pd.concat({"TEST": source, "OTHER": other}, axis=1)
        for dataframe in (source, grouped, grouped.swaplevel(axis=1)):
            with self.subTest(columns=dataframe.columns):
                exact = scanner.single_ticker_ohlcv_frame(dataframe, "TEST")
                bars = scanner.dataframe_bars(exact, include_open=True)
                self.assertEqual(bars[0]["open"], 24.99)
                self.assertEqual(bars[0]["volume"], 182316.0)
                self.assertIsNone(bars[0]["close"])
                self.assertEqual(scanner.isolated_missing_close_index(bars), 0)

        # Non-price values the ordinary normalizer maps to None must not be
        # converted into a repairable missing quote.
        for invalid in (True, "NaN", "invalid", float("inf")):
            malformed = source.assign(Close=invalid)
            bars = scanner.dataframe_bars(malformed,include_open=True)
            self.assertIsNone(bars[0]["close"])
            self.assertIsNone(scanner.isolated_missing_close_index(bars))
