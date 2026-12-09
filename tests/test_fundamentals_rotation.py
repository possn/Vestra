import ast
import datetime
import math
import logging
from types import SimpleNamespace
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
# Rotation budget is deterministic; this file intentionally avoids network access.
RUN_PATH = ROOT / "scripts" / "run.py"


def load_selector():
    source = RUN_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_select_nonpriority_refresh")
    module = ast.Module(body=[fn], type_ignores=[])
    ns = {"datetime": datetime, "math": math}
    exec(compile(ast.fix_missing_locations(module), str(RUN_PATH), "exec"), ns)
    return ns["_select_nonpriority_refresh"]


def load_continuity_helpers():
    tree = ast.parse(RUN_PATH.read_text(encoding="utf-8"))
    names = {"_published_us_smallcap_roster", "_fresh_smallcap_continuity_matches",
             "_validate_published_smallcap_continuity"}
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    ns = {"math": math, "log": logging.getLogger("test-smallcap-continuity")}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(RUN_PATH), "exec"), ns)
    return ns


class SmallCapRosterContinuityTests(unittest.TestCase):
    def setUp(self):
        self.helpers = load_continuity_helpers()

    def test_expanding_source_does_not_hide_loss_of_published_names(self):
        prior = {f"P{i}": {"quote_type": "EQUITY", "currency": "USD", "market_cap": 500_000_000}
                 for i in range(814)}
        roster = self.helpers["_published_us_smallcap_roster"](prior)
        kept = {f"P{i}" for i in range(367)}
        substitutions = {f"N{i}" for i in range(2812)}
        rows = [{"ticker": symbol, "quote_type": "EQUITY", "market_cap": 550_000_000}
                for symbol in kept | substitutions]
        with self.assertRaisesRegex(RuntimeError, "447/814"):
            self.helpers["_validate_published_smallcap_continuity"](roster, kept | substitutions, rows)

    def test_cap_migration_is_not_loss_but_catalogue_shell_is(self):
        validate = self.helpers["_validate_published_smallcap_continuity"]
        roster = {f"P{i}" for i in range(400)}
        rows = [{"ticker": symbol, "quote_type": "EQUITY", "market_cap": 3_000_000_000}
                for symbol in roster]
        validate(roster, roster, rows)
        for row in rows[:121]:
            row["market_cap"] = None
        with self.assertRaisesRegex(RuntimeError, "121/400"):
            validate(roster, roster, rows)

    def test_recovery_requires_fresh_matching_usd_equity_and_no_successor(self):
        matches = self.helpers["_fresh_smallcap_continuity_matches"]
        common = dict(ticker="ABC", name="Example Corporation", error=None,
                      retrieval_ticker=None, quote_type="EQUITY", currency="USD",
                      market_cap_quote_currency="USD", market_cap_source="yahoo_info_marketCap",
                      market_cap=450_000_000, current_price=5.0)
        prior = {"ABC": {"name": "example  corporation"}}
        accepted = SimpleNamespace(**common)
        self.assertEqual(matches([accepted], prior), {"ABC": accepted})
        for rejected in ({"currency": "CAD"}, {"market_cap_quote_currency": None},
                         {"name": "Replacement Company"}, {"retrieval_ticker": "NEW"},
                         {"quote_type": "ETF"}, {"current_price": None}, {"error": "throttle"},
                         {"market_cap_source": None}, {"market_cap": float("nan")}):
            with self.subTest(rejected=rejected):
                self.assertEqual(matches([SimpleNamespace(**(common | rejected))], prior), {})


