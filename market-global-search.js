/* Vestra Global Market Search v2.3 — Worker-backed name search + exact provider identity. */
(() => {
  'use strict';

  const txt = v => String(v ?? '').trim();
  const esc = v => txt(v).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const n = v => { if (v === null || v === undefined || v === '') return null; const x = Number(v); return Number.isFinite(x) ? x : null; };
  const REMOTE_FETCH_TIMEOUT_MS = 12000;
  const SEARCH_FETCH_TIMEOUT_MS = 6000;
  const LEARN_FETCH_TIMEOUT_MS = 8000;
  const BROKER_SEARCH_ALIASES = Object.freeze([
    Object.freeze({
      ticker:'HHPD.IL',
      broker_symbols:Object.freeze(['HHPD']),
      terms:Object.freeze(['hon hai', 'hon hai precision industry', 'foxconn']),
      name:'Hon Hai Precision Industry (Foxconn)',
      exchange:'LSE IOB',
      currency:'USD',
      quote_type:'EQUITY',
    }),
  ]);

  let timer = null;
  let seq = 0;
  let remoteOpenSeq = 0;
  let enterOpenSeq = 0;
  // Search results are only a short-lived aid to identification, not a price feed.
  // Key by endpoint as users may change the configured Worker at runtime.
  const EXACT_CACHE_TTL_MS = 60 * 1000;
  const NAME_CACHE_TTL_MS = 5 * 60 * 1000;
  const SEARCH_CACHE_MAX = 120;
  const cache = new Map();
  function cacheKey(base, kind, query){ return JSON.stringify([base,kind,query]); }
  function fromCache(key){
    const entry=cache.get(key);
    if(!entry) return null;
    if(Date.now()>=entry.expires){cache.delete(key);return null;}
    return entry.rows;
  }
  function toCache(key, rows, ttl){
    cache.delete(key);
    cache.set(key,{rows,expires:Date.now()+ttl});
    while(cache.size>SEARCH_CACHE_MAX) cache.delete(cache.keys().next().value);
  }
  const learnedPosted = new Set();

  function workerBase(){
    try { return txt(window.state?.settings?.workerUrl).replace(/\/$/,''); } catch (_) { return ''; }
  }

  function learnedApi(){ return window.VestraLearnedUniverse || null; }
  function validTickerQuery(q){ return /^[A-Z0-9][A-Z0-9.\-]{0,14}$/i.test(txt(q)); }
  function foldSearch(value){
    return txt(value).toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/\s+/g,' ');
  }
  function brokerAliasSearch(query){
    const key=foldSearch(query);
    if(key.length<2)return [];
    return BROKER_SEARCH_ALIASES.filter(alias=>{
      if(foldSearch(alias.ticker)===key)return true;
      if(alias.broker_symbols.some(symbol=>foldSearch(symbol)===key))return true;
      return alias.terms.some(term=>foldSearch(term).includes(key)||key.includes(foldSearch(term)));
    }).map(alias=>({...alias,provider_symbol:alias.ticker,identity_verified:false,_brokerAlias:true}));
  }
  function invalidatePendingEnterOpen(){ enterOpenSeq += 1; }
  function exactProviderIdentity(ticker,payload){
    const requested=txt(ticker).toUpperCase();
    const canonical=txt(payload?.ticker).toUpperCase();
    const provider=txt(payload?.provider_symbol).toUpperCase();
    const retrieval=txt(payload?.retrieval_ticker||canonical).toUpperCase();
    return !!requested && canonical===requested && provider===requested && retrieval===requested;
  }

  async function fetchRemoteWithDeadline(url,options={},timeoutMs=REMOTE_FETCH_TIMEOUT_MS,timeoutMessage='Timeout a carregar dados globais.'){
    const controller=typeof AbortController==='function'?new AbortController():null;
    let timeoutId=null;
    try{
      const request=fetch(url,controller?{...options,signal:controller.signal}:options);
      const timeout=new Promise((_,reject)=>{
        timeoutId=setTimeout(()=>{
          try{controller?.abort();}catch(_){}
          reject(new Error(timeoutMessage));
        },timeoutMs);
      });
      return await Promise.race([request,timeout]);
    }finally{
      if(timeoutId!==null)clearTimeout(timeoutId);
    }
  }

  async function learnCentral(row, timeoutMs=LEARN_FETCH_TIMEOUT_MS){
    const ticker = txt(row?.ticker || row?.symbol).toUpperCase();
    const base = workerBase();
    if (!base || !validTickerQuery(ticker) || learnedPosted.has(ticker)) return false;
    learnedPosted.add(ticker);
    try {
      const response = await fetchRemoteWithDeadline(`${base}/learned-universe`,{
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({ticker}),
        cache:'no-store',
      }, timeoutMs, 'Timeout a guardar ticker aprendido.');
      if (!response.ok) throw new Error(`learn ${response.status}`);
      return true;
    } catch (_) {
      learnedPosted.delete(ticker);
      return false;
    }
  }

  async function learn(row, source){
    try { await learnedApi()?.upsert?.(row, source); } catch (_) {}
    void learnCentral(row);
    return row;
  }

  async function validateExactTicker(q){
    const ticker = txt(q).toUpperCase();
    const base = workerBase();
    if (!base || !validTickerQuery(ticker)) return [];
    const key = cacheKey(base, 'exact', ticker);
    const cached = fromCache(key);
    if (cached) return cached;
    try {
      const r = await fetchRemoteWithDeadline(`${base}/quote?ticker=${encodeURIComponent(ticker)}`, {cache:'no-store'}, SEARCH_FETCH_TIMEOUT_MS, 'Timeout a validar ticker.');
      if (!r.ok) return [];
      const d = await r.json();
      if (!d || d.error || n(d.price)==null || !exactProviderIdentity(ticker,d)) return [];
      const type = txt(d.quote_type).toUpperCase();
      if (type && !['EQUITY','ETF','MUTUALFUND'].includes(type)) return [];
      const out = [{
        ticker,
        provider_symbol:ticker,
        identity_verified:true,
        name:txt(d.name||ticker),
        exchange:txt(d.exchange),
        quote_type:type||'EQUITY',
        currency:txt(d.currency),
        price:n(d.price)
      }];
      toCache(key,out,EXACT_CACHE_TTL_MS);
      await learn(out[0],'worker-quote-exact');
      return out;
    } catch (_) { return []; }
  }

  async function yahooNameSearch(q){
    const text = txt(q); if (text.length < 2) return [];
    const base = workerBase();
    if (!base) return [];
    const key = cacheKey(base, 'name', foldSearch(text));
    const cached = fromCache(key);
    if (cached) return cached;
    try {
      const u = `${base}/search?q=${encodeURIComponent(text)}`;
      const r = await fetchRemoteWithDeadline(u, {cache:'no-store'}, SEARCH_FETCH_TIMEOUT_MS, 'Timeout na pesquisa global.');
      if (!r.ok) return [];
      const d = await r.json();
      const rows = (d?.rows||[]).map(x=>({
        ticker:txt(x.ticker).toUpperCase(), name:txt(x.name||x.ticker), exchange:txt(x.exchange), quote_type:txt(x.quote_type).toUpperCase(), currency:txt(x.currency)
      })).filter(x=>x.ticker && ['EQUITY','ETF','MUTUALFUND'].includes(x.quote_type)).slice(0,8);
      toCache(key,rows,NAME_CACHE_TTL_MS); return rows;
    } catch (_) { return []; }
  }

  async function learnedSearch(q){
    try {
      const rows = await learnedApi()?.search?.(q,6);
      return (rows||[]).map(r=>({...r,_learned:true}));
    } catch (_) { return []; }
  }

  function localExactPresent(ticker){
    const box = document.getElementById('marketSuggestions');
    if (!box) return false;
    return [...box.querySelectorAll('[data-market-ticker]')].some(el=>txt(el.dataset.marketTicker).toUpperCase()===ticker);
  }

  function renderGlobalSuggestions(q, rows){
    const box = document.getElementById('marketSuggestions');
    if (!box) return;
    const filtered = rows.filter((r,i,a)=>a.findIndex(x=>x.ticker===r.ticker)===i).filter(r=>r._brokerAlias || !localExactPresent(r.ticker)).slice(0,6);
    let host = box.querySelector('.vestra-global-search');
    if (!filtered.length) { host?.remove(); return; }

    if (!host) {
      host = document.createElement('div');
      host.className = 'vestra-global-search';
      host.innerHTML = '<div class="vestra-global-search__label"></div>';
      box.appendChild(host);
    }

    const label = host.querySelector('.vestra-global-search__label');
    const hasLearned = filtered.some(r=>r._learned);
    if (label) label.textContent = hasLearned ? 'UNIVERSO APRENDIDO + LIVE' : 'PESQUISA GLOBAL · LIVE';

    const existing = new Map([...host.querySelectorAll('[data-vestra-global-ticker]')].map(el=>[txt(el.dataset.vestraGlobalTicker).toUpperCase(), el]));
    const keep = new Set();
    for (const r of filtered) {
      const ticker = txt(r.ticker).toUpperCase();
      let row = existing.get(ticker);
      if (!row) {
        row = document.createElement('button');
        row.type = 'button';
        row.className = 'vestra-global-search__row';
        row.dataset.vestraGlobalTicker = ticker;
        host.appendChild(row);
      }
      const html = `<span><strong>${esc(r.ticker)}</strong><small>${esc(r.name)}</small></span><em>${esc([r.exchange,r.currency,r._learned?'Guardada':''].filter(Boolean).join(' · '))}</em>`;
      if (row.innerHTML !== html) row.innerHTML = html;
      keep.add(ticker);
    }
    for (const [ticker,row] of existing) if (!keep.has(ticker)) row.remove();
    box.hidden=false;
  }

  async function runSearch(q){
    const current = ++seq;
    const aliases = brokerAliasSearch(q);
    if (aliases.length) renderGlobalSuggestions(q,aliases);
    const learned = await learnedSearch(q);
    if (current !== seq || txt(document.getElementById('marketSearch')?.value) !== txt(q)) return;
    if (learned.length) renderGlobalSuggestions(q,[...aliases,...learned]);
    const [exact,names] = await Promise.all([validateExactTicker(q),yahooNameSearch(q)]);
    if (current !== seq || txt(document.getElementById('marketSearch')?.value) !== txt(q)) return;
    renderGlobalSuggestions(q,[...aliases,...learned,...exact,...names]);
  }

  function schedule(q){
    clearTimeout(timer);
    const text=txt(q); if(!text){document.querySelector('.vestra-global-search')?.remove();return;}
    timer=setTimeout(()=>runSearch(text),160);
  }

  function ownsRemoteOpen(request,ticker){
    const sh=document.getElementById('marketSheet');
    return request===remoteOpenSeq && !!sh && !sh.hidden && txt(sh.dataset.ticker).toUpperCase()===ticker;
  }

  async function openRemoteTicker(ticker,options={}){
    invalidatePendingEnterOpen();
    const base=workerBase(); if(!base) return false;
    ticker=txt(ticker).toUpperCase(); if(!validTickerQuery(ticker)) return false;
    const request=++remoteOpenSeq;

    const exactRows=await validateExactTicker(ticker);
    if(request!==remoteOpenSeq) return false;
    const exact=exactRows.find(row=>txt(row?.ticker).toUpperCase()===ticker && row?.identity_verified===true);
    if(!exact) return false;

    const market=window.VestraMarket;
    const nav=window.VestraNavigation;
    if(!market?.upsertRemoteStock || !nav?.openCompany) return false;
    try{ await market.ensureLoaded?.(); }catch(_){}
    if(request!==remoteOpenSeq) return false;

    market.upsertRemoteStock({
      ticker,
      provider_symbol:ticker,
      identity_verified:true,
      name:exact.name||ticker,
      exchange:exact.exchange||'',
      currency:exact.currency||'',
      quote_type:exact.quote_type||'EQUITY',
      current_price:exact.price,
      _remoteLoading:true,
      _remoteGlobal:true,
      source:'global-search-live-exact',
    });
    await nav.openCompany(ticker,{origin:'market',sourceNode:options.sourceNode||null});
    document.querySelector('.vestra-global-search')?.remove();

    try{
      const r=await fetchRemoteWithDeadline(base+'/market?ticker='+encodeURIComponent(ticker),{cache:'no-store'});
      if(request!==remoteOpenSeq) return false;
      if(!r.ok) throw new Error('HTTP '+r.status);
      const d=await r.json();
      if(!d||d.error) throw new Error(d?.error||'Sem dados');
      if(!exactProviderIdentity(ticker,d)) throw new Error('Provider identity mismatch');

      const row=market.upsertRemoteStock({
        ...d,
        ticker,
        provider_symbol:ticker,
        identity_verified:true,
        name:txt(d.name)||ticker,
        quote_type:txt(d.quote_type||exact.quote_type||'EQUITY').toUpperCase(),
        _remoteLoading:false,
        _remoteGlobal:true,
        _liveUpdated:d.quote_updated||d.updated||new Date().toISOString(),
        source:d.source||'worker-market-exact',
      });
      await learn({
        ticker,
        provider_symbol:ticker,
        identity_verified:true,
        name:txt(row?.name||ticker),
        exchange:txt(row?.exchange),
        currency:txt(row?.currency),
        quote_type:txt(row?.quote_type||'EQUITY'),
        sector:txt(row?.sector),
        industry:txt(row?.industry),
        country:txt(row?.country)
      },'worker-market-exact');

      if(ownsRemoteOpen(request,ticker)) market.openTicker(ticker);
      return true;
    }catch(e){
      if(request!==remoteOpenSeq) return false;
      market.upsertRemoteStock({
        ticker,
        provider_symbol:ticker,
        identity_verified:true,
        name:exact.name||ticker,
        quote_type:exact.quote_type||'EQUITY',
        _remoteLoading:false,
        _remoteGlobal:true,
        _remoteError:txt(e?.message)||'Sem dados',
        source:'global-search-error',
      });
      if(ownsRemoteOpen(request,ticker)) market.openTicker(ticker);
      return false;
    }
  }

  function style(){
    if(document.getElementById('vestra-global-search-style'))return;
    const link=document.createElement('link');
    link.id='vestra-global-search-style';
    link.rel='stylesheet';
    link.href='market-global-search.css?v=1.0';
    document.head.appendChild(link);
  }

  document.addEventListener('input',e=>{
    if(e.target?.id!=='marketSearch')return;
    invalidatePendingEnterOpen();
    remoteOpenSeq += 1;
    seq += 1;
    document.querySelector('.vestra-global-search')?.remove();
    schedule(e.target.value);
  });
  document.addEventListener('focusin',e=>{if(e.target?.id==='marketSearch')schedule(e.target.value);});
  document.addEventListener('click',e=>{const b=e.target.closest?.('[data-vestra-global-ticker]');if(!b)return;e.preventDefault();openRemoteTicker(txt(b.dataset.vestraGlobalTicker).toUpperCase(),{sourceNode:b});});
  document.addEventListener('keydown',e=>{if(e.key!=='Enter'||e.target?.id!=='marketSearch')return;const input=e.target;const raw=txt(input.value);const q=raw.toUpperCase();const aliasTicker=txt(brokerAliasSearch(raw)[0]?.ticker).toUpperCase();const target=aliasTicker||q;if(!validTickerQuery(target)||(!aliasTicker&&localExactPresent(q)))return;const enterRequest=++enterOpenSeq;setTimeout(async()=>{const rows=await validateExactTicker(target);if(enterRequest!==enterOpenSeq||txt(input.value).toUpperCase()!==q)return;if(rows[0])openRemoteTicker(rows[0].ticker,{sourceNode:input});},0);});
  style();
  window.VestraGlobalMarketSearch=Object.freeze({version:'2.3',validateExactTicker,openRemoteTicker,runSearch,learnCentral,exactProviderIdentity,brokerAliasSearch});
})();
