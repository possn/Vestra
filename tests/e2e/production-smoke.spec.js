const { test, expect } = require('@playwright/test');

const PREFERRED_SENTINELS = [
  'MSFT', 'AAPL', 'NVDA', 'AMZN', 'META', 'GOOGL', 'JPM', 'XOM', 'TSLA', 'V'
];
const REQUIRED_STARTUP_FIELDS = ['ticker', 'name', 'score', 'currency', 'quote_type', 'dossier_shard'];
const STARTUP_PAYLOAD_FILES = ['stocks-startup.json', 'stocks-index.json', 'stocks.json'];

function urlFromBase(base, relative) {
  return new URL(relative, base).toString();
}

function unpackStartupRow(payload, values, rowIndex) {
  if (!Array.isArray(values)) throw new Error(`Invalid startup row ${rowIndex}: not an array`);
  const fields = payload.fields;
  // The published columnar contract intentionally trims trailing null cells.
  // Rows may be shorter than fields but must never contain surplus cells.
  const masked = payload.layout === 'field_rows_v3';
  if (!masked && values.length > fields.length) {
    throw new Error(`Invalid startup row ${rowIndex}: ${values.length} cells exceed ${fields.length} fields`);
  }
  const dictionaries = payload.layout !== 'field_rows_v1' ? payload.string_dictionaries : {};
  if (!dictionaries || typeof dictionaries !== 'object' || Array.isArray(dictionaries)) {
    throw new Error('Invalid startup dictionaries');
  }
  let dense = values;
  if (masked) {
    const mask = values[0];
    if (typeof mask !== 'string' || mask.length > 2 * Math.ceil(fields.length / 8) || !/^(?:[a-f0-9]{2})*$/.test(mask)) {
      throw new Error(`Invalid startup null mask in row ${rowIndex}`);
    }
    const bytes = Array.from({ length: mask.length / 2 }, (_, i) => parseInt(mask.slice(2*i, 2*i+2), 16));
    if (bytes.length && bytes[bytes.length - 1] === 0) throw new Error(`Noncanonical null mask in row ${rowIndex}`);
    dense = [];
    let cell = 1;
    for (let i = 0; i < bytes.length * 8; i += 1) {
      if (bytes[i >> 3] & (1 << (i & 7))) {
        if (i >= fields.length || cell >= values.length || values[cell] === null) throw new Error(`Invalid masked cell in row ${rowIndex}`);
        while (dense.length < i) dense.push(null);
        dense.push(values[cell++]);
      }
    }
    if (cell !== values.length) throw new Error(`Surplus masked cells in row ${rowIndex}`);
  }
  const out = {};
  for (let i = 0; i < dense.length; i += 1) {
    let value = dense[i];
    const options = dictionaries?.[String(i)];
    if (options !== undefined && value !== null) {
      if (!Array.isArray(options)) {
        throw new Error(`Invalid dictionary in startup field ${fields[i]}`);
      }
      if (!Number.isInteger(value) || value < 0 || value >= options.length) {
        throw new Error(`Invalid categorical code in startup row ${rowIndex}, field ${fields[i]}`);
      }
      value = options[value];
      if (typeof value !== 'string') {
        throw new Error(`Invalid decoded category in startup row ${rowIndex}, field ${fields[i]}`);
      }
    }
    out[fields[i]] = value;
  }
  return out;
}

test('independent startup decoder preserves dictionary values, nulls and v3 mask integrity', () => {
  const payload = { layout: 'field_rows_v3', fields: ['ticker','missing','score','flag','quote_type'], string_dictionaries: { 4: ['EQUITY','ETF'] } };
  expect(unpackStartupRow(payload, ['1d','EQIX',0,false,0], 0)).toEqual({ticker:'EQIX',missing:null,score:0,flag:false,quote_type:'EQUITY'});
  expect(unpackStartupRow(payload, [''], 0)).toEqual({});
  for (const row of [['01'],['01',null],['00'],['80','outside'],['01','EQIX','extra'],['zz',1],['0100','EQIX'],['10',3]]) {
    expect(() => unpackStartupRow(payload, row, 0)).toThrow();
  }
  expect(unpackStartupRow({...payload,layout:'field_rows_v2'}, ['EQIX',null,0,false,0], 0)).toEqual({ticker:'EQIX',missing:null,score:0,flag:false,quote_type:'EQUITY'});
});

async function isolateExternalSearch(page) {
  // Vestra's published compact universe + dossier shards are the primary path used
  // by this smoke. Yahoo's direct autocomplete endpoint rejects browser CORS in
  // WebKit, so isolate only that secondary external request. All Vestra pageerror
  // exceptions remain observable and still fail the smoke.
  await page.route('https://query1.finance.yahoo.com/v1/finance/search**', async route => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ quotes: [], news: [], lists: [] })
    });
  });
}

