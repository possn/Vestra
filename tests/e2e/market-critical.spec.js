const { test, expect } = require('@playwright/test');
const fs = require('node:fs');

async function isolateExternalSearch(page) {
  // The critical journey uses Vestra's local canonical market index and dossier
  // shards. A direct Yahoo search request is only a secondary autocomplete path
  // and is CORS-blocked from the local CI origin in WebKit. Fulfil only that
  // external search endpoint deterministically so real Vestra JS exceptions
  // remain visible through `pageerror`.
  await page.route('https://query1.finance.yahoo.com/v1/finance/search**', async route => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ quotes: [], news: [], lists: [] })
    });
  });
}

async function openMarket(page) {
  await isolateExternalSearch(page);
  await page.goto('/index.html');
  await page.waitForFunction(() => typeof window.setView === 'function');
  await page.evaluate(() => window.setView('market'));
  await page.waitForFunction(() => window.VestraMarket && typeof window.VestraMarket.ensureLoaded === 'function');
  await page.evaluate(() => window.VestraMarket.ensureLoaded());
  await expect(page.locator('#viewMarket')).toBeVisible();
  await expect(page.locator('#marketSearch')).toBeVisible();
}

async function openTicker(page, ticker) {
  const search = page.locator('#marketSearch');
  await search.fill(ticker);
  const row = page.locator(`.market-row[data-market-ticker="${ticker}"]`).first();
  await expect(row).toBeVisible({ timeout: 15_000 });
  await row.click();
  const sheet = page.locator('#marketSheet');
  await expect(sheet).toBeVisible();
  await expect(sheet).toHaveAttribute('data-ticker', ticker);
  return sheet;
}

test('iPhone/WebKit: pesquisa -> dossier -> métricas -> tabs -> fechar -> reabrir', async ({ page }) => {
  const pageErrors = [];
  page.on('pageerror', error => pageErrors.push(error.message));

  // Exercise the new wire layout using all the repository's real startup rows,
  // even when the next production rebuild has not yet emitted v3.
  const source = JSON.parse(fs.readFileSync('data/stocks-startup.json', 'utf8'));
  const packed = source.layout === 'field_rows_v3' ? source : {
    ...source, layout: 'field_rows_v3', string_dictionaries: source.string_dictionaries || {},
    rows: source.rows.map(row => {
      const bits = Buffer.alloc(Math.ceil(row.length / 8));
      const values = [];
      row.forEach((value, i) => {
        if (value !== null) { bits[i >> 3] |= 1 << (i & 7); values.push(value); }
      });
      return [bits.toString('hex'), ...values];
    }),
  };
  let served = 0;
  await page.route('**/data/stocks-startup.json', async route => {
    served++;
    await route.fulfill({ json: packed });
  });
  await openMarket(page);
  expect(served).toBeGreaterThan(0);
  const loaded = await page.evaluate(() => window.VestraMarketStaticUniverse.getStocks().length);
  expect(loaded).toBe(packed.rows.length);
  const health = page.locator('#vestraDataHealth');
  await expect(health).toBeVisible({ timeout: 15_000 });
  const healthSummary = health.locator('summary');
  // Freshness health distinguishes the published reference build from live quote
  // state. A clean browser profile can legitimately start in reference-only mode
  // until the first live quote refresh has been persisted.
  await expect(healthSummary).toContainText(/Dados de referência atualizados|Referência por atualizar|Atualização pendente|Cotações (?:atualizadas|antigas|parciais)|Atenção às cotações|Estado das cotações indisponível/);
  await expect(healthSummary).not.toContainText('Dados ·');
  await healthSummary.click();
  await expect(health).toContainText('Universo verificado');

  const sheet = await openTicker(page, 'MSFT');

  await expect(sheet.locator('.market-detail-head h2')).toHaveText('MSFT');
  await expect(sheet.locator('[data-live-field="current_price"]')).toBeVisible();
  await expect(sheet.locator('.market-dossier-price-row')).toContainText('MARKET CAP');
  await expect(sheet.locator('.market-dossier-price-row')).not.toContainText('FORWARD P/E');
  await expect(sheet.locator('.market-tabs')).toBeVisible();
  await expect(sheet.locator('#marketSheetContent svg').first()).toBeVisible();

  const watchStar = page.locator('#marketDossierActionPortal [data-portal-watch]');
  const frozenClose = page.locator('#marketDossierActionPortal [data-portal-close]');
  await expect(watchStar).toBeVisible();
  await expect(frozenClose).toBeVisible();
  const [watchBox, closeBox] = await Promise.all([watchStar.boundingBox(), frozenClose.boundingBox()]);
  expect(watchBox).toBeTruthy();
  expect(closeBox).toBeTruthy();
  expect(Math.abs(watchBox.y - closeBox.y)).toBeLessThanOrEqual(2);
  const actionGap = closeBox.x - (watchBox.x + watchBox.width);
  expect(actionGap).toBeGreaterThanOrEqual(6);
  expect(actionGap).toBeLessThanOrEqual(12);

  const valuationTab = sheet.locator('[data-detail-tab="valuation"]');
  await valuationTab.click();
  await expect(valuationTab).toHaveClass(/is-active/);
  await expect(sheet.locator('#marketDetailBody')).not.toBeEmpty();

  const financialTab = sheet.locator('[data-detail-tab="financials"]');
  await financialTab.click();
  await expect(financialTab).toHaveClass(/is-active/);
  await expect(sheet.locator('#marketDetailBody')).not.toBeEmpty();

  await sheet.locator('.market-sheet__panel').evaluate(el => { el.scrollTop = el.scrollHeight; });
  const persistentClose = page.locator('#marketDossierActionPortal [data-portal-close]');
  await expect(persistentClose).toBeVisible();
  await expect(sheet.locator('#marketSheetContent .market-detail-actions [data-market-close]')).toBeHidden();
  await persistentClose.click();
  await expect(sheet).toBeHidden();

  const row = page.locator('.market-row[data-market-ticker="MSFT"]').first();
  await row.click();
  await expect(sheet).toBeVisible();
  await expect(sheet.locator('.market-detail-head h2')).toHaveText('MSFT');
  await expect(sheet.locator('#marketDetailBody')).not.toBeEmpty();

  expect(pageErrors, `Browser page errors: ${pageErrors.join(' | ')}`).toEqual([]);
});

