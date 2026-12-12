from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding='utf-8')


class PortfolioHierarchyArchitectureTests(unittest.TestCase):
    def test_hotfix_uses_canonical_hierarchy_and_swap_lab(self):
        h=read('index.html')
        loader=read('market-static-universe.js')
        runtime_loader=read('market-runtime-loader.js')
        self.assertNotIn('market-hotfix.js', h)
        self.assertIn("portfolio-card-classifier.js?v=1.9", runtime_loader)
        self.assertNotIn('src="portfolio-card-classifier.js', h)
        for direct in (
            'src="vestra-portfolio-hierarchy.js',
            'src="vestra-swap-lab.js',
            'src="vestra-portfolio-ui.js',
            'src="portfolio-diagnostics.js',
            'src="portfolio-dossier-routing.js',
            'src="vestra-ai-brief.js',
        ):
            self.assertNotIn(direct, h)
        expected = (
            "vestra-swap-lab.js?v=1.2",
            "vestra-portfolio-ui.js?v=3.5",
            "portfolio-diagnostics.js?v=1.4",
            "portfolio-dossier-routing.js?v=1.5",
            "vestra-portfolio-hierarchy.js?v=2.4",
            "vestra-ai-brief.js?v=1.2",
        )
        for module in expected:
            self.assertIn(module, loader)
        for legacy in ('vestra-ux-v452.js','vestra-ux-v454.js','vestra-ux-v455.js','vestra-ux-v456.js','vestra-ux-v457.js','market-enhancements.js','vestra-portfolio-nav-fix-v464.js','vestra-portfolio-tabs-v479.js','vestra-portfolio-dossier-routing-v482.js'):
            self.assertNotIn(legacy, h)
            self.assertNotIn(legacy, loader)
        self.assertLess(runtime_loader.index('portfolio-collapsibles.js'), runtime_loader.index('portfolio-card-classifier.js'))
        positions = [loader.index(module) for module in expected]
        self.assertEqual(positions, sorted(positions))

    def test_portfolio_fit_card_is_classified_into_monitor(self):
        classifier=read('portfolio-card-classifier.js')
        ui=read('vestra-portfolio-ui.js')
        self.assertIn("{q:'Aderência desta carteira aos objetivos',kind:'target'", classifier)
        self.assertIn("monitor:{label:'Risco e exposição'", ui)
        self.assertIn("kinds:['target','history','risk','stress','inflation','overlap']", ui)
        self.assertIn("{q:'Evolução da carteira',kind:'history'", classifier)
        self.assertIn("{q:'Como reage a parte analisável?',kind:'stress'", classifier)
        self.assertIn("{q:'Como reage a parte classificável à inflação?',kind:'inflation'", classifier)
        self.assertIn("version:'1.9'", classifier)

    def test_monitor_cards_cannot_escape_explore_group(self):
        classifier=read('portfolio-card-classifier.js')
        ui=read('vestra-portfolio-ui.js')
        for token in (
            "{q:'Evolução da carteira',kind:'history'",
            "{q:'Como reage a parte analisável?',kind:'stress'",
            "{q:'Como reage a parte classificável à inflação?',kind:'inflation'",
        ):
            self.assertIn(token, classifier)
        self.assertIn("kinds:['target','history','risk','stress','inflation','overlap']", ui)
        self.assertIn("evolução da carteira", ui)
        self.assertIn("como reage a parte analisável", ui)
        self.assertIn("como reage a parte classificável à inflação", ui)
        self.assertIn("el.classList.toggle('vpu-hidden',!expanded||g!==active||(secondary&&!showSupport))", ui)

    def test_four_areas_keep_holdings_and_overlap_reachable(self):
        ui=read('vestra-portfolio-ui.js')
        for label in ('Prioridades','Posições','Risco e exposição','Otimização'):
            self.assertIn("label:'"+label+"'", ui)
        self.assertIn("tabs.hidden=false", ui)
        self.assertIn("c.dataset.vpuExpanded=active==='positions'?'0':'1'", ui)
        self.assertIn("if(/concentração e overlap/.test(x))return'monitor'", ui)
        self.assertIn(".market-portfolio-section", ui)

    def test_hierarchy_preserves_final_card_order_and_swap_hooks(self):
        s=read('vestra-portfolio-hierarchy.js')
        for token in (
            "['research','priority','reinforce','review']",
            "['swap','etfopt','scenario','rebalance','map','plan']",
            "['target','history','risk','stress','inflation','overlap']",
            'ux454-swap-head','ux454-overlap-head','ux455-swap-summary','ux455-overlap-note',
            "rebalance:'Redistribuir capital'","plan:'Plano multi-movimento'",
        ):
            self.assertIn(token, s)
        self.assertEqual(s.count('new MutationObserver'), 1)
        self.assertIn("const anchor=c.querySelector('.market-decision-center')", s)
        self.assertIn('function orderedCards(c)', s)
        self.assertNotIn('function makeLabel', s)
        self.assertNotIn("createElement('div');d.className='ux455-group-label'", s)
        self.assertIn("version:'2.4'", s)
        self.assertNotIn('VestraPortfolioFocus', s)

    def test_swap_lab_preserves_v456_contract_under_hierarchy_observer(self):
        s=read('vestra-swap-lab.js')
        for token in (
            "cmp('Score Vestra',n(a?.score),n(b?.score),true,3)",
            "cmp('timing',timing(a),timing(b),true,5)",
            "cmp('confiança',n(a?.confidence_score),n(b?.confidence_score),true,5)",
            "cmp('ROE',n(a?.roe),n(b?.roe),true,0.02)",
            "cmp('FCF yield',n(a?.free_cash_flow_yield_pct),n(b?.free_cash_flow_yield_pct),true,1)",
            "cmp('Forward P/E',n(a?.forward_pe),n(b?.forward_pe),false,2)",
            'ux456-swaplab','data-ux456-impact','window.VestraSwapLab','refresh:apply',
        ):
            self.assertIn(token, s)
        self.assertEqual(s.count('new MutationObserver'), 0)
        hierarchy=read('vestra-portfolio-hierarchy.js')
        self.assertEqual(hierarchy.count('new MutationObserver'), 1)
        self.assertIn('VestraSwapLab?.refresh?.()', hierarchy)

    def test_service_worker_caches_hierarchy_and_swap_lab(self):
        sw=read('sw.js')
        loader=read('market-static-universe.js')
        self.assertIn('const CACHE_NAME = "vestra-cache-', sw)
        self.assertIn('staleWhileRevalidate', sw)
        self.assertIn('./market-live-overlay.js', sw)
        self.assertIn('./portfolio-card-classifier.js', sw)
        self.assertIn('./vestra-portfolio-hierarchy.js', sw)
        self.assertIn('./vestra-swap-lab.js', sw)
        self.assertIn('./portfolio-collapsibles.js', sw)
        self.assertIn('./portfolio-diagnostics.js', sw)
        self.assertIn('./vestra-ai-brief.js', sw)
        self.assertIn('./portfolio-dossier-routing.js', sw)
        self.assertIn('./market-opportunity-lenses.js', sw)
        self.assertIn('./mobile-ui-refresh.js', sw)
        self.assertNotIn('./vestra-portfolio-focus.js', sw)
        self.assertNotIn('./vestra-portfolio-focus.css', sw)
        self.assertNotIn('vestra-portfolio-focus.js', loader)


if __name__ == '__main__':
    unittest.main(verbosity=2)
