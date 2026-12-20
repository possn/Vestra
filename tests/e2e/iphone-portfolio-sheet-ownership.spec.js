const { test, expect } = require('@playwright/test');

test.use({ serviceWorkers: 'block' });

test('iPhone/WebKit: portfolio sheet owns the viewport and always reopens at the top', async ({ page }) => {
  await page.goto('/index.html');
  await page.waitForFunction(() => typeof window.setView === 'function');
  await page.evaluate(() => window.setView('market'));
  await page.waitForFunction(() => window.VestraMarket?.ensureLoaded);
  await page.evaluate(() => window.VestraMarket.ensureLoaded());

  // Reproduce the reported failure with a visible opportunity-shaped row in
  // the underlying Market surface. It must never bleed through the sheet.
  await page.evaluate(() => {
    const sentinel = document.createElement('div');
    sentinel.id = 'underlyingOpportunitySentinel';
    sentinel.className = 'ux453-opp';
    sentinel.textContent = 'CF Industries · ENTRY 90';
    sentinel.style.cssText = 'position:fixed;inset:auto 0 0 0;height:90px;z-index:1';
    document.getElementById('viewMarket').appendChild(sentinel);
  });

  const trigger = page.locator('[data-market-tool="portfolio"]').first();
  await trigger.click();
  const sheet = page.locator('#marketSheet');
  await expect(sheet).toBeVisible();
  await expect(page.locator('#viewMarket')).toHaveCSS('visibility', 'hidden');

  await expect.poll(
    () => sheet.evaluate(el => el.scrollHeight - el.clientHeight),
    { timeout: 15_000 }
  ).toBeGreaterThan(0);
  await sheet.evaluate(el => { el.scrollTop = el.scrollHeight; });
  await expect.poll(() => sheet.evaluate(el => el.scrollTop)).toBeGreaterThan(0);
  await sheet.locator('.market-close-persistent').click();
  await expect(sheet).toBeHidden();
  await expect(page.locator('#viewMarket')).toBeVisible();

  await page.evaluate(() => window.setView('market'));
  await page.locator('[data-market-tool="portfolio"]').first().click();
  await expect(sheet).toBeVisible();
  await page.waitForTimeout(80);
  expect(await sheet.evaluate(el => el.scrollTop)).toBe(0);
  await expect(sheet.locator('.market-detail-head h2')).toHaveText('As minhas posições');
  await expect(sheet).not.toContainText('CF Industries · ENTRY 90');
});


test('iPhone/WebKit: expanded portfolio explorer hides base market and keeps close control in viewport', async ({ page }) => {
  await page.goto('/index.html');
  await page.waitForFunction(() => typeof window.setView === 'function');
  await page.evaluate(() => window.setView('market'));
  await page.waitForFunction(() => window.VestraMarket?.ensureLoaded);
  await page.evaluate(() => window.VestraMarket.ensureLoaded());

  await page.locator('[data-market-tool="portfolio"]').first().click();
  const sheet = page.locator('#marketSheet');
  await expect(sheet).toBeVisible();
  await expect(page.locator('#viewMarket')).toHaveCSS('visibility', 'hidden');

  const toggle = sheet.locator('[data-vpu-open-analysis]');
  await expect(toggle).toBeVisible();
  await toggle.click();

  const explorer = sheet.locator('.vpu-tabs-shell');
  await expect(explorer).toBeVisible();
  await expect(sheet.locator('.vpu-portfolio[data-vpu-expanded="1"] > .market-portfolio-section')).toBeHidden();

  const inflation = sheet.locator('[data-ux-kind="inflation"]');
  if (await inflation.count()) {
    await sheet.locator('[data-vpu-tab="monitor"]').click();
    await inflation.scrollIntoViewIfNeeded();
  } else {
    await sheet.evaluate(el => { el.scrollTop = el.scrollHeight; });
  }

  const closeExplorer = sheet.locator('.market-close-persistent');
  await expect(closeExplorer).toBeVisible();
  const box = await closeExplorer.boundingBox();
  const viewport = page.viewportSize();
  expect(box).not.toBeNull();
  expect(box.y).toBeGreaterThanOrEqual(0);
  expect(box.y + box.height).toBeLessThanOrEqual(viewport.height);

  await closeExplorer.click();
  await expect(sheet).toBeHidden();
  await expect(page.locator('#viewMarket')).toBeVisible();
});


test('iPhone/WebKit: portfolio stylesheet loads before any sheet opens', async ({ page }) => {
  await page.goto('/index.html');
  const link = page.locator('head link[href*="vestra-portfolio-ui.css"]');
  await expect(link).toHaveCount(1);
  const probe = await page.evaluate(async () => {
    await document.fonts.ready;
    const node = document.createElement('div');
    node.className = 'vpu-grid';
    document.body.appendChild(node);
    const display = getComputedStyle(node).display;
    node.remove();
    return display;
  });
  expect(probe).toBe('grid');
});

test('portfolio import keeps identical holdings at distinct brokers without counting reimports', async ({ page }) => {
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated && typeof window.canonicalizeStoredBrokerKeys === 'function');
  const actual = await page.evaluate(() => {
    const holding = {
      ticker: 'AAPL', name: 'Apple', isin: 'US0378331005', qty: 3,
      costBasisEUR: 450, marketValueEUR: 500, priceCurrency: 'EUR',
      positionKind: 'market_snapshot', snapshotDate: '2026-12-01',
    };
    const position = (broker, sourceHash) => ({ ...holding, broker, sourceHash });
    const data = { events: [], positions: [
      position('XTB', 'xtb-original'), position('XTB', 'xtb-repeat'),
      position('Trading 212', 't212-original'), position('Trading 212', 't212-repeat'),
    ] };
    window.canonicalizeStoredBrokerKeys(data);
    const core = window.VestraBrokerParsingCore;
    return {
      brokers: data.positions.map(row => row.broker),
      quantity: core.buildAuthoritativeBrokerQuantityMap([], data.positions).get(core.brokerCurrentQuantityKey(holding)),
    };
  });
  expect(actual).toEqual({ brokers: ['XTB', 'Trading 212'], quantity: 6 });
});

test('portfolio opened from Market keeps the desktop close in view with the sidebar expanded', async ({ browser, baseURL }) => {
  const context = await browser.newContext({
    baseURL, viewport: { width: 1363, height: 936 }, serviceWorkers: 'block',
  });
  const page = await context.newPage();
  try {
    await page.goto('/index.html');
    await page.waitForFunction(() => window.__vestraAppHydrated === true);
    await expect(page.locator('body')).not.toHaveClass(/desktop-sidebar-collapsed/);
    await page.locator('#sidebar [data-view="market"]').click();
    await page.locator('[data-market-tool="portfolio"]').first().click();
    const sheet = page.locator('#marketSheet[data-tool="portfolio"]');
    const close = sheet.locator(':scope > .market-close-persistent');
    await expect(sheet).toBeVisible();

    // Do not let Playwright auto-scroll the close into view before measuring it.
    await expect.poll(() => close.evaluate(button => {
      const r = button.getBoundingClientRect();
      return r.width >= 44 && r.height >= 44 && r.left >= 0 && r.right <= innerWidth &&
        r.top >= 0 && r.bottom <= innerHeight &&
        button.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2));
    })).toBe(true);
    await sheet.evaluate(el => { el.scrollTop = el.scrollHeight; });
    await expect.poll(() => sheet.evaluate(el => el.scrollTop)).toBeGreaterThan(0);
    await expect.poll(() => close.evaluate(button => {
      const r = button.getBoundingClientRect();
      return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight &&
        button.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2));
    })).toBe(true);

    await close.click();
    await expect(sheet).toBeHidden();
    await expect(page.locator('#viewMarket')).toBeVisible();
  } finally {
    await context.close();
  }
});

