"""An enlarged discovery universe must not flood unrelated dossier requests."""
import ast
from pathlib import Path
import unittest

RUN = (Path(__file__).resolve().parents[1] / 'scripts/run.py').read_text()
TREE = ast.parse(RUN)
TARGET = next(n for n in TREE.body if isinstance(n, ast.FunctionDef)
              and n.name == '_canonical_dossier_request_tickers')
NS = {}
exec(compile(ast.Module(body=[TARGET], type_ignores=[]), 'run.py', 'exec'), NS)
select = NS[TARGET.name]

class CanonicalDossierRosterTests(unittest.TestCase):
    def test_new_research_rows_do_not_trigger_dossier_calls(self):
        unseen = {f'RESEARCH{i}' for i in range(1957)}
        canonical = {'OLD', 'CARRIED', 'METADATA'}
        portfolio = {'LEARNED', 'PORTFOLIO'}
        curated = {'CURATED'}
        etfs = {'ETF', 'ETF_CATALOG'}
        universe = unseen | canonical | portfolio | curated | {'ETF', 'NEWLY_ENRICHED'}
        self.assertEqual(set(select(universe, canonical, {'NEWLY_ENRICHED'}, portfolio, curated, etfs)),
                         canonical | portfolio | curated | etfs | {'NEWLY_ENRICHED'})
        self.assertEqual(len(universe), 1965) # full discovery roster unchanged

    def test_absent_previous_rows_are_not_resurrected_except_etf_catalog(self):
        self.assertEqual(select(['A'], {'A','ABSENT'}, {'GONE'}, {'OLD_PORTFOLIO'}, {}, {'ETF'}),
                         ['A','ETF'])

    def test_canonical_price_and_news_share_roster_fundamentals_do_not(self):
        self.assertIn('remainder_tickers = [t for t in all_tickers if t not in portfolio_set]', RUN)
        self.assertIn('fetch_insider_prices(price_history_tickers)', RUN)
        self.assertIn('fetch_daily_returns(price_history_tickers, workers=2)', RUN)
        self.assertIn('"news", fetch_news_for_universe, price_history_tickers,', RUN)

if __name__ == '__main__':
    unittest.main()
