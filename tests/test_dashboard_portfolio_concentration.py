from pathlib import Path
import unittest
import subprocess

ROOT = Path(__file__).resolve().parents[1]
JS = (ROOT / "dashboard-portfolio-concentration.js").read_text(encoding="utf-8")
CSS = (ROOT / "dashboard-portfolio-concentration.css").read_text(encoding="utf-8")
LOADER = (ROOT / "market-static-universe.js").read_text(encoding="utf-8")
SW = (ROOT / "sw.js").read_text(encoding="utf-8")
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")


class DashboardPortfolioConcentrationTests(unittest.TestCase):
    def test_companion_is_reachable_and_offline_capable(self):
        self.assertIn("ensureDashboardPortfolioConcentration", LOADER)
        self.assertIn("dashboard-portfolio-concentration.js?v=2.5", LOADER)
        self.assertIn('"./dashboard-portfolio-concentration.js"', SW)
        self.assertIn('"./dashboard-portfolio-concentration.css"', SW)
        self.assertIn("version:'2.5'", JS)

    def test_explicit_non_market_classes_override_stale_quote_metadata(self):
        self.assertIn("function isExplicitNonMarketAsset", JS)
        self.assertIn("certificado", JS)
        self.assertIn("aforro", JS)
        self.assertIn("obrigac", JS)
        self.assertIn("if(!(assetValue(asset)>0)||isExplicitNonMarketAsset(asset)) return false;", JS)

    def test_concentration_is_market_sleeve_only_and_transparent(self):
        self.assertIn("function marketHoldings", JS)
        self.assertIn("filter(row=>isThemeEligibleAsset(row.asset))", JS)
        self.assertIn("Concentração dos ativos de mercado", JS)
        self.assertIn("Certificados de Aforro, depósitos, obrigações, PPR, imóveis e cripto", JS)
        self.assertIn("dos ativos de mercado", JS)

    def test_concentration_is_direct_and_transparent(self):
        self.assertIn("function concentrationSnapshot", JS)
        self.assertIn("const hhi=weighted.reduce", JS)
        self.assertIn("1/hhi", JS)
        self.assertIn("Top 3", JS)
        self.assertIn("A percentagem principal mede apenas ações, ETFs e fundos de mercado", JS)

    def test_etf_lookthrough_uses_only_observed_holdings_and_keeps_residual(self):
        self.assertIn("function buildLookthrough", JS)
        self.assertIn("top_holdings", JS)
        self.assertIn("holdingPercent", JS)
        self.assertIn("etf-residual", JS)
        self.assertIn("unknown-etf", JS)
        self.assertIn("A parte por identificar não entra no ranking.", JS)
        self.assertIn("sem dupla contagem", JS)
        self.assertIn("VestraMarketData?.hydrateTicker", JS)
        self.assertIn("function hydrationCandidates", JS)
        self.assertIn("slice(0,24)", JS)
        self.assertIn("i+=6", JS)
        self.assertIn("requestIdleCallback", JS)
        self.assertEqual(JS.count("buildLookthrough(marketAssets,details)"), 2)
        self.assertNotIn("buildLookthrough(assets,details)", JS)
        self.assertNotIn("fund_theme", JS)

    def test_etf_concentration_runtime_and_rendered_card(self):
        subprocess.run(["node", str(ROOT / "tests/runtime_dashboard_concentration_contract.js")], check=True)

    def test_methodology_is_progressively_disclosed(self):
        self.assertIn("dpc-method", JS)
        self.assertIn("Como calculamos", JS)
        self.assertIn("concentrationMethodOpen:false", JS)
        self.assertIn("themeMethodOpen:false", JS)
        self.assertIn('data-dpc-method="concentration"', JS)
        self.assertIn('data-dpc-method="theme"', JS)
        self.assertIn("addEventListener('toggle'", JS)
        self.assertIn("S.concentrationMethodOpen=!!details.open", JS)
        self.assertIn("S.themeMethodOpen=!!details.open", JS)
        self.assertIn(".dpc-method", CSS)
        self.assertIn("Mede apenas a fatia de mercado da carteira.", JS)
        self.assertIn("Ranking das exposições que realmente movem a carteira.", JS)

    def test_concentration_rank_collapses_after_top_three(self):
        self.assertIn("holdingsExpanded:false", JS)
        self.assertIn("slice(0,S.holdingsExpanded?5:3)", JS)
        self.assertIn("Ver top 5", JS)
        self.assertIn("Mostrar top 3", JS)
        self.assertIn("data-dpc-holdings-toggle", JS)
        self.assertIn(".dpc-holdings-more", CSS)

    def test_concentration_copy_is_plain_language_and_modes_are_clear(self):
        self.assertIn("Concentração dos ativos de mercado", JS)
        self.assertIn("Top 3 posições", JS)
        self.assertIn("dpc-concentration-hero", JS)
        self.assertIn("holdingsRankMarkup", JS)
        self.assertIn(">Posições</button>", JS)
        self.assertIn(">Dentro dos ETFs</button>", JS)
        self.assertIn("posições iguais", JS)
        self.assertIn(".dpc-answer", CSS)

    def test_theme_exposure_is_primary_normalized_and_evidence_based(self):
        self.assertIn("const THEME_RULES", JS)
        self.assertIn("function primaryTheme", JS)
        self.assertIn("function buildThemeExposure", JS)
        self.assertIn("Não classificado", JS)
        self.assertIn("portfolioThemeExposureCard", JS)
        self.assertIn("isThemeEligibleAsset", JS)
        self.assertIn("assetThemeEvidence", JS)
        self.assertIn("marketShare", JS)
        self.assertIn("marketWeight", JS)
        self.assertIn("Ativos de mercado", JS)
        self.assertIn("isExplicitNonMarketAsset", JS)
        self.assertIn("EXPOSIÇÃO TEMÁTICA", JS)
        self.assertIn("IA & Robótica", JS)
        self.assertIn("Semicondutores", JS)
        self.assertIn("Matérias-primas", JS)
        self.assertNotIn('data-dpc-mode="themes"', JS)
        self.assertNotIn("themeWeights", JS)

    def test_selected_theme_survives_live_value_rerenders(self):
        self.assertIn("const observer=new MutationObserver(()=>{S.lookthrough=null;S.themes=null;S.details={};render();scheduleLookthrough();});", JS)
        self.assertNotIn("const observer=new MutationObserver(()=>{S.lookthrough=null;S.themes=null;S.details={};S.selectedTheme='';render();scheduleLookthrough();});", JS)

    def test_theme_evidence_keeps_contributor_provenance_and_drilldown(self):
        self.assertIn("contributors:new Map()", JS)
        self.assertIn("dpc-theme-rank-group", JS)
        self.assertIn("active?themeDetailMarkup(row):''", JS)
        self.assertIn('aria-expanded="${active?\'true\':\'false\'}"', JS)
        self.assertNotIn("${themeDetailMarkup(themes)}", JS)
        self.assertIn(".dpc-theme-detail--inline", CSS)
        self.assertIn("dpc-theme-rank", JS)
        self.assertIn("O QUE ESTÁS A VER.", JS)
        self.assertIn("data-dpc-theme", JS)
        self.assertIn("data-dpc-theme-close", JS)
        self.assertIn(".dpc-theme-detail", CSS)

    def test_theme_ranking_removes_duplicate_chip_list_and_collapses_after_five(self):
        self.assertIn("themeView:'top3'", JS)
        self.assertIn("S.themeView==='all'?classified.length:S.themeView==='top5'?5:3", JS)
        self.assertIn("Ver top 5", JS)
        self.assertIn("Ver todos os temas", JS)
        self.assertIn("Mostrar top 3", JS)
        self.assertIn("data-dpc-themes-toggle", JS)
        self.assertIn("TEMAS PRINCIPAIS", JS)
        self.assertIn(".dpc-theme-ranking", CSS)
        self.assertNotIn("dpc-theme-chip", JS)
        self.assertNotIn("VER O QUE COMPÕE CADA TEMA", JS)

    def test_theme_hydration_has_single_assignment_and_fail_soft_theme_rebuild(self):
        self.assertEqual(JS.count("S.details=details;"), 2)
        self.assertEqual(JS.count("S.themes=buildThemeExposure(assets,details"), 2)
        self.assertIn("}catch(_){", JS)
        self.assertIn("S.themes=buildThemeExposure(assets,details", JS)

    def test_theme_exposure_replaces_class_allocation_card(self):
        self.assertNotIn("function classAllocation", JS)
        self.assertNotIn("portfolioClassAllocationCard", JS)
        self.assertIn("Onde estão as tuas apostas de mercado?", JS)
        self.assertIn("dashboardDistributionCard", INDEX)
        self.assertIn('id="dashboardDistributionCard" hidden', INDEX)
        self.assertIn(".dpc-theme-bar", CSS)
        self.assertIn(".dpc-theme-stats", CSS)

    def test_assets_and_liabilities_do_not_share_analysis_cards(self):
        self.assertIn("portfolioShowsAssets", JS)
        self.assertIn("#segAssets,#segLiabs", JS)
        self.assertIn("document.getElementById(CARD_ID)?.remove()", JS)
        self.assertIn("document.getElementById(THEME_CARD_ID)?.remove()", JS)

    def test_card_is_owned_by_portfolio_view_and_responsive(self):
        self.assertIn("viewAssets", JS)
        self.assertIn("portfolioGlance", JS)
        self.assertNotIn("dashboardPortfolioPulseCard", JS)
        self.assertIn("dpc-holdings-rank", JS)
        self.assertIn("@media(max-width:560px)", CSS)
        self.assertIn("@media(max-width:360px)", CSS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