test('GitHub Pages: compact startup data and representative market dossiers are usable on iPhone/WebKit', async ({ page, request, baseURL }) => {
  const pageErrors = [];
  const browserStartupRequests = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  page.on('request', req => {
    try {
      const pathname = new URL(req.url()).pathname;
      const filename = pathname.split('/').pop();
      if (STARTUP_PAYLOAD_FILES.includes(filename)) browserStartupRequests.push(filename);
    } catch (_) {}
  });

  const indexURL = urlFromBase(baseURL, 'index.html');
  const startupURL = urlFromBase(baseURL, 'data/stocks-startup.json');
  const manifestURL = urlFromBase(baseURL, 'data/dossiers-manifest.json');
  const marketURL = urlFromBase(baseURL, 'market.js');

  console.log('[production-smoke] Fetching published index, startup, manifest and market bundle');
  const [indexResponse, startupResponse, manifestResponse, marketResponse] = await Promise.all([
    request.get(indexURL, { failOnStatusCode: false, timeout: 15_000 }),
    request.get(startupURL, { failOnStatusCode: false, timeout: 15_000 }),
    request.get(manifestURL, { failOnStatusCode: false, timeout: 15_000 }),
    request.get(marketURL, { failOnStatusCode: false, timeout: 15_000 })
  ]);

  expect(indexResponse.ok(), `index.html returned ${indexResponse.status()}`).toBeTruthy();
  expect(startupResponse.ok(), `stocks-startup returned ${startupResponse.status()}`).toBeTruthy();
  expect(manifestResponse.ok(), `dossiers-manifest returned ${manifestResponse.status()}`).toBeTruthy();
  expect(marketResponse.ok(), `market.js returned ${marketResponse.status()}`).toBeTruthy();
  expect(await indexResponse.text()).toContain('<title>Vestra</title>');

  // Validate the payload the production loader prefers. This must fail closed:
  // a missing/malformed compact payload may still let the UI work via the legacy
  // index fallback, but that would silently lose the startup-performance rollout.
  console.log('[production-smoke] Published payloads fetched; validating columnar data');
  const startup = await startupResponse.json();
  expect(['field_rows_v1', 'field_rows_v2', 'field_rows_v3']).toContain(startup?.layout);
  if (startup.layout !== 'field_rows_v1') {
    expect(startup.string_dictionaries && typeof startup.string_dictionaries === 'object').toBeTruthy();
  }
  expect(Array.isArray(startup?.fields)).toBeTruthy();
  expect(Array.isArray(startup?.rows)).toBeTruthy();
  expect(startup.fields.length).toBeGreaterThan(5);
  expect(startup.rows.length).toBeGreaterThan(100);
  for (const field of REQUIRED_STARTUP_FIELDS) {
    expect(startup.fields, `stocks-startup missing required field ${field}`).toContain(field);
  }

  console.log('[production-smoke] Startup parsed; validating manifest');
  const manifest = await manifestResponse.json();
  const tickers = manifest?.tickers || {};
  const manifestTickerCount = Object.keys(tickers).length;
  expect(manifestTickerCount).toBeGreaterThan(100);
  expect(startup.rows.length, 'stocks-startup and dossier manifest cardinality diverged').toBe(manifestTickerCount);
  if (Number.isFinite(Number(manifest?.ticker_count))) {
    expect(Number(manifest.ticker_count)).toBe(manifestTickerCount);
  }

  console.log('[production-smoke] Manifest validated; decoding ' + startup.rows.length + ' startup rows');
  const startupRows = startup.rows.map((values, index) => unpackStartupRow(startup, values, index));
  console.log('[production-smoke] Startup rows decoded');
  const startupTickers = new Set(
    startupRows
      .map(row => String(row.ticker || '').trim().toUpperCase())
      .filter(Boolean)
  );
  expect(startupTickers.size, 'stocks-startup contains missing/duplicate ticker identities').toBe(manifestTickerCount);

  // New market index retains bounded, genuine company activities. Their presence
  // is measured on the decoded data, not inferred from sector taxonomy.
  const summaries = startupRows.filter(row =>
    typeof row.business_summary === 'string' && row.business_summary.trim().length >= 22
    && row.business_summary.length <= 105
  );
  expect(summaries.length, 'Published market startup is missing all company business summaries').toBeGreaterThan(0);

  const sentinels = PREFERRED_SENTINELS.filter(ticker => tickers[ticker]).slice(0, 5);
  expect(
    sentinels.length,
    `Expected at least five stable sentinels in published manifest; found: ${sentinels.join(', ')}`
  ).toBeGreaterThanOrEqual(5);

  // Market breadth is a production contract too. Select live representatives
  // dynamically so the smoke covers London identity/hydration and an ETF without
  // coupling the test to one specific fund or FTSE constituent forever.
  const ukEquity = startupRows.find(row => {
    const ticker = String(row.ticker || '').toUpperCase();
    return ticker.endsWith('.L') && String(row.quote_type || '').toUpperCase() !== 'ETF' && tickers[ticker];
  });
  const etf = startupRows.find(row => {
    const ticker = String(row.ticker || '').toUpperCase();
    return String(row.quote_type || '').toUpperCase() === 'ETF' && tickers[ticker];
  });
  expect(ukEquity?.ticker, 'Expected at least one London-listed equity in published startup data').toBeTruthy();
  expect(etf?.ticker, 'Expected at least one ETF in published startup data').toBeTruthy();

  const etfTicker = String(etf.ticker).toUpperCase();
  const journeyTickers = Array.from(new Set([
    ...sentinels,
    String(ukEquity.ticker).toUpperCase(),
    etfTicker,
  ]));
  for (const ticker of journeyTickers) {
    expect(startupTickers.has(ticker), `${ticker} missing from published stocks-startup`).toBeTruthy();
  }

  // Verify the actual published dossier shard for every representative before
  // opening UI. This catches a manifest/index publication that points at a stale
  // or missing shard even when the initial market list itself still renders.
  console.log('[production-smoke] Validating ' + journeyTickers.length + ' published dossier shards');
  for (const ticker of journeyTickers) {
    const shard = tickers[ticker];
    const shardResponse = await request.get(
      urlFromBase(baseURL, `data/dossiers/${encodeURIComponent(shard)}.json`),
      { failOnStatusCode: false, timeout: 15_000 }
    );
    expect(shardResponse.ok(), `${ticker} shard ${shard} returned ${shardResponse.status()}`).toBeTruthy();
    const payload = await shardResponse.json();
    expect(payload?.stocks?.[ticker], `${ticker} missing from published shard ${shard}`).toBeTruthy();
  }

  console.log('[production-smoke] Shards validated; starting iPhone WebKit UI journey');
  await isolateExternalSearch(page);
  await page.goto('index.html', { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => typeof window.setView === 'function');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(() => window.setView('market'));
  await expect(page.locator('#viewMarket')).toBeVisible();

  const search = page.locator('#marketSearch');
  await expect(search).toBeVisible();

  // Equities appear in the Discover result list. Funds intentionally remain in
  // their own Discover mode, but the global search suggestions include both
  // equities and ETFs and must open an exact ETF dossier from the same search box.
  for (const [index, ticker] of journeyTickers.entries()) {
    console.log('[production-smoke] Opening dossier ' + ticker);
    await search.fill(ticker);

    if (ticker === etfTicker) {
      const suggestion = page.locator(`#marketSuggestions [data-market-ticker="${ticker}"]`).first();
      await expect(suggestion, `${ticker} missing from global market suggestions`).toBeVisible({ timeout: 20_000 });
      await expect(suggestion.locator('.market-suggestion__type')).toContainText('ETF');
      await suggestion.click();
    } else {
      const row = page.locator(`.market-row[data-market-ticker="${ticker}"]`).first();
      await expect(row, `${ticker} missing from published market search`).toBeVisible({ timeout: 20_000 });
      await row.click();
    }

    if (index === 0) {
      expect(
        browserStartupRequests,
        `Expected browser to load stocks-startup.json; observed: ${browserStartupRequests.join(', ') || 'none'}`
      ).toContain('stocks-startup.json');
      expect(
        browserStartupRequests,
        `Production browser unexpectedly fell back to stocks-index.json; observed: ${browserStartupRequests.join(', ')}`
      ).not.toContain('stocks-index.json');
      expect(
        browserStartupRequests,
        `Production browser unexpectedly fell back to stocks.json; observed: ${browserStartupRequests.join(', ')}`
      ).not.toContain('stocks.json');
    }

    const sheet = page.locator('#marketSheet');
    await expect(sheet, `${ticker} dossier did not open`).toBeVisible({ timeout: 15_000 });
    await expect(sheet).toHaveAttribute('data-ticker', ticker);
    await expect(sheet.locator('.market-detail-head h2')).toHaveText(ticker);
    await expect(sheet.locator('#marketDetailBody')).not.toBeEmpty();

    // Canonical iPhone dossier contract: body-level portal owns the visible
    // close action so WebKit cannot move it with the scrolling sheet.
    const persistentClose = sheet.locator(':scope > .market-close-persistent[data-market-close]');
    await expect(persistentClose).toBeHidden();
    const portalClose = page.locator('#marketDossierActionPortal .market-close--portal[data-portal-close]');
    await expect(portalClose, `${ticker} portal dossier close missing`).toBeVisible();
    const inlineClose = sheet.locator('#marketSheetContent .market-detail-actions [data-market-close]').first();
    await expect(inlineClose).toBeHidden();
    await portalClose.click();
    await expect(sheet).toBeHidden();
  }

  expect(pageErrors, `Production browser errors: ${pageErrors.join(' | ')}`).toEqual([]);
});
