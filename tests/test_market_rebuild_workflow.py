from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "update-market-data.yml"


class MarketRebuildWorkflowTests(unittest.TestCase):
    def test_market_and_earnings_publishers_queue_without_replacing_each_other(self):
        for name in (
            "update-market-data.yml",
            "rebuild-market-startup.yml",
            "refresh-weekly-earnings.yml",
        ):
            with self.subTest(workflow=name):
                source = WORKFLOW.with_name(name).read_text(encoding="utf-8")
                self.assertIn(
                    "\nconcurrency:\n  group: market-data-publish\n"
                    "  queue: max\n  cancel-in-progress: false\n",
                    source,
                )
                self.assertRegex(
                    source,
                    r"(?m)^        uses: actions/checkout@[^\n]+\n"
                    r"        with:\n          ref: main\n",
                )
                self.assertIn("bash scripts/publish_with_retry.sh origin main", source)

    def test_canonical_rebuild_is_bounded(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("timeout-minutes: 45", source)
        expected = {
            'FINSCANNER_FUNDAMENTALS_PORTFOLIO_REFRESH: "140"',
            'FINSCANNER_FUNDAMENTALS_NONPRIORITY_REFRESH: "180"',
            'FINSCANNER_ESEF_NONPRIORITY_REFRESH: "60"',
            'FINSCANNER_GAP_REFRESH: "80"',
            'FINSCANNER_QUARTERLY_GAP_REFRESH: "80"',
            'FINSCANNER_ANALYST_PRIORITY_REFRESH: "100"',
            'FINSCANNER_ANALYST_NONPRIORITY_REFRESH: "80"',
            'FINSCANNER_CAPITAL_RISK_PRIORITY_REFRESH: "80"',
            'FINSCANNER_CAPITAL_RISK_NONPRIORITY_REFRESH: "30"',
        }
        for item in expected:
            self.assertIn(item, source)

    def test_canonical_rebuild_materializes_rotation_before_startup_payloads(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("run: python postprocess_market.py", source)
        self.assertIn("run: python build_market_shards.py", source)
        self.assertLess(
            source.index("run: python postprocess_market.py"),
            source.index("run: python build_market_shards.py"),
        )
        self.assertIn(".github/triggers/market-data-rebuild.txt", source)

    def test_fast_startup_rebuild_keeps_official_trigger_wired(self):
        startup = (ROOT / ".github" / "workflows" / "rebuild-market-startup.yml").read_text(encoding="utf-8")
        self.assertIn(".github/triggers/market-startup-rebuild.txt", startup)
        self.assertIn("scripts/build_market_shards.py", startup)
        self.assertIn("python rotation_coverage_audit.py", startup)

    def test_production_preflight_compiles_current_runtime_layers(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        required = (
            "scripts/run_market_pipeline.py",
            "scripts/yahoo_rate_limit.py",
            "scripts/yahoo_retry_hygiene.py",
            "scripts/sec_archives_enrich.py",
            "scripts/sec_archives_runtime.py",
            "scripts/sec_worker_fallback.py",
            "scripts/insider_prices.py",
        )
        for path in required:
            self.assertIn(path, source, path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