async function checkNewestCostSnapshot(page, desktop) {
  // This journey asserts the imported report, not a live mark-to-market.
  // Leave the post-import refresh running, but return no competing quotes for
  // the two fixture holdings (ordinary successful worker response, no rows).
  await page.route(/\/quotes\?tickers=/, async route => {
    const tickers = new URL(route.request().url()).searchParams.get('tickers')?.split(',') ?? [];
    if (!tickers.some(ticker => ticker === 'AAPL' || ticker === 'MSFT')) return route.fallback();
    return route.fulfill({ json: {} });
  });
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.locator(desktop ? '#sidebar [data-view="cashflow"]' : '#navCashflow').click();
  await page.locator('#segImportar').click();

  const importButton = page.locator('#btnImportBrokerFiles');
  const label = (await importButton.textContent()).trim();
  const snapshots = [
    { date: '2026-10-01', qty: 10, cost: 100, value: 1000 },
    { date: '2026-10-02', qty: 3, cost: 105, value: 333 },
  ];
  for (const {date,qty,cost,value} of [...snapshots,snapshots[1]]) {
    await page.locator('#brokerFiles').setInputFiles({
      name: 'xtb-positions.csv', mimeType: 'text/csv',
      buffer: Buffer.from('ticker,isin,name,quantity,cost_per_share,currency,market_value,date\n'+
        `AAPL,US0378331005,Apple,${qty},${cost},EUR,${value},${date}\n`+
        (qty === 10 ? `MSFT,US5949181045,Microsoft,2,70,EUR,155,${date}\n` : '')),
    });
    await importButton.click();
    await expect(importButton).toHaveText(label);
  }

  await page.locator(desktop ? '#sidebar [data-view="market"]' : '#navMarket').click();
  await page.locator('[data-market-tool="portfolio"]').first().click();
  const sheet = page.locator('#marketSheet[data-tool="portfolio"]');
  const position = sheet.locator('.market-portfolio-section .market-list [data-market-ticker="AAPL"]');
  await expect(position).toHaveCount(1);
  // A subsequent snapshot with fewer shares supersedes the older one.
  await expect(position.locator('.market-row__meta')).toContainText(/333(?:,00)?\s*€/);
  // The newer partial file says nothing about the other position.
  await expect(sheet.locator('.market-portfolio-section .market-list [data-market-ticker="MSFT"]')).toHaveCount(1);
  const positionState = await page.evaluate(() => {
    const asset = state.assets.find(a => a.generatedFromBroker && a.ticker === 'AAPL');
    return { qty: asset?.qty, costBasis: asset?.costBasis, value: asset?.value, snapshotDate: asset?.brokerSnapshotDate };
  });
  expect(positionState).toEqual({ qty: 3, costBasis: 315, value: 333, snapshotDate: '2026-10-02' });
}

test('iPhone Market portfolio uses the newest cost snapshot, not the largest holding', async ({page}) => {
  await checkNewestCostSnapshot(page, false);
});

test('desktop Market portfolio uses the newest cost snapshot, not the largest holding', async ({browser,baseURL}) => {
  const context = await browser.newContext({baseURL,viewport:{width:1363,height:936},serviceWorkers:'block'});
  try {
    await checkNewestCostSnapshot(await context.newPage(), true);
  } finally {
    await context.close();
  }
});

async function checkPortfolioListingIdentity(page, desktop) {
  // Retain the real index; freeze only the missing US listing in this case.
  await page.route(/\/data\/stocks-(?:startup|index)\.json(?:\?|$)/, async route => {
    const response = await route.fetch();
    const data = await response.json();
    if (Array.isArray(data.stocks)) {
      data.stocks = data.stocks.filter(s => s.ticker !== 'AAL');
    } else {
      const tickerIndex = data.fields.indexOf('ticker');
      data.rows = data.rows.filter(row => row[tickerIndex] !== 'AAL');
    }
    await route.fulfill({response, json:data});
  });
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(() => {
    state.settings.autoRefreshQuotes = false;
    state.assets = [
      {id:'aal-us',ticker:'AAL',name:'American Airlines',class:'Ações/ETFs',value:700},
      {id:'aal-uk',ticker:'AAL.L',name:'Anglo American',class:'Ações/ETFs',value:300},
    ];
  });
  await page.locator(desktop ? '#sidebar [data-view="market"]' : '#navMarket').click();
  await page.waitForFunction(() => window.VestraMarket?.ensureLoaded);
  await page.evaluate(() => window.VestraMarket.ensureLoaded());
  await page.locator('[data-market-tool="portfolio"]').first().click();
  const sheet = page.locator('#marketSheet[data-tool="portfolio"]');
  await sheet.locator('button[data-vpu-positions]').click();
  const matched = sheet.locator('.market-portfolio-section .market-list [data-market-ticker="AAL.L"]');
  await expect(matched.locator('.market-row__meta')).toContainText(/300\s*€/);
  await expect(sheet.locator('.market-portfolio-summary')).toHaveAttribute('data-vpu-coverage', '30');
  const unmatched = sheet.locator('[data-portfolio-unmatched]');
  await expect(unmatched).toBeVisible();
  await expect(unmatched).toContainText('Sem correspondência exata');
  await expect(unmatched).toContainText('American Airlines');
  await expect(unmatched).toContainText(/700\s*€/);
  await expect(unmatched.locator('[data-market-ticker], [data-market-watch]')).toHaveCount(0);
  await matched.locator('.market-row__ticker').click();
  await expect(page.locator('#marketSheet')).toHaveAttribute('data-ticker', 'AAL.L');
}

test('iPhone Market portfolio never attributes a missing listing to a different issuer', async ({page}) => {
  await checkPortfolioListingIdentity(page, false);
});

test('desktop Market portfolio never attributes a missing listing to a different issuer', async ({browser,baseURL}) => {
  const context = await browser.newContext({baseURL,viewport:{width:1363,height:936},serviceWorkers:'block'});
  try {
    await checkPortfolioListingIdentity(await context.newPage(), true);
  } finally {
    await context.close();
  }
});

