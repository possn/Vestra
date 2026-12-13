/* Vestra Market Scanner Data v1.3 — lazy strategy payload with rollout compatibility. */
(() => {
  'use strict';

  const LEGACY_STRATEGY_ALIASES = Object.freeze({
    quality_at_fair_price: ['qarp'],
    growth_at_reasonable_price: ['positive_revisions', 'turnarounds'],
    deep_value: ['fallen_angels'],
    // "Mínimos 52s" is intentionally strict: only the dedicated lows_intact
    // strategy may satisfy this UI tab. Fallen Angels can extend materially
    // farther from the 52-week low and must not be relabelled as a near-low hit.
    low_52w: ['lows_intact'],
  });

  function repeatsLegacyTurnaround(alias, turn) {
    if (!alias || !turn) return false;
    if (alias === turn) return true;
    if (alias.label !== turn.label || alias.label !== 'Turnarounds'
        || !Number.isFinite(turn.score) || alias.score !== turn.score) return false;
    return !Array.isArray(alias.reasons) || !Array.isArray(turn.reasons)
      || (alias.reasons.length === turn.reasons.length
        && alias.reasons.every((reason, i) => reason === turn.reasons[i]));
  }

  function getResult(results, key) {
    if (!results || typeof results !== 'object') return null;
    const turn = results.turnarounds;
    if (key === 'turnarounds') return turn?.evidence_stage === 'operational' ? turn : null;
    if (key === 'growth_at_reasonable_price' && turn?.evidence_stage !== 'operational'
        && repeatsLegacyTurnaround(results[key], turn)) {
      return results.positive_revisions || null;
    }
    if (key !== 'turnaround_watch') return results[key] || null;
    if (results.turnaround_watch) return results.turnaround_watch;
    if (!turn || typeof turn !== 'object' || turn.evidence_stage === 'operational') return null;

    // Before the next market build the old feed did not distinguish score
    // improvement from operating evidence. Keep it investigable, but do not
    // show its former qualitative, unmeasured "receita a melhorar" promises.
    const datedOrMeasured = /^Δ score 30d [+-]?[0-9]+(?:\.[0-9]+)?$|^(?:Aceleração receita|Margem) [+-][0-9]+(?:\.[0-9]+)? pp$/;
    const reasons = Array.isArray(turn.reasons)
      ? turn.reasons.filter(reason => typeof reason === 'string' && datedOrMeasured.test(reason))
      : [];
    return {
      label: 'Tese a melhorar · confirmação pendente',
      score: turn.score,
      reasons: [...reasons, 'Confirmação operacional por verificar'],
      evidence_stage: 'legacy_unverified',
    };
  }

  function create({
    resolveStock = () => null,
    fetchImpl = (...args) => fetch(...args),
    text = v => String(v ?? '').trim(),
  } = {}) {
    let loaded = false;
    let loading = null;
    let lastError = '';
    let lastMergeCount = null;
    let lastFeedCount = null;

    function bestResult(results, keys) {
      let best = null;
      for (const key of keys || []) {
        const candidate = results?.[key];
        if (!candidate || typeof candidate !== 'object' || Array.isArray(candidate)) continue;
        const score = Number(candidate.score);
        const bestScore = Number(best?.score);
        if (!best || (Number.isFinite(score) && (!Number.isFinite(bestScore) || score > bestScore))) best = candidate;
      }
      return best;
    }

    function withCompatibilityAliases(results) {
      const merged = { ...results };
      if (results.turnarounds && !getResult(results, 'turnarounds')) {
        const watch = getResult(results, 'turnaround_watch');
        delete merged.turnarounds;
        if (repeatsLegacyTurnaround(merged.growth_at_reasonable_price, results.turnarounds)) {
          delete merged.growth_at_reasonable_price;
        }
        if (watch) merged.turnaround_watch = watch;
      }
      for (const [alias, keys] of Object.entries(LEGACY_STRATEGY_ALIASES)) {
        if (merged[alias]) continue;
        const candidate = bestResult(merged, keys);
        if (candidate) merged[alias] = candidate;
      }
      return merged;
    }

    function mergeTickers(tickers) {
      if (!tickers || typeof tickers !== 'object' || Array.isArray(tickers)) return 0;
      let merged = 0;
      for (const [rawTicker, results] of Object.entries(tickers)) {
        if (!results || typeof results !== 'object' || Array.isArray(results)) continue;
        const ticker = text(rawTicker).toUpperCase();
        const stock = resolveStock(ticker);
        if (!stock) continue;
        stock.scanner_results = withCompatibilityAliases(results);
        merged += 1;
      }
      return merged;
    }

    async function load() {
      if (loaded) return true;
      if (loading) return loading;
      loading = (async () => {
        const response = await fetchImpl('data/stocks-scanner.json', { cache: 'no-store' });
        if (!response.ok) throw new Error(`scanner data ${response.status}`);
        const payload = await response.json();
        const tickers = payload?.tickers;
        if (!tickers || typeof tickers !== 'object' || Array.isArray(tickers)) {
          throw new Error('scanner data inválido');
        }
        const feedCount = Object.keys(tickers).length;
        const mergeCount = mergeTickers(tickers);
        lastFeedCount = feedCount;
        lastMergeCount = mergeCount;
        // A populated feed with no resolved companies is not a successful scan.
        // Otherwise the UI silently freezes a blank scanner until reload.
        if (feedCount > 0 && mergeCount === 0) {
          throw new Error('scanner data: nenhum ticker associado ao universo carregado');
        }
        loaded = true;
        lastError = '';
        return true;
      })().catch(error => {
        lastError = text(error?.message) || 'scanner indisponível';
        throw error;
      }).finally(() => {
        loading = null;
      });
      return loading;
    }

    return Object.freeze({ load, mergeTickers, isReady: () => loaded, error: () => lastError, diagnostics: () => ({ loaded, feedCount: lastFeedCount, mergedCount: lastMergeCount, lastError }) });
  }

  let controller = null;
  let replaying = false;

  function runtimeController() {
    if (controller) return controller;
    const api = window.VestraMarket;
    if (!api?.resolvePortfolioStock) return null;
    controller = create({
      resolveStock: ticker => api.resolvePortfolioStock({
        ticker,
        yahooTicker: ticker,
        symbol: ticker,
        class: 'Ações',
      }),
    });
    return controller;
  }

  async function hydrateScanner(toolNode) {
    const api = window.VestraMarket;
    const control = runtimeController();
    if (!api?.ensureLoaded || !control || control.isReady()) return;
    await api.ensureLoaded();
    try {
      await control.load();
    } catch (_) {
      // Rollout compatibility: before the next data rebuild, the published
      // stocks-index.json can still contain inline scanner_results and the new
      // lazy payload may not exist yet. Leave the already-rendered Scanner intact.
      return;
    }
    const sheet = document.getElementById('marketSheet');
    if (!sheet || sheet.dataset.tool !== 'scanner') return;
    replaying = true;
    try { toolNode?.click?.(); } finally { replaying = false; }
  }

  document.addEventListener('click', event => {
    if (replaying) return;
    const tool = event.target.closest?.('[data-market-tool="scanner"]');
    if (!tool) return;
    // market.js handles the original click first in the bubble phase. The lazy
    // payload is then merged and the same tool is replayed once so the private
    // renderScanner() path remains the single renderer.
    queueMicrotask(() => hydrateScanner(tool));
  });

  window.VestraMarketScannerData = Object.freeze({ create, getResult, runtimeController, version: '1.3' });
})();
