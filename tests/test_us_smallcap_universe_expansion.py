"""The discovery universe is not the verified OHLCV/signal population."""
import sys
import types
import unittest
from datetime import date, timedelta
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

        def screen(low, high, limit, **kwargs):
            calls.append((low, high, limit))
            return [f"B{len(calls)}_{i}" for i in range(min(limit, 600))]

        with patch.object(universe, "_us_cap_range_screener", side_effect=screen):
            symbols = universe.us_small_micro_cap()
        self.assertEqual(len(calls), 4)
        self.assertEqual(len(symbols), 2300)
        self.assertEqual(len(symbols), len(set(symbols)))
        self.assertEqual(calls[0][:2], (50_000_000, 150_000_000))
        self.assertEqual(calls[-1][:2], (900_000_000, 2_000_000_000))

    def test_saturated_bands_still_sample_upper_band_with_eleven_calls(self):
        calls = []
        def screen(query, **kwargs):
            low = query[1][1][1][1]
            offset = kwargs["offset"]
            calls.append((low, offset))
            return {"total": 1400,
                    "quotes": [{"symbol": f"{low}:{i}"} for i in range(offset, offset+250)]}

        baseline = date(2026, 12, 9)
        for day in (baseline + timedelta(days=i) for i in range(4)):
            calls.clear()
            with patch.object(universe.yf, "EquityQuery", side_effect=lambda op, args: (op, args), create=True), \
                 patch.object(universe.yf, "screen", side_effect=screen, create=True):
                out = universe.us_small_micro_cap(as_of=day)
            self.assertEqual(len(calls), 11)
            self.assertEqual(len(out), 2500)
            for low in (50_000_000, 150_000_000, 400_000_000, 900_000_000):
                offsets = [offset for band, offset in calls if band == low]
                self.assertIn(0, offsets)
                self.assertIn(1150, offsets)
                if len(offsets) == 3:
                    self.assertIn(575, offsets)
                self.assertGreaterEqual(sum(t.startswith(f"{low}:") for t in out), 500)

    def test_prior_identity_needs_current_membership_and_new_names_have_capacity(self):
        prior = {f"B{band}_{i}" for band in range(4) for i in range(10)} | {"STALE_ONLY"}
        def screen(low, high, limit, **kwargs):
            band = (50_000_000, 150_000_000, 400_000_000, 900_000_000).index(low)
            return [f"B{band}_{i}" for i in range(limit - 1)] + [f"NEW_{band}"]
        with patch.object(universe, "_us_cap_range_screener", side_effect=screen):
            out = universe.us_small_micro_cap(limit=6, prior_observed=prior)
        self.assertEqual(len(out), 6)
        self.assertNotIn("STALE_ONLY", out)
        self.assertEqual(sum(name.startswith("NEW_") for name in out), 1)
        self.assertEqual(sum(name in prior for name in out), 5)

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