async function checkPortfolioWatchControls(page, desktop) {
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(() => {
    state.settings.autoRefreshQuotes = false;
    state.assets = [
      {id:'watch-aapl',ticker:'AAPL',name:'Apple',class:'Ações/ETFs',value:700},
      {id:'watch-msft',ticker:'MSFT',name:'Microsoft',class:'Ações/ETFs',value:300},
    ];
  });
  await page.locator(desktop ? '#sidebar [data-view="market"]' : '#navMarket').click();
  await page.waitForFunction(() => window.VestraMarket?.ensureLoaded);
  await page.evaluate(() => window.VestraMarket.ensureLoaded());
  await page.locator('[data-market-tool="portfolio"]').first().click();

  const sheet = page.locator('#marketSheet');
  const positions = sheet.locator('button[data-vpu-positions]');
  await positions.click();
  const aapl = sheet.locator('.market-portfolio-section .market-list [data-market-ticker="AAPL"]');
  const watch = aapl.locator('button[data-market-watch="AAPL"]');
  const other = sheet.locator('.market-portfolio-section .market-list [data-market-ticker="MSFT"] button[data-market-watch="MSFT"]');
  const storedWatchlist = () => page.evaluate(() => JSON.parse(localStorage.getItem('vestra-market-watchlist-v1') || '[]'));

  await expect(watch).toHaveText('☆');
  await expect(watch).toHaveAccessibleName('Guardar para acompanhar');
  await watch.click();
  await expect.poll(storedWatchlist).toEqual(['AAPL']);
  await expect(watch).toHaveText('★');
  await expect(watch).toHaveClass(/is-active/);
  await expect(watch).toHaveAccessibleName('Remover da lista');
  await expect(other).toHaveText('☆');
  await expect(sheet).toHaveAttribute('data-tool', 'portfolio');
  await expect(sheet).toHaveAttribute('data-ticker', '');

  // Real dossier navigation must consume exactly the same watch state.
  await aapl.locator('.market-row__ticker').click();
  await expect(sheet).toHaveAttribute('data-ticker', 'AAPL');
  const dossierWatch = desktop
    ? sheet.locator(':scope > .market-watch--detail[data-market-watch="AAPL"]')
    : page.locator('#marketDossierActionPortal [data-portal-watch]');
  await expect(dossierWatch).toBeVisible();
  await expect(dossierWatch).toHaveText('★');
  const dossierClose = desktop
    ? sheet.locator(':scope > .market-close-persistent')
    : page.locator('#marketDossierActionPortal [data-portal-close]');
  await expect.poll(() => sheet.evaluate(el => el.scrollHeight - el.clientHeight)).toBeGreaterThan(150);
  // Dossier hydration can schedule a final top reset just after first paint.
  // Wait for a scroll that survives the next visual frame before tapping X.
  await expect.poll(() => sheet.evaluate(async el => {
    el.scrollTop = Math.min(300, el.scrollHeight - el.clientHeight);
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    return el.scrollTop;
  })).toBeGreaterThan(0);
  await dossierClose.click();
  await expect(sheet).toHaveAttribute('data-tool', 'portfolio');
  await expect(sheet).toHaveAttribute('data-ticker', '');
  await expect(sheet.locator('.market-detail-head h2')).toHaveText('As minhas posições');
  await expect.poll(() => sheet.evaluate(el => el.scrollTop)).toBe(0);
  await positions.click();
  await expect(watch).toHaveText('★');

  await watch.click();
  await expect.poll(storedWatchlist).toEqual([]);
  await expect(watch).toHaveText('☆');
  await expect(watch).not.toHaveClass(/is-active/);
  await expect(watch).toHaveAccessibleName('Guardar para acompanhar');
  await expect(sheet).toHaveAttribute('data-tool', 'portfolio');
  await expect(sheet).toHaveAttribute('data-ticker', '');
}

test('iPhone Market portfolio watch star updates in the sheet and agrees with the dossier', async ({page}) => {
  await checkPortfolioWatchControls(page, false);
});

test('desktop Market portfolio watch star updates in the sheet and agrees with the dossier', async ({browser,baseURL}) => {
  const context = await browser.newContext({baseURL,viewport:{width:1363,height:936},serviceWorkers:'block'});
  try {
    await checkPortfolioWatchControls(await context.newPage(), true);
  } finally {
    await context.close();
  }
});

async function checkPortfolioPrivacy(page, desktop) {
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(() => {
    state.settings.autoRefreshQuotes = false;
    state.assets = [
      {id:'private-aapl',ticker:'AAPL',name:'Apple',class:'Ações/ETFs',value:731},
      {id:'private-msft',ticker:'MSFT',name:'Microsoft',class:'Ações/ETFs',value:83},
    ];
  });
  const eye = page.locator('#vestraIntelligenceHome button[data-vi-privacy]');
  await expect(eye).toHaveAccessibleName('Ocultar valores patrimoniais');
  await eye.click();
  await expect(eye).toHaveAttribute('aria-pressed','true');

  const enterMarket = () => page.locator(desktop ? '#sidebar [data-view="market"]' : '#navMarket').click();
  const enterPortfolio = () => page.locator('[data-market-tool="portfolio"]').first().click();
  await enterMarket();
  await page.waitForFunction(() => window.VestraMarket?.ensureLoaded);
  await page.evaluate(() => window.VestraMarket.ensureLoaded());
  await enterPortfolio();
  const sheet = page.locator('#marketSheet[data-tool="portfolio"]');
  const alert = sheet.locator('.market-portfolio-section .market-list [data-market-ticker="AAPL"] .market-row__meta');
  await sheet.locator('button[data-vpu-positions]').click();
  await expect(alert).toBeVisible();
  const positionMeta = await alert.textContent();
  await sheet.locator('button[data-vpu-open-analysis]').click();
  await sheet.locator('button[data-vpu-tab="optimize"]').click();
  await sheet.locator('button[data-vpu-guide="rebalance"]').click();
  const source = sheet.locator('[data-rebalance-source]');
  const amount = sheet.locator('[data-rebalance-amount]');
  await expect(source).toBeVisible();
  await expect(amount).toBeVisible();
  const rebalancer = {
    options: await source.textContent(),
    value: await amount.inputValue(),
    max: await amount.getAttribute('max'),
  };

  expect(positionMeta).toContain('•••• €');
  expect(positionMeta).not.toContain('731');
  expect(rebalancer.options).toContain('•••• €');
  expect(rebalancer.options).not.toContain('731');
  expect(rebalancer.value).toBe('');
  expect(rebalancer.max).toBeNull();
  // Neither validation messages nor successful simulation summaries should disclose amounts.
  const simulationResults = sheet.locator('[data-rebalance-results]');
  await amount.fill('2000');
  await sheet.locator('[data-rebalance-run]').click();
  await expect(simulationResults).toContainText('O montante excede o valor da posição selecionada.');
  await expect(simulationResults).not.toContainText(/731|2000/);
  await amount.fill('25.50');
  await sheet.locator('[data-rebalance-run]').click();
  await expect(simulationResults).toContainText('Montante simulado: •••• €');
  await expect(simulationResults).not.toContainText(/25,50\s*€/);

  await sheet.locator(':scope > .market-close-persistent').click();
  await page.locator(desktop ? '#sidebar [data-view="dashboard"]' : '#navDashboard').click();
  await expect(eye).toHaveAccessibleName('Mostrar valores patrimoniais');
  await eye.click();
  await expect(eye).toHaveAttribute('aria-pressed','false');
  await enterMarket();
  await enterPortfolio();
  await sheet.locator('button[data-vpu-positions]').click();
  await expect(alert).toContainText(/731\s*€/);
}