test('iPhone/WebKit: ETF discovery opens a usable fund dossier', async ({ page }) => {
  const pageErrors = [];
  page.on('pageerror', error => pageErrors.push(error.message));

  await openMarket(page);
  await page.locator('[data-market-mode="funds"]').click();
  await expect(page.locator('.market-etf-theme-grid')).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('#marketPrimary .market-row[data-market-ticker]')).toHaveCount(0);

  const firstTheme = page.locator('[data-market-fund-theme]:not([data-market-fund-theme=""])').first();
  await expect(firstTheme).toBeVisible();
  await firstTheme.click();

  const firstFund = page.locator('#marketPrimary .market-row[data-market-ticker]').first();
  await expect(firstFund).toBeVisible({ timeout: 15_000 });
  const ticker = await firstFund.getAttribute('data-market-ticker');
  expect(ticker).toBeTruthy();

  await firstFund.click();
  const sheet = page.locator('#marketSheet');
  await expect(sheet).toBeVisible();
  await expect(sheet).toHaveAttribute('data-ticker', ticker);
  await expect(sheet.locator('.market-kicker').first()).toHaveText('ETF / Fundo');
  await expect(sheet.locator('[data-detail-tab="overview"]')).toHaveClass(/is-active/);
  await expect(sheet.locator('#marketDetailBody')).not.toBeEmpty();

  const persistentClose = page.locator('#marketDossierActionPortal [data-portal-close]');
  await expect(persistentClose).toBeVisible();
  await persistentClose.click();
  await expect(sheet).toBeHidden();

  expect(pageErrors, `Browser page errors: ${pageErrors.join(' | ')}`).toEqual([]);
});

