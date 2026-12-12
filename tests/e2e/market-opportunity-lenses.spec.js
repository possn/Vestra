const { test, expect } = require('@playwright/test');

const candidate = (ticker, extra = {}) => ({
  ticker,
  name: `${ticker} Corp`,
  quote_type: 'EQUITY',
  score: 70,
  data_coverage_pct: 80,
  confidence_score: 75,
  critical_metric_coverage_pct: 70,
  score_reliability: 'good',
  risk_gate: 'low',
  opportunity_eligible: true,
  opportunity_timing_score: 60,
  ...extra,
});

async function waitForLaunch(page) {
  await page.goto('/index.html');
  await expect(page.locator('#appLoadingOverlay')).toBeHidden({ timeout: 10_000 });
  await page.locator('#navMarket').tap();
  await page.waitForFunction(() => Boolean(window.VestraMarketOpportunityLenses && window.VestraMarketOpportunities));
}

test('iPhone/WebKit: each opportunity lens ranks canonical Discovery independently', async ({ page }) => {
  const pageErrors = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  await waitForLaunch(page);

  await page.evaluate((rows) => {
    window.VestraMarketStaticUniverse = { getStocks: () => rows };
    const fixture = document.createElement('section');
    fixture.id = 'lensFixture';
    fixture.className = 'market-section';
    // The synthetic list must occupy a hittable top-level layer on iPhone;
    // otherwise the fixed market shell can receive the click instead.
    fixture.style.cssText = 'position:fixed;left:8px;right:8px;top:96px;z-index:2147483647;max-height:70vh;overflow:auto;background:#fff;';
    fixture.innerHTML = `
      <div class="market-section__head"><div><h3>Oportunidades agora</h3><p></p></div></div>
      <div class="market-list"></div>`;
    document.querySelector('#viewMarket').prepend(fixture);
    window.VestraMarketOpportunityLenses.select('all');
  }, [
    candidate('EARLY', { market_return_asof_date: new Date().toISOString().slice(0,10), market_return_5d_pct: 3, market_return_20d_pct: 4, estimate_signal: 'improving', opportunity_revision_evidence: 'current', recovery_status: '', thesis_direction: 'up', opportunity_timing_score: 68 }),
    candidate('LIMITED', { market_return_asof_date: new Date().toISOString().slice(0,10), market_return_5d_pct: 2, market_return_20d_pct: -4,
      estimate_signal: 'improving', opportunity_revision_evidence: 'limited', recovery_status: 'unconfirmed', thesis_direction: 'stable', opportunity_timing_score: 68 }),
    candidate('SUPPORTED', { market_return_asof_date: new Date().toISOString().slice(0,10), market_return_5d_pct: 2, market_return_20d_pct: -4,
      estimate_signal: 'improving', opportunity_revision_evidence: 'current', recovery_status: 'unconfirmed', thesis_direction: 'stable', opportunity_timing_score: 68 }),
    candidate('RECOV', { estimate_signal: 'improving', recovery_status: 'confirmed', opportunity_timing_score: 66 }),
    candidate('ESTONLY', { estimate_signal: 'improving', thesis_direction: 'up', recovery_status: 'unconfirmed', opportunity_timing_score: 67 }),
    candidate('FAILREC', { estimate_signal: 'improving', thesis_direction: 'up', recovery_status: 'failed', opportunity_timing_score: 67 }),
    candidate('LOW52', { low52_above_low_pct: 2.1, low52_status: 'watch', low52_price_low: 7.5, low52_price_high: 12.5,
      low52_price_basis: 'observed_weekly_closes_approximately_52weeks',
      low52_observed_last_session: new Date().toISOString().slice(0,10), opportunity_timing_score: 55 }),
    candidate('NOTIMING', {
      opportunity_timing_score: null,
      fair_value_upside_pct: 25,
      opportunity_upside_support: 'moderate',
      valuation_signal: 'undervalued',
    }),
    candidate('VALUE', {
      fair_value_upside_pct: 34,
      margin_of_safety_pct: 12,
      valuation_signal: 'undervalued',
      valuation_confidence: 'high',
      valuation_method_count: 3,
      valuation_dispersion_pct: 18,
      estimate_signal: 'improving',
      estimate_momentum_score: 70,
      analyst_eps_revisions_up_30d: 4,
      analyst_eps_revisions_down_30d: 1,
      analyst_snapshot_age_days: 1,
      analyst_refresh_state: 'fresh',
      analyst_coverage_pct: 80,
      estimate_confidence: 'high',
      opportunity_upside_support: 'strong',
      opportunity_valuation_evidence: 'robust',
      opportunity_valuation_method_count: 3,
      opportunity_revision_evidence: 'current',
      opportunity_market_regime: 'supportive',
      opportunity_rotation_signal: 'inflow',
      opportunity_rotation_theme: 'Semiconductors',
      opportunity_event_risk: 'none',
      opportunity_timing_score: 57,
    }),
  ]);

  const fixture = page.locator('#lensFixture');
  const bar = fixture.locator('.vestra-opportunity-lenses');
  await expect(bar).toBeVisible();
  const select = async (lens, ticker) => {
    const button = bar.locator(`[data-vestra-lens="${lens}"]`);
    await button.tap();
    await expect(button).toHaveClass(/is-active/);
    await expect(button).toHaveAttribute('aria-pressed', 'true');
    await expect(fixture.locator(`[data-market-ticker="${ticker}"]`)).toBeVisible();
    return fixture.locator('.market-row').evaluateAll(rows => rows.map(row => row.dataset.marketTicker));
  };
  const low52 = await select('low52', 'LOW52');
  expect(low52).toEqual(['LOW52']);
  const emerging = await select('emerging', 'EARLY');
  expect(emerging).toContain('EARLY');
  expect(emerging).toContain('SUPPORTED');
  expect(emerging).not.toContain('LIMITED');
  expect(emerging).not.toContain('ESTONLY');
  expect(emerging).not.toContain('FAILREC');
  // Same ticker and same Discovery score, but changed evidence: the old
  // ticker:rounded-score signature left stale thesis text on screen.
  await expect(fixture.locator('[data-market-ticker="EARLY"] .ux453-thesis')).toContainText('estimativas ↑');
  await page.evaluate(() => {
    const row = window.VestraMarketStaticUniverse.getStocks().find(s => s.ticker === 'EARLY');
    row.opportunity_revision_evidence = 'limited';
    window.VestraMarketOpportunities.refresh('emerging');
  });
  await expect(fixture.locator('[data-market-ticker="EARLY"]')).toBeVisible();
  await expect(fixture.locator('[data-market-ticker="EARLY"] .ux453-thesis')).not.toContainText('estimativas ↑');
  const recovery = await select('recovery', 'RECOV');
  expect(recovery).toContain('RECOV');
  expect(recovery).not.toContain('ESTONLY');
  expect(recovery).not.toContain('FAILREC');
  const value = await select('value', 'VALUE');
  expect(value).toContain('VALUE');
  expect(value).not.toContain('NOTIMING');
  const evidence = fixture.locator('[data-market-ticker="VALUE"] .ux453-evidence');
  const whyNow = fixture.locator('[data-market-ticker="VALUE"] .ux453-why');
  const toggle = evidence.locator('.ux453-evidence-toggle');
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await expect(whyNow).toBeHidden();
  const hit = await toggle.evaluate(el=>{
    const bounds=el.getBoundingClientRect();
    const center=document.elementFromPoint(bounds.left+bounds.width/2,bounds.top+bounds.height/2);
    return {width:bounds.width,height:bounds.height,hit:center?.className||center?.tagName,
      targetIsButton:el===center||el.contains(center)};
  });
  expect(hit.width).toBeGreaterThan(25);
  expect(hit.height).toBeGreaterThan(20);
  expect(hit.targetIsButton, JSON.stringify(hit)).toBe(true);
  // WebKit on installed-iPhone can suppress click after pointerdown.
  // Pointer activation must work; keyboard click remains a separate contract.
  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await expect(page.locator('#viewMarket')).toBeVisible();
  await expect(whyNow).toBeVisible();
  await expect(whyNow).toContainText('Porque agora');
  await expect(whyNow).toContainText('Valuation');
  await expect(whyNow).toContainText('Revisões');
  await expect(whyNow).toContainText('Timing');
  expect(new Set([low52.join(','), emerging.join(','), recovery.join(','), value.join(',')]).size).toBeGreaterThan(2);
  expect(pageErrors, `Browser page errors: ${pageErrors.join(' | ')}`).toEqual([]);
});