test('iPhone Market portfolio respects patrimonial privacy in positions and analysis', async ({page}) => {
  await checkPortfolioPrivacy(page, false);
});

test('desktop Market portfolio respects patrimonial privacy in positions and analysis', async ({browser,baseURL}) => {
  const context = await browser.newContext({baseURL,viewport:{width:1363,height:936},serviceWorkers:'block'});
  try {
    await checkPortfolioPrivacy(await context.newPage(), true);
  } finally {
    await context.close();
  }
});

async function checkDollarWeightedEtfOverlap(page, desktop) {
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(() => {
    state.settings.autoRefreshQuotes = false;
    state.assets = [
      {id:'overlap-vti',ticker:'VTI',name:'Vanguard Total Stock Market ETF',class:'Ações/ETFs',value:799},
      {id:'overlap-vgt',ticker:'VGT',name:'Vanguard Information Technology ETF',class:'Ações/ETFs',value:200},
      {id:'overlap-aapl',ticker:'AAPL',name:'Apple',class:'Ações/ETFs',value:1},
    ];
  });
  await page.locator(desktop ? '#sidebar [data-view="market"]' : '#navMarket').click();
  await page.waitForFunction(() => window.VestraMarket?.ensureLoaded && window.VestraMarketData?.hydratePortfolio);
  await page.evaluate(async () => {
    await window.VestraMarket.ensureLoaded();
    // Pin a simplified holdings payload so live fund rebalances never affect
    // this quantitative regression. The rest of the actual Market UI runs.
    window.VestraMarket.upsertRemoteStock({ticker:'VTI',quote_type:'ETF',top_holdings:[
      {symbol:'AAPL',weight:0.07}, {symbol:'NVDA',weight:0.07},
    ]});
    window.VestraMarket.upsertRemoteStock({ticker:'VGT',quote_type:'ETF',top_holdings:[
      {symbol:'AAPL',weight:0.15}, {symbol:'NVDA',weight:0.18},
    ]});
  });
  await page.locator('[data-market-tool="portfolio"]').first().click();
  const sheet = page.locator('#marketSheet[data-tool="portfolio"]');
  await sheet.locator('button[data-vpu-open-analysis]').click();
  await sheet.locator('button[data-vpu-tab="monitor"]').click();
  const overlap = sheet.locator('[data-ux-kind="overlap"]');
  await overlap.locator(':scope > [data-collapse-toggle]').click();
  const pair = overlap.locator('.vpd-overlap-row').filter({hasText:'VTI × VGT'});

  await expect(pair).toBeVisible();
  await expect(pair).toContainText('14.0% de top holdings comuns');
  // AAPL duplicates min(5.593%, 3.0%) and NVDA min(5.593%, 3.6%).
  await expect(pair.locator('b')).toHaveText('6.60%');
  // Only 0.10% is held directly; the extra 5.59% inside VTI
  // is indirect exposure, not overlap with that tiny direct position.
  const direct = overlap.locator('.vpd-overlap-row').filter({hasText:'AAPL também dentro de VTI'});
  await expect(direct).toBeVisible();
  await expect(direct.locator('b')).toHaveText('0.10%');
  await expect(direct).toContainText('exposição indireta ~5.59%');
}

test('iPhone Market portfolio overlap weights each common holding by euros invested', async ({page}) => {
  await checkDollarWeightedEtfOverlap(page, false);
});

test('desktop Market portfolio overlap weights each common holding by euros invested', async ({browser,baseURL}) => {
  const context = await browser.newContext({baseURL,viewport:{width:1363,height:936},serviceWorkers:'block'});
  try {
    await checkDollarWeightedEtfOverlap(await context.newPage(), true);
  } finally {
    await context.close();
  }
});

async function checkColdPortfolioEtfOverlap(page, desktop) {
  const shards = require('../../data/dossiers-manifest.json').tickers;
  const fundPaths = new Set([shards.VTI, shards.VGT].map(shard => `/data/dossiers/${shard}.json`));
  let releaseShards;
  const delayedShards = new Promise(resolve => { releaseShards = resolve; });
  await page.route(url => fundPaths.has(url.pathname), async route => {
    await delayedShards;
    await route.continue();
  });
  try {
    await page.goto('/index.html');
    await page.waitForFunction(() => window.__vestraAppHydrated === true);
    await page.evaluate(() => {
      state.settings.autoRefreshQuotes = false;
      state.assets = [
        {id:'cold-vti',ticker:'VTI',name:'Vanguard Total Stock Market ETF',class:'Ações/ETFs',value:800},
        {id:'cold-vgt',ticker:'VGT',name:'Vanguard Information Technology ETF',class:'Ações/ETFs',value:200},
      ];
    });
    await page.locator(desktop ? '#sidebar [data-view="market"]' : '#navMarket').click();
    await page.waitForFunction(() => window.VestraMarket?.ensureLoaded && window.VestraMarketData?.hydratePortfolio);
    await page.evaluate(() => window.VestraMarket.ensureLoaded());
    const sheet = page.locator('#marketSheet[data-tool="portfolio"]');
    const card = sheet.locator('[data-ux-kind="overlap"]');
    const results = card.locator('.vpd-overlap-results');
    // Observe the first render directly. Holding the requests while Playwright
    // scrolls through three visual controls can hit the actual shard deadline.
    const [coldResults] = await Promise.all([
      expect(results).toContainText('0/2 ETFs com holdings detalhados').then(async () => {
        const firstNode = await results.elementHandle();
        releaseShards();
        return firstNode;
      }),
      page.locator('[data-market-tool="portfolio"]').first().click(),
    ]);
    await sheet.locator('button[data-vpu-open-analysis]').click();
    await sheet.locator('button[data-vpu-tab="monitor"]').click();
    await card.locator(':scope > [data-collapse-toggle]').click();

    // Assert the actual canonical shard hydration succeeded in both references.
    await page.waitForFunction(() => ['VTI','VGT'].every(ticker =>
      window.VestraMarket.resolvePortfolioStock({ticker,class:'Ações/ETFs'})?.top_holdings?.length),
      null, {timeout:8_000});
    await expect(results).toContainText('2/2 ETFs com holdings detalhados');
    await expect(coldResults.evaluate(el => el.isConnected && el.textContent.includes('2/2 ETFs'))).resolves.toBe(true);
    await expect(results.locator('.vpd-overlap-row').filter({hasText:'VTI × VGT'})).toBeVisible();
    // The same sheet and card must remain usable after hydration.
    await expect(sheet.locator('button[data-vpu-tab="monitor"]')).toHaveAttribute('aria-selected','true');
    await expect(card).not.toHaveClass(/is-collapsed/);
  } finally {
    releaseShards();
  }
}

