from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding='utf-8')


class MarketEnhancementSplitTests(unittest.TestCase):

    def test_editorial_dossier_does_not_repeat_company_brief_in_header(self):
        s = read('market-company-brief.js')
        self.assertIn("const editorial=!!sh.querySelector('.market-dossier-shell .market-detail-head--editorial')", s)
        self.assertIn("if(editorial){node?.remove();return;}", s)
        self.assertIn("version:'2.2'", s)


    def test_hotfix_uses_canonical_modules_not_legacy_overlays(self):
        h = read('index.html')
        loader = read('market-static-universe.js')
        runtime_loader = read('market-runtime-loader.js')
        self.assertNotIn('market-hotfix.js', h)
        self.assertNotIn('market-enhancements.js', h)
        self.assertNotIn('vestra-ux-v452.js', h)
        for module in ('portfolio-collapsibles.js?v=1.7', 'portfolio-card-classifier.js?v=1.9'):
            self.assertIn(module, runtime_loader)
            self.assertNotIn(f'src="{module.split("?")[0]}', h)
        for module in ('market-metric-cleanup.js?v=1.2', 'market-company-brief.js?v=2.2'):
            self.assertIn(module, runtime_loader)
            self.assertNotIn(f'src="{module.split("?")[0]}', h)
        for module in (
            'portfolio-diagnostics.js?v=1.3',
            'vestra-ai-brief.js?v=1.2',
            'portfolio-dossier-routing.js?v=1.5',
        ):
            self.assertIn(module, loader)
        for direct in (
            'src="portfolio-diagnostics.js',
            'src="vestra-ai-brief.js',
            'src="portfolio-dossier-routing.js',
        ):
            self.assertNotIn(direct, h)

    def test_company_brief_reuses_market_runtime_and_keeps_copy_fallbacks(self):
        s = read('market-company-brief.js')
        self.assertIn('window.VestraMarket', s)
        self.assertIn('resolvePortfolioStock', s)
        self.assertNotIn("fetch('./data/stocks-index.json'", s)
        self.assertNotIn("fetch('./data/stocks.json'", s)
        for token in ('business_summary', 'longBusinessSummary', 'company_description', 'Empresa cotada acompanhada pelo universo Vestra.'):
            self.assertIn(token, s)
        self.assertIn('new MutationObserver', s)
        self.assertIn('requestAnimationFrame', s)
        self.assertIn('window.VestraMarketCompanyBrief', s)

    def test_metric_cleanup_preserves_invalid_multiple_rules(self):
        s = read('market-metric-cleanup.js')
        for label in ("'P/E'", "'Forward P/E'", "'EV/EBITDA'", "'PEG'"):
            self.assertIn(label, s)
        self.assertIn("if(!z||!/[0-9]/.test(z))return null", s)
        self.assertIn("x!=null&&x<=0&&v.textContent!=='—'", s)
        self.assertIn("v.textContent='—'", s)
        self.assertIn('window.VestraMarketMetricCleanup', s)

    def test_collapsibles_preserve_per_section_state_without_hidden_global_toolbar(self):
        s = read('portfolio-collapsibles.js')
        css = read('portfolio-collapsibles.css')
        self.assertIn("const COLLAPSE_KEY='vestra-market-collapse-v1'", s)
        self.assertIn('data-collapse-toggle', s)
        for token in ('data-collapse-all', 'Abrir tudo', 'Fechar tudo', 'market-collapse-toolbar'):
            self.assertNotIn(token, s)
        self.assertIn("portfolio-collapsibles.css?v=1.2", s)
        self.assertIn("link.rel='stylesheet'", s)
        self.assertNotIn("document.createElement('style')", s)
        self.assertNotIn('s.textContent=', s)
        self.assertIn('.market-collapse-toggle{', css)
        self.assertNotIn('.market-collapse-toolbar{', css)
        self.assertIn('window.VestraPortfolioCollapsibles', s)
        self.assertIn("version:'1.7'", s)

    def test_classifier_preserves_all_portfolio_kinds_hints_and_static_styles_without_hidden_shortcuts(self):
        s = read('portfolio-card-classifier.js')
        css = read('portfolio-card-classifier.css')
        for kind in ('research','priority','map','reinforce','review','overlap','swap','etfopt','scenario','target','history','risk','stress'):
            self.assertIn(f"kind:'{kind}'", s)
        self.assertNotIn('data-ux-jump', s)
        self.assertNotIn('jumpPortfolio', s)
        self.assertIn('Trocas inteligentes · compara alternativas sem assumir que vender é obrigatório.', s)
        self.assertIn('Sobreposição · mostra onde várias posições estão a comprar a mesma exposição.', s)
        self.assertIn("portfolio-card-classifier.css?v=1.1", s)
        self.assertIn("link.rel='stylesheet'", s)
        self.assertNotIn("document.createElement('style')", s)
        self.assertNotIn('s.textContent=', s)
        self.assertNotIn('.ux-portfolio-shortcuts{', css)
        self.assertIn('[data-ux-tone="violet"].is-collapsed', css)
        for token in ('TROCAS INTELIGENTES','DUPLICAÇÃO DE EXPOSIÇÃO','CAPITAL NOVO'):
            self.assertIn(token, s)
        for token in ('.ux-card-badge.is-purple','.ux-card-badge.is-amber','.ux-card-badge.is-green'):
            self.assertIn(token, css)
        self.assertIn('window.VestraPortfolioCardClassifier', s)
        self.assertIn("version:'1.9'", s)

    def test_portfolio_dossier_routing_delegates_navigation_exclusively(self):
        s = read('portfolio-dossier-routing.js')
        self.assertIn('window.VestraNavigation', s)
        self.assertIn('nav.openCompany', s)
        self.assertIn("origin:'portfolio'", s)
        self.assertNotIn('VestraMarketData?.hydrateTicker', s)
        self.assertNotIn('VestraMarket?.openTicker', s)
        self.assertNotIn('Promise.resolve(hydrate', s)

    def test_portfolio_sheet_navigation_uses_static_stylesheet(self):
        js = read('portfolio-sheet-navigation.js')
        css = read('portfolio-sheet-navigation.css')
        self.assertIn("portfolio-sheet-navigation.css?v=1.0", js)
        self.assertIn("link.rel='stylesheet'", js)
        self.assertNotIn("document.createElement('style')", js)
        self.assertNotIn('s.textContent=', js)
        self.assertIn('#marketSheet:not([hidden]) #marketSheetContent .market-detail-head [data-market-close]', css)

    def test_market_dossier_controls_use_static_stylesheet(self):
        js = read('market-dossier-controls.js')
        css = read('market-dossier-controls.css')
        self.assertIn("market-dossier-controls.css?v=1.4", js)
        self.assertIn("link.rel = 'stylesheet'", js)
        self.assertNotIn("document.createElement('style')", js)
        self.assertNotIn('style.textContent', js)
        self.assertIn('.market-detail-actions', css)
        self.assertIn('safe-area-inset-top', css)
        self.assertIn('safe-area-inset-right', css)

    def test_browser_e2e_covers_all_top_level_runtime_js_and_css(self):
        workflow = read('.github/workflows/browser-e2e.yml')
        self.assertRegex(workflow, r"(?m)^  pull_request: \{\}$")
        push = workflow.split("\n  push:", 1)[1].split("\npermissions:", 1)[0]
        self.assertIn("- '*.js'", push)
        self.assertIn("- '*.css'", push)
        self.assertNotIn("- 'portfolio*.js'", workflow)

    def test_service_worker_caches_all_canonical_modules(self):
        sw = read('sw.js')
        self.assertIn('const CACHE_NAME = "vestra-cache-', sw)
        self.assertIn('staleWhileRevalidate', sw)
        for module in ('./market-live-overlay.js', './market-company-brief.js', './market-metric-cleanup.js', './market-dossier-controls.css', './portfolio-collapsibles.js', './portfolio-collapsibles.css', './portfolio-sheet-navigation.css', './portfolio-card-classifier.js', './portfolio-card-classifier.css', './portfolio-diagnostics.js', './vestra-ai-brief.js', './portfolio-dossier-routing.js', './market-opportunity-lenses.js', './mobile-ui-refresh.js'):
            self.assertIn(module, sw)
        self.assertNotIn('./vestra-portfolio-focus.js', sw)
        self.assertNotIn('./vestra-portfolio-focus.css', sw)


if __name__ == '__main__':
    unittest.main(verbosity=2)
