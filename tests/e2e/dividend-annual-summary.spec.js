const { test, expect } = require('@playwright/test');
test.use({ serviceWorkers: 'block' });

test('dividend summary excludes future payments and distinguishes annual summaries', async ({ page }) => {
  await page.clock.setFixedTime(new Date(2026, 5, 15, 12));
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(() => {
    state.divSummaries = [];
    state.dividends = [
      { date:'2024-12-01', grossAmount:90, netAmount:90 },
      { date:'2025-06-15', grossAmount:20, netAmount:20 },
      { date:'2025-10-01', grossAmount:40, netAmount:40 },
      { date:'2026-02-10', grossAmount:60, netAmount:60 },
      { date:'2026-06-16', grossAmount:500, netAmount:500 },
      { date:'2026-02-31', grossAmount:700, netAmount:700 },
    ];
    setView('dividends');
    setDivMode('summary');
  });
  const result = await page.evaluate(() => {
    const w=dividendRecordedWindow(state.dividends, new Date());
    return { ttm: w.ttm.map(x => x.date), gross: calcDividendYield().gross };
  });
  expect(result).toEqual({ ttm: ['2025-10-01','2026-02-10'], gross: 100 });
  const kpi = page.locator('#divSummaryKPIs');
  await expect(kpi).toContainText('Últimos 12 meses');
  await expect(kpi).not.toContainText('700,00');
  await page.evaluate(() => {
    state.dividends = [];
    state.divSummaries = [{ year: 2025, gross: 200, tax: 50, yieldPct: 2 }];
    setDivMode('summary');
  });
  await expect(kpi).toContainText('Resumo anual manual');
  await expect(kpi).not.toContainText('Últimos 12 meses');
});

test('manual annual dividend summary uses decimal yield and honors zero withholding', async ({ page }) => {
  await page.goto('/index.html');
  await page.waitForFunction(() => window.__vestraAppHydrated === true);
  await page.evaluate(() => {
    setView('dividends');
    setDivMode('summary');
  });
  await page.locator("#paneDivSummary details > summary").first().click();
  const selectedYear = page.locator('#divSummaryYear');
  const previousYear = await selectedYear.locator('option').nth(1).getAttribute('value');
  await selectedYear.selectOption(previousYear);
  await page.locator('input[name="divInputMode"][value="portfolio_yield"]').check();
  await page.locator('#divSummaryPortfolio').fill('10.000');
  await page.locator('#divSummaryYield_py').fill('2,071');
  await page.locator('#divSummaryRetRate_py').fill('0');
  // Simulate a quotes/import-driven redraw while the user is still editing.
  const result = await page.evaluate(() => { renderDividends(); return calcDivFromInputs(); });
  await expect(selectedYear).toHaveValue(previousYear);
  await expect(page.locator('#divSummaryYield_py')).toHaveValue('2,071');
  expect(result.valid).toBe(true);
  expect(result.gross).toBeCloseTo(207.1, 2);
  expect(result.net).toBeCloseTo(207.1, 2);
  expect(result.tax).toBe(0);
  expect(await page.evaluate(() => {
    document.getElementById('divSummaryYield_py').value = '2071';
    return calcDivFromInputs().valid;
  })).toBe(false);
});