test('iPhone Market portfolio overlap updates on first visit when real fund holdings arrive', async ({page}) => {
  await checkColdPortfolioEtfOverlap(page, false);
});

test('desktop Market portfolio overlap updates on first visit when real fund holdings arrive', async ({browser,baseURL}) => {
  const context = await browser.newContext({baseURL,viewport:{width:1363,height:936},serviceWorkers:'block'});
  try {
    await checkColdPortfolioEtfOverlap(await context.newPage(), true);
  } finally {
    await context.close();
  }
});

async function checkQualifiedPortfolioOverlap(page, desktop) {
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(() => {
    state.settings.autoRefreshQuotes = false;
    state.assets = [
      {id:'identity-ewq',ticker:'EWQ',name:'iShares MSCI France ETF',class:'Ações/ETFs',value:400},
      {id:'identity-ewp',ticker:'EWP',name:'iShares MSCI Spain ETF',class:'Ações/ETFs',value:400},
      {id:'identity-san',ticker:'SAN.MC',name:'Banco Santander',class:'Ações/ETFs',value:100},
      {id:'identity-su',ticker:'SU',name:'Suncor Energy',class:'Ações/ETFs',value:100},
    ];
  });
  await page.locator(desktop ? '#sidebar [data-view="market"]' : '#navMarket').click();
  await page.waitForFunction(() => window.VestraMarket?.ensureLoaded && window.VestraMarketData?.hydratePortfolio);
  await page.evaluate(async () => {
    await window.VestraMarket.ensureLoaded();
    // Pin real constituent examples; do not rely on future rebalance dates.
    window.VestraMarket.upsertRemoteStock({ticker:'EWQ',quote_type:'ETF',top_holdings:[
      {symbol:'SAN.PA',name:'Sanofi SA',weight:0.0443197},
      {symbol:'SU.PA',name:'Schneider Electric SE',weight:0.0896213},
    ]});
    window.VestraMarket.upsertRemoteStock({ticker:'EWP',quote_type:'ETF',top_holdings:[
      {symbol:'SAN.MC',name:'Banco Santander SA',weight:0.1922395},
    ]});
  });
  await page.locator('[data-market-tool="portfolio"]').first().click();
  const sheet = page.locator('#marketSheet[data-tool="portfolio"]');
  await sheet.locator('button[data-vpu-open-analysis]').click();
  await sheet.locator('button[data-vpu-tab="monitor"]').click();
  const overlap = sheet.locator('[data-ux-kind="overlap"]');
  await overlap.locator(':scope > [data-collapse-toggle]').click();
  const results = overlap.locator('.vpd-overlap-results');
  await expect(results).toContainText('2/2 ETFs com holdings detalhados');
  const rows = results.locator('.vpd-overlap-row');
  // France's Sanofi and Spain's Santander share a root, not an instrument.
  await expect(rows.filter({hasText:'EWQ × EWP'})).toHaveCount(0);
  // Neither Sanofi nor Schneider Electric is a direct portfolio holding.
  await expect(rows.filter({hasText:'EWQ'})).toHaveCount(0);
  const match = rows.filter({hasText:'SAN.MC também dentro de EWP'});
  await expect(match).toBeVisible();
  await expect(match.locator('b')).toHaveText('7.69%');
}

test('iPhone Market overlap keeps distinct listing identities', async ({page}) => {
  await checkQualifiedPortfolioOverlap(page, false);
});

test('desktop Market overlap keeps distinct listing identities', async ({browser,baseURL}) => {
  const context = await browser.newContext({baseURL,viewport:{width:1363,height:936},serviceWorkers:'block'});
  try {
    await checkQualifiedPortfolioOverlap(await context.newPage(), true);
  } finally {
    await context.close();
  }
});

async function checkManualRebalanceAmount(page, desktop) {
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(() => {
    state.settings.autoRefreshQuotes = false;
    state.assets = [
      {id:'rebalance-aapl',ticker:'AAPL',name:'Apple',class:'Ações/ETFs',value:731},
      {id:'rebalance-msft',ticker:'MSFT',name:'Microsoft',class:'Ações/ETFs',value:83},
    ];
  });
  await page.locator(desktop ? '#sidebar [data-view="market"]' : '#navMarket').click();
  await page.waitForFunction(() => window.VestraMarket?.ensureLoaded);
  await page.evaluate(() => window.VestraMarket.ensureLoaded());
  await page.locator('[data-market-tool="portfolio"]').first().click();

  const sheet = page.locator('#marketSheet[data-tool="portfolio"]');
  await sheet.locator('button[data-vpu-open-analysis]').click();
  await sheet.locator('button[data-vpu-tab="optimize"]').click();
  await sheet.locator('button[data-vpu-guide="rebalance"]').click();
  const source = sheet.locator('[data-rebalance-source]');
  const amount = sheet.locator('[data-rebalance-amount]');
  const run = sheet.locator('[data-rebalance-run]');
  const results = sheet.locator('[data-rebalance-results]');

  await source.selectOption('MSFT');
  await expect(source.locator('option:checked')).toContainText(/83\s*€/);
  await amount.fill('200');
  await run.click();
  await expect(results).toContainText('O montante excede o valor da posição selecionada.');
  await expect(results.locator('.market-rebalance-row')).toHaveCount(0);
  expect(await amount.getAttribute('max')).toBeNull();

  await amount.fill('25.50');
  await run.click();
  await expect(results).toContainText(/Montante simulado:\s*25,50\s*€/);
  await expect(results).not.toContainText('O montante excede');
}

test('iPhone manual portfolio rebalance rejects a transfer larger than its source', async ({page}) => {
  await checkManualRebalanceAmount(page, false);
});

test('desktop manual portfolio rebalance rejects a transfer larger than its source', async ({browser,baseURL}) => {
  const context = await browser.newContext({baseURL,viewport:{width:1363,height:936},serviceWorkers:'block'});
  try {
    await checkManualRebalanceAmount(await context.newPage(), true);
  } finally {
    await context.close();
  }
});

