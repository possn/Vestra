from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

if "yfinance" not in sys.modules:
    yf_stub = types.ModuleType("yfinance")
    yf_stub.download = lambda *args, **kwargs: None
    sys.modules["yfinance"] = yf_stub

if "requests" not in sys.modules:
    requests_stub = types.ModuleType("requests")
    requests_stub.get = lambda *args, **kwargs: None
    sys.modules["requests"] = requests_stub

import insider_prices


class PriceHistoryIdentityTests(unittest.TestCase):
    def test_crypto_internal_symbol_maps_to_yahoo_usd_pair(self):
        self.assertEqual(insider_prices._history_symbol("BTC.CC"), "BTC-USD")
        self.assertEqual(insider_prices._history_symbol("ETH.CC"), "ETH-USD")

    def test_official_successor_is_used_only_for_retrieval(self):
        self.assertEqual(insider_prices._history_symbol("BITF"), "KEEL")
        self.assertEqual(insider_prices._history_symbol("IINN"), "QTEX")
        self.assertEqual(insider_prices._history_symbol("MSFT"), "MSFT")

    def test_batch_results_are_mapped_back_to_canonical_ticker(self):
        original_batch = insider_prices._download_batch
        original_direct = insider_prices._download_direct
        calls = []
        try:
            def fake_batch(batch):
                calls.extend(batch)
                return {symbol: [{"date": "2026-09-01", "close": 1.0}, {"date": "2026-09-02", "close": 2.0}] for symbol in batch}

            insider_prices._download_batch = fake_batch
            insider_prices._download_direct = lambda ticker: []
            result = insider_prices.fetch_many(["BTC.CC", "BITF", "MSFT"], workers=1, batch_size=10)
        finally:
            insider_prices._download_batch = original_batch
            insider_prices._download_direct = original_direct

        self.assertEqual(set(calls), {"BTC-USD", "KEEL", "MSFT"})
        self.assertEqual(set(result), {"BTC.CC", "BITF", "MSFT"})
        self.assertEqual(result["BTC.CC"][-1]["close"], 2.0)
        self.assertEqual(result["BITF"][-1]["close"], 2.0)

    def test_compact_daily_returns_use_trading_session_windows(self):
        closes = [100.0 + i for i in range(61)]
        out = insider_prices._compact_daily_returns(closes)
        self.assertAlmostEqual(out["market_return_5d_pct"], round((160.0 / 155.0 - 1.0) * 100.0, 4))
        self.assertAlmostEqual(out["market_return_20d_pct"], round((160.0 / 140.0 - 1.0) * 100.0, 4))
        self.assertAlmostEqual(out["market_return_60d_pct"], 60.0)

    def test_activity_uses_only_complete_exact_dated_volume(self):
        import pandas as pd

        index = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=25)
        closes = pd.Series(7.5, index=index)
        volumes = pd.Series(0, index=index)
        expected = "market_return_20d_activity"
        self.assertEqual(insider_prices._dated_daily_returns(closes, volumes)[expected],
                         "zero_reported_volume")
        active = volumes.copy()
        active.iloc[-7] = 100
        self.assertEqual(insider_prices._dated_daily_returns(closes, active)[expected],
                         "positive_reported_volume")
        # A missing volume, a duplicated or shifted activity date, or a gap
        # inside the close sample all abstain, rather than fabricating zero.
        self.assertNotIn(expected, insider_prices._dated_daily_returns(closes, active.iloc[:-1]))
        self.assertNotIn(expected, insider_prices._dated_daily_returns(closes, volumes.shift(1, freq="D")))
        self.assertNotIn(expected, insider_prices._dated_daily_returns(
            closes, pd.concat([volumes, volumes.iloc[-1:]])))
        gapped = closes.copy()
        gapped.iloc[-7] = None
        self.assertNotIn(expected, insider_prices._dated_daily_returns(gapped, volumes))
        self.assertIsNone(insider_prices._activity_20d([7.5] * 21, [False] * 21))
        self.assertIsNone(insider_prices._activity_20d([1.0] * 20 + [True], [0] * 21))

    def test_existing_yahoo_batch_layouts_retain_activity_without_an_extra_request(self):
        import pandas as pd

        index = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=25)
        frame = pd.DataFrame({"Close": [7.5] * 25, "Volume": [0] * 25}, index=index)
        for feed in (frame, pd.concat({"XYZ": frame}, axis=1),
                     pd.concat({"XYZ": frame}, axis=1).swaplevel(axis=1)):
            with self.subTest(feed=feed.columns):
                # Other suites may install a ticker-only yfinance stub.
                # This test owns its independent batch provider in all test orders.
                download = Mock(return_value=feed)
                with patch.object(insider_prices, "yf", types.SimpleNamespace(download=download)):
                    actual = insider_prices._download_daily_return_batch(["XYZ"])
                download.assert_called_once()
                self.assertEqual(actual["XYZ"]["market_return_20d_activity"], "zero_reported_volume")
                self.assertEqual(actual["XYZ"]["market_return_20d_pct"], 0)

    def test_existing_yahoo_chart_reads_volumes_from_the_exact_return_window(self):
        from datetime import datetime, timedelta, timezone

        day = datetime.now(timezone.utc).replace(hour=12)
        dates = sorted(day - timedelta(days=i) for i in range(35)
                       if (day - timedelta(days=i)).weekday() < 5)
        q = {"close": [7.5] * len(dates), "volume": [0] * len(dates)}
        payload = {"chart": {"result": [{"timestamp": [int(v.timestamp()) for v in dates],
            "meta": {"exchangeTimezoneName": "UTC"}, "indicators": {"quote": [q]}}]}}
        resp = types.SimpleNamespace(status_code=200, json=lambda: payload)
        with patch.object(insider_prices.requests, "get", return_value=resp) as get:
            exact = insider_prices._download_direct_daily_returns("XYZ")
            get.assert_called_once()
            self.assertEqual(exact["market_return_20d_activity"], "zero_reported_volume")
            q["volume"][-2] = None
            self.assertNotIn("market_return_20d_activity", insider_prices._download_direct_daily_returns("XYZ"))
            q["volume"][-2] = 50
            self.assertEqual(insider_prices._download_direct_daily_returns("XYZ")[
                "market_return_20d_activity"], "positive_reported_volume")

    def test_explicit_zero_activity_blocks_fresh_opportunity_timing_despite_stale_score(self):
        import datetime as dt
        from test_opportunity_market_context_caps import load_ranker, strong_row

        mod = load_ranker()
        controls = strong_row(
            opportunity_score=87.5, opportunity_eligible=True, opportunity_featured=True,
            opportunity_timing_score=88,
            market_return_asof_date=dt.datetime.now(dt.timezone.utc).date().isoformat(),
            market_return_5d_pct=0.0, market_return_20d_pct=0.0, market_return_60d_pct=0.0,
        )
        self.assertTrue(mod.assess(controls)["opportunity_eligible"])
        self.assertTrue(mod.assess({**controls, "market_return_20d_activity": "positive_reported_volume"})
                        ["opportunity_eligible"])
        zero = mod.assess({**controls, "market_return_20d_activity": "zero_reported_volume"})
        self.assertIsNone(zero["opportunity_timing_score"])
        self.assertIsNone(zero["opportunity_score"])
        self.assertFalse(zero["opportunity_eligible"])
        self.assertFalse(zero["opportunity_featured"])
        self.assertIn("Sem volume negociado reportado", zero["opportunity_suppressed_reason"])

    def test_daily_return_results_map_back_to_canonical_ticker(self):
        original_batch = insider_prices._download_daily_return_batch
        original_direct = insider_prices._download_direct_daily_returns
        calls = []
        try:
            def fake_batch(batch):
                calls.extend(batch)
                return {symbol: {"market_return_5d_pct": 1.25} for symbol in batch}

            insider_prices._download_daily_return_batch = fake_batch
            insider_prices._download_direct_daily_returns = lambda ticker: {}
            result = insider_prices.fetch_daily_returns(["BTC.CC", "BITF", "MSFT"], workers=1, batch_size=10)
        finally:
            insider_prices._download_daily_return_batch = original_batch
            insider_prices._download_direct_daily_returns = original_direct

        self.assertEqual(set(calls), {"BTC-USD", "KEEL", "MSFT"})
        self.assertEqual(result["BTC.CC"]["market_return_5d_pct"], 1.25)
        self.assertEqual(result["BITF"]["market_return_5d_pct"], 1.25)

    def test_direct_fallback_uses_retrieval_symbol_but_canonical_output_key(self):
        original_batch = insider_prices._download_batch
        original_direct = insider_prices._download_direct
        direct_calls = []
        try:
            insider_prices._download_batch = lambda batch: {symbol: [] for symbol in batch}

            def fake_direct(symbol):
                direct_calls.append(symbol)
                return [{"date": "2026-09-01", "close": 3.0}, {"date": "2026-09-02", "close": 4.0}]

            insider_prices._download_direct = fake_direct
            result = insider_prices.fetch_many(["ETH.CC"], workers=1, batch_size=10)
        finally:
            insider_prices._download_batch = original_batch
            insider_prices._download_direct = original_direct

        self.assertEqual(direct_calls, ["ETH-USD"])
        self.assertIn("ETH.CC", result)
        self.assertEqual(result["ETH.CC"][-1]["close"], 4.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
