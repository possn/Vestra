import importlib.util
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("prebreakout", ROOT/"scripts/refresh_prebreakout_scanner.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class Archive:
    """Dictionary-backed immutable slot files for a pure selector regression."""
    def __init__(self, path="", files=None):
        self.path = path
        self.files = {} if files is None else files

    def __truediv__(self, child):
        return Archive(f"{self.path}/{child}", self.files)

    def read_text(self, *, encoding):
        try:
            return json.dumps(self.files[self.path])
        except KeyError:
            raise FileNotFoundError(self.path)


def snapshot(stamp, rows, deferred=()):
    return {"schema": "vestra_prebreakout_v1", "generated_at": stamp,
            "research_observations": {"scope": "current_observed_slot_only", "captured_at": stamp, "rows": rows},
            "slot_selection_audit": {"stale_session_refresh": {"reallocations": [
                {"deferred_ticker": ticker} for ticker in deferred]}}}


def failed(ticker, reason="insufficient_daily_sessions"):
    return {"ticker": ticker, "evaluable": False, "first_rejection": reason}


def price(ticker, session):
    return {"ticker": ticker, "evaluable": True, "last_session": session}


class SameSessionRefreshTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 18, 14, tzinfo=timezone.utc)
        self.vintage = "2026-12-17T21:12:52+00:00"
        self.midnight = "2026-12-18T00:19:00+00:00"
        self.morning = "2026-12-18T08:22:30+00:00"
        self.verified = {t: datetime.fromisoformat(self.vintage) for t in
                         ["STALE", "FRESH", "WRONG", "ALREADY", "DUPLICATE"]}
        self.files = {
            "/2026/slots/2026-12-17-slot3.json": snapshot(self.vintage, [
                price("STALE", "2026-12-16"), price("FRESH", "2026-12-17"),
                price("WRONG", "2026-12-15"), price("ALREADY", "2026-12-16")]),
            "/2026/slots/2026-12-18-slot0.json": snapshot(self.midnight, [
                failed("FAIL"), failed("CONFLICT", "inconsistent_ohlc"), failed("NETWORK", "provider_error"),
                failed("ONCE"), failed("CHANGE"), failed("DEFERRED")]),
            "/2026/slots/2026-12-18-slot1.json": snapshot(self.morning, [
                failed("FAIL"), failed("CONFLICT", "inconsistent_ohlc"), failed("NETWORK", "provider_error"),
                failed("CHANGE", "inconsistent_ohlc"), failed("DEFERRED"), failed("ALREADY")], ("DEFERRED",))
        }
        self.previous = self.files["/2026/slots/2026-12-18-slot1.json"]

    def read(self):
        return mod.same_session_refresh_inputs(self.previous, self.now, self.verified, Archive(files=self.files))

    def test_exact_frozen_rows_and_stale_session_only(self):
        data = self.read()
        self.assertEqual(data["repeat_failures"], {"FAIL": "insufficient_daily_sessions", "CONFLICT": "inconsistent_ohlc"})
        self.assertEqual(set(data["stale_evaluable"]), {"STALE"})
        self.assertEqual(data["target_session"], "2026-12-17")

    def test_missing_or_unjoined_frozen_snapshot_disables_reallocation(self):
        self.files.pop("/2026/slots/2026-12-18-slot0.json")
        self.assertEqual(self.read()["repeat_failures"], {})
        self.assertEqual(self.read()["stale_evaluable"], {})

    def test_duplicate_identity_fails_closed(self):
        slot = self.files["/2026/slots/2026-12-18-slot0.json"]
        slot["research_observations"]["rows"].append(failed("FAIL"))
        self.assertEqual(self.read()["status"], "not_enough_frozen_same_day_evidence")

    def test_oversubscribed_same_lane_preserves_primary_pins_and_fixed_budget(self):
        bad = [f"FAIL{i:02}" for i in range(24)]
        incoming = [f"STALE{i:02}" for i in range(24)]
        selected = ["WATCH", "PRIORITY", "FIRST", "FRESH", "ALREADY", *bad]
        everyone = {t: 500_000_000 for t in [*selected, *incoming]}
        everyone["OTHER_LANE"] = 3_000_000_000
        inputs = {"status": "proof", "target_session": "2026-12-17",
                  "repeat_failures": {t: "inconsistent_ohlc" for t in [*bad, "WATCH", "PRIORITY"]},
                  "stale_evaluable": {t: self.now for t in ["ALREADY", "OTHER_LANE", *incoming]}}
        audit = {}
        mod.same_session_refresh_rotation(selected, ["ALREADY", "OTHER_LANE", *incoming],
                                          everyone, 1, {"PRIORITY"}, inputs, audit)
        self.assertEqual(selected[:5], ["WATCH", "PRIORITY", "FIRST", "FRESH", "ALREADY"])
        self.assertEqual(len(selected), 29)
        self.assertEqual(len(set(selected)), 29)
        self.assertEqual(len(audit["reallocations"]), mod.MAX_STALE_SESSION_REFRESH_SWAPS)
        self.assertNotIn("OTHER_LANE", selected)
        self.assertEqual({row["deferred_ticker"] for row in audit["reallocations"]}, set(bad[:16]))


if __name__ == "__main__":
    unittest.main()