async function checkQualifiedPortfolioDestinations(page, desktop) {
  // Real listing identities, synthetic holdings and evidence. Pin the small
  // universe so market refreshes cannot change which destinations are ranked.
  const evidence = {quote_type:'EQUITY',risk_gate:'clear',confidence_score:90,
    score_reliability:'robust',data_coverage_pct:90,critical_metric_coverage_pct:90};
  const stocks = [
    {...evidence,ticker:'AAPL',name:'Apple',sector:'Technology',score:40,value_pct:70},
    {...evidence,ticker:'SU',name:'Suncor Energy',sector:'Energy',score:45,value_pct:70},
    {...evidence,ticker:'SU.PA',name:'Schneider Electric',sector:'Industrials',score:95,dividend_yield:.03},
    {...evidence,ticker:'SAN.MC',name:'Banco Santander',sector:'Financial Services',score:55,value_pct:70},
  ];
  const fields = Object.keys(stocks.reduce((all, stock) => ({...all,...stock}), {}));
  await page.route('**/data/stocks-startup.json', route => route.fulfill({
    json:{layout:'field_rows_v1',fields,rows:stocks.map(stock=>fields.map(field=>stock[field]??null))},
  }));
  await page.route('**/data/dossiers/*.json', route => route.fulfill({json:{}}));
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(() => {
    state.settings.autoRefreshQuotes = false;
    state.assets = [
      {id:'dest-apple',ticker:'AAPL',name:'Apple',class:'Ações/ETFs',value:800},
      {id:'dest-suncor',ticker:'SU',name:'Suncor Energy',class:'Ações/ETFs',value:150},
      {id:'dest-santander',ticker:'SAN.MC',name:'Banco Santander',class:'Ações/ETFs',value:50},
    ];
  });
  await page.locator(desktop ? '#sidebar [data-view="market"]' : '#navMarket').click();
  await page.waitForFunction(() => window.VestraMarket?.ensureLoaded);
  await page.evaluate(() => window.VestraMarket.ensureLoaded());
  await page.locator('[data-market-tool="portfolio"]').first().click();

  const sheet = page.locator('#marketSheet[data-tool="portfolio"]');
  await expect(sheet.locator('.market-portfolio-summary')).toHaveAttribute('data-vpu-coverage', '100');
  await sheet.locator('button[data-vpu-open-analysis]').click();
  await sheet.locator('button[data-vpu-tab="optimize"]').click();
  await sheet.locator('button[data-vpu-guide="rebalance"]').click();
  await sheet.locator('[data-rebalance-source]').selectOption('AAPL');
  await sheet.locator('[data-rebalance-amount]').fill('50');
  await sheet.locator('[data-rebalance-run]').click();
  const results = sheet.locator('[data-rebalance-results]');
  await expect(results.locator('[data-market-ticker="SU.PA"]')).toContainText(/nova posição.*peso após 5\.0%/);
  await expect(results.locator('[data-market-ticker="SAN.MC"]')).toContainText(/já em carteira.*peso após 10\.0%/);
  await sheet.locator('button[data-vpu-tab="decide"]').click();
  const freshCard = sheet.locator('[data-fresh-capital-card]');
  const freshToggle = freshCard.locator(':scope > [data-collapse-toggle]');
  await expect(freshToggle).toHaveAttribute('aria-expanded', 'false');
  await freshToggle.click();
  await freshCard.locator('[data-fresh-amount]').fill('50');
  await sheet.locator('[data-fresh-run]').click();
  const allocation = sheet.locator('[data-fresh-results] [data-market-ticker="SU.PA"]');
  await expect(allocation).toContainText(/Elegível p\/ capital novo · nova posição/);
  await expect(allocation).toContainText('Peso 4.8%');
  const freshResult = sheet.locator('[data-fresh-results]');
  await expect(freshResult).not.toContainText('ficam por alocar');
  await freshCard.locator('[data-fresh-amount]').fill('75.50');
  await sheet.locator('[data-fresh-run]').click();
  await expect(allocation).toContainText(/50\s*€/);
  await expect(freshResult.locator('.market-fresh-summary')).toContainText(/25,50\s*€ ficam por alocar/);
  await freshCard.locator('[data-fresh-amount]').fill('75.501');
  await sheet.locator('[data-fresh-run]').click();
  await expect(freshResult).toContainText('Indica um montante com, no máximo, duas casas decimais.');

  await page.evaluate(() => { state.settings.hideDashboardValues = true; });
  await freshCard.locator('[data-fresh-amount]').fill('75.50');
  await sheet.locator('[data-fresh-run]').click();
  await expect(freshResult.locator('.market-fresh-summary')).toContainText('•••• € ficam por alocar');
  await expect(freshResult).not.toContainText(/25,50\s*€/);
}

test('iPhone portfolio simulators retain exact destination listings', async ({page}) => {
  await checkQualifiedPortfolioDestinations(page, false);
});

test('desktop portfolio simulators retain exact destination listings', async ({browser,baseURL}) => {
  const context = await browser.newContext({baseURL,viewport:{width:1363,height:936},serviceWorkers:'block'});
  try {
    await checkQualifiedPortfolioDestinations(await context.newPage(), true);
  } finally {
    await context.close();
  }
});

test('first iPhone touch stays on Minhas posições when lazy tools arrive', async ({page}) => {
  let releaseCompanions;
  const companionGate = new Promise(resolve => { releaseCompanions = resolve; });
  await page.route(/\/market-(?:stock-themes-tools|data-health|model-validation)\.js\?/, async route => {
    await companionGate;
    await route.continue();
  });
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(() => {
    state.settings.autoRefreshQuotes = false;
    state.assets = [{id:'portfolio-touch',ticker:'AAPL',name:'Apple',class:'Ações/ETFs',value:333}];
  });
  await page.locator('#navMarket').click();
  const button = page.getByRole('button',{name:'Abrir inteligência das minhas posições'});
  let start;
  try {
    await expect(button).toBeVisible();
    await expect(page.locator('.market-analysis-tools')).toHaveCount(0);
    start = await button.boundingBox();
    expect(start.y).toBeGreaterThan(0);
    expect(start.y + start.height).toBeLessThan(800);
  } finally { releaseCompanions(); }
  await expect(page.locator('.market-analysis-tools')).toBeVisible();
  const status = page.locator('#marketResearchStatus');
  await expect(status.locator('#vestraDataHealth > summary')).toBeVisible();
  await expect(status.getByRole('button',{name:'Validação do modelo'})).toBeVisible();
  await expect(page.locator('#vestraStockThemesToolsStyles')).toBeAttached();
  await page.waitForFunction(() => Boolean(document.getElementById('vestraStockThemesToolsStyles')?.sheet));
  const end = await button.boundingBox();
  const x = start.x + start.width / 2, y = start.y + start.height / 2;
  const hit = await page.evaluate(({x,y}) => {
    const n=document.elementFromPoint(x,y);
    return [n?.closest('[data-market-tool]')?.dataset.marketTool,n?.className,n?.textContent?.trim().slice(0,40)];
  },{x,y});
  expect(end.y).toBe(start.y);
  expect(hit[0]).toBe('portfolio');
  await page.touchscreen.tap(x,y);
  const sheet = page.locator('#marketSheet[data-tool="portfolio"]');
  await expect(sheet).toBeVisible();
  await expect(sheet.locator('.market-portfolio-section .market-list [data-market-ticker="AAPL"]')).toHaveCount(1);
  await sheet.locator('.market-close-persistent').tap();
  await expect(sheet).toBeHidden();

  const health = status.locator('#vestraDataHealth');
  await health.locator('summary').tap();
  await expect(health).toHaveAttribute('open', '');
  await status.getByRole('button',{name:'Validação do modelo'}).tap();
  await expect(page.getByRole('dialog',{name:'Validação do modelo'})).toContainText('Validação do modelo');
});