test('iPhone/WebKit: More sectors defers canonical rerender until the native picker has closed', async ({ page }) => {
  const pageErrors = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  await waitForLaunch(page);

  await page.evaluate((rows) => {
    window.VestraMarketStaticUniverse = { getStocks: () => rows };
    window.__sectorCommitLog = [];
    document.querySelector('#moreSectorFixture')?.remove();
    const fixture = document.createElement('section');
    fixture.id = 'moreSectorFixture';
    fixture.className = 'market-section';
    fixture.style.cssText = 'position:fixed;left:8px;right:8px;top:96px;z-index:2147483647;max-height:70vh;overflow:auto;background:#fff;';
    fixture.innerHTML = `
      <div class="market-section__head"><div><h3>Oportunidades agora</h3><p></p></div></div>
      <div class="market-sector-row">
        <button type="button" data-market-sector="all" class="is-active">Todos</button>
        <button type="button" data-market-sector="Technology">Technology</button>
        <label class="market-sector-more"><span>Mais</span>
          <select data-market-sector-select aria-label="Mais setores">
            <option value="">Mais setores</option>
            <option value="Energy">Energy</option>
            <option value="Communication Services">Communication Services</option>
          </select>
        </label>
      </div>
      <div class="market-list"></div>`;
    document.body.prepend(fixture);

    // Mimic market.js's delegated canonical ownership. A native change must be
    // suppressed in capture; only the deferred change on whichever select is
    // currently connected may reach this owner.
    document.addEventListener('change', event => {
      const select = event.target;
      if (!select?.matches?.('#moreSectorFixture [data-market-sector-select]')) return;
      window.__sectorCommitLog.push({ value: select.value, connected: select.isConnected, at: performance.now() });
      window.VestraMarketOpportunities.refresh('emerging', select.value || 'all');
    });
    window.VestraMarketOpportunityLenses.select('emerging');
  }, [
    candidate('ENERGY1', { market_return_asof_date: new Date().toISOString().slice(0,10), market_return_5d_pct: 3, market_return_20d_pct: 4, sector: 'Energy', estimate_signal: 'improving', thesis_direction: 'up', opportunity_timing_score: 72 }),
    candidate('COMM1', { market_return_asof_date: new Date().toISOString().slice(0,10), market_return_5d_pct: 3, market_return_20d_pct: 4, sector: 'Communication Services', estimate_signal: 'improving', thesis_direction: 'up', opportunity_timing_score: 71 }),
    candidate('TECH1', { market_return_asof_date: new Date().toISOString().slice(0,10), market_return_5d_pct: 3, market_return_20d_pct: 4, sector: 'Technology', estimate_signal: 'improving', thesis_direction: 'up', opportunity_timing_score: 70 }),
  ]);

  const fixture = page.locator('#moreSectorFixture');
  const dropdown = fixture.locator('[data-market-sector-select]');
  const more = fixture.locator('.market-sector-more');
  const rowTickers = () => fixture.locator('.market-row').evaluateAll(rows => rows.map(row => row.dataset.marketTicker));

  const assertLiveNativeSelect = async () => {
    await expect(more).toBeVisible();
    await expect(dropdown).toBeEnabled();
    await expect(dropdown).toHaveCSS('pointer-events', 'auto');
    const hit = await dropdown.evaluate(select => {
      const r = select.getBoundingClientRect();
      const target = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return {
        width: r.width,
        height: r.height,
        connected: select.isConnected,
        targetIsSelectOrInsideLabel: target === select || Boolean(target?.closest?.('.market-sector-more')),
      };
    });
    expect(hit.connected).toBe(true);
    expect(hit.width).toBeGreaterThan(0);
    expect(hit.height).toBeGreaterThan(0);
    expect(hit.targetIsSelectOrInsideLabel).toBe(true);
  };

  const chooseMore = async (value) => {
    await assertLiveNativeSelect();
    const beforeCommits = await page.evaluate(() => window.__sectorCommitLog.length);
    const immediate = await dropdown.evaluate((select, next) => {
      window.__sectorOriginalNode = select;
      select.value = next;
      select.dispatchEvent(new Event('change', { bubbles: true }));
      return {
        connected: select.isConnected,
        sameNode: document.querySelector('#moreSectorFixture [data-market-sector-select]') === select,
      };
    }, value);
    // The native event must not synchronously reach the canonical owner or
    // replace the select while WebKit is dismissing the picker.
    expect(immediate.connected).toBe(true);
    expect(immediate.sameNode).toBe(true);
    expect(await page.evaluate(() => window.__sectorCommitLog.length)).toBe(beforeCommits);

    await expect.poll(() => page.evaluate(() => window.__sectorCommitLog.length)).toBeGreaterThan(beforeCommits);
    const lastCommit = await page.evaluate(() => window.__sectorCommitLog.at(-1));
    expect(lastCommit.value).toBe(value);
    expect(lastCommit.connected).toBe(true);
    await assertLiveNativeSelect();
  };

  await chooseMore('Energy');
  await expect(more).toHaveClass(/is-active/);
  await expect(more).not.toHaveAttribute('data-market-sector', /.+/);
  await expect.poll(rowTickers).toEqual(['ENERGY1']);

  const firstCommitCount = await page.evaluate(() => window.__sectorCommitLog.length);
  expect(firstCommitCount).toBe(1);

  await chooseMore('Communication Services');
  await expect(dropdown).toHaveValue('Communication Services');
  await expect(more).not.toHaveAttribute('data-market-sector', /.+/);
  await expect.poll(rowTickers).toEqual(['COMM1']);

  const commits = await page.evaluate(() => window.__sectorCommitLog.map(item => item.value));
  expect(commits).toEqual(['Energy', 'Communication Services']);
  expect(pageErrors, `Browser page errors: ${pageErrors.join(' | ')}`).toEqual([]);
});
test('iPhone/WebKit: Pre-breakout excludes unverified local fixtures when publisher is authoritative', async ({ page }) => {
  await waitForLaunch(page);
  await page.evaluate(() => {
    const today=Date.now();
    const bars=Array.from({length:260},(_,i)=>{
      const base=50+.075*i;
      const wiggle=i>=160&&i<200?5*Math.sin(i*1.4):.22*Math.sin(i*.4);
      const close=base+wiggle;
      return {date:new Date(today-(259-i)*86400000).toISOString().slice(0,10),
        close,high:close+(i>=220?.4:1),low:close-(i>=220?.4:1),volume:i===259?180000:100000};
    });
    window.VestraMarketStaticUniverse={getStocks:()=>[{
      ticker:'VCPX',name:'Compression Fixture Corp',quote_type:'EQUITY',
      price_history_1y:bars,opportunity_eligible:false
    }]};
    const fixture=document.createElement('section');
    fixture.id='prebreakoutFixture';fixture.className='market-section';
    fixture.innerHTML='<div class="market-section__head"><h3>Oportunidades agora</h3><p></p></div><div class="market-list"></div>';
    document.body.prepend(fixture);
    window.VestraMarketOpportunities.selectLens('all');
    window.VestraMarketOpportunityLenses.refresh();
    window.VestraMarketOpportunityLenses.select('breakout');
  });
  await expect(page.locator('#prebreakoutFixture h3')).toContainText('Pré-breakout');
  await expect(page.locator('#prebreakoutFixture [data-market-ticker="VCPX"]')).toHaveCount(0);
  // A synthetic local history must not resurrect a setup absent from the published feed.
  await page.evaluate(()=>window.VestraMarketOpportunityLenses.select('all'));
  await expect(page.locator('#prebreakoutFixture h3')).toContainText('Oportunidades agora');
});

