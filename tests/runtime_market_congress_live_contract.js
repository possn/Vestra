const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const source = fs.readFileSync('market-congress-live.js', 'utf8');
const store = new Map();
const storage = {
  getItem: key => store.has(key) ? store.get(key) : null,
  setItem: (key, value) => store.set(key, value),
};
const now = Date.parse('2026-08-31T20:00:00Z');
const calls = [];
let resolver;
const pending = new Promise(resolve => { resolver = resolve; });
const context = {
  window: { localStorage: storage },
  fetch: async () => { throw new Error('unexpected global fetch'); },
  console,
  Date,
  Map,
  Set,
  JSON,
  Number,
  String,
  Object,
  Array,
  Promise,
  AbortController,
  setTimeout,
  clearTimeout,
  encodeURIComponent,
};
vm.createContext(context);
vm.runInContext(source, context, { filename: 'market-congress-live.js' });
assert.ok(context.window.VestraMarketCongressLive, 'module should publish its factory');
assert.strictEqual(context.window.VestraMarketCongressLive.version, '1.3');

const state = { trades: [], loaded: false, loading: null, error: '' };
const stock = { ticker: 'MSFT', congress_trades: [{ transaction_date: '2026-08-20', representative: 'A', type: 'Purchase', amount: '$1', asset: 'Microsoft' }] };
const api = context.window.VestraMarketCongressLive.create({
  state,
  getStocksByTicker: () => new Map([['MSFT', stock]]),
  getStocks: () => [stock],
  text: v => String(v ?? '').trim(),
  storage,
  now: () => now,
  fetchImpl: async (url, init) => {
    calls.push({ url, init });
    await pending;
    return {
      ok: true,
      json: async () => ({
        schema_version: 2,
        newest_disclosure: '2026-08-30',
        trades: [
          { ticker: 'MSFT', representative: 'A', type: 'Purchase', amount: '$1', transaction_date: '2026-08-20', asset: 'Microsoft' },
          { ticker: 'MSFT', member: 'B', transaction: 'Sale', amount_range: '$2-$3', date: '2026-08-29', asset: 'Microsoft' },
          { ticker: 'MSFT', member: 'B', transaction: 'Sale', amount_range: '$2-$3', date: '2026-08-29', asset: 'Microsoft' }, // repeated within same batch
          { ticker: 'AAPL', representative: 'C', type: 'Purchase', amount: '$4', transaction_date: '2026-08-29', asset: 'Apple' },
        ],
      }),
    };
  },
});