test('iPhone portfolio opens from a native button activation without redispatch', async ({page}) => {
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(() => {
    state.settings.autoRefreshQuotes = false;
    state.assets = [{id:'portfolio-activation',ticker:'AAPL',name:'Apple',class:'Ações/ETFs',value:333}];
  });
  await page.locator('#navMarket').click();
  await page.waitForFunction(() => window.VestraMarket?.ensureLoaded);
  await page.evaluate(() => window.VestraMarket.ensureLoaded());
  // Native activation has an in-progress guard: a nested HTMLElement.click()
  // on this same button is ignored. The owner must call the actual action.
  await page.locator('[data-market-tool="portfolio"]').first().evaluate(button => button.click());
  const sheet = page.locator('#marketSheet[data-tool="portfolio"]');
  await expect(sheet).toBeVisible();
  await expect(sheet.locator('.market-portfolio-section .market-list [data-market-ticker="AAPL"]')).toHaveCount(1);
});

async function checkPortfolioDossierKeyboardClose(page, desktop) {
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(() => {
    state.settings.autoRefreshQuotes = false;
    state.assets = [{id:'portfolio-keyboard',ticker:'AAPL',name:'Apple',class:'Ações/ETFs',value:333}];
  });
  await page.locator(desktop ? '#sidebar [data-view="market"]' : '#navMarket').click();
  await page.waitForFunction(() => window.VestraMarket?.ensureLoaded);
  await page.evaluate(() => window.VestraMarket.ensureLoaded());
  await page.locator('[data-market-tool="portfolio"]').first().click();

  const sheet = page.locator('#marketSheet');
  await sheet.locator('button[data-vpu-positions]').click();
  await sheet.locator('.market-portfolio-section .market-list [data-market-ticker="AAPL"] .market-row__ticker').click();
  await expect(sheet).toHaveAttribute('data-ticker', 'AAPL');
  await expect(sheet).toHaveAttribute('data-return-view', 'portfolio');
  await page.keyboard.press('Escape');
  await expect(sheet).toBeVisible();
  await expect(sheet).toHaveAttribute('data-tool', 'portfolio');
  await expect(sheet).toHaveAttribute('data-ticker', '');
  await expect(sheet.locator('.market-detail-head h2')).toHaveText('As minhas posições');
  if (desktop) await expect(page.locator('body')).not.toHaveClass(/desktop-sidebar-collapsed/);

  await page.keyboard.press('Escape');
  await expect(sheet).toBeHidden();
  await expect(page.locator('#viewMarket')).toBeVisible();

  if (desktop) {
    await expect(page.locator('body')).not.toHaveClass(/desktop-sidebar-collapsed/);
    // A normal Market search must not acquire the portfolio return context.
    const search = page.locator('#marketSearch');
    await search.fill('AAPL');
    await search.press('Enter');
    await expect(sheet).toBeVisible();
    await expect(sheet).toHaveAttribute('data-ticker', 'AAPL');
    await expect(sheet).not.toHaveAttribute('data-return-view', 'portfolio');
    await page.keyboard.press('Escape');
    await expect(sheet).toBeHidden();
    await expect(page.locator('#viewMarket')).toBeVisible();

    // Likewise for a dossier opened directly from the native Carteira list.
    await page.locator('#sidebar [data-view="assets"]').click();
    const assets = page.locator('#viewAssets');
    await assets.getByRole('button',{name:'Abrir dossier de mercado'}).first().click();
    await expect(sheet).toBeVisible();
    await expect(sheet).toHaveAttribute('data-ticker', 'AAPL');
    await expect(sheet).not.toHaveAttribute('data-return-view', 'portfolio');
    await page.keyboard.press('Escape');
    await expect(sheet).toBeHidden();
    await expect(assets).toBeVisible();
    await expect(page.locator('body')).not.toHaveClass(/desktop-sidebar-collapsed/);
    await page.keyboard.press('Escape');
    await expect(page.locator('body')).toHaveClass(/desktop-sidebar-collapsed/);

    // The model overlay owns Escape if it appears above an open dossier.
    await assets.getByRole('button',{name:'Abrir dossier de mercado'}).first().click();
    await expect(sheet).toBeVisible();
    await page.waitForFunction(() => window.VestraModelValidation?.open);
    await page.evaluate(() => window.VestraModelValidation.open());
    const model = page.getByRole('dialog',{name:'Validação do modelo'});
    await expect(model).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(model).toBeHidden();
    await expect(sheet).toBeVisible();
    await expect(sheet).toHaveAttribute('data-ticker', 'AAPL');
  }
}

test('iPhone WebKit Escape from a portfolio dossier returns to positions', async ({page}) => {
  await checkPortfolioDossierKeyboardClose(page, false);
});

test('desktop WebKit Escape from a portfolio dossier returns to positions', async ({browser,baseURL}) => {
  const context = await browser.newContext({baseURL,viewport:{width:1363,height:936},serviceWorkers:'block'});
  try {
    await checkPortfolioDossierKeyboardClose(await context.newPage(), true);
  } finally {
    await context.close();
  }
});

async function checkPortfolioAlternativeEvidence(page, desktop) {
  // Real listings; deliberately let conviction improve while raw Score falls.
  const evidence = {quote_type:'EQUITY',sector:'Technology',value_pct:70,risk_gate:'clear',
    confidence_score:90,score_reliability:'robust',data_coverage_pct:90,critical_metric_coverage_pct:90};
  const stocks = [
    {...evidence,ticker:'AAPL',name:'Apple',score:60,valuation_signal:'overvalued',estimate_momentum_score:20},
    {...evidence,ticker:'MSFT',name:'Microsoft',score:58,valuation_signal:'undervalued',estimate_momentum_score:80},
  ];
  const fields = Object.keys(stocks[0]);
  await page.route('**/data/stocks-startup.json', route => route.fulfill({
    json:{layout:'field_rows_v1',fields,rows:stocks.map(stock=>fields.map(field=>stock[field]))},
  }));
  await page.route('**/data/dossiers/*.json', route => route.fulfill({json:{}}));
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(() => {
    state.settings.autoRefreshQuotes = false;
    state.assets = [{id:'alternative-aapl',ticker:'AAPL',name:'Apple',class:'Ações/ETFs',value:731}];
  });
  await page.locator(desktop ? '#sidebar [data-view="market"]' : '#navMarket').click();
  await page.waitForFunction(() => window.VestraMarket?.ensureLoaded);
  await page.evaluate(() => window.VestraMarket.ensureLoaded());
  await page.locator('[data-market-tool="portfolio"]').first().click();

  const sheet = page.locator('#marketSheet[data-tool="portfolio"]');
  await sheet.locator('button[data-vpu-open-analysis]').click();
  await sheet.locator('button[data-vpu-tab="optimize"]').click();
  await sheet.locator('button[data-vpu-guide="swap"]').click();
  const card = sheet.locator('[data-ux-kind="swap"]');
  const candidate = card.locator('.market-row[data-market-ticker="MSFT"] .market-row__meta');
  await expect(candidate).toBeVisible();
  await expect(candidate).toContainText('Alternativa a AAPL · Convicção +17 · Score Vestra -2');
  await expect(card).toContainText('A variação do Score Vestra é informativa.');
  await expect(card).not.toContainText('Score ≥3');
}