test('iPhone/WebKit: FUND and CRYPTOCURRENCY cannot enter equity opportunity lenses', async ({page}) => {
  await waitForLaunch(page);
  const observed = await page.evaluate(() => {
    const api=window.VestraMarketOpportunities;
    const base={
      ticker:'EXCLUDED',quote_type:'FUND',score:95,opportunity_score:99,
      opportunity_eligible:true,opportunity_featured:true,
      data_coverage_pct:100,confidence_score:100,critical_metric_coverage_pct:100,
      score_reliability:'robust',risk_gate:'clear',opportunity_timing_score:75,
      low52_status:'opportunity',low52_above_low_pct:1,
      recovery_status:'confirmed',estimate_signal:'improving',
      thesis_direction:'up',fair_value_upside_pct:40,
      opportunity_upside_support:'strong'
    };
    return Object.fromEntries(['FUND','CRYPTOCURRENCY'].map(type => [
      type,
      Object.fromEntries(['all','low52','emerging','recovery','value'].map(
        lens => [lens,api.lensEligible({...base,quote_type:type},lens)]
      ))
    ]));
  });
  for(const cases of Object.values(observed))
    for(const value of Object.values(cases))expect(value).toBe(false);
});


test('iPhone/WebKit: 52-week low requires a real range where extremes are known', async ({ page }) => {
  await waitForLaunch(page);
  const observed = await page.evaluate(() => {
    const api = window.VestraMarketOpportunities;
    const today = new Date().toISOString().slice(0, 10);
    const old = new Date(Date.now() - 21 * 86400000).toISOString().slice(0, 10);
    const base = { ticker: 'TEST', quote_type: 'EQUITY', low52_status: 'insufficient',
                   low52_price_low: 7.5, low52_price_high: 12.5,
                   low52_price_basis: 'observed_weekly_closes_approximately_52weeks' };
    return {
      verified: api.lensEligible({ ...base, low52_above_low_pct: 0, low52_observed_last_session: today }, 'low52'),
      flat: api.lensEligible({ ...base, low52_price_high: 7.5, low52_above_low_pct: 0, low52_observed_last_session: today }, 'low52'),
      inverted: api.lensEligible({ ...base, low52_price_high: 7, low52_above_low_pct: 0, low52_observed_last_session: today }, 'low52'),
      noRange: api.lensEligible({ ...base, low52_price_high: null, low52_above_low_pct: 0, low52_observed_last_session: today }, 'low52'),
      noBasis: api.lensEligible({ ...base, low52_price_basis: null, low52_above_low_pct: 0, low52_observed_last_session: today }, 'low52'),
      providerOnly: api.lensEligible({ ...base, low52_price_basis: 'provider_reported_52week_extrema', low52_above_low_pct: 0, low52_observed_last_session: today }, 'low52'),
      below: api.lensEligible({ ...base, low52_above_low_pct: -0.001, low52_observed_last_session: today }, 'low52'),
      missingDate: api.lensEligible({ ...base, low52_above_low_pct: 0, low52_observed_last_session: null }, 'low52'),
      stale: api.lensEligible({ ...base, low52_above_low_pct: 0, low52_observed_last_session: old }, 'low52'),
    };
  });
  expect(observed).toEqual({ verified: true, flat: false, inverted: false, noRange: false, noBasis: false, providerOnly: false, below: false, missingDate: false, stale: false });
});
