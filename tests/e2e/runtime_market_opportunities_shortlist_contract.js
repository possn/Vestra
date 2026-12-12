// CI-executed runtime contract for the canonical Opportunity shortlist.
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const source = fs.readFileSync('market-opportunities.js', 'utf8');
const documentStub = {
  readyState: 'loading',
  addEventListener() {},
  getElementById() { return null; },
  querySelectorAll() { return []; },
  head: { appendChild() {} },
  createElement() { return { className:'', dataset:{}, appendChild(){}, setAttribute(){}, style:{} }; },
};
const context = {
  window: {
    VestraMarketStaticUniverse: { getStocks: () => [] },
  },
  document: documentStub,
  console,
  CSS: { escape: x => String(x) },
  requestAnimationFrame: fn => fn(),
  MutationObserver: function(){ this.observe = () => {}; },
};
vm.createContext(context);
vm.runInContext(source, context);

const api = context.window.VestraMarketOpportunities;
assert(api, 'Opportunity API should be exposed');

{
  const near={earningsRiskGate:{status:'near_term',next_date:'2026-11-23',
                               method:'conservative_17_calendar_day_proxy'}};
  assert.match(api.earningsRiskText(near), /Risco de resultados próximos/);
  assert.match(api.earningsRiskText(near), /2026-11-23/);
  assert.match(api.earningsRiskText(near), /confirmar calendário/);
  assert.match(api.earningsRiskText({earningsRiskGate:{status:'unknown'}}), /não verificado/);
  assert.match(api.earningsRiskText({earningsRiskGate:'unknown'}), /não verificado/);
  assert.match(api.earningsRiskText({earningsRiskGate:{status:'dated_beyond_buffer'}}),
               /fora da janela conservadora/);
  assert(!api.earningsRiskText({earningsRiskGate:{status:'unknown'}}).includes('sem risco'),
         'Missing earnings evidence cannot be shown as a clear risk gate');
  assert(source.includes('${esc(earningsRiskText(setup))}'),
         'Published pre-breakout row must display the evidence-backed earnings risk');
}

function candidate(ticker, score, sector, industry) {
  return {
    ticker,
    name: ticker,
    opportunity_eligible: true,
    opportunity_score: score,
    sector,
    industry,
    score: 80,
    confidence_score: 80,
    data_coverage_pct: 80,
    critical_metric_coverage_pct: 80,
    score_reliability: 'reliable',
    risk_gate: 'clear',
    zombie: 'no',
  };
}

{
  const universe = [
    candidate('TOP1', 99, 'Technology', 'Software'),
    candidate('TOP2', 98, 'Technology', 'Semiconductors'),
    candidate('TOP3', 97, 'Industrials', 'Aerospace'),
    candidate('A', 90, 'Healthcare', 'Biotechnology'),
    candidate('B', 89, 'Financial Services', 'Banks'),
    candidate('C', 88, 'Energy', 'Oil & Gas'),
  ];
  const rows = api.rankLens(universe, 'all', {limit: 6, sector: 'all'});
  assert.deepStrictEqual(Array.from(rows.slice(0, 3), x => x.ticker), ['TOP1','TOP2','TOP3'],
    'compatible top-3 Discovery anchors must survive the final shortlist');
}

{
  const universe = [
    candidate('TOP1', 99, 'Technology', 'Software'),
    candidate('TOP2', 98, 'Technology', 'Software'),
    candidate('TOP3', 97, 'Technology', 'Software'),
    candidate('ALT1', 96, 'Technology', 'Semiconductors'),
    candidate('ALT2', 95, 'Healthcare', 'Biotechnology'),
    candidate('ALT3', 94, 'Financial Services', 'Banks'),
    candidate('ALT4', 93, 'Energy', 'Oil & Gas'),
  ];
  const rows = api.rankLens(universe, 'all', {limit: 6, sector: 'all'});
  const tickers = Array.from(rows, x => x.ticker);
  assert(tickers.includes('TOP1') && tickers.includes('TOP2'));
  assert(!tickers.includes('TOP3'),
    'third same-industry anchor must yield to the industry concentration cap');

  const sectorCounts = new Map();
  const industryCounts = new Map();
  for (const row of rows) {
    sectorCounts.set(row.sector, (sectorCounts.get(row.sector) || 0) + 1);
    industryCounts.set(row.industry, (industryCounts.get(row.industry) || 0) + 1);
  }
  assert([...sectorCounts.values()].every(x => x <= 3), 'sector cap must remain <=3');
  assert([...industryCounts.values()].every(x => x <= 2), 'industry cap must remain <=2');
}

