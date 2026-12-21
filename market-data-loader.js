/* Vestra Market Data Loader v2.6 — instant navigation + bounded, exact-identity background hydration. */
(() => {
  'use strict';

  const originalFetch = window.fetch.bind(window);
  const MARKET_DATA_FETCH_TIMEOUT_MS = 5000;
  const shardCache = new Map();
  const tickerHydrationCache = new Map();
  const dossierPerf = [];
  const dossierOpenMarks = new Map();
  let manifestPromise = null;
  let dossierHydrationSeq = 0;

  function recordDossierPerf(entry){
    const row={ts:new Date().toISOString(),...entry};
    dossierPerf.push(row);
    if(dossierPerf.length>20) dossierPerf.splice(0,dossierPerf.length-20);
    return row;
  }

  function markDossierOpen(ticker){
    const key=tickerKey(ticker); if(!key) return;
    const mark={startedAt:performance.now(),sheetMs:null};
    dossierOpenMarks.set(key,mark);
    requestAnimationFrame(()=>{
      if(dossierOpenMarks.get(key)!==mark || mark.sheetMs!=null) return;
      const sh=dossierSheetFor(key);
      if(sh) mark.sheetMs=Math.round(performance.now()-mark.startedAt);
    });
  }

  function releaseDossierOpenMark(ticker,mark){
    const key=tickerKey(ticker);
    if(key && mark && dossierOpenMarks.get(key)===mark) dossierOpenMarks.delete(key);
  }

  const txt = v => String(v ?? '').trim();
  const tickerKey = v => txt(v).toUpperCase();
  const LIVE_FIELDS = [
    'current_price','currency','exchange','quote_type','sector','industry','country','business_summary',
    'market_cap','trailing_pe','forward_pe','price_to_book','enterprise_to_ebitda','dividend_yield',
    'roe','roa','revenue_growth','earnings_growth','eps_growth','profit_margin','operating_margin',
    'gross_margin','operating_cash_flow','free_cash_flow','fcf_yield','ebitda','total_debt',
    'cash_and_short_term_investments','net_cash','stockholders_equity','debt_to_equity','current_ratio',
    'quick_ratio','analyst_price_target_mean','analyst_price_target_upside_pct','analyst_strong_buy',
    'analyst_buy','analyst_hold','analyst_sell','analyst_strong_sell','analyst_eps_next_y_growth',
    'analyst_next_earnings_date','fifty_two_week_high','fifty_two_week_low','beta','revenue_latest',
    'net_income_latest','eps_latest','price_history_1y','updated','source','_liveUpdated'
  ];

  async function fetchWithTimeout(url,options={},timeoutMs=MARKET_DATA_FETCH_TIMEOUT_MS){
    const controller=typeof AbortController==='function'?new AbortController():null;
    const fetchOptions={...options};
    if(controller) fetchOptions.signal=controller.signal;
    let timeoutId=null;
    const deadline=Math.max(1,Number(timeoutMs)||MARKET_DATA_FETCH_TIMEOUT_MS);
    const timeout=new Promise((_,reject)=>{
      timeoutId=setTimeout(()=>{
        try{ controller?.abort(); }catch(_){}
        reject(new Error(`market data timeout after ${deadline}ms`));
      },deadline);
    });
    try{
      return await Promise.race([originalFetch(url,fetchOptions),timeout]);
    }finally{
      if(timeoutId!==null) clearTimeout(timeoutId);
    }
  }

  async function loadManifest(){
    if(manifestPromise) return manifestPromise;
    manifestPromise=(async()=>{
      const r=await fetchWithTimeout('data/dossiers-manifest.json',{cache:'no-store'});
      if(!r.ok) throw new Error(`dossiers-manifest ${r.status}`);
      const d=await r.json();
      return d?.tickers || {};
    })().catch(err=>{ manifestPromise=null; throw err; });
    return manifestPromise;
  }

  async function loadShard(name){
    const key=txt(name).toUpperCase()||'_';
    if(shardCache.has(key)) return shardCache.get(key);
    const work=(async()=>{
      const r=await fetchWithTimeout(`data/dossiers/${encodeURIComponent(key)}.json`,{cache:'no-store'});
      if(!r.ok) throw new Error(`dossier shard ${key} ${r.status}`);
      const d=await r.json();
      return d?.stocks || {};
    })().catch(err=>{ shardCache.delete(key); throw err; });
    shardCache.set(key,work);
    return work;
  }

  function resolveIndexStock(ticker){
    const api=window.VestraMarket;
    if(!api?.resolvePortfolioStock) return null;
    const key=tickerKey(ticker);
    try{
      return api.resolvePortfolioStock({ticker:key,yahooTicker:key,symbol:key,class:'Ações'});
    }catch(_){ return null; }
  }

  function mergeHydrated(ref,full,extra={}){
    if(!ref || !full) return ref || full || null;
    const live={};
    if(ref._liveUpdated){
      for(const key of LIVE_FIELDS){
        if(ref[key]!==undefined && ref[key]!==null && ref[key]!=='') live[key]=ref[key];
      }
    }
    Object.assign(ref,full,extra);
    if(Object.keys(live).length) Object.assign(ref,live);
    return ref;
  }

  async function hydrateTickerCore(ticker){
    const key=tickerKey(ticker);
    if(!key) return null;
    const ref=resolveIndexStock(key);
    if(ref?._dossierHydrated) return ref;

    try{
      let shard=txt(ref?.dossier_shard);
      if(!shard){
        const manifest=await loadManifest();
        shard=txt(manifest[key]);
      }
      if(!shard) throw new Error('ticker sem shard exato');
      const rows=await loadShard(shard);
      const full=rows[key];
      if(!full) throw new Error('ticker exato ausente no shard');
      if(ref) return mergeHydrated(ref,full,{_dossierHydrated:true,_dossierHydrationError:''});
      return full;
    }catch(err){
      // Never download the ~54 MB full market file while the user is opening a dossier.
      // The startup index is a valid fallback and keeps navigation responsive on iOS.
      // Never substitute another exchange/issuer just because it shares the same base ticker.
      if(ref){
        ref._dossierHydrationError=err?.message||'dossier indisponível';
        return ref;
      }
      return null;
    }
  }

  function hydrateTicker(ticker){
    const key=tickerKey(ticker);
    if(!key) return Promise.resolve(null);
    const ref=resolveIndexStock(key);
    if(ref?._dossierHydrated) return Promise.resolve(ref);
    if(tickerHydrationCache.has(key)) return tickerHydrationCache.get(key);
    const work=hydrateTickerCore(key).finally(()=>tickerHydrationCache.delete(key));
    tickerHydrationCache.set(key,work);
    return work;
  }

  function dossierSheetFor(ticker){
    const sh=document.getElementById('marketSheet');
    if(!sh || sh.hidden || tickerKey(sh.dataset.ticker)!==tickerKey(ticker)) return null;
    return sh;
  }

  function ownsDossierHydration(request,ticker){
    return request===dossierHydrationSeq && !!dossierSheetFor(ticker);
  }

  function setHydrationBadge(ticker,state){
    const sh=dossierSheetFor(ticker); if(!sh) return;
    const head=sh.querySelector('.market-detail-head > div:first-child'); if(!head) return;
    let badge=head.querySelector('.market-dossier-hydration');
    if(state==='loading'){
      if(!badge){ badge=document.createElement('span'); badge.className='market-live-badge market-dossier-hydration'; head.appendChild(badge); }
      badge.dataset.hydrationGeneration=String((Number(badge.dataset.hydrationGeneration)||0)+1);
      badge.textContent='◌ A carregar detalhe…';
      badge.setAttribute('aria-live','polite');
      return;
    }
    if(!badge) return;
    const generation=badge.dataset.hydrationGeneration||'';
    const label=state==='ready'?'✓ Dossier completo':'Detalhe parcial';
    const delay=state==='ready'?1400:1800;
    badge.textContent=label;
    setTimeout(()=>{
      if(badge?.isConnected && badge.dataset.hydrationGeneration===generation && badge.textContent===label) badge.remove();
    },delay);
  }

  function dossierSparkSvg(history){
    const arr=(Array.isArray(history)?history:[]).map(x=>typeof x==='number'?Number(x):Number(x?.close??x?.price)).filter(Number.isFinite);
    if(arr.length<2) return '';
    const vals=arr.slice(-120), min=Math.min(...vals), max=Math.max(...vals), range=max-min||1;
    const pts=vals.map((v,i)=>`${(i/(vals.length-1)*100).toFixed(2)},${(92-(v-min)/range*78).toFixed(2)}`).join(' ');
    return `<svg class="market-spark" viewBox="0 0 100 100" preserveAspectRatio="none" aria-label="Preço 1 ano"><polyline points="${pts}" fill="none" stroke="currentColor" stroke-width="2" vector-effect="non-scaling-stroke" style="color:var(--vio)"/></svg>`;
  }

  function focusHeartbeatPriceChart(ticker, signalSession){
    const key=tickerKey(ticker), sh=dossierSheetFor(key);
    const stamp=Date.parse(String(signalSession||'')+'T00:00:00Z');
    if(!sh||!/^\d{4}-\d{2}-\d{2}$/.test(signalSession)||!Number.isFinite(stamp)||
       new Date(stamp).toISOString().slice(0,10)!==signalSession||
       signalSession>=new Date().toISOString().slice(0,10))return false;
    const content=sh.querySelector('#marketSheetContent');
    const head=content?.querySelector('.market-detail-head');
    if(!head)return false;
    let card=content.querySelector('[data-heartbeat-price-chart]');
    if(!card){
      card=document.createElement('figure');
      card.dataset.heartbeatPriceChart='';
      card.className='market-detail-card';
      card.style.marginInline='0';
      card.tabIndex=-1;
      card.setAttribute('aria-label','Gráfico histórico de '+key);
      const heading=document.createElement('h4');
      heading.textContent='Gráfico de preço';
      const caption=document.createElement('figcaption');
      caption.dataset.heartbeatPriceCaption='';
      const status=document.createElement('p');
      status.dataset.heartbeatPriceStatus='';
      status.setAttribute('aria-live','polite');
      status.textContent='A carregar o gráfico histórico…';
      const existing=content.querySelector('.market-spark');
      head.after(card);
      card.append(heading,caption,status);
      if(existing){card.append(existing);status.hidden=true;}
      else setTimeout(()=>{
        if(card.isConnected&&!card.querySelector('.market-spark'))
          status.textContent='Gráfico histórico indisponível neste dossier.';
      },6000);
    }
    const caption=card.querySelector('[data-heartbeat-price-caption]');
    if(caption)caption.textContent='Sessão do sinal Heartbeat: '+signalSession+
      '. O gráfico é histórico de contexto, sem médias móveis validadas pelo scanner.';
    try{card.focus({preventScroll:true});}catch(_){card.focus();}
    const intent=Symbol();
    card.heartbeatPriceFocusIntent=intent;
    // The existing dossier owner resets scroll at 35 ms on first open.
    // After that reset, reveal only the still-current, offscreen chart heading.
    setTimeout(()=>{
      if(dossierSheetFor(key)!==sh||!card.isConnected||card.heartbeatPriceFocusIntent!==intent)return;
      const title=card.querySelector('h4')||card;
      const target=title.getBoundingClientRect(), panel=sh.getBoundingClientRect();
      if(target.top<Math.max(0,panel.top)||target.bottom>Math.min(window.innerHeight,panel.bottom))
        title.scrollIntoView({block:'nearest'});
    },36);
    return true;
  }

  function refreshOpenDossier(ticker,stock){
    const sh=dossierSheetFor(ticker); if(!sh || !stock) return;
    const scrollTop=sh.scrollTop;
    const content=document.getElementById('marketSheetContent');
    const spark=dossierSparkSvg(stock.price_history_1y);
    if(spark && content){
      const existing=content.querySelector('.market-spark');
      const chart=content.querySelector('[data-heartbeat-price-chart]');
      if(existing) existing.outerHTML=spark;
      else if(chart)chart.insertAdjacentHTML('beforeend',spark);
      else content.querySelector('.market-detail-head')?.insertAdjacentHTML('afterend',spark);
      const chartStatus=chart?.querySelector('[data-heartbeat-price-status]');
      if(chartStatus&&chart.querySelector('.market-spark'))chartStatus.hidden=true;
    }
    const active=sh.querySelector('.market-tab.is-active');
    if(active) active.click();
    requestAnimationFrame(()=>{ if(!sh.hidden){ sh.scrollTop=scrollTop; } });
    setHydrationBadge(ticker,stock._dossierHydrated?'ready':'partial');
  }

  function hydrateOpenDossier(ticker){
    const key=tickerKey(ticker);
    if(!key) return Promise.resolve(null);
    const request=++dossierHydrationSeq;
    const hydrationStartedAt=performance.now();
    const openMark=dossierOpenMarks.get(key)||null;
    setHydrationBadge(key,'loading');
    return hydrateTicker(key).then(stock=>{
      if(!ownsDossierHydration(request,key)){
        releaseDossierOpenMark(key,openMark);
        return stock;
      }
      refreshOpenDossier(key,stock);
      const mark=openMark||{};
      recordDossierPerf({
        ticker:key,
        sheetMs:mark.sheetMs,
        hydrationMs:Math.round(performance.now()-hydrationStartedAt),
        complete:!!stock?._dossierHydrated,
        error:txt(stock?._dossierHydrationError)
      });
      releaseDossierOpenMark(key,openMark);
      return stock;
    }).catch(err=>{
      if(!ownsDossierHydration(request,key)){
        releaseDossierOpenMark(key,openMark);
        return resolveIndexStock(key);
      }
      setHydrationBadge(key,'partial');
      const mark=openMark||{};
      recordDossierPerf({
        ticker:key,
        sheetMs:mark.sheetMs,
        hydrationMs:Math.round(performance.now()-hydrationStartedAt),
        complete:false,
        error:txt(err?.message)||'hydration failed'
      });
      releaseDossierOpenMark(key,openMark);
      return resolveIndexStock(key);
    });
  }

  async function hydratePortfolio(){
    let assets=[];
    try{ assets=Array.isArray(window.state?.assets)?window.state.assets:[]; }catch(_){}
    const tickers=[...new Set(assets.filter(a=>{
      const c=txt(a?.class).toLowerCase();
      return !c.includes('cripto') && (c.includes('ações')||c.includes('acoes')||c.includes('etf')||c.includes('fund'));
    }).map(a=>tickerKey(a?.yahooTicker||a?.ticker||a?.symbol)).filter(Boolean))];
    const queue=[...tickers];
    const workerCount=Math.min(2,queue.length);
    let newHoldings=false;
    const workers=Array.from({length:workerCount},async()=>{
      while(queue.length){
        const ticker=queue.shift();
        if(!ticker) break;
        try{
          const previous=resolveIndexStock(ticker)?.top_holdings;
          const holdings=(await hydrateTicker(ticker))?.top_holdings;
          if(Array.isArray(holdings)&&holdings.length&&holdings!==previous) newHoldings=true;
        }catch(_){}
      }
    });
    await Promise.allSettled(workers);
    // The compact first-paint index omits ETF holdings. Refresh only the
    // existing diagnostics when dossiers add data, without reopening the sheet.
    if(newHoldings) window.VestraPortfolioDiagnostics?.refresh?.();
  }

  function installApiWrapper(){
    const api=window.VestraMarket;
    if(!api || api.__lazyDossiersInstalled) return false;
    const rawOpen=api.openTicker?.bind(api);
    if(rawOpen){
      api.openTicker=ticker=>{
        const result=rawOpen(ticker);
        hydrateOpenDossier(ticker);
        return result;
      };
    }
    const rawPortfolio=api.openPortfolioAsset?.bind(api);
    if(rawPortfolio){
      api.openPortfolioAsset=asset=>{
        const result=rawPortfolio(asset);
        hydrateTicker(asset?.yahooTicker||asset?.ticker||asset?.symbol).catch(()=>{});
        return result;
      };
    }
    api.hydrateTicker=hydrateTicker;
    api.hydratePortfolio=hydratePortfolio;
    api.__lazyDossiersInstalled=true;
    return true;
  }

  function ensureApiWrapper(){
    if(installApiWrapper()) return;
    let tries=0;
    const id=setInterval(()=>{ if(installApiWrapper()||++tries>80) clearInterval(id); },50);
  }

  if (typeof window.addEventListener === 'function') {
    window.addEventListener('vestra:market-core-ready', () => {
      installApiWrapper();
    });
  }

  function openDossier(ticker,options={}){
    const tk=tickerKey(ticker);
    if(!tk) return Promise.resolve(false);
    const nav=window.VestraNavigation;
    if(!nav?.openCompany) return Promise.resolve(false);
    markDossierOpen(tk);
    try{
      return Promise.resolve(nav.openCompany(tk,options)).then(opened=>{
        if(opened&&options.heartbeatSession)focusHeartbeatPriceChart(tk,options.heartbeatSession);
        return opened;
      });
    }
    catch(_){ return Promise.resolve(false); }
  }

  document.addEventListener('click',e=>{
    const watch=e.target.closest?.('[data-market-watch]');
    if(watch) return;
    const row=e.target.closest?.('[data-market-ticker]');
    if(row){
      const ticker=tickerKey(row.dataset.marketTicker);
      if(!ticker) return;
      e.preventDefault(); e.stopImmediatePropagation();
      if(row.dataset.marketHeartbeatSession){
        openDossier(ticker,{sourceNode:row,heartbeatSession:row.dataset.marketHeartbeatSession});
      }else openDossier(ticker,{sourceNode:row});
      return;
    }

    const jump=e.target.closest?.('[data-decision-jump="ticker"]');
    if(jump?.dataset.decisionValue){
      const ticker=tickerKey(jump.dataset.decisionValue);
      e.preventDefault(); e.stopImmediatePropagation();
      openDossier(ticker,{origin:'market',sourceNode:jump});
      return;
    }

    const portfolio=e.target.closest?.('[data-market-tool="portfolio"]');
    if(portfolio){
      // A native activation already in progress ignores a nested click on
      // the same button. Open through the canonical action instead.
      const api=window.VestraMarket;
      if(typeof api?.openPortfolio!=='function') return; // early intent belongs to the lazy loader
      e.preventDefault(); e.stopImmediatePropagation();
      api.openPortfolio();
      hydratePortfolio().catch(()=>{});
    }
  },true);

  document.addEventListener('keydown',e=>{
    if(e.key!=='Enter' || e.target?.id!=='marketSearch') return;
    const ticker=tickerKey(e.target.value);
    if(!ticker) return;
    e.preventDefault(); e.stopImmediatePropagation();
    openDossier(ticker,{origin:'market',sourceNode:e.target});
  },true);

  ensureApiWrapper();
  window.VestraMarketData={
    hydrateTicker,hydratePortfolio,loadManifest,openDossier,refreshOpenDossier,hydrateOpenDossier,focusHeartbeatPriceChart,
    performance:()=>dossierPerf.map(x=>({...x})),
    version:'2.6'
  };
})();