test('iPhone Portfolio alternatives distinguish conviction from a lower Score', async ({page}) => {
  await checkPortfolioAlternativeEvidence(page, false);
});

test('desktop Portfolio alternatives distinguish conviction from a lower Score', async ({browser,baseURL}) => {
  const context = await browser.newContext({baseURL,viewport:{width:1363,height:936},serviceWorkers:'block'});
  try {
    await checkPortfolioAlternativeEvidence(await context.newPage(), true);
  } finally {
    await context.close();
  }
});

async function checkPortfolioStressCoverage(page, desktop, partial) {
  const fixtures = {ticker:'AAPL', name:'Apple', quote_type:'EQUITY', sector:'Technology', currency:'USD'};
  const fields = Object.keys(fixtures);
  await page.route('**/data/stocks-startup.json', route => route.fulfill({
    json:{layout:'field_rows_v1', fields, rows:[Object.values(fixtures)]},
  }));
  await page.route('**/data/dossiers/*.json', route => route.fulfill({json:{}}));
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(missingResearch => {
    state.settings.autoRefreshQuotes = false;
    state.assets = [{id:'stress-aapl',ticker:'AAPL',name:'Apple',class:'Ações/ETFs',value:731}];
    if (missingResearch) state.assets.push({id:'stress-unmatched',ticker:'ZZSTRESS',name:'Posição sem research',class:'Ações/ETFs',value:731});
  }, partial);
  await page.locator(desktop ? '#sidebar [data-view="market"]' : '#navMarket').click();
  await page.waitForFunction(() => window.VestraMarket?.ensureLoaded);
  await page.evaluate(() => window.VestraMarket.ensureLoaded());
  await page.locator('[data-market-tool="portfolio"]').first().click();

  const sheet = page.locator('#marketSheet[data-tool="portfolio"]');
  await sheet.locator('button[data-vpu-open-analysis]').click();
  await sheet.locator('button[data-vpu-tab="monitor"]').click();
  await sheet.locator('button[data-vpu-support]').click();
  const stress = sheet.locator('.market-stress-test');
  await stress.locator('button[data-collapse-toggle]').click();
  await stress.locator('button[data-stress-scenario="usd"]').click();
  const usd = stress.locator('[data-stress-panel="usd"]');
  await expect(stress.locator('.market-data-age')).toHaveText(partial ? '50% coberto' : '100% coberto');
  await expect(usd.locator('.market-stress-kpis')).toContainText('-10.0%');
  await expect(usd.locator('.market-stress-kpis')).toContainText('Exposição forte100%');
  await expect(usd.locator('.market-stress-list')).toContainText('peso 100.0%');
  if (partial) {
    await expect(usd.getByText('Resultado parcial: só 50% da carteira analisada.')).toBeVisible();
    await expect(usd).toContainText('Impacto, resiliência, exposição e pesos referem-se só a essa parte.');
  } else {
    await expect(usd.getByText('Resultado parcial:',{exact:false})).toHaveCount(0);
  }
}

test('iPhone Portfolio stress result explains its partial denominator', async ({page}) => {
  await checkPortfolioStressCoverage(page, false, true);
});

test('desktop Portfolio stress distinguishes partial and full coverage', async ({browser,baseURL}) => {
  for (const partial of [true,false]) {
    const context = await browser.newContext({baseURL,viewport:{width:1363,height:936},serviceWorkers:'block'});
    try {
      await checkPortfolioStressCoverage(await context.newPage(), true, partial);
    } finally {
      await context.close();
    }
  }
});

test('iPhone/WebKit: a cold dossier hand-off cannot overwrite newer navigation', async ({page}) => {
  await page.route('**/nav-ownership-fixture.html', route => route.fulfill({
    contentType:'text/html',
    body:'<div id="marketSheet" data-tool="portfolio"><div id="marketSheetContent"></div></div><script src="/portfolio-sheet-navigation.js"></script>'
  }));
  await page.goto('/nav-ownership-fixture.html');
  const actual=await page.evaluate(async () => {
    let release;
    const pending=new Promise(resolve => { release=resolve; });
    const sh=document.getElementById('marketSheet');
    const renders=[];
    const api={openTicker(ticker){renders.push(ticker);sh.dataset.ticker=ticker;}};
    window.VestraMarketLoader={ensure:()=>pending};
    const older=window.VestraNavigation.openCompany('OLD',{origin:'portfolio'});
    window.VestraMarket=api;
    const newer=await window.VestraNavigation.openCompany('NEW',{origin:'market'});
    release(api);
    return {oldResult:await older,newer,renders,ticker:sh.dataset.ticker,returnView:sh.dataset.returnView||''};
  });
  expect(actual).toEqual({oldResult:false,newer:true,renders:['NEW'],ticker:'NEW',returnView:''});
});

test('iPhone/WebKit: portfolio coverage distinguishes no denominator from genuine zero and restores focus', async ({page}) => {
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated && typeof window.setView==='function');
  await page.evaluate(() => { state.settings.autoRefreshQuotes=false; window.setView('market'); });
  const button=page.locator('#viewMarket .market-portfolio-access[data-market-tool="portfolio"]');
  const sheet=page.locator('#marketSheet[data-tool="portfolio"]');
  const hero=sheet.locator('.vpu-overview');
  const coverage=sheet.locator('.market-portfolio-summary');
  const close=sheet.locator('[data-market-close].market-close-persistent');
  for(const sample of [
    {assets:[],expected:'',reason:'Ainda não tens posições'},
    {assets:[{id:'coverage-crypto',ticker:'BTC',name:'Bitcoin',class:'Cripto',value:400}],expected:'',reason:'Sem valor elegível para calcular cobertura'},
    {assets:[{id:'coverage-unpriced',ticker:'AAPL',name:'Apple',class:'Ações/ETFs',value:0}],expected:'',reason:'Sem valor elegível para calcular cobertura'},
    {assets:[{id:'coverage-missing',ticker:'VSTRUNCOV',name:'Posição sem research',class:'Ações/ETFs',value:400}],expected:'0',reason:'0%'},
  ]){
    await page.evaluate(assets=>{state.assets=assets;},sample.assets);
    await button.tap();
    await expect(sheet).toBeVisible();
    await expect(coverage).toHaveAttribute('data-vpu-coverage',sample.expected);
    await expect(hero).toContainText(sample.reason);
    if(sample.expected==='') await expect(hero).not.toContainText('Avaliação parcial da carteira');
    await close.tap();
    await expect(sheet).toBeHidden();
    await expect(button).toBeFocused();
  }
});
