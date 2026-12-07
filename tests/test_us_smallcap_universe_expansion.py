"""The discovery universe is not the verified OHLCV/signal population."""
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
# Discovery tests do not need network clients or provider installations.
for module in ("pandas", "requests", "yfinance"):
    if module not in sys.modules:
        try:
            __import__(module)
        except ImportError:
            sys.modules[module] = types.ModuleType(module)
import importlib.util
# Other test modules replace sys.modules["universe"] with lightweight stubs;
# load the real module from its file so this suite is independent of test order.
_spec = importlib.util.spec_from_file_location(
    "universe_real_for_smallcap_tests",
    Path(__file__).resolve().parents[1] / "scripts" / "universe.py")
universe = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = universe  # dataclasses resolve their module by name
_spec.loader.exec_module(universe)


class SmallcapUniverseExpansionTests(unittest.TestCase):
    def test_smallcap_discovery_does_not_depend_on_intraday_volume(self):
        calls = []
        def query(op, args):
            return (op, args)
        def screen(q, **kwargs):
            calls.append(q)
            return {"quotes": [{"symbol": "AAA"}]}
        with patch.object(universe.yf, "EquityQuery", side_effect=query, create=True), \
             patch.object(universe.yf, "screen", side_effect=screen, create=True):
            universe._us_cap_range_screener(50_000_000, 150_000_000, 100)
            universe._us_cap_range_screener(2_000_000_000, 750_000_000_000, 100, sort_desc=True)
        self.assertNotIn(("gt", ["dayvolume", 100_000]), calls[0][1])
        self.assertIn(("gt", ["dayvolume", 100_000]), calls[1][1])

    def test_four_cap_bands_prevent_global_first_500_truncation(self):
        calls = []

        def screen(low, high, limit, sort_desc=False):
            calls.append((low, high, limit))
            return [f"B{len(calls)}_{i}" for i in range(600)]

        with patch.object(universe, "_us_cap_range_screener", side_effect=screen):
            symbols = universe.us_small_micro_cap()
        self.assertEqual(len(calls), 4)
        self.assertEqual(len(symbols), 2400)
        self.assertEqual(len(symbols), len(set(symbols)))
        self.assertEqual(calls[0][:2], (50_000_000, 150_000_000))
        self.assertEqual(calls[-1][:2], (900_000_000, 2_000_000_000))

    def test_overlap_is_deduplicated_and_budget_respected(self):
        with patch.object(universe, "_us_cap_range_screener", return_value=["AAA", "BBB"]):
            self.assertEqual(universe.us_small_micro_cap(), ["AAA", "BBB"])
        with patch.object(universe, "_us_cap_range_screener", return_value=["AAA", "BBB", "CCC"]):
            self.assertEqual(universe.us_small_micro_cap(2), ["AAA", "BBB"])

    def test_invalid_budget_is_rejected(self):
        for value in (-1, 1.5, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                universe.us_small_micro_cap(value)


if __name__ == "__main__":
    unittest.main()
