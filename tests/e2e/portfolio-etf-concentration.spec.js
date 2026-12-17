const { test, expect } = require('@playwright/test');

test('Carteira ranks identified ETF exposure without treating residual as an underlying position', async ({ page, isMobile }) => {
  await page.goto('/index.html?vestra2=0');
  await page.waitForFunction(() => Boolean(window.VestraDashboardPortfolioConcentration));
  await page.evaluate(async () => {
    await window.VestraMarketLoader.ensureHelpers();
    const datasets = {
      TESTFUND1: {ticker:'TESTFUND1', quote_type:'ETF', top_holdings:[
        {weight:0.1}, {symbol:'TESTABC', weight:0.05},
      ]},
      TESTFUND2: {ticker:'TESTFUND2', quote_type:'ETF', top_holdings:[
        {weight:0.1}, {symbol:'TESTABC', weight:0.1},
      ]},
      TESTABC: {ticker:'TESTABC', quote_type:'EQUITY'},
    };
    const hydrate = window.VestraMarketData.hydrateTicker;
    window.VestraMarketData.hydrateTicker = ticker =>
      datasets[ticker] ? Promise.resolve(datasets[ticker]) : hydrate(ticker);
    state.assets = [
      {id:'fund-1', class:'Ações/ETFs', ticker:'TESTFUND1', value:600},
      {id:'fund-2', class:'Ações/ETFs', ticker:'TESTFUND2', value:300, meta:{quoteType:'ETF'}},
      {id:'stock', class:'Ações/ETFs', ticker:'TESTABC', value:100, meta:{quoteType:'EQUITY'}},
      {id:'deposit', class:'Depósitos', value:1000},
    ];
    window.VestraDashboardPortfolioConcentration.render();
  });
  await page.locator(isMobile ? '#navAssets' : '.sidenavbtn[data-view="assets"]').click();
  const card = page.locator('#viewAssets #dashboardPortfolioConcentrationCard');
  const top = card.locator('.dpc-concentration-hero');
  await expect(top).toContainText('Top 3 posições');
  await expect(top.locator('strong')).toHaveText('100%');

  await card.getByRole('button',{name:'Dentro dos ETFs',exact:true}).click();
  await expect(top).toContainText('Top 3 exposições identificadas');
  await expect(top.locator('strong')).toHaveText('16%');
  await expect(top).toContainText('8% do património total');
  await expect(card).toContainText('84% dos ativos de mercado por identificar');
  await expect(card.locator('.dpc-holding-row')).toHaveCount(1);
  await expect(card.locator('.dpc-holding-row')).toContainText('TESTABC');
  await expect(card).not.toContainText(/Holding 1|Equivalente a|€/);

  await card.getByRole('button',{name:'Posições',exact:true}).click();
  await expect(top).toContainText('Top 3 posições');
  await expect(top.locator('strong')).toHaveText('100%');
});
