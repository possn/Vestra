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
    return { qty: asset?.qty, costBasis: asset?.costBasis };
  });
  expect(positionState).toEqual({ qty: 3, costBasis: 315 });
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
