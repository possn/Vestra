/* Vestra Portfolio Sheet Navigation v1.8 — scoped sheet click ownership, zero mutation observers. */
(() => {
  'use strict';
  const VERSION='1.8';
  // Normal companion navigation is guarded to flow through VestraNavigation.openCompany().
  let openingFromPortfolio=false;
  let navigationSequence=0;

  const txt=v=>String(v??'').trim();
  const sheet=()=>document.getElementById('marketSheet');
  const content=()=>document.getElementById('marketSheetContent');
  const normalizeTicker=value=>txt(value).toUpperCase();

  function inferOrigin(node){
    const sh=sheet(), c=content();
    if(node && sh && !sh.hidden && sh.dataset.tool==='portfolio' && c?.contains(node)) return 'portfolio';
    return 'market';
  }

  function prepareDossierOrigin(origin){
    const sh=sheet();
    if(!sh) return;
    if(origin==='portfolio'){
      // Critical ordering: leave portfolio mode before openTicker replaces the
      // sheet content. Otherwise portfolio MutationObservers can mutate/collapse
      // the fresh company dossier during the async hand-off on iOS.
      sh.dataset.tool='ticker-from-portfolio';
      sh.dataset.returnView='portfolio';
      openingFromPortfolio=false;
      return;
    }
    if(sh.dataset.tool==='ticker-from-portfolio') sh.dataset.tool='';
    if(sh.dataset.returnView==='portfolio') sh.dataset.returnView='';
  }

  function applyDossierOrigin(origin){
    const sh=sheet();
    if(!sh || sh.hidden || !sh.dataset.ticker) return;
    prepareDossierOrigin(origin);
    if(origin==='portfolio') cleanupPortfolioChrome();
  }

  async function openCompany(ticker,options={}){
    const origin=txt(options.origin)||inferOrigin(options.sourceNode);
    const tk=normalizeTicker(ticker);
    if(!tk){
      if(origin==='portfolio') openingFromPortfolio=false;
      return false;
    }
    const request=++navigationSequence;
    const sourceDashboard=options.ensureMarketData===true
      ? options.sourceNode?.closest?.('#viewDashboard') : null;

    try{
      let api=window.VestraMarket;
      if(options.ensureMarketData===true){
        // Keep the cold chart's existing index load inside the navigation
        // sequence so a newer dossier intent cancels this one before it opens.
        if(typeof api?.ensureLoaded==='function')await api.ensureLoaded();
        else api=await window.VestraMarketLoader?.ensure?.({loadData:true});
        if(request!==navigationSequence||sourceDashboard?.hidden)return false;
      }
      if(!api?.openTicker){
        try{ api=await window.VestraMarketLoader?.ensure?.(); }catch(_){}
      }
      if(request!==navigationSequence) return false;
      if(!api?.openTicker){
        if(origin==='portfolio') openingFromPortfolio=false;
        return false;
      }

      // Establish the navigation state synchronously before dossier rendering.
      prepareDossierOrigin(origin);
      const result=api.openTicker(tk);
      applyDossierOrigin(origin);

      // openTicker is normally synchronous. If a wrapper returns a promise, wait
      // only after the visible dossier and its origin state are established.
      await Promise.resolve(result);
      if(request!==navigationSequence) return false;
      applyDossierOrigin(origin);

      // Compatibility path for a runtime where the lazy wrapper has not installed
      // yet. It must stay fire-and-forget and never delay the visible navigation.
      if(!api.__lazyDossiersInstalled){
        const data=window.VestraMarketData;
        if(data?.hydrateOpenDossier) Promise.resolve(data.hydrateOpenDossier(tk)).catch(()=>{});
        else if(data?.hydrateTicker) Promise.resolve(data.hydrateTicker(tk)).then(stock=>data.refreshOpenDossier?.(tk,stock)).catch(()=>{});
      }
    }catch(err){
      console.error('Vestra navigation openCompany',err);
      return false;
    }

    return true;
  }

  function cleanupPortfolioChrome(){
    const sh=sheet(), c=content();
    if(!sh||!c||!sh.dataset.ticker) return;
    c.querySelectorAll('.market-collapse-toolbar').forEach(x=>x.remove());
    c.querySelectorAll('.market-collapse-toggle').forEach(x=>x.remove());
    c.querySelectorAll('.market-detail-card[data-collapsible="1"]').forEach(card=>{
      card.classList.remove('is-collapsed');
      card.removeAttribute('data-collapsible');
      card.removeAttribute('data-collapse-key');
    });
  }

  function markTickerFromPortfolio(){
    const sh=sheet();
    if(!sh||sh.hidden||!sh.dataset.ticker) return;
    if(openingFromPortfolio || sh.dataset.tool==='portfolio' || sh.dataset.tool==='ticker-from-portfolio' || sh.dataset.returnView==='assets' || sh.dataset.returnView==='portfolio'){
      applyDossierOrigin('portfolio');
    }
  }

  function reopenPortfolioAnalysis(){
    const api=window.VestraMarket;
    if(!api?.openPortfolio) return false;
    // The trigger's document capture handler replays its own click. Replaying a
    // click on that same element is ignored while HTMLElement.click is active.
    api.openPortfolio();
    window.VestraMarketData?.hydratePortfolio?.()?.catch(()=>{});
    return true;
  }

  function closePortfolioToMarket(){
    const sh=sheet();
    if(!sh || sh.hidden || sh.dataset.tool!=='portfolio' || sh.dataset.ticker) return false;
    sh.hidden=true;
    sh.setAttribute('aria-hidden','true');
    sh.dataset.liveReady='0';
    sh.dataset.tool='';
    sh.dataset.returnView='';
    document.documentElement.classList.remove('modal-open');
    document.body.classList.remove('modal-open');
    sh.scrollTop=0; sh.scrollLeft=0;
    // Restore the underlying Market view through the canonical navigation owner.
    // This keeps the actual section visibility, nav state and lazy Market runtime
    // in sync instead of only toggling button classes.
    if(typeof window.setView==='function') window.setView('market');
    else {
      document.querySelectorAll('[data-view]').forEach(el=>{
        if(el.dataset.view==='market') el.hidden=false;
        else if(el.classList?.contains('view')) el.hidden=true;
      });
    }
    const opener=document.querySelector('#viewMarket .market-portfolio-access[data-market-tool="portfolio"]');
    if(opener?.isConnected && !opener.closest('[hidden]')) opener.focus({preventScroll:true});
    return true;
  }

  function normalizeCloseChrome(){
    const sh=sheet(), c=content(); if(!sh||!c)return;
    const persistent=sh.querySelector(':scope > [data-market-close].market-close-persistent');
    if(persistent){ persistent.hidden=false; persistent.setAttribute('aria-label','Fechar'); }
    c.querySelectorAll('.market-detail-head [data-market-close]').forEach(btn=>{
      btn.setAttribute('aria-hidden','true');
      btn.tabIndex=-1;
    });
  }

  function repair(){
    const sh=sheet();
    normalizeCloseChrome();
    if(!sh||sh.hidden) return;
    if(sh.dataset.ticker){
      markTickerFromPortfolio();
      cleanupPortfolioChrome();
    }
  }

  function ensureStyles(){
    if(document.getElementById('vestra-portfolio-sheet-navigation-style')) return;
    const link=document.createElement('link');
    link.id='vestra-portfolio-sheet-navigation-style';
    link.rel='stylesheet';
    link.href='portfolio-sheet-navigation.css?v=1.0';
    document.head.appendChild(link);
  }

  function handleSheetClick(e){
    const sh=sheet();
    if(!sh) return;

    const ticker=e.target.closest?.('[data-market-ticker]');
    const watch=e.target.closest?.('[data-market-watch]');
    const portfolioSheet=!sh.hidden && sh.dataset.tool==='portfolio';

    if(watch && portfolioSheet && content()?.contains(watch)){
      e.preventDefault();
      e.stopImmediatePropagation();
      window.VestraMarket?.toggleWatch?.(watch.dataset.marketWatch);
      return;
    }

    if(ticker && portfolioSheet && content()?.contains(ticker)){
      e.preventDefault();
      e.stopImmediatePropagation();
      openingFromPortfolio=true;
      void openCompany(ticker.dataset.marketTicker,{origin:'portfolio',sourceNode:ticker});
      return;
    }

    const close=e.target.closest?.('[data-market-close]');
    if(!close || sh.hidden) return;

    if(sh.dataset.ticker && sh.dataset.returnView==='portfolio'){
      e.preventDefault();
      e.stopImmediatePropagation();
      reopenPortfolioAnalysis();
      return;
    }

    if(sh.dataset.tool==='portfolio' && !sh.dataset.ticker){
      e.preventDefault();
      e.stopPropagation();
      e.stopImmediatePropagation();
      closePortfolioToMarket();
    }
  }

  function installSheetClickOwner(){
    const sh=sheet();
    if(!sh || sh.dataset.vestraPortfolioClickOwner==='1') return false;
    sh.dataset.vestraPortfolioClickOwner='1';
    sh.addEventListener('click',handleSheetClick,true);
    return true;
  }

  function start(){
    ensureStyles();
    repair();
    installSheetClickOwner();
    // Market owns sheet rendering and emits one semantic signal after each
    // meaningful open/close/rerender. Avoid observing every descendant class
    // mutation while tabs, live data and cards update on iPhone.
    window.addEventListener('vestra:market-sheet-changed',repair);
  }

  window.VestraNavigation=Object.freeze({version:VERSION,normalizeTicker,inferOrigin,prepareDossierOrigin,applyDossierOrigin,openCompany});
  window.VestraPortfolioSheetNavigation={version:VERSION,repair,reopenPortfolioAnalysis,closePortfolioToMarket,openCompany};
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true}); else start();
})();
