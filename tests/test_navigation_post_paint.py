from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "app.js").read_text(encoding="utf-8")


class NavigationPostPaintTests(unittest.TestCase):
    def test_visible_section_switch_stays_synchronous(self):
        view = APP.split("function setView(view) {", 1)[1].split(
            "\nfunction openModal(", 1
        )[0]
        self.assertLess(
            view.index('for (const s of _viewEls) s.toggleAttribute("hidden", s.dataset.view !== view);'),
            view.index("requestAnimationFrame(() => {"),
        )

    def test_dirty_view_render_yields_one_paint(self):
        start = APP.index("// Phase 2 (post-paint)")
        block = APP[start:start + 1400]
        raf = block.index("requestAnimationFrame(() => {")
        task = block.index("setTimeout(() => {")
        render = block.index("renderView(view, { force: false, sync: true });")
        self.assertLess(raf, task)
        self.assertLess(task, render)
        self.assertIn("if (currentView !== view) return;", block)

    def test_navigation_does_not_reintroduce_double_raf(self):
        start = APP.index("// Phase 2 (post-paint)")
        block = APP[start:start + 1400]
        self.assertEqual(block.count("requestAnimationFrame(() => {"), 1)

    def test_navigation_skips_noop_scroll_to_top(self):
        self.assertIn("if (Math.abs(Number(window.scrollY || 0)) <= 1) return;", APP)

    def test_passivebar_scroll_work_is_scoped_to_visible_views(self):
        start = APP.index('window.addEventListener("scroll", () => {')
        block = APP[start:start + 700]
        guard = block.index('if (currentView !== "dashboard" && currentView !== "assets") return;')
        mutate = block.index('document.body.classList.add("is-scrolling")')
        self.assertLess(guard, mutate)


if __name__ == "__main__":
    unittest.main(verbosity=2)