(async () => {
  assert.strictEqual(api.snapshotFresh({schema_version:2,trades:[],newest_disclosure:'2026-09-01'}),
    false, 'future-dated disclosure must not count as current');
  assert.strictEqual(api.snapshotFresh({schema_version:2,trades:[],newest_disclosure:'2026-08-30'}),
    true);
  const first = api.load('MSFT');
  const second = api.load('MSFT');
  assert.strictEqual(calls.length, 1, 'concurrent loads should share one request');
  assert.strictEqual(calls[0].init.cache, 'no-store');
  resolver();
  const [a, b] = await Promise.all([first, second]);
  assert.strictEqual(a.length, 2);
  assert.strictEqual(b.length, 2);
  assert.strictEqual(state.loaded, true);
  assert.strictEqual(state.error, '');
  assert.strictEqual(stock.congress_trades.length, 2, 'existing trade must not be duplicated');
  assert.strictEqual(stock.congress_trades[1].representative, 'B');

  // Same member/date/asset/amount can belong to different official filings.
  // Do not erase those disclosures when their provenance differs.
  const classStock = {ticker:'BRK.B.US', congress_trades:[]};
  const distinctApi = context.window.VestraMarketCongressLive.create({
    state: {trades: [], loaded: false, loading: null, error: ''},
    getStocksByTicker: () => new Map([['BRK.B',classStock]]),
    getStocks: () => [classStock],
    text: v => String(v ?? '').trim(),
    now: () => now,
    storage: {getItem:()=>null,setItem:()=>{}},
    fetchImpl: async () => ({ok:true,json:async()=>({
      schema_version:2,newest_disclosure:'2026-08-30',trades:[
        {ticker:'BRK-B',member:'Member A',type:'buy',transaction_date:'2026-08-25',
          disclosure_date:'2026-08-29',filing_url:'https://official.example/one',amount:'$1,001 - $15,000',asset:'Berkshire B'},
        {ticker:'BRK.B',member:'Member A',type:'buy',transaction_date:'2026-08-25',
          disclosure_date:'2026-08-30',filing_url:'https://official.example/two',amount:'$1,001 - $15,000',asset:'Berkshire B'},
        {ticker:'BRK.B.US',member:'Member A',type:'buy',transaction_date:'2026-08-25',
          disclosure_date:'2026-08-30',filing_url:'https://official.example/two',amount:'$1,001 - $15,000',asset:'Berkshire B'},
        {ticker:'BRK.A',member:'Other class',type:'sell',transaction_date:'2026-08-25',
          disclosure_date:'2026-08-30',amount:'$1,001 - $15,000',asset:'Berkshire A'},
      ],
    })}),
  });
  assert.strictEqual((await distinctApi.load('BRK.B.US')).length,2,
    'same-class official filings remain distinct, suffix aliases deduplicate');
  assert.strictEqual(classStock.congress_trades.length,2,
    'US-suffixed stock receives both independently sourced filings');
  assert.strictEqual((await distinctApi.load('BRK.A')).length,1,
    'BRK.A must never be merged into BRK.B');
  assert.strictEqual(classStock.congress_trades.length,2,
    'loading share-class A must not attach to class B');

  const cachedState = { trades: [], loaded: false, loading: null, error: '' };
  let cachedFetches = 0;
  const cachedApi = context.window.VestraMarketCongressLive.create({
    state: cachedState,
    getStocksByTicker: () => new Map(),
    getStocks: () => [],
    text: v => String(v ?? '').trim(),
    storage,
    now: () => now + 1000,
    fetchImpl: async () => { cachedFetches += 1; throw new Error('cache should win'); },
  });
  const cached = await cachedApi.load('AAPL');
  assert.strictEqual(cachedFetches, 0, 'fresh local cache should avoid network');
  assert.strictEqual(cached.length, 1);
  assert.strictEqual(cached[0].ticker, 'AAPL');

  const futureCacheState = { trades: [], loaded: false, loading: null, error: '' };
  let futureCacheFetches = 0;
  const futureCacheApi = context.window.VestraMarketCongressLive.create({
    state: futureCacheState,
    getStocksByTicker: () => new Map(),
    getStocks: () => [],
    text: v => String(v ?? '').trim(),
    storage: { getItem: () => JSON.stringify({
      ts: now + 3600000, trades: [{ticker:'FAKE',transaction_date:'2026-08-28'}],
    }), setItem: () => {} },
    now: () => now,
    fetchImpl: async () => {
      futureCacheFetches += 1;
      return {ok:true,json:async () => ({
        schema_version:2,newest_disclosure:'2026-08-30',trades:[],
      })};
    },
  });
  const fromFutureCache = await futureCacheApi.load();
  assert.strictEqual(futureCacheFetches, 1, 'future cache timestamp must not short-circuit network');
  assert.deepStrictEqual(Array.from(fromFutureCache), []);

  // A fresh cache timestamp cannot bypass stale/invalid source provenance.
  for (const metadata of [
    {schema_version: 2, newest_disclosure: '2026-01-01', data_current: true},
    {schema_version: 2, newest_disclosure: '2026-08-30', data_current: false},
    null,
  ]) {
    let networkCalls = 0;
    const isolated = context.window.VestraMarketCongressLive.create({
      state: {trades: [], loaded: false, loading: null, error: ''},
      getStocksByTicker: () => new Map(),
      getStocks: () => [],
      text: v => String(v ?? '').trim(),
      storage: {getItem: () => JSON.stringify({ts: now, snapshot: metadata,
        trades: [{ticker: 'FAKE', transaction_date: '2026-08-29'}]}), setItem: () => {}},
      now: () => now,
      fetchImpl: async () => {
        networkCalls++;
        return {ok: true, json: async () => ({
          schema_version: 2, newest_disclosure: '2026-08-30', trades: [],
        })};
      },
    });
    assert.strictEqual((await isolated.load()).length, 0);
    assert.strictEqual(networkCalls, 1, 'invalid cached provenance must revalidate via network');
  }

  // Valid snapshot metadata does not excuse future or malformed individual trades.
  const filteredApi = context.window.VestraMarketCongressLive.create({
    state: {trades: [], loaded: false, loading: null, error: ''},
    getStocksByTicker: () => new Map(),
    getStocks: () => [],
    text: v => String(v ?? '').trim(),
    storage: {getItem: () => null, setItem: () => {}},
    now: () => now,
    fetchImpl: async () => ({ok: true, json: async () => ({
      schema_version: 2, newest_disclosure: '2026-08-30',
      trades: [
        {ticker:'AAPL',transaction_date:'2026-08-29',type:'buy'},
        {ticker:'AAPL',transaction_date:'2026-09-01',type:'buy'},
        {ticker:'AAPL',transaction_date:'2026-02-30',type:'buy'},
        {ticker:'AAPL',transaction_date:'2026-08-29',disclosure_date:'2026-09-01',type:'buy'},
        {ticker:'AAPL',transaction_date:'2026-08-29',disclosure_date:'bad',type:'buy'},
      ],
    })}),
  });
  const validTrades = await filteredApi.load();
  assert.strictEqual(validTrades.length, 1, 'only canonical nonfuture trade dates qualify');

  const staleState = { trades: [], loaded: false, loading: null, error: '' };
  const staleApi = context.window.VestraMarketCongressLive.create({
    state: staleState,
    getStocksByTicker: () => new Map(),
    getStocks: () => [],
    text: v => String(v ?? '').trim(),
    storage: { getItem: () => null, setItem: () => {} },
    now: () => now,
    fetchImpl: async () => ({ ok: true, json: async () => ({ schema_version: 2, newest_disclosure: '2026-01-01', trades: [] }) }),
  });
  const stale = await staleApi.load();
  assert.deepStrictEqual(Array.from(stale), []);
  assert.strictEqual(staleState.loaded, false, 'stale feed must remain retryable');
  assert.strictEqual(staleState.error, 'Congress snapshot desactualizado');


  const retryState = { trades: [], loaded: false, loading: null, error: '' };
  let attempts = 0;
  const retryApi = context.window.VestraMarketCongressLive.create({
    state: retryState,
    getStocksByTicker: () => new Map(),
    getStocks: () => [],
    text: v => String(v ?? '').trim(),
    storage: { getItem: () => null, setItem: () => {} },
    now: () => now,
    fetchImpl: async () => {
      attempts += 1;
      if (attempts <= 2) throw new Error('temporary network error');
      return { ok: true, json: async () => ({
        schema_version: 2, newest_disclosure: '2026-08-30',
        trades: [{ ticker: 'AAPL', representative: 'C', type: 'Purchase', transaction_date: '2026-08-29' }],
      }) };
    },
  });
  const failed = await retryApi.load('AAPL');
  assert.strictEqual(failed.length, 0);
  assert.strictEqual(retryState.loaded, false, 'failed fetch may not lock the session');
  assert.strictEqual(retryState.error, 'temporary network error');
  const recovered = await retryApi.load('AAPL');
  assert.strictEqual(attempts, 3, 'after both sources fail, next call retries the primary');
  assert.strictEqual(recovered.length, 1);
  assert.strictEqual(retryState.loaded, true);
  assert.strictEqual(retryState.error, '');

  // An empty 200 body, a stale page, or a request that does not respond
  // all permit one same-repository fallback with the identical strict gate.
  for (const reason of ['invalid-json', 'invalid-rows', 'stale', 'timeout']) {
    const mirrorCalls = [];
    const mirrorState = {trades:[],loaded:false,loading:null,error:''};
    let signal;
    const mirrorApi = context.window.VestraMarketCongressLive.create({
      state: mirrorState, now: () => now, requestTimeoutMs:10,
      storage:{getItem:()=>null,setItem:()=>{}},
      fetchImpl: async (url, opts) => {
        mirrorCalls.push(url);
        if (mirrorCalls.length === 1) {
          signal = opts.signal;
          if (reason === 'timeout') return new Promise(() => {});
          if (reason === 'invalid-rows') return {ok:true,json:async()=>({schema_version:2,
            newest_disclosure:'2026-08-30',trades:[{ticker:'INVALID',transaction_date:'bad-date'}]})};
          if (reason === 'stale') return {ok:true,json:async()=>({schema_version:2,
            newest_disclosure:'2026-01-01',trades:[{ticker:'STALE',transaction_date:'2026-01-01'}]})};
          return {ok:true,json:async()=>{throw new SyntaxError('Unexpected end of JSON input');}};
        }
        return {ok:true,json:async()=>({schema_version:2,newest_disclosure:'2026-08-30',
          trades:[{ticker:'AAPL',representative:'C',type:'Purchase',transaction_date:'2026-08-29'}]})};
      },
    });
    const [mainTrade, stillNoMatch] = await Promise.all([mirrorApi.load('AAPL'),mirrorApi.load('MSFT')]);
    assert.deepStrictEqual(mirrorCalls,[
      `./data/politicians.json?ts=${now}`,
      'https://raw.githubusercontent.com/possn/Vestra/main/data/politicians.json',
    ]);
    if(reason==='timeout')assert(signal.aborted,'deadline must cancel the primary request');
    assert.strictEqual(mainTrade.length,1);
    assert.strictEqual(stillNoMatch.length,0);
    assert.strictEqual(mirrorState.loaded,true);
    assert.strictEqual(mirrorState.error,'');
  }

  const unusable = {trades:[],loaded:false,loading:null,error:''};
  let invalidCalls=0;
  const unusableApi=context.window.VestraMarketCongressLive.create({
    state:unusable,now:()=>now,storage:{getItem:()=>null,setItem:()=>{}},
    fetchImpl:async()=>({ok:true,json:async()=>{invalidCalls++;return {
      schema_version:2,newest_disclosure:'2026-08-30',trades:[{ticker:'INVALID',transaction_date:'invalid'}],
    };}}),
  });
  assert.strictEqual((await unusableApi.load()).length,0);
  assert.strictEqual(invalidCalls,2);
  assert.strictEqual(unusable.loaded,false,'two unusable feeds are not a verified empty observation');
  assert.match(unusable.error,/sem divulgações válidas/);

  let directoryChecks=0;
  let directoryRequests=0;
  const directory=await context.window.VestraMarketCongressLive.readCanonicalSnapshot(data=>{
    directoryChecks++;
    if (!Array.isArray(data.members)) throw new Error('directory incomplete');
    return data.members;
  }, {
    now:()=>now,
    fetchImpl:async()=>({ok:true,json:async()=>++directoryRequests===1?{trades:[]}:{trades:[],members:['Member A']}}),
  });
  assert.strictEqual(directoryChecks,2,'each route uses the standalone directory validator');
  assert.deepStrictEqual(directory,['Member A']);

  // The actual Market consumer must not display false zero after a failed
  // source load or confuse a verified lower-bound count with a complete scan.
  const market = fs.readFileSync('market.js', 'utf8');
  const begin = market.indexOf('  function insiderEvidence(s)');
  const end = market.indexOf('  function renderSmart(){', begin);
  assert(begin >= 0 && end > begin, 'Market must consume source coverage explicitly');
  const marketState = { congressError: '', congressLoaded: false };
  const consumer = {
    M: marketState, congressLiveFeed: {}, txt: v => String(v ?? '').trim(),
    n: v => v == null || v === '' || !Number.isFinite(Number(v)) ? null : Number(v),
  };
  vm.createContext(consumer);
  vm.runInContext(market.slice(begin, end), consumer);
  assert.match(consumer.congressCoverageCopy(), /verificar divulgações/);
  const nvda = { insider_status: 'degraded', insider_buy_count_30d: null, congress_trades: [{ ticker:'NVDA' }] };
  assert.match(consumer.smartRowEvidence(nvda), /Compras insider por confirmar · 1 divulgação/);
  assert.doesNotMatch(consumer.smartRowEvidence(nvda), /0 compras/);

  marketState.congressError = staleState.error;
  assert.match(consumer.congressCoverageCopy(), /indisponíveis/);
  const bh = { insider_status:'partial', insider_buy_count_30d:16, insider_sell_count_30d:0 };
  assert.match(consumer.smartRowEvidence(bh), /≥16 compras insider · Congresso indisponível/);
  assert.strictEqual(consumer.insiderEvidence(bh).sellCount, null);
  const partialZero = { insider_status:'partial', insider_buy_count_30d:0, insider_buy_value_30d:0 };
  assert.strictEqual(consumer.insiderEvidence(partialZero).buyValue, null);
  assert.match(consumer.smartRowEvidence(partialZero), /Compras insider por confirmar/);

  marketState.congressError = '';
  marketState.congressLoaded = true;
  const poet = { insider_status:'ok', insider_buy_count_30d:0, insider_sell_count_30d:0 };
  assert.match(consumer.smartRowEvidence(poet), /0 compras insider · Sem divulgações no feed/);
  assert.match(consumer.congressCoverageCopy(), /no feed consultado/);
  assert.strictEqual(consumer.insiderEvidence({...poet, insider_buy_count_30d:true}).buyCount, null);

  console.log('market congress live contract: ok');
})().catch(error => {
  console.error(error);
  process.exit(1);
});