test('iPhone/WebKit: global ticker opens live and persists locally across reload', async ({ page }) => {
  const pageErrors = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  const ticker = 'E2EVS';

  await isolateExternalSearch(page);
  await page.goto('/index.html');
  await page.waitForFunction(() => typeof window.setView === 'function' && !!window.VestraMarketLoader);
  await page.evaluate(() => window.setView('market'));
  await page.waitForFunction(() => !!window.VestraLearnedUniverse && !!window.VestraGlobalMarketSearch);

  await page.route(/\/quote\?ticker=E2EVS(?:&|$)/, async route => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ticker, provider_symbol: ticker, retrieval_ticker: ticker,
        name: 'Vestra Synthetic Systems', exchange: 'NMS',
        quote_type: 'EQUITY', currency: 'USD', price: 42.5
      }),
    });
  });

  await page.route(/\/market\?ticker=E2EVS(?:&|$)/, async route => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ticker, provider_symbol: ticker, retrieval_ticker: ticker,
        name: 'Vestra Synthetic Systems', exchange: 'NMS',
        quote_type: 'EQUITY', currency: 'USD', current_price: 42.5,
        market_cap: 1200000000, forward_pe: 18.2, price_to_book: 3.1,
        roe: 0.18, fcf_yield: 0.052, revenue_growth: 0.14,
        earnings_growth: 0.17, operating_margin: 0.21, profit_margin: 0.16,
        debt_to_equity: 0.4, current_ratio: 1.8, fifty_two_week_high: 55,
        fifty_two_week_low: 38, sector: 'Technology', industry: 'Software',
        country: 'United States'
      }),
    });
  });

  await page.route(/\/learned-universe$/, async route => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ ok: true }),
    });
  });
  const search = page.locator('#marketSearch');
  await expect(search).toBeVisible();
  await search.fill(ticker);

  const globalRow = page.locator(`[data-vestra-global-ticker="${ticker}"]`).first();
  await expect(globalRow).toBeVisible({ timeout: 15_000 });
  await globalRow.click();

  const sheet = page.locator('#marketSheet');
  await expect(sheet).toBeVisible();
  await expect(sheet).toHaveAttribute('data-ticker', ticker);
  await expect(sheet.locator('.market-detail-head h2')).toHaveText(ticker);
  await expect(sheet).not.toHaveAttribute('data-tool', 'remote-live');
  expect(await sheet.locator('[data-detail-tab]').count()).toBeGreaterThanOrEqual(7);
  await expect(sheet).not.toContainText('DOSSIER GLOBAL · LIVE');

  const learnedBeforeReload = await page.evaluate(async learnedTicker => {
    const rows = await window.VestraLearnedUniverse.list();
    return rows.find(row => row.ticker === learnedTicker) || null;
  }, ticker);
  expect(learnedBeforeReload).toBeTruthy();
  expect(learnedBeforeReload.ticker).toBe(ticker);
  expect(learnedBeforeReload.provider_symbol).toBe(ticker);
  expect(learnedBeforeReload.identity_verified).toBe(true);
  expect(learnedBeforeReload.validation_count).toBeGreaterThanOrEqual(1);

  await page.reload();
  await page.waitForFunction(() => typeof window.setView === 'function' && !!window.VestraMarketLoader);
  await page.evaluate(() => window.setView('market'));
  await page.waitForFunction(() => !!window.VestraLearnedUniverse);
  const learnedAfterReload = await page.evaluate(async learnedTicker => {
    const rows = await window.VestraLearnedUniverse.list();
    return rows.find(row => row.ticker === learnedTicker) || null;
  }, ticker);
  expect(learnedAfterReload).toBeTruthy();
  expect(learnedAfterReload.ticker).toBe(ticker);

  expect(pageErrors, `Browser page errors: ${pageErrors.join(' | ')}`).toEqual([]);
});

test('iPhone/WebKit: portfolio alternative card opens dossier and watch star stays separate', async ({ page }) => {
  const pageErrors = [];
  page.on('pageerror', error => pageErrors.push(error.message));

  await isolateExternalSearch(page);
  await page.goto('/index.html');
  await page.waitForFunction(() => typeof window.setView === 'function' && !!window.VestraMarketLoader);
  await page.evaluate(() => window.setView('market'));
  await page.waitForFunction(() => !!window.VestraMarket?.__lazyDossiersInstalled);
  await expect(page.locator('#viewMarket')).toBeVisible();
  await page.locator('.market-portfolio-access').click();

  const sheet = page.locator('#marketSheet');
  await expect(sheet).toBeVisible({ timeout: 15_000 });
  await expect(sheet).toHaveAttribute('data-tool', 'portfolio');
  await expect(sheet).toHaveAttribute('data-ticker', '');

  const installFixture = async () => {
    await page.evaluate(() => {
      document.getElementById('e2ePortfolioAlternative')?.remove();
      const content = document.getElementById('marketSheetContent');
      const card = document.createElement('div');
      card.id = 'e2ePortfolioAlternative';
      card.className = 'market-detail-card';
      card.dataset.collapsible = '1';
      card.style.cssText = 'position:relative;z-index:10000;margin:24px 12px 32px;padding:12px;background:var(--card);border-radius:18px;';
      card.innerHTML = '<div class="market-row" data-market-ticker="MSFT"><div><strong>MSFT</strong><span>Microsoft Corporation</span></div><button type="button" class="market-watch" data-market-watch="MSFT">☆</button></div>';
      content.appendChild(card);
    });
  };

  await installFixture();
  let alternative = page.locator('#e2ePortfolioAlternative .market-row[data-market-ticker="MSFT"]');
  await expect(alternative).toBeVisible();

  await alternative.locator('[data-market-watch="MSFT"]').click();
  await expect(sheet).toHaveAttribute('data-tool', 'portfolio');
  await expect(sheet).toHaveAttribute('data-ticker', '');

  await installFixture();
  alternative = page.locator('#e2ePortfolioAlternative .market-row[data-market-ticker="MSFT"]');
  await alternative.click({ position: { x: 32, y: 22 } });

  await expect(sheet).toHaveAttribute('data-ticker', 'MSFT');
  await expect(sheet.locator('.market-detail-head h2')).toHaveText('MSFT');
  await expect(sheet).toHaveAttribute('data-return-view', 'portfolio');
  await expect(sheet.locator('#marketDetailBody')).not.toBeEmpty();

  expect(pageErrors, `Browser page errors: ${pageErrors.join(' | ')}`).toEqual([]);
});


