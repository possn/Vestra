from pathlib import Path
import unittest
import subprocess
ROOT=Path(__file__).resolve().parents[1]
def read(p): return (ROOT/p).read_text(encoding="utf-8")
class DividendProjectionEngineTests(unittest.TestCase):
  def test_engine_owns_dividend_projection(self):
    e=read("app-financial-engine.js"); a=read("app.js")
    self.assertIn("function projectDividendScenarios",e)
    self.assertIn("projectDividendScenarios({",a)
    self.assertNotIn("const allData = scenarios.map(sc => {",a)
  def test_projection_preserves_year_zero_and_growth_contract(self):
    e=read("app-financial-engine.js")
    for token in ("grossArr.push(gross0)","netArr.push(net0)","curPortfolio * (yieldPct / 100)","contribution * 12"):
      self.assertIn(token,e)
  def test_projection_decimal_locales_gross_net_and_zero(self):
    subprocess.run(["node", "-e", """
      const assert = require('node:assert/strict');
      global.window = {};
      require('./app-financial-engine.js');
      const { projectDividendScenarios: project, parseDividendProjectionPercent: parse } = window.VestraFinancialEngine;
      assert.equal(parse('2.071'), 2.071);
      assert.equal(parse('2,071'), 2.071);
      assert.equal(parse('0'), 0);
      assert.equal(parse(''), null);
      assert.ok(Number.isNaN(parse('1.234,56')));
      const input = { portfolioValue: 10000, baseGross: 200, baseNet: 150,
        retentionRate: .28, portfolioGrowthPct: 0, monthlyContribution: 1000, years: 1,
        scenarios: [{ yield: parse('2.071') }] };
      const gross = project(input)[0];
      const net = project({ ...input, yieldBasis: 'net' })[0];
      assert.equal(gross.netArr[0], 150);
      assert.ok(Math.abs(gross.netArr[1] - 328.0464) < 1e-8);
      assert.ok(Math.abs(net.netArr[1] - 455.62) < 1e-8);
      assert.ok(Math.abs(project({ ...input, retentionRate: 0 })[0].netArr[1] - 455.62) < 1e-8);
    """], cwd=ROOT, check=True)
  def test_bundle_versions(self):
    i=read("index.html"); sw=read("sw.js")
    self.assertIn("app-financial-engine.js?v=1.2",i)
    self.assertIn("app.js?v=20260930v3",i)
    self.assertIn('const CACHE_NAME = "vestra-cache-',sw)
    self.assertIn("staleWhileRevalidate",sw)
    self.assertIn('./market-live-overlay.js',sw)
    self.assertIn('./market-opportunity-lenses.js',sw)
    self.assertIn('./mobile-ui-refresh.js',sw)
if __name__=="__main__": unittest.main(verbosity=2)
