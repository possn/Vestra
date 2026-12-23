const {test,expect}=require('@playwright/test');
test('Small Caps is a compact pre-breakout lens with no inventory',async({page})=>{
 const stamp=new Date().toISOString();
 await page.route('**/data/prebreakout-signals.json',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({
   schema:'vestra_prebreakout_v1',early_setup_policy_version:'initial_base_lineage_v2',generated_at:stamp,signals:[],
   recovery_setup_rankings:{scope:'rolling_36h_last_observation',probability_calibrated:false,small_caps:[],mid_large_caps:[]}})}));
 await page.route('**/data/breakout-lab-smallcap-ohlcv-research.json',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({
   schema:'vestra_breakout_lab_smallcap_ohlcv_research_v1',chart_session_policy:'known_us_core_session_continuity_v1',generated_at:stamp,status:'observed_research_only_not_breakout_signals',signals:[]})}));
 await page.goto('/index.html');await page.waitForFunction(()=>typeof window.setView==='function');
 await page.evaluate(()=>window.setView('market'));
 const chip=page.locator('#viewMarket [data-vestra-lens="smallcap_breakout"]');
 await expect(chip).toBeVisible({timeout:20000});
 await chip.click();
 await expect(chip).toHaveAttribute('aria-pressed','true');
 const age=page.locator('#marketPrimary .market-section:has(.ux454-opportunity-guide) .market-data-age');
 await expect(age).toContainText('OHLCV');
 await expect(age).not.toContainText('Dados ');
 await expect(page.locator('#marketPrimary')).toContainText('Small Caps · Pré-breakout');
 await expect(page.locator('#marketPrimary')).toContainText('Sem small caps em pré-breakout elegíveis');
 await expect(page.locator('#marketPrimary .market-smallcaps')).toHaveCount(0);
 await expect(page.locator('#viewMarket [data-market-mode="smallcaps"]')).toHaveCount(0);
 // Leaving this research lens must restore canonical stock-index provenance.
 await page.locator('#marketPrimary .market-section:has(.ux454-opportunity-guide) [data-vestra-lens="all"]').click();
 await expect(age).not.toContainText('OHLCV');
 await expect(page.locator('#marketPrimary .vestra-heartbeat-research')).toHaveCount(0);
});