test('iPhone/WebKit: weekly rotation stays compact and explicit', async ({ page }) => {
  const pageErrors = [];
  page.on('pageerror', error => pageErrors.push(error.message));

  await openMarket(page);
  const rotation = page.locator('.market-rotation');
  await expect(rotation).toBeVisible({ timeout: 15_000 });
  await expect(rotation.locator('h4')).toHaveText('Para onde está a rodar o mercado?');

  // The primary state is deliberately concise: no always-visible explanatory summary.
  await expect(rotation.locator('.market-rotation-summary')).toHaveCount(0);

  const waiting = await rotation.evaluate(el => el.classList.contains('market-rotation--waiting'));
  if (!waiting) {
    const groups = rotation.locator('.market-rotation-group');
    const titles = await groups.locator('.market-rotation-group__head strong').allTextContents();
    expect(titles[0]).toBe('Entradas por preço');
    expect(titles.at(-1)).toBe('Saídas por preço');
    expect(titles.length).toBeGreaterThanOrEqual(2);
    expect(titles.length).toBeLessThanOrEqual(3);
    if (titles.length === 3) expect(titles[1]).toBe('A ganhar força relativa');

    for (let i = 0; i < titles.length; i += 1) {
      expect(await groups.nth(i).locator('.market-rotation-row').count()).toBeLessThanOrEqual(3);
    }

    const method = rotation.locator('.market-rotation-method');
    await expect(method.locator('summary')).toHaveText('Como é calculado?');
    await expect(method.locator('.market-rotation-method__body')).toBeHidden();
    await method.locator('summary').click();
    await expect(method.locator('.market-rotation-method__body')).toBeVisible();
    if (titles.includes('A ganhar força relativa')) {
      await expect(method.locator('.market-rotation-method__body')).toContainText('sem chamar “entrada” a um retorno ainda negativo');
      await expect(groups.nth(1).locator('.market-rotation-group__head small')).toContainText('não implica entrada líquida');
    }

    const explanatoryColors = await rotation.locator('.market-rotation-group__head small, .market-rotation-method summary').evaluateAll(nodes =>
      nodes.map(node => getComputedStyle(node).color)
    );
    expect(explanatoryColors.length).toBeGreaterThan(0);
    expect(explanatoryColors.every(color => color !== 'rgb(255, 255, 255)' && color !== 'rgba(255, 255, 255, 1)')).toBe(true);
  } else {
    await expect(rotation.locator('.market-rotation-wait-copy')).toHaveText('A formar a primeira leitura semanal.');
  }

  expect(pageErrors, `Browser page errors: ${pageErrors.join(' | ')}`).toEqual([]);
});


test('iPhone/WebKit: shared Worker hydrates into legacy blank settings', async ({ page }) => {
  const worker = 'https://delicate-bar-cc80.pedrossnunes.workers.dev';
  await page.addInitScript(() => {
    localStorage.setItem('PF_STATE_V6', JSON.stringify({
      settings: { currency: 'EUR', workerUrl: '' },
      assets: [{ id: 'legacy-worker-fixture', class: 'Ações/ETFs', name: 'Fixture', ticker: 'MSFT', value: 100 }],
      liabilities: [], transactions: [], bankTransactions: [], dividends: [], divSummaries: [], history: [],
      brokerData: { files: [], events: [], positions: [] }, priceHistory: {}, fxHistory: {}
    }));
  });

  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(() => window.setView('settings'));

  const input = page.locator('#settingsWorkerUrl');
  await expect(input).toHaveValue(worker);
  await expect(page.locator('#quoteSyncStatus')).not.toHaveText('Worker por configurar');

  const runtimeWorker = await page.evaluate(() => window.VestraRuntimeConfig?.workerUrl || '');
  expect(runtimeWorker).toBe(worker);
});
