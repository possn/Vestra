const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, '../dashboard-portfolio-concentration.js'), 'utf8');

function fixture(assets, details) {
  const handlers = {};
  const elements = new Map();
  const attach = node => { if (node?.id) elements.set(node.id, node); };
  elements.set('viewAssets', { appendChild: attach });
  const doc = {
    readyState: 'complete',
    getElementById: id => elements.get(id),
    head: { appendChild: attach },
    addEventListener: (type, handler) => { handlers[type] = handler; },
    createElement() {
      return {
        replaceWith: attach,
        insertAdjacentElement: (_, next) => attach(next),
        set innerHTML(html) {
          const id = html.match(/<section[^>]* id="([^"]+)"/)?.[1];
          this.firstElementChild = id ? {
            id, html, replaceWith: attach,
            insertAdjacentElement: (_, next) => attach(next),
          } : null;
        },
      };
    },
  };
  const window = {
    addEventListener() {},
    VestraMarketData: { hydrateTicker: async ticker => details[ticker] },
  };
  vm.runInNewContext(source, {
    document: doc, window, state: { assets }, setTimeout() {},
  });
  return {
    api: window.VestraDashboardPortfolioConcentration,
    selectMode: mode => handlers.click({
      target: { closest: selector => selector === '[data-dpc-mode]' ? {dataset:{dpcMode:mode}} : null },
    }),
    markup: () => elements.get('dashboardPortfolioConcentrationCard').html,
  };
}

(async () => {
  const assets = [
    { ticker:'VTI', class:'Ações/ETFs', value:600 },
    { ticker:'VGT', class:'Ações/ETFs', value:300, meta:{quoteType:'ETF'} },
    { ticker:'AAPL', class:'Ações/ETFs', value:100, meta:{quoteType:'EQUITY'} },
    { class:'Depósitos', value:1000 },
  ];
  const details = {
    VTI: { ticker:'VTI', quote_type:'ETF', top_holdings:[
      {holdingPercent:0.1},
      {symbol:'AAPL',holdingPercent:0.05},
    ] },
    VGT: { ticker:'VGT', quote_type:'ETF', top_holdings:[
      {holdingPercent:0.1},
      {symbol:'AAPL',holdingPercent:0.1},
    ] },
  };
  const f = fixture(assets, details);
  assert.match(f.markup(), /Top 3 posições<\/span><strong>100%/);
  const s = await f.api.hydrateLookthrough();
  assert.equal(s.total,1000);
  assert.equal(s.count,1);
  assert.equal(s.rows[0].label,'AAPL');
  assert.equal(s.rows[0].value,160);
  assert.equal(s.rows[0].kind,'overlap');
  assert.equal(s.top3,0.16);
  assert.equal(s.unidentifiedWeight,0.84);
  assert.equal(s.knownUnderlyingWeight,0.06);
  assert.equal(s.effective,null);
  assert.equal(s.rows.reduce((a,r)=>a+r.value,0)+s.residuals.reduce((a,r)=>a+r.value,0),s.total);
  f.selectMode('lookthrough');
  const html=f.markup();
  assert.match(html,/Top 3 exposições identificadas<\/span><strong>16%/);
  assert.match(html,/8% do património total/);
  assert.match(html,/84% dos ativos de mercado por identificar/);
  assert.doesNotMatch(html,/Holding 1|Equivalente a|€|800/);
  f.selectMode('direct');
  assert.match(f.markup(),/Top 3 posições<\/span><strong>100%/);

  const allUnknown = f.api.buildLookthrough(assets.slice(0,2), {});
  assert.equal(allUnknown.top3,null);
  assert.equal(allUnknown.unidentifiedWeight,1);
  assert.equal(allUnknown.effective,null);
  const wrongListing = f.api.buildLookthrough([{...assets[0],meta:{quoteType:'ETF'}}], {
    VTI:{ticker:'VTI.L',quote_type:'ETF',top_holdings:[{symbol:'AAPL',holdingPercent:1}]},
  });
  assert.equal(wrongListing.unidentifiedWeight,1);
  const complete = f.api.buildLookthrough([assets[1],assets[2]], {
    VGT:{ticker:'VGT',quote_type:'ETF',top_holdings:[{symbol:'MSFT',holdingPercent:1}]},
  });
  assert.equal(complete.top3,1);
  assert.equal(complete.unidentifiedWeight,0);
  assert.equal(complete.effective,1.6);
  console.log('Dashboard ETF concentration: direct mode, mixed imports, partial/unknown/complete disclosures, exact identity and privacy markup passed.');
})().catch(err=>{console.error(err);process.exitCode=1;});
