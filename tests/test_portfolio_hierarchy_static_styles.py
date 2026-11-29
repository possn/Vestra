from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding='utf-8')


class PortfolioHierarchyStaticStyleTests(unittest.TestCase):
    def test_hierarchy_preserves_structure_and_uses_static_stylesheet(self):
        js = read('vestra-portfolio-hierarchy.js')
        css = read('vestra-portfolio-hierarchy.css')
        sw = read('sw.js')

        for group in ("id:'decide'", "id:'optimize'", "id:'monitor'"):
            self.assertIn(group, js)
        # Preserve the simulation panel, but prohibit unsupported DOM-derived recommendations.
        self.assertIn('AVALIAÇÃO DA TROCA', js)
        self.assertIn('Simular antes de decidir', js)
        self.assertIn('data-ux455-simulate', js)
        self.assertNotIn('MELHOR MELHORIA DETETADA', js)
        self.assertNotIn('function parseAlternative', js)
        self.assertNotIn('b.delta??', js)
        self.assertIn('openScenario()', js)
        self.assertIn('vestra-portfolio-hierarchy.css?v=1.1', js)
        self.assertIn("link.rel='stylesheet'", js)
        self.assertNotIn("document.createElement('style')", js)
        self.assertNotIn('s.textContent=', js)
        self.assertNotIn('.ux454-nav-title', css)
        self.assertNotIn('.ux455-group-label', css)
        self.assertNotIn('function makeLabel', js)
        self.assertIn('function orderedCards(c)', js)
        self.assertIn('.ux455-swap-summary', css)
        self.assertIn('./vestra-portfolio-hierarchy.css', sw)
        self.assertIn('window.VestraPortfolioHierarchy', js)


if __name__ == '__main__':
    unittest.main(verbosity=2)