class FundamentalsRotationTests(unittest.TestCase):
    def test_source_contraction_blocks_destructive_rebuild(self):
        tree = ast.parse(RUN_PATH.read_text(encoding="utf-8"))
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name == "_validate_us_universe_continuity")
        ns = {}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), str(RUN_PATH), "exec"), ns)
        validate = ns["_validate_us_universe_continuity"]
        with self.assertRaisesRegex(RuntimeError, "contracted"):
            validate({"US": 2580}, {"US": list(range(1171))})
        validate({"US": 2580}, {"US": list(range(2533))})
        validate({}, {"US": []})

    def test_unenriched_names_rotate_instead_of_repeating_first_alphabetical_slice(self):
        select = load_selector()
        names = list("ABCDEFGHIJ")
        one = select(names, {}, 3, today=datetime.date(2026, 12, 6))
        two = select(names, {}, 3, today=datetime.date(2026, 12, 7))
        self.assertEqual(len(one), 3)
        self.assertEqual(len(two), 3)
        self.assertFalse(set(one) & set(two))

    def test_stale_recovery_shadow_only_prioritizes_fresh_observed_price_context(self):
        select=load_selector()
        today=datetime.date(2026,11,13)
        def row(last="2026-11-09",r4=4,r12=8,near=6):
            return {"pipeline_status":"equity_carried_forward_rotating",
                    "recovery_label":"Dados fundamentais não atualizados",
                    "recovery_observed_last_session":last,
                    "recovery_return_4w_pct":r4,"recovery_return_12w_pct":r12,
                    "low52_above_low_pct":near}
        tickers=["A","B","C","D","E"]
        previous={"A":row(near=4),"B":row(near=2),
                  "C":row(last="2026-10-20"),"D":row(r4=-2),
                  "E":{"pipeline_status":"ok"}}
        chosen=select(tickers,previous,3,today=today,shadow_priority_slots=2)
        self.assertEqual(chosen[:2],["B","A"])
        self.assertEqual(len(chosen),3)

    def test_shadow_budget_never_promotes_a_stale_classification(self):
        source=RUN_PATH.read_text(encoding="utf-8")
        self.assertIn('shadow_priority_slots=min(24, portfolio_budget//6)',source)
        self.assertIn('shadow_priority_slots=min(30, nonpriority_budget//6)',source)
        self.assertIn('row.get("recovery_label")!="Dados fundamentais não atualizados"',source)

    def test_near_low_unknown_capital_risk_gets_bounded_refresh_not_promotion(self):
        select = load_selector()
        today = datetime.date(2026, 11, 29)
        tickers = ["A", "B", "C", "D", "E", "F", "G", "H", "I"]
        base = {"quote_type": "EQUITY", "pipeline_status": "ok",
                "low52_observed_last_session": "2026-11-27",
                "low52_above_low_pct": 2, "capital_structure_risk": "unknown"}
        previous = {t: {"pipeline_status": "ok"} for t in tickers}
        previous.update(A=dict(base), B=dict(base, capital_structure_risk="clear"),
                        C=dict(base, low52_observed_last_session="2026-10-01"),
                        D=dict(base, quote_type="ETF"))
        before = dict(previous["A"])
        chosen = select(tickers, previous, 6, today=today, shadow_priority_slots=1)
        self.assertEqual(chosen[0], "A")
        self.assertEqual(len(chosen), 6)
        self.assertEqual(len(set(chosen)), 6)
        self.assertEqual(previous["A"], before)

    def test_full_low52_zone_gets_bounded_refresh(self):
        select = load_selector()
        today = datetime.date(2026, 11, 29)
        tickers = list("ABCDEFGHI")
        previous = {t: {"pipeline_status": "ok"} for t in tickers}
        base = {"quote_type": "EQUITY", "pipeline_status": "ok",
                "low52_observed_last_session": "2026-11-27",
                "capital_structure_risk": "unknown"}
        previous.update(A=dict(base, low52_above_low_pct=9.9),
                        B=dict(base, low52_above_low_pct=10.1),
                        C=dict(base, low52_above_low_pct=8,
                               low52_observed_last_session="2026-10-01"))
        self.assertEqual(select(tickers, previous, 6, today=today,
                                shadow_priority_slots=1)[0], "A")

    def test_missing_snapshots_are_refreshed_before_cached_rotation(self):
        select = load_selector()
        tickers = ["A", "B", "C", "D", "E"]
        previous = {
            "A": {"pipeline_status": "ok"},
            "B": {"pipeline_status": "equity_catalog_only"},
            "C": {"pipeline_status": "ok"},
            "D": {"pipeline_status": "ok"},
        }
        chosen = select(tickers, previous, 2, today=datetime.date(2026, 10, 3))
        self.assertEqual(chosen, ["B", "E"])

    def test_cached_universe_is_bounded_and_rotates_by_day(self):
        select = load_selector()
        tickers = [f"T{i}" for i in range(10)]
        previous = {t: {"pipeline_status": "ok"} for t in tickers}
        day1 = select(tickers, previous, 3, today=datetime.date(2026, 10, 3))
        day2 = select(tickers, previous, 3, today=datetime.date(2026, 10, 4))
        self.assertEqual(len(day1), 3)
        self.assertEqual(len(day2), 3)
        self.assertNotEqual(day1, day2)
        self.assertTrue(set(day1).issubset(tickers))
        self.assertTrue(set(day2).issubset(tickers))

    def test_pipeline_fetches_only_bounded_portfolio_and_nonpriority_slices(self):
        source = RUN_PATH.read_text(encoding="utf-8")
        self.assertIn('FINSCANNER_FUNDAMENTALS_PORTFOLIO_REFRESH", "140"', source)
        self.assertIn('FINSCANNER_FUNDAMENTALS_NONPRIORITY_REFRESH", "180"', source)
        self.assertIn("portfolio_refresh = _select_nonpriority_refresh(", source)
        self.assertIn("raw_portfolio = fetch_many(portfolio_refresh, workers_override=2, retries=1", source)
        self.assertIn("raw_remainder = fetch_many(remainder_refresh, retries=0)", source)
        self.assertNotIn("raw_portfolio = fetch_many(portfolio_remainder", source)
        self.assertNotIn("raw_remainder = fetch_many(remainder_tickers", source)

    def test_slow_enrichment_lanes_have_explicit_budgets_and_stage_timers(self):
        source = RUN_PATH.read_text(encoding="utf-8")
        self.assertIn('FINSCANNER_ESEF_NONPRIORITY_REFRESH", "60"', source)
        self.assertIn('FINSCANNER_GAP_REFRESH", "80"', source)
        self.assertIn('FINSCANNER_QUARTERLY_GAP_REFRESH", "80"', source)
        self.assertIn('PIPELINE_STAGE done %s elapsed=%.1fs', source)

    def test_carried_equities_receive_latest_price_history(self):
        source = RUN_PATH.read_text(encoding="utf-8")
        self.assertIn('carried["pipeline_status"] = "equity_carried_forward_rotating"', source)
        self.assertIn('_hist = insider_price_map.get(ticker) or carried.get("price_history_1y") or []', source)
        self.assertIn('carried["current_price"] = _hist[-1].get("close")', source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
