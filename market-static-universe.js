/* Vestra Market static universe loader v1.30 */
(() => {
  'use strict';

  const DATA_FETCH_TIMEOUT_MS = 8000;
  const ETF_INTELLIGENCE_LOAD_TIMEOUT_MS = 8000;
  const COMPANION_LOAD_TIMEOUT_MS = 8000;
  let sharedStocks = [];
  let etfIntelligencePromise = null;
  let opportunitySuitePromise = null;
  let portfolioSheetSuitePromise = null;

  function getStocks() { return sharedStocks; }

  function ensureEtfIntelligence() {
    if (typeof document === 'undefined') return Promise.resolve(window.VestraEtfIntelligence || null);
    if (window.VestraEtfIntelligence) return Promise.resolve(window.VestraEtfIntelligence);
    if (etfIntelligencePromise) return etfIntelligencePromise;
    const existing = document.querySelector('script[data-vestra-etf-intelligence]');
    etfIntelligencePromise = new Promise(resolve => {
      const script = existing || document.createElement('script');
      let settled = false;
      let timeoutId = null;
      const cleanup = () => {
        if (timeoutId !== null && typeof clearTimeout === 'function') clearTimeout(timeoutId);
        script.removeEventListener('load', onLoad);
        script.removeEventListener('error', onError);
      };
      const finish = value => {
        if (settled) return;
        settled = true;
        cleanup();
        etfIntelligencePromise = null;
        resolve(value || null);
      };
      const discardAndFinish = () => {
        if (script.isConnected) script.remove();
        finish(null);
      };
      const onLoad = () => {
        const api = window.VestraEtfIntelligence || null;
        if (!api) { discardAndFinish(); return; }
        finish(api);
      };
      const onError = () => discardAndFinish();

      script.addEventListener('load', onLoad, { once: true });
      script.addEventListener('error', onError, { once: true });
      if (typeof setTimeout === 'function') {
        timeoutId = setTimeout(discardAndFinish, ETF_INTELLIGENCE_LOAD_TIMEOUT_MS);
      }
      if (!existing) {
        script.src = 'market-etf-intelligence.js?v=1.2';
        script.defer = true;
        script.dataset.vestraEtfIntelligence = '1';
        document.head.appendChild(script);
      }
    });
    return etfIntelligencePromise;
  }

  function loadCompanion(globalName, selector, src, datasetKey, attempt = 0) {
    if (typeof document === 'undefined') return;
    if (window[globalName] || document.querySelector(selector)) return;
    const script = document.createElement('script');
    let settled = false;
    let timeoutId = null;
    const cleanup = () => {
      if (timeoutId !== null && typeof clearTimeout === 'function') clearTimeout(timeoutId);
      script.removeEventListener('load', onLoad);
      script.removeEventListener('error', onError);
    };
    const retry = () => {
      if (attempt < 1 && typeof setTimeout === 'function') {
        setTimeout(() => loadCompanion(globalName, selector, src, datasetKey, attempt + 1), 1000);
      }
    };
    const fail = () => {
      if (settled) return;
      settled = true;
      cleanup();
      if (script.isConnected) script.remove();
      retry();
    };
    const onLoad = () => {
      if (settled) return;
      if (!window[globalName]) { fail(); return; }
      settled = true;
      cleanup();
    };
    const onError = () => fail();

    script.src = src;
    script.defer = true;
    script.dataset[datasetKey] = '1';
    script.addEventListener('load', onLoad, { once: true });
    script.addEventListener('error', onError, { once: true });
    if (typeof setTimeout === 'function') {
      timeoutId = setTimeout(fail, COMPANION_LOAD_TIMEOUT_MS);
    }
    document.head.appendChild(script);
  }

  function ensureScannerCompanion() { loadCompanion('VestraMarketScannerData','script[data-vestra-scanner-data]','market-scanner-data.js?v=1.3','vestraScannerData'); }
  function ensureAnalysisToolsRuntime() { loadCompanion('VestraMarketAnalysisToolsRuntime','script[data-vestra-analysis-tools-runtime]','market-analysis-tools-runtime.js?v=1.4','vestraAnalysisToolsRuntime'); }
  function ensureWeeklyEventsCompanion() { loadCompanion('VestraWeeklyEvents','script[data-vestra-weekly-events]','dashboard-weekly-events.js?v=3.7','vestraWeeklyEvents'); }
  function ensureWeeklyEventsNavigation() { loadCompanion('VestraWeeklyEventsNavigation','script[data-vestra-weekly-events-navigation]','dashboard-weekly-events-navigation.js?v=1.3','vestraWeeklyEventsNavigation'); }
  function ensureDashboardUiRefresh() { loadCompanion('VestraDashboardUiRefresh','script[data-vestra-dashboard-ui-refresh]','dashboard-ui-refresh.js?v=1.9','vestraDashboardUiRefresh'); }
  function ensureDashboardDailyNews() { loadCompanion('VestraDashboardDailyNews','script[data-vestra-dashboard-daily-news]','dashboard-daily-news.js?v=1.9','vestraDashboardDailyNews'); }
  function ensureDashboardMarketSentiment() { loadCompanion('VestraDashboardMarketSentiment','script[data-vestra-dashboard-market-sentiment]','dashboard-market-sentiment.js?v=2.2-editorial-speed','vestraDashboardMarketSentiment'); }
  function ensureDashboardPortfolioConcentration() { loadCompanion('VestraDashboardPortfolioConcentration','script[data-vestra-dashboard-portfolio-concentration]','dashboard-portfolio-concentration.js?v=2.5','vestraDashboardPortfolioConcentration'); }
  function ensureMobileUiRefresh() { loadCompanion('VestraMobileUiRefresh','script[data-vestra-mobile-ui-refresh]','mobile-ui-refresh.js?v=1.5','vestraMobileUiRefresh'); }
  function ensureMarketUiPolish() { loadCompanion('VestraMarketUiPolish','script[data-vestra-market-ui-polish]','market-ui-polish.js?v=1.3&stockthemes=2','vestraMarketUiPolish'); }
  function ensureUiVisualPolish() { loadCompanion('VestraUiVisualPolish','script[data-vestra-ui-visual-polish]','ui-visual-polish.js?v=1.1','vestraUiVisualPolish'); }
  function ensurePoliticiansCompanion() { loadCompanion('VestraPoliticians','script[data-vestra-politicians]','politicians.js?v=2.1','vestraPoliticians'); }
  function ensureMetalsCompanion() { loadCompanion('VestraMetals','script[data-vestra-market-metals]','market-metals.js?v=1.2','vestraMarketMetals'); }

  function loadOrderedCompanion(globalName, selector, src, datasetKey, attempt = 0) {
    if (typeof document === 'undefined') return Promise.resolve(window[globalName] || null);
    if (window[globalName]) return Promise.resolve(window[globalName]);
    return new Promise(resolve => {
      const existing = document.querySelector(selector);
      const script = existing || document.createElement('script');
      let settled = false;
      let timeoutId = null;
      const cleanup = () => {
        if (timeoutId !== null && typeof clearTimeout === 'function') clearTimeout(timeoutId);
        script.removeEventListener('load', onLoad);
        script.removeEventListener('error', onError);
      };
      const finish = value => {
        if (settled) return;
        settled = true;
        cleanup();
        resolve(value || null);
      };
      const retryOrFinish = () => {
        if (settled) return;
        settled = true;
        cleanup();
        if (script.isConnected && !window[globalName]) script.remove();
        if (attempt < 1 && typeof setTimeout === 'function') {
          setTimeout(() => {
            loadOrderedCompanion(globalName, selector, src, datasetKey, attempt + 1).then(resolve);
          }, 500);
        } else {
          resolve(null);
        }
      };
      const onLoad = () => {
        const api = window[globalName] || null;
        if (!api) { retryOrFinish(); return; }
        finish(api);
      };
      const onError = () => retryOrFinish();

      script.addEventListener('load', onLoad, { once: true });
      script.addEventListener('error', onError, { once: true });
      if (typeof setTimeout === 'function') timeoutId = setTimeout(retryOrFinish, COMPANION_LOAD_TIMEOUT_MS);
      if (!existing) {
        script.src = src;
        script.defer = true;
        script.dataset[datasetKey] = '1';
        document.head.appendChild(script);
      }
    });
  }

  function ensureOpportunitySuite() {
    if (window.VestraMarketOpportunities && window.VestraMarketOpportunityLenses) {
      return Promise.resolve(window.VestraMarketOpportunityLenses);
    }
    if (opportunitySuitePromise) return opportunitySuitePromise;
    opportunitySuitePromise = loadOrderedCompanion('VestraMarketOpportunities','script[data-vestra-market-opportunities]','market-opportunities.js?v=1.28-current-heartbeat&cycle=20261225-local-preparation','vestraMarketOpportunities').then(base => {
      if (!base) return null;
      return loadOrderedCompanion('VestraMarketOpportunityLenses','script[data-vestra-market-opportunity-lenses]','market-opportunity-lenses.js?v=3.3','vestraMarketOpportunityLenses');
    }).finally(() => { opportunitySuitePromise = null; });
    return opportunitySuitePromise;
  }

  function ensurePortfolioSheetSuite() {
    if (
      window.VestraSwapLab && window.VestraPortfolioUI &&
      window.VestraPortfolioDiagnostics && window.VestraPortfolioDossierRouting &&
      window.VestraPortfolioHierarchy && window.VestraAiBrief
    ) {
      return Promise.resolve(window.VestraPortfolioHierarchy);
    }
    if (portfolioSheetSuitePromise) return portfolioSheetSuitePromise;
    portfolioSheetSuitePromise = loadOrderedCompanion('VestraSwapLab','script[data-vestra-swap-lab]','vestra-swap-lab.js?v=1.2','vestraSwapLab')
      .then(api => api && loadOrderedCompanion('VestraPortfolioUI','script[data-vestra-portfolio-ui]','vestra-portfolio-ui.js?v=3.5-v4','vestraPortfolioUi'))
      .then(api => api && loadOrderedCompanion('VestraPortfolioDiagnostics','script[data-vestra-portfolio-diagnostics]','portfolio-diagnostics.js?v=1.5','vestraPortfolioDiagnostics'))
      .then(api => api && loadOrderedCompanion('VestraPortfolioDossierRouting','script[data-vestra-portfolio-dossier-routing]','portfolio-dossier-routing.js?v=1.5','vestraPortfolioDossierRouting'))
      .then(api => api && loadOrderedCompanion('VestraPortfolioHierarchy','script[data-vestra-portfolio-hierarchy]','vestra-portfolio-hierarchy.js?v=2.4','vestraPortfolioHierarchy'))
      .then(api => api && loadOrderedCompanion('VestraAiBrief','script[data-vestra-ai-brief]','vestra-ai-brief.js?v=1.2','vestraAiBrief'))
      .finally(() => { portfolioSheetSuitePromise = null; });
    return portfolioSheetSuitePromise;
  }

  function ensureMarketCompanions() {
    // Market-only helpers are deliberately deferred until Market is first used.
    // Dashboard startup should not pay network/parse/execute cost for scanner,
    // analysis tools, ETF enrichment or market-only visual polish.
    ensureScannerCompanion();
    ensureAnalysisToolsRuntime();
    ensureMarketUiPolish();
    ensurePoliticiansCompanion();
    ensureMetalsCompanion();
    void ensureOpportunitySuite();
    void ensurePortfolioSheetSuite();
    return ensureEtfIntelligence();
  }

  function announceReady(stocks) {
    try {
      if (typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') window.dispatchEvent(new CustomEvent('vestra:market-ready', { detail: { count: stocks.length } }));
    } catch (_) {}
  }

  function unpackStartupPayload(payload) {
    if (!payload || !['field_rows_v1', 'field_rows_v2', 'field_rows_v3'].includes(payload.layout)) return null;
    const fields = Array.isArray(payload.fields) ? payload.fields : [];
    const rows = Array.isArray(payload.rows) ? payload.rows : [];
    if (!fields.length || !rows.length) return null;
    const masked = payload.layout === 'field_rows_v3';
    const dictionaries = payload.layout !== 'field_rows_v1' ? payload.string_dictionaries : {};
    if (payload.layout !== 'field_rows_v1' &&
        (!dictionaries || typeof dictionaries !== 'object' || Array.isArray(dictionaries))) return null;
    // Resolve dictionary columns once, not for each of the hundreds of
    // thousands of row cells decoded on the startup path.
    const dictionaryByIndex = fields.map((_, i) => Object.hasOwn(dictionaries, String(i)) ? dictionaries[String(i)] : null);
    const stocks = [];
    for (const values of rows) {
      if (!Array.isArray(values)) return null;
      const stock = {};
      let limit = Math.min(values.length, fields.length), bits = null, cursor = 0;
      if (masked) {
        const mask = values[0];
        if (typeof mask !== 'string' || mask.length > 2 * Math.ceil(fields.length / 8) || !/^(?:[a-f0-9]{2})*$/.test(mask)) return null;
        bits = new Uint8Array(mask.length / 2);
        for (let i = 0; i < bits.length; i += 1) bits[i] = parseInt(mask.slice(2*i,2*i+2),16);
        const last = bits.length ? bits[bits.length - 1] : 0;
        if (bits.length && !last) return null;
        limit = bits.length ? (bits.length - 1) * 8 + 32 - Math.clz32(last) : 0;
        if (limit > fields.length) return null;
        cursor = 1;
      }
      for (let i = 0; i < limit; i += 1) {
        let value = values[i];
        if (masked) {
          if (bits[i >> 3] & (1 << (i & 7))) {
            if (cursor >= values.length || values[cursor] === null) return null;
            value = values[cursor++];
          } else value = null;
        }
        const dictionary = dictionaryByIndex[i];
        if (dictionary !== null && value !== null) {
          if (!Array.isArray(dictionary) || !Number.isInteger(value) ||
              value < 0 || value >= dictionary.length || typeof dictionary[value] !== 'string') return null;
          value = dictionary[value];
        }
        stock[fields[i]] = value;
      }
      if (masked && cursor !== values.length) return null;
      stocks.push(stock);
    }
    if (!stocks.length) return null;
    const data = { ...payload, stocks };
    delete data.layout; delete data.fields; delete data.rows; delete data.string_dictionaries;
    return data;
  }

  function create({ state, text, fetchImpl = (...args) => fetch(...args), fetchTimeoutMs = DATA_FETCH_TIMEOUT_MS, beforeReady = () => {}, onReady = () => {}, onError = () => {} } = {}) {
    if (!state) throw new Error('VestraMarketStaticUniverse: state is required');
    const txt = typeof text === 'function' ? text : (v => String(v ?? '').trim());
    async function fetchCandidate(url, packed) {
      const controller = typeof AbortController === 'function' ? new AbortController() : null;
      const request = (async () => {
        try {
          const init = { cache: 'no-store' };
          if (controller) init.signal = controller.signal;
          const response = await fetchImpl(url, init);
          const status = Number(response?.status) || 0;
          if (!response?.ok) return { status, data: null };
          const raw = await response.json();
          const data = packed ? unpackStartupPayload(raw) : raw;
          return { status, data };
        } catch (_) {
          return { status: 0, data: null };
        }
      })();
      if (typeof setTimeout !== 'function') return request;
      let timeoutId = null;
      const timeout = new Promise(resolve => {
        timeoutId = setTimeout(() => {
          try { controller?.abort(); } catch (_) {}
          resolve({ status: 0, data: null });
        }, Math.max(1, Number(fetchTimeoutMs) || DATA_FETCH_TIMEOUT_MS));
      });
      try {
        return await Promise.race([request, timeout]);
      } finally {
        if (timeoutId !== null && typeof clearTimeout === 'function') clearTimeout(timeoutId);
      }
    }
    async function loadFirstAvailable() {
      const candidates = [['data/stocks-startup.json', true], ['data/stocks-index.json', false]];
      let lastStatus = 0;
      for (const [url, packed] of candidates) {
        const result = await fetchCandidate(url, packed);
        if (result.status) lastStatus = result.status;
        const data = result.data;
        if (data && Array.isArray(data.stocks) && data.stocks.length) return data;
      }
      throw new Error(`market data ${lastStatus || 'unavailable'}`);
    }
    async function ensureLoaded() {
      if (state.loaded) return;
      if (state.loading) return state.loading;
      state.loading = (async () => {
        const etfReady = ensureMarketCompanions();
        const data = await loadFirstAvailable();
        const stocks = data.stocks;
        state.data = data; state.stocks = stocks;
        state.byTicker = new Map(stocks.map(stock => [txt(stock?.ticker).toUpperCase(), stock]));
        sharedStocks = stocks;
        // The canonical stock universe is immediately usable. ETF enrichment
        // runs after first paint; an unavailable optional ETF companion must
        // not hold the whole Market screen behind a network timeout.
        beforeReady(); state.loaded = true; onReady(); announceReady(stocks);
        Promise.resolve(etfReady).then(() => {
          try { window.VestraEtfIntelligence?.enrichStocks(stocks); }
          catch (error) { console.warn('[Vestra] ETF enrichment unavailable', error); }
          try { window.dispatchEvent(new CustomEvent('vestra:market-etf-ready')); } catch (_) {}
        }).catch(error => {
          console.warn('[Vestra] Optional ETF companion unavailable', error);
        });
      })().catch(error => { onError(error); }).finally(() => { state.loading = null; });
      return state.loading;
    }
    return Object.freeze({ ensureLoaded });
  }

  // Dashboard/mobile companions remain eager because they affect the initial
  // visible shell. Market-only companions start inside ensureLoaded().
  ensureWeeklyEventsCompanion(); ensureWeeklyEventsNavigation(); ensureDashboardUiRefresh(); ensureDashboardDailyNews(); ensureDashboardMarketSentiment(); ensureDashboardPortfolioConcentration();
  ensureMobileUiRefresh(); ensureUiVisualPolish();
  window.VestraMarketStaticUniverse = Object.freeze({
    create, getStocks, ensureEtfIntelligence, ensureScannerCompanion, ensureAnalysisToolsRuntime,
    ensureWeeklyEventsCompanion, ensureWeeklyEventsNavigation, ensureDashboardUiRefresh, ensureDashboardDailyNews, ensureDashboardMarketSentiment, ensureDashboardPortfolioConcentration,
    ensureMobileUiRefresh, ensureMarketUiPolish, ensureUiVisualPolish, ensurePoliticiansCompanion, ensureMetalsCompanion,
    ensureOpportunitySuite, ensurePortfolioSheetSuite, ensureMarketCompanions, unpackStartupPayload,
    dataFetchTimeoutMs: DATA_FETCH_TIMEOUT_MS, etfIntelligenceLoadTimeoutMs: ETF_INTELLIGENCE_LOAD_TIMEOUT_MS,
    companionLoadTimeoutMs: COMPANION_LOAD_TIMEOUT_MS, version: '1.30',
  });
})();