{
  for (const quoteType of ['ETF','CRYPTO','CRYPTOCURRENCY','MUTUALFUND']) {
    const blocked = candidate(`BLOCKED-${quoteType}`, 99, 'Technology', 'Software');
    blocked.quote_type = quoteType;
    blocked.opportunity_eligible = true;
    const rows = api.rankLens([blocked], 'all', {limit: 12, sector: 'all'});
    assert.strictEqual(rows.length, 0,
      `${quoteType} must stay excluded even if stale payload marks it opportunity_eligible`);
    for (const lens of ['low52','emerging','recovery','value']) {
      assert.strictEqual(api.lensEligible(blocked, lens), false,
        `${quoteType} must stay excluded from ${lens} lens`);
    }
  }
}

function observedLow52(row) {
  Object.assign(row, {
    low52_price_low: 7.5,
    low52_price_high: 12.5,
    low52_price_basis: 'observed_weekly_closes_approximately_52weeks',
  });
}


{
  const stronger = candidate('DISCOVERY80', 80, 'Technology', 'Software');
  observedLow52(stronger);
  stronger.low52_above_low_pct = 5;
  stronger.low52_observed_last_session = new Date().toISOString().slice(0,10);
  stronger.low52_status = 'opportunity';
  stronger.opportunity_timing_score = 60;
  const weaker = candidate('DISCOVERY79', 79, 'Healthcare', 'Biotechnology');
  observedLow52(weaker);
  weaker.low52_above_low_pct = 0;
  weaker.low52_observed_last_session = new Date().toISOString().slice(0,10);
  weaker.low52_status = 'watch';
  weaker.opportunity_timing_score = 60;

  const rows = api.rankLens([weaker, stronger], 'low52', {limit: 12, sector: 'all'});
  assert.deepStrictEqual(Array.from(rows, x => x.ticker), ['DISCOVERY79','DISCOVERY80'],
    'factual Low52 observations must order by distance to the observed minimum within classification tier');
  assert.strictEqual(api.lensScore(stronger, 'low52'), 80,
    'lens score must be the canonical Discovery score');
  assert.strictEqual(api.lensScore(weaker, 'low52'), 79,
    'lens metadata must not reweight canonical Discovery');
}

{
  const statuses = ['structural_risk', 'value_trap_risk', 'insufficient', 'uncertain', 'not_near_low', '', 'unknown'];
  for (const status of statuses) {
    const stock = candidate('UNSAFE', 95, 'Technology', 'Software');
    observedLow52(stock);
    stock.low52_above_low_pct = 1;
    stock.low52_observed_last_session = new Date().toISOString().slice(0,10);
    stock.opportunity_timing_score = 85;
    if (status) stock.low52_status = status;
    assert.strictEqual(api.lensEligible(stock, 'low52'), true,
      `observed Low52 price must remain visible with explicit ${status || 'missing'} classification, not promoted`);
  }
}

{
  const weekly = api.low52BasisLabel({low52_price_basis:'observed_weekly_closes_approximately_52weeks'});
  assert.match(weekly, /fechos semanais/);
  assert.match(weekly, /não é mínimo intradiário/);
  assert.match(api.low52BasisLabel({low52_price_basis:'observed_daily_closes_minimum_200_sessions'}), /fechos diários/);
  assert.match(api.low52BasisLabel({low52_price_basis:'provider_reported_52week_extrema'}), /fornecedor/);
  assert.match(api.low52BasisLabel({}), /não verificada/);
}

console.log('opportunity shortlist runtime contract: ok');
