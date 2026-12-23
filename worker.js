/**
 * Cloudflare Worker — Proxy de Cotações (Yahoo Finance)
 * Versão 4.7 — exact provider identity + null-safe market semantics
 */

const QUOTE_CACHE_TTL = 60; // quotes: align with browser freshness
const MARKET_CACHE_TTL = 1800; // market/fundamentals: 30 minutes

const TICKER_ALIASES = {
  "MPW.US": "MPW",
  "MPW": "MPW",
  "UNA": "UNA.AS",
  "UNA.L": "UNA.AS",
  "UNA.DE": "UNA.AS",
  "UNA.PA": "UNA.AS",
  "UNA.AS": "UNA.AS",
  "CRSP": "CRSP",
  "CRSP.SW": "CRSP"
};

const TICKER_SUCCESSORS = Object.freeze({
  "BITF": { ticker: "KEEL", effective_date: "2026-04-06" },
  "IINN": { ticker: "QTEX", effective_date: "2026-05-20" },
});

function corsHeaders(origin) {
  // Vestra is served from possn.github.io. Match the exact browser origin;
  // local loopback remains available for development. CORS is not auth, but
  // this prevents unrelated GitHub/Cloudflare Pages sites from reading responses.
  let allowed = !origin;
  if (origin) {
    try {
      const u = new URL(origin);
      const host = u.hostname.toLowerCase();
      const vestraPages = u.protocol === "https:" && u.origin === "https://possn.github.io";
      const local = host === "localhost" || host === "127.0.0.1" || host === "::1";
      const localDev = local && (u.protocol === "http:" || u.protocol === "https:");
      allowed = vestraPages || localDev;
    } catch (_) {
      allowed = false;
    }
  }
  return {
    "Access-Control-Allow-Origin": allowed ? (origin || "*") : "null",
    "Access-Control-Allow-Methods": "GET, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin",
  };
}

function normCcy(price, ccy) {
  if (ccy === "GBp" || ccy === "GBX") return { price: price / 100, ccy: "GBP" };
  return { price, ccy: ccy || "USD" };
}

function normalizeInputTicker(raw) {
  const t = String(raw || "").trim().toUpperCase();
  return TICKER_SUCCESSORS[t]?.ticker || TICKER_ALIASES[t] || t;
}

function successorMetadata(raw) {
  const t = String(raw || "").trim().toUpperCase();
  return TICKER_SUCCESSORS[t] || null;
}

function uniqueNonEmpty(arr) {
  return [...new Set((arr || []).map(v => String(v || '').trim().toUpperCase()).filter(Boolean))];
}

async function fetchJsonMaybe(url, init = {}, timeoutMs = 3500) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), Math.max(1000, Number(timeoutMs) || 3500));
  try {
    const resp = await fetch(url, { ...init, signal: controller.signal });
    if (!resp.ok) return null;
    try { return await resp.json(); } catch (_) { return null; }
  } catch (_) {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

function positiveNumber(...vals) {
  for (const v of vals) if (Number.isFinite(v) && v > 0) return v;
  return null;
}

function finiteNumber(v) {
  // Preserve unavailable metrics as unavailable; Number(null) and Number('')
  // incorrectly produce a genuine zero, especially for funding/market data.
  if (v === null || v === undefined || v === '' || typeof v === 'boolean') return null;
  const x = Number(v);
  return Number.isFinite(x) ? x : null;
}

// Crypto-only upstream diagnostics. Keep the quote providers and their
// fetchJsonMaybe helper untouched; publish status classes, never raw errors.
async function fetchCryptoObserved(name, url, init, timeoutMs, statuses) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), Math.max(1000, Number(timeoutMs) || 5000));
  try {
    const response = await fetch(url, { ...init, signal: controller.signal });
    if (!response.ok) {
      statuses[name] = `http_${response.status}`;
      return null;
    }
    try {
      const data = await response.json();
      statuses[name] = 'ok';
      return data;
    } catch (_) {
      statuses[name] = 'invalid_json';
      return null;
    }
  } catch (error) {
    statuses[name] = error?.name === 'AbortError' ? 'timeout' : 'network_error';
    return null;
  } finally {
    clearTimeout(timer);
  }
}

function okxCompletedDailyOi(payload, contract, fundingPayload, now = Date.now()) {
  const day = 86400000;
  const end = Math.floor(now / day) * day - day;
  if (!['BTC-USDT-SWAP', 'ETH-USDT-SWAP'].includes(contract)
      || String(fundingPayload?.code) !== '0'
      || !Array.isArray(fundingPayload?.data)
      || !fundingPayload.data.some(r => r?.instId === contract)
      || String(payload?.code) !== '0' || !Array.isArray(payload?.data)
      || payload.data.length > 100) return null;
  const rows = new Map();
  for (const row of payload.data) {
    if (!Array.isArray(row) || row.length !== 4) return null;
    const ts = finiteNumber(row[0]);
    if (!Number.isSafeInteger(ts) || ts <= 0 || ts % day !== 0 || ts > end + day) return null;
    if (ts > end) continue; // UTC day still open
    if (rows.has(ts)) return null;
    const units = finiteNumber(row[1]), coins = finiteNumber(row[2]), usd = finiteNumber(row[3]);
    if (!(units > 0) || !(coins > 0) || !(usd > 0)) return null;
    rows.set(ts, {units, coins, usd});
  }
  const last = rows.get(end);
  if (!last) return null;
  const contractSize = last.coins / last.units;
  if (!Number.isFinite(contractSize) || contractSize <= 0) return null;
  // A rebase or mixed contract size breaks comparability; do not infer a jump.
  if ([...rows.values()].some(r => Math.abs(r.coins / r.units / contractSize - 1) > 1e-6)) return null;
  const change = (days, field) => {
    for (let n = 0; n <= days; n++) if (!rows.has(end - n * day)) return null;
    const result = (last[field] / rows.get(end - days * day)[field] - 1) * 100;
    return Number.isFinite(result) ? result : null;
  };
  return {
    contract, source: 'OKX', basis: 'usd_notional',
    last_completed_utc_date: new Date(end).toISOString().slice(0, 10),
    changes: {d1: change(1, 'usd'), d7: change(7, 'usd'), d30: change(30, 'usd')},
    contract_changes: {d1: change(1, 'units'), d7: change(7, 'units'), d30: change(30, 'units')},
  };
}

async function fetchCryptoIntelligence(ctx) {
  const cache = caches.default;
  const cacheUrl = "https://cache.internal/crypto-intelligence-v3";
  const cached = await cache.match(cacheUrl);
  if (cached) {
    const data = await cached.json();
    data._cached = true;
    return data;
  }

  const providerStatus = {};
  const cryptoGet = (name, url, init, timeoutMs) => fetchCryptoObserved(name, url, init, timeoutMs, providerStatus);

  const [globalData, globalFallback, globalThird, fearGreed, btcPremium, ethPremium, btcOi, ethOi, btcOiHist, ethOiHist, btcFundingHist, ethFundingHist, btcBybit, ethBybit, btcBybitOi, ethBybitOi, btcBybitFunding, ethBybitFunding, btcOkxFunding, ethOkxFunding, btcOkxOiHistory, ethOkxOiHistory] = await Promise.all([
    cryptoGet("coingecko_global", "https://api.coingecko.com/api/v3/global", { headers: { "Accept": "application/json", "User-Agent": "Vestra/1.0" } }, 5000),
    cryptoGet("coinpaprika_global", "https://api.coinpaprika.com/v1/global", { headers: { "Accept": "application/json", "User-Agent": "Vestra/1.0" } }, 5000),
    cryptoGet("coinlore_global", "https://api.coinlore.net/api/global/", { headers: { "Accept": "application/json" } }, 5000),
    cryptoGet("alternative_fear_greed", "https://api.alternative.me/fng/?limit=31&format=json", { headers: { "Accept": "application/json" } }, 5000),
    cryptoGet("binance_btc_premium", "https://fapi.binance.com/fapi/v1/premiumIndex?symbol=BTCUSDT", {}, 5000),
    cryptoGet("binance_eth_premium", "https://fapi.binance.com/fapi/v1/premiumIndex?symbol=ETHUSDT", {}, 5000),
    cryptoGet("binance_btc_oi", "https://fapi.binance.com/fapi/v1/openInterest?symbol=BTCUSDT", {}, 5000),
    cryptoGet("binance_eth_oi", "https://fapi.binance.com/fapi/v1/openInterest?symbol=ETHUSDT", {}, 5000),
    cryptoGet("binance_btc_oi_hist", "https://fapi.binance.com/futures/data/openInterestHist?symbol=BTCUSDT&period=1d&limit=30", {}, 5000),
    cryptoGet("binance_eth_oi_hist", "https://fapi.binance.com/futures/data/openInterestHist?symbol=ETHUSDT&period=1d&limit=30", {}, 5000),
    cryptoGet("binance_btc_funding_hist", "https://fapi.binance.com/fapi/v1/fundingRate?symbol=BTCUSDT&limit=100", {}, 5000),
    cryptoGet("binance_eth_funding_hist", "https://fapi.binance.com/fapi/v1/fundingRate?symbol=ETHUSDT&limit=100", {}, 5000),
    cryptoGet("bybit_btc_ticker", "https://api.bybit.com/v5/market/tickers?category=linear&symbol=BTCUSDT", {}, 5000),
    cryptoGet("bybit_eth_ticker", "https://api.bybit.com/v5/market/tickers?category=linear&symbol=ETHUSDT", {}, 5000),
    cryptoGet("bybit_btc_oi_hist", "https://api.bybit.com/v5/market/open-interest?category=linear&symbol=BTCUSDT&intervalTime=1d&limit=30", {}, 5000),
    cryptoGet("bybit_eth_oi_hist", "https://api.bybit.com/v5/market/open-interest?category=linear&symbol=ETHUSDT&intervalTime=1d&limit=30", {}, 5000),
    cryptoGet("bybit_btc_funding_hist", "https://api.bybit.com/v5/market/funding/history?category=linear&symbol=BTCUSDT&limit=100", {}, 5000),
    cryptoGet("bybit_eth_funding_hist", "https://api.bybit.com/v5/market/funding/history?category=linear&symbol=ETHUSDT&limit=100", {}, 5000),
    cryptoGet("okx_btc_funding", "https://www.okx.com/api/v5/public/funding-rate?instId=BTC-USDT-SWAP", {}, 5000),
    cryptoGet("okx_eth_funding", "https://www.okx.com/api/v5/public/funding-rate?instId=ETH-USDT-SWAP", {}, 5000),
    cryptoGet("okx_btc_oi_history", "https://www.okx.com/api/v5/rubik/stat/contracts/open-interest-history?instId=BTC-USDT-SWAP&period=1Dutc&limit=35", {}, 5000),
    cryptoGet("okx_eth_oi_history", "https://www.okx.com/api/v5/rubik/stat/contracts/open-interest-history?instId=ETH-USDT-SWAP&period=1Dutc&limit=35", {}, 5000),
  ]);

  const g = globalData?.data || {};
  const gp = globalFallback || {};
  const gl = Array.isArray(globalThird) && globalThird[0] && typeof globalThird[0] === 'object' ? globalThird[0] : {};
  const coinloreValid = positiveNumber(finiteNumber(gl.total_mcap)) !== null
    && positiveNumber(finiteNumber(gl.total_volume)) !== null
    && finiteNumber(gl.btc_d) > 0 && finiteNumber(gl.btc_d) < 100;
  const bybitRow = (payload) => Array.isArray(payload?.result?.list) ? payload.result.list[0] : null;
  // Require matching contract identity, success code and bounded numeric rate.
  // A public quote for another market must not enter the BTC/ETH funding signal.
  const okxFundingPct = (payload, contract) => {
    if (String(payload?.code) !== '0' || !Array.isArray(payload?.data)) return null;
    const row = payload.data.find(item => item?.instId === contract);
    if (!row || row.fundingRate === null || row.fundingRate === undefined || row.fundingRate === '') return null;
    const rate = finiteNumber(row.fundingRate);
    return rate !== null && Math.abs(rate) <= 0.05 ? rate * 100 : null;
  };
  const btcOkxFundingPct = okxFundingPct(btcOkxFunding, 'BTC-USDT-SWAP');
  const ethOkxFundingPct = okxFundingPct(ethOkxFunding, 'ETH-USDT-SWAP');
  // OKX Trading Statistics: [ts, oi (contracts), oiCcy, oiUsd].
  // https://www.okx.com/docs-v5/en/#trading-statistics-rest-api-get-contract-open-interest-history
  // Use only completed UTC daily bars and exact calendar-day intervals.
  // Never substitute today's incomplete observation or a different contract.
  const btcOkxOi = okxCompletedDailyOi(btcOkxOiHistory, 'BTC-USDT-SWAP', btcOkxFunding);
  const ethOkxOi = okxCompletedDailyOi(ethOkxOiHistory, 'ETH-USDT-SWAP', ethOkxFunding);
  const bybitHist = (payload) => Array.isArray(payload?.result?.list) ? payload.result.list : [];
  const fngRows = Array.isArray(fearGreed?.data) ? fearGreed.data : [];
  const fngNow = fngRows[0] || null;
  const fngPrev = fngRows[1] || null;

  const pctChange = (first, last) => first && last ? (last / first - 1) * 100 : null;
  const mean = (xs) => {
    const vals = (xs || []).map(finiteNumber).filter(v => v !== null);
    return vals.length ? vals.reduce((a,b)=>a+b,0) / vals.length : null;
  };
  const oiChangePct = (hist, days=1) => {
    if (!Array.isArray(hist) || hist.length < 2) return null;
    const rows = hist.slice(-Math.max(2, days + 1));
    const first = finiteNumber(rows[0]?.sumOpenInterestValue);
    const last = finiteNumber(rows[rows.length - 1]?.sumOpenInterestValue);
    return pctChange(first, last);
  };
  const fundingSummary = (hist, days) => {
    if (!Array.isArray(hist) || !hist.length) return null;
    const cutoff = Date.now() - days * 86400000;
    const vals = hist.filter(r => finiteNumber(r?.fundingTime ?? r?.fundingRateTimestamp) >= cutoff)
      .map(r => finiteNumber(r?.fundingRate))
      .filter(v => v !== null)
      .map(v => v * 100);
    return mean(vals);
  };
  const oiChangePctFlexible = (binanceHist, bybitPayload, days=1) => {
    const primary = oiChangePct(binanceHist, days);
    if (primary !== null) return primary;
    const rows = bybitHist(bybitPayload).slice().reverse();
    if (rows.length < 2) return null;
    const scoped = rows.slice(-Math.max(2, days + 1));
    const first = finiteNumber(scoped[0]?.openInterest);
    const last = finiteNumber(scoped[scoped.length - 1]?.openInterest);
    return pctChange(first,last);
  };
  // Keep the existing primary-provider lane intact. Only when its seven-day
  // metric is unavailable do we use the independently complete OKX history.
  const btcUseOkxOi = oiChangePctFlexible(btcOiHist, btcBybitOi, 7) === null && btcOkxOi?.changes.d7 != null;
  const ethUseOkxOi = oiChangePctFlexible(ethOiHist, ethBybitOi, 7) === null && ethOkxOi?.changes.d7 != null;
  const derivativePrimarySource = (btcPremium || ethPremium || btcOi || ethOi) ? "Binance Futures" : ((bybitRow(btcBybit) || bybitRow(ethBybit)) ? "Bybit" : ((btcOkxFundingPct !== null || ethOkxFundingPct !== null) ? "OKX" : null));
  const okxOiLabel = btcUseOkxOi && ethUseOkxOi ? 'OKX · OI BTC/ETH USD' : (btcUseOkxOi ? 'OKX · OI BTC USD' : 'OKX · OI ETH USD');
  const derivativeSource = btcUseOkxOi || ethUseOkxOi
    ? (derivativePrimarySource && derivativePrimarySource !== 'OKX' ? derivativePrimarySource + ' · ' + okxOiLabel : okxOiLabel)
    : derivativePrimarySource;
  const fngPoint = (index) => {
    const row = fngRows[index];
    return row ? { value: finiteNumber(row.value), label: String(row.value_classification || ""), timestamp: finiteNumber(row.timestamp) } : null;
  };
  const fngHistory = fngRows.slice(0,31).map(row => ({
    value: finiteNumber(row?.value),
    label: String(row?.value_classification || ""),
    timestamp: finiteNumber(row?.timestamp),
  })).filter(row => row.value !== null && row.timestamp !== null);

  const out = {
    global: {
      total_market_cap_usd: finiteNumber(g?.total_market_cap?.usd) ?? finiteNumber(gp?.market_cap_usd) ?? (coinloreValid ? finiteNumber(gl.total_mcap) : null),
      total_volume_24h_usd: finiteNumber(g?.total_volume?.usd) ?? finiteNumber(gp?.volume_24h_usd) ?? (coinloreValid ? finiteNumber(gl.total_volume) : null),
      market_cap_change_24h_pct: finiteNumber(g?.market_cap_change_percentage_24h_usd) ?? finiteNumber(gp?.market_cap_change_24h) ?? (coinloreValid ? finiteNumber(gl.mcap_change) : null),
      volume_change_24h_pct: finiteNumber(g?.volume_change_percentage_24h_usd) ?? finiteNumber(gp?.volume_24h_change_24h) ?? (coinloreValid ? finiteNumber(gl.volume_change) : null),
      btc_dominance_pct: finiteNumber(g?.market_cap_percentage?.btc) ?? finiteNumber(gp?.bitcoin_dominance_percentage) ?? (coinloreValid ? finiteNumber(gl.btc_d) : null),
      eth_dominance_pct: finiteNumber(g?.market_cap_percentage?.eth) ?? (coinloreValid ? finiteNumber(gl.eth_d) : null),
      active_cryptocurrencies: finiteNumber(g?.active_cryptocurrencies) ?? finiteNumber(gp?.cryptocurrencies_number) ?? (coinloreValid ? finiteNumber(gl.coins_count) : null),
      source: globalData?.data ? "CoinGecko" : (finiteNumber(gp?.market_cap_usd) ? "CoinPaprika" : (coinloreValid ? "CoinLore" : null)),
    },
    fear_greed: {
      value: finiteNumber(fngNow?.value),
      label: String(fngNow?.value_classification || ""),
      previous_value: finiteNumber(fngPrev?.value),
      week_ago_value: fngPoint(7)?.value ?? null,
      month_ago_value: fngPoint(30)?.value ?? null,
      change_7d: fngPoint(7)?.value == null || finiteNumber(fngNow?.value) == null ? null : finiteNumber(fngNow?.value) - fngPoint(7).value,
      change_30d: fngPoint(30)?.value == null || finiteNumber(fngNow?.value) == null ? null : finiteNumber(fngNow?.value) - fngPoint(30).value,
      timestamp: finiteNumber(fngNow?.timestamp),
      history_30d: fngHistory,
      source: fngNow ? "Alternative.me" : null,
    },
    derivatives: {
      btc: {
        funding_rate_pct: finiteNumber(btcPremium?.lastFundingRate) != null ? finiteNumber(btcPremium?.lastFundingRate) * 100 : (finiteNumber(bybitRow(btcBybit)?.fundingRate) != null ? finiteNumber(bybitRow(btcBybit)?.fundingRate) * 100 : btcOkxFundingPct),
        mark_price: finiteNumber(btcPremium?.markPrice) ?? finiteNumber(bybitRow(btcBybit)?.markPrice),
        open_interest: finiteNumber(btcOi?.openInterest) ?? finiteNumber(bybitRow(btcBybit)?.openInterest),
        open_interest_change_24h_pct: btcUseOkxOi ? btcOkxOi.changes.d1 : oiChangePctFlexible(btcOiHist,btcBybitOi,1),
        open_interest_change_7d_pct: btcUseOkxOi ? btcOkxOi.changes.d7 : oiChangePctFlexible(btcOiHist,btcBybitOi,7),
        open_interest_change_30d_pct: btcUseOkxOi ? btcOkxOi.changes.d30 : oiChangePctFlexible(btcOiHist,btcBybitOi,29),
        open_interest_history_evidence: btcUseOkxOi ? btcOkxOi : null,
        funding_avg_7d_pct: fundingSummary(btcFundingHist,7) ?? fundingSummary(bybitHist(btcBybitFunding),7),
        funding_avg_30d_pct: fundingSummary(btcFundingHist,30) ?? fundingSummary(bybitHist(btcBybitFunding),30),
      },
      eth: {
        funding_rate_pct: finiteNumber(ethPremium?.lastFundingRate) != null ? finiteNumber(ethPremium?.lastFundingRate) * 100 : (finiteNumber(bybitRow(ethBybit)?.fundingRate) != null ? finiteNumber(bybitRow(ethBybit)?.fundingRate) * 100 : ethOkxFundingPct),
        mark_price: finiteNumber(ethPremium?.markPrice) ?? finiteNumber(bybitRow(ethBybit)?.markPrice),
        open_interest: finiteNumber(ethOi?.openInterest) ?? finiteNumber(bybitRow(ethBybit)?.openInterest),
        open_interest_change_24h_pct: ethUseOkxOi ? ethOkxOi.changes.d1 : oiChangePctFlexible(ethOiHist,ethBybitOi,1),
        open_interest_change_7d_pct: ethUseOkxOi ? ethOkxOi.changes.d7 : oiChangePctFlexible(ethOiHist,ethBybitOi,7),
        open_interest_change_30d_pct: ethUseOkxOi ? ethOkxOi.changes.d30 : oiChangePctFlexible(ethOiHist,ethBybitOi,29),
        open_interest_history_evidence: ethUseOkxOi ? ethOkxOi : null,
        funding_avg_7d_pct: fundingSummary(ethFundingHist,7) ?? fundingSummary(bybitHist(ethBybitFunding),7),
        funding_avg_30d_pct: fundingSummary(ethFundingHist,30) ?? fundingSummary(bybitHist(ethBybitFunding),30),
      },
      source: derivativeSource,
    },
    updated: new Date().toISOString(),
    provider_probe_status: providerStatus,
  };

  try {
    ctx.waitUntil(cache.put(cacheUrl, new Response(JSON.stringify(out), {
      headers: { "Content-Type": "application/json", "Cache-Control": "public, max-age=300" }
    })));
  } catch (_) {}
  return out;
}

async function fetchYahooQuoteCore(ticker, ctx) {
  const cacheKey = `quote47:${ticker.toUpperCase()}`;
  const cache = caches.default;
  const cacheUrl = `https://cache.internal/${cacheKey}`;

  const cached = await cache.match(cacheUrl);
  if (cached) {
    const data = await cached.json();
    const provider = String(data?.provider_symbol || '').trim().toUpperCase();
    if (provider === ticker.toUpperCase()) {
      data._cached = true;
      return data;
    }
    try { ctx.waitUntil(cache.delete(cacheUrl)); } catch (_) {}
  }

  const headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9"
  };

  const quoteUrls = [
    `https://query1.finance.yahoo.com/v7/finance/quote?symbols=${encodeURIComponent(ticker)}`,
    `https://query2.finance.yahoo.com/v7/finance/quote?symbols=${encodeURIComponent(ticker)}`
  ];
  for (const url of quoteUrls) {
    try {
      const d = await fetchJsonMaybe(url, { headers });
      const wanted = ticker.toUpperCase();
      const q = (d?.quoteResponse?.result || []).find(item => String(item?.symbol || '').trim().toUpperCase() === wanted);
      const rawPrice = positiveNumber(
        q?.regularMarketPrice, q?.postMarketPrice, q?.preMarketPrice,
        q?.regularMarketPreviousClose, q?.regularMarketOpen, q?.bid, q?.ask
      );
      if (q && rawPrice) {
        const { price, ccy } = normCcy(rawPrice, q.currency);
        const result = {
          ticker: ticker.toUpperCase(),
          provider_symbol: String(q?.symbol || ticker).trim().toUpperCase(),
          price,
          currency: ccy,
          name: q.shortName || q.longName || ticker,
          change_pct: Number.isFinite(q.regularMarketChangePercent) ? q.regularMarketChangePercent : null,
          sector: q.sector || "",
          industry: q.industry || "",
          country: q.country || "",
          exchange: q.exchange || q.fullExchangeName || "",
          quote_type: q.quoteType || "",
          market_cap: Number.isFinite(q.marketCap) ? q.marketCap : null,
          trailing_pe: Number.isFinite(q.trailingPE) ? q.trailingPE : null,
          forward_pe: Number.isFinite(q.forwardPE) ? q.forwardPE : null,
          price_to_book: Number.isFinite(q.priceToBook) ? q.priceToBook : null,
          eps_ttm: Number.isFinite(q.epsTrailingTwelveMonths) ? q.epsTrailingTwelveMonths : null,
          eps_forward: Number.isFinite(q.epsForward) ? q.epsForward : null,
          fifty_two_week_high: Number.isFinite(q.fiftyTwoWeekHigh) ? q.fiftyTwoWeekHigh : null,
          fifty_two_week_low: Number.isFinite(q.fiftyTwoWeekLow) ? q.fiftyTwoWeekLow : null,
          // Dividend data from Yahoo Finance
          div_rate: Number.isFinite(q.trailingAnnualDividendRate) ? q.trailingAnnualDividendRate : null,
          div_yield: Number.isFinite(q.trailingAnnualDividendYield) ? q.trailingAnnualDividendYield : null,
          ex_div_date: q.exDividendDate ? new Date(q.exDividendDate * 1000).toISOString().slice(0,10) : "",
          div_date: q.dividendDate ? new Date(q.dividendDate * 1000).toISOString().slice(0,10) : "",
          updated: new Date().toISOString(),
        };
        ctx.waitUntil(cache.put(cacheUrl, new Response(JSON.stringify(result), {
          headers: { "Content-Type": "application/json", "Cache-Control": `public, max-age=${QUOTE_CACHE_TTL}` }
        })));
        return result;
      }
    } catch (_) {}
  }

  const chartUrls = [
    `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(ticker)}?interval=1d&range=5d`,
    `https://query2.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(ticker)}?interval=1d&range=5d`
  ];
  for (const url of chartUrls) {
    try {
      const json = await fetchJsonMaybe(url, { headers, cf: { cacheTtl: QUOTE_CACHE_TTL, cacheEverything: false } });
      const result0 = json?.chart?.result?.[0];
      const meta = result0?.meta;
      if (String(meta?.symbol || '').trim().toUpperCase() !== ticker.toUpperCase()) continue;
      const closes = result0?.indicators?.quote?.[0]?.close || [];
      const lastClose = [...closes].reverse().find(v => Number.isFinite(v) && v > 0);
      const rawPrice = positiveNumber(meta?.regularMarketPrice, meta?.previousClose, lastClose);
      if (meta && rawPrice) {
        const { price, ccy } = normCcy(rawPrice, meta.currency);
        const result = {
          ticker: ticker.toUpperCase(),
          provider_symbol: String(meta?.symbol || ticker).trim().toUpperCase(),
          price,
          currency: ccy,
          name: meta.shortName || meta.symbol || ticker,
          change_pct: (Number.isFinite(meta.regularMarketPrice) && Number.isFinite(meta.previousClose) && meta.previousClose > 0)
            ? ((meta.regularMarketPrice - meta.previousClose) / meta.previousClose) * 100 : null,
          sector: "",
          industry: "",
          country: "",
          exchange: meta.exchangeName || "",
          quote_type: meta.instrumentType || "",
          updated: new Date().toISOString(),
        };
        ctx.waitUntil(cache.put(cacheUrl, new Response(JSON.stringify(result), {
          headers: { "Content-Type": "application/json", "Cache-Control": `public, max-age=${QUOTE_CACHE_TTL}` }
        })));
        return result;
      }
    } catch (_) {}
  }

  const qsUrls = [
    `https://query1.finance.yahoo.com/v10/finance/quoteSummary/${encodeURIComponent(ticker)}?modules=price`,
    `https://query2.finance.yahoo.com/v10/finance/quoteSummary/${encodeURIComponent(ticker)}?modules=price`
  ];
  for (const url of qsUrls) {
    try {
      const qsJson = await fetchJsonMaybe(url, { headers });
      const priceNode = qsJson?.quoteSummary?.result?.[0]?.price;
      if (String(priceNode?.symbol || '').trim().toUpperCase() !== ticker.toUpperCase()) continue;
      const rawPrice = positiveNumber(
        priceNode?.regularMarketPrice?.raw,
        priceNode?.regularMarketPreviousClose?.raw,
        priceNode?.postMarketPrice?.raw,
        priceNode?.preMarketPrice?.raw
      );
      if (rawPrice) {
        const { price, ccy } = normCcy(rawPrice, priceNode?.currency);
        const result = {
          ticker: ticker.toUpperCase(),
          provider_symbol: String(priceNode?.symbol || ticker).trim().toUpperCase(),
          price,
          currency: ccy,
          name: priceNode?.shortName || priceNode?.longName || ticker,
          change_pct: Number.isFinite(priceNode?.regularMarketChangePercent?.raw) ? priceNode.regularMarketChangePercent.raw : null,
          sector: "", industry: "", country: "",
          exchange: priceNode?.exchangeName || priceNode?.exchange || "",
          quote_type: priceNode?.quoteType || "",
          updated: new Date().toISOString(),
        };
        ctx.waitUntil(cache.put(cacheUrl, new Response(JSON.stringify(result), {
          headers: { "Content-Type": "application/json", "Cache-Control": `public, max-age=${QUOTE_CACHE_TTL}` }
        })));
        return result;
      }
    } catch (_) {}
  }

  // Último recurso: página HTML do Yahoo (útil quando as APIs devolvem 404 inconsistentes)
  try {
    const resp = await fetch(`https://finance.yahoo.com/quote/${encodeURIComponent(ticker)}`, { headers });
    if (resp.ok) {
      const html = await resp.text();
      const rawPriceMatch = html.match(/"regularMarketPrice":\{"raw":([0-9]+(?:\.[0-9]+)?)/);
      const prevCloseMatch = html.match(/"regularMarketPreviousClose":\{"raw":([0-9]+(?:\.[0-9]+)?)/);
      const ccyMatch = html.match(/"currency":"([A-Z]{3,4})"/);
      const nameMatch = html.match(/"shortName":"([^"]+)"/) || html.match(/<title>([^<]+?) \(/i);
      const symbolMatch = html.match(/"symbol":"([^"]+)"/);
      const providerSymbol = String(symbolMatch?.[1] || '').trim().toUpperCase();
      const rawPrice = positiveNumber(rawPriceMatch ? Number(rawPriceMatch[1]) : null, prevCloseMatch ? Number(prevCloseMatch[1]) : null);
      if (rawPrice && providerSymbol === ticker.toUpperCase()) {
        const { price, ccy } = normCcy(rawPrice, ccyMatch ? ccyMatch[1] : "USD");
        const result = {
          ticker: ticker.toUpperCase(),
          provider_symbol: providerSymbol,
          price,
          currency: ccy,
          name: nameMatch ? String(nameMatch[1]).replace(/\u002F/g, '/').trim() : ticker,
          change_pct: null, sector: "", industry: "", country: "", exchange: "", quote_type: "",
          updated: new Date().toISOString(),
        };
        ctx.waitUntil(cache.put(cacheUrl, new Response(JSON.stringify(result), {
          headers: { "Content-Type": "application/json", "Cache-Control": `public, max-age=${QUOTE_CACHE_TTL}` }
        })));
        return result;
      }
    }
  } catch (_) {}

  throw new Error(`Sem dados para ${ticker}`);
}

async function fetchYahooQuote(ticker, ctx) {
  const raw = String(ticker || '').trim().toUpperCase();
  const canonical = normalizeInputTicker(raw);
  const candidates = uniqueNonEmpty([canonical, raw]);
  let lastErr = null;
  for (const tk of candidates) {
    try {
      const data = await fetchYahooQuoteCore(tk, ctx);
      const successor = successorMetadata(raw);
      if (successor && tk === canonical) {
        return {
          ...data,
          ticker: raw,
          retrieval_ticker: canonical,
          ticker_successor_effective_date: successor.effective_date,
        };
      }
      return data;
    } catch (e) {
      lastErr = e;
    }
  }
  throw lastErr || new Error(`Sem dados para ${canonical || raw}`);
}


function raw(node) {
  if (node == null) return null;
  if (typeof node === 'number' || typeof node === 'string') return node;
  return node.raw ?? node.fmt ?? null;
}

function numberOrNull(node) {
  const value = raw(node);
  if (value === null || value === undefined || value === '') return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function pctRaw(node) {
  const v = numberOrNull(node);
  if (v === null) return null;
  return Math.abs(v) <= 1 ? v * 100 : v;
}

function isoFromUnix(v) {
  const n = numberOrNull(v);
  if (n === null || n <= 0) return '';
  return new Date(n * 1000).toISOString().slice(0,10);
}



function latestTimeseriesValue(series) {
  if (!Array.isArray(series) || !series.length) return null;
  const sorted = [...series].sort((a,b) => Number(a?.asOfDate?.replaceAll?.('-','') || 0) - Number(b?.asOfDate?.replaceAll?.('-','') || 0));
  for (let i=sorted.length-1; i>=0; i--) {
    const v = numberOrNull(sorted[i]?.reportedValue);
    if (v !== null) return v;
  }
  return null;
}

function previousTimeseriesValue(series) {
  if (!Array.isArray(series) || series.length < 2) return null;
  const vals = [...series].sort((a,b) => String(a?.asOfDate||'').localeCompare(String(b?.asOfDate||'')))
    .map(x => numberOrNull(x?.reportedValue)).filter(v => v !== null);
  return vals.length >= 2 ? vals[vals.length-2] : null;
}

function growthPct(current, previous) {
  if (!Number.isFinite(current) || !Number.isFinite(previous) || previous === 0) return null;
  return ((current / Math.abs(previous)) - (previous < 0 ? -1 : 1)) * 100;
}

async function fetchYahooFundamentalTimeseries(ticker, headers) {
  // Yahoo quoteSummary is frequently sparse for LSE/Euronext names. The
  // fundamentals-timeseries endpoint often still exposes the statements.
  const now = Math.floor(Date.now()/1000);
  const period1 = now - 60*60*24*365*4;
  const types = [
    'annualTotalRevenue','quarterlyTotalRevenue',
    'annualNetIncome','quarterlyNetIncome',
    'annualDilutedEPS','quarterlyDilutedEPS',
    'annualFreeCashFlow','quarterlyFreeCashFlow',
    'annualOperatingCashFlow','quarterlyOperatingCashFlow',
    'annualEBITDA','quarterlyEBITDA',
    'annualTotalDebt','quarterlyTotalDebt',
    'annualCashCashEquivalentsAndShortTermInvestments','quarterlyCashCashEquivalentsAndShortTermInvestments',
    'annualStockholdersEquity','quarterlyStockholdersEquity',
    'annualGrossProfit','quarterlyGrossProfit',
    'annualOperatingIncome','quarterlyOperatingIncome'
  ];
  let json = null;
  for (const host of ['query1.finance.yahoo.com','query2.finance.yahoo.com']) {
    try {
      const u = `https://${host}/ws/fundamentals-timeseries/v1/finance/timeseries/${encodeURIComponent(ticker)}?symbol=${encodeURIComponent(ticker)}&type=${types.join(',')}&period1=${period1}&period2=${now}`;
      const d = await fetchJsonMaybe(u, { headers });
      if (Array.isArray(d?.timeseries?.result)) { json=d; break; }
    } catch (_) {}
  }
  const out = {};
  for (const block of (json?.timeseries?.result || [])) {
    const key = (block?.meta?.type?.[0] || block?.type || '').toString();
    if (key) out[key] = block[key] || block.timeseries || [];
  }
  return out;
}

function firstFinite(...vals) {
  for (const v of vals) if (Number.isFinite(v)) return v;
  return null;
}

async function fetchYahooMarketDetail(ticker, ctx) {
  const requested = String(ticker || '').trim().toUpperCase();
  const canonical = normalizeInputTicker(requested);
  const successor = successorMetadata(requested);
  const cache = caches.default;
  const cacheUrl = `https://cache.internal/market46:${canonical}`;
  const cached = await cache.match(cacheUrl);
  if (cached) {
    const data = await cached.json();
    const cachedProvider = String(data?.provider_symbol || '').trim().toUpperCase();
    if (cachedProvider !== canonical) {
      try { ctx.waitUntil(cache.delete(cacheUrl)); } catch (_) {}
    } else {
    // Fundamentals may stay cached for 30 minutes, but price-sensitive fields must
    // inherit the 60-second quote freshness contract. This prevents /market from
    // showing an older price than /quote in an open dossier.
    try {
      const quote = await fetchYahooQuote(canonical, ctx);
      const current = numberOrNull(quote?.price);
      if (current !== null && current > 0) {
        data.current_price = current;
        if (quote.currency) data.currency = quote.currency;
        if (quote.exchange) data.exchange = quote.exchange;
        if (quote.quote_type) data.quote_type = quote.quote_type;
        for (const [targetKey, quoteKey] of [
          ['market_cap','market_cap'],
          ['trailing_pe','trailing_pe'],
          ['forward_pe','forward_pe'],
          ['price_to_book','price_to_book'],
          ['fifty_two_week_high','fifty_two_week_high'],
          ['fifty_two_week_low','fifty_two_week_low'],
        ]) {
          const value = numberOrNull(quote?.[quoteKey]);
          if (value !== null) data[targetKey] = value;
        }
        const target = numberOrNull(data.analyst_price_target_mean);
        data.analyst_price_target_upside_pct = target !== null && target > 0 ? ((target / current) - 1) * 100 : null;
        const fcf = numberOrNull(data.free_cash_flow);
        const marketCap = numberOrNull(data.market_cap);
        data.fcf_yield = fcf !== null && marketCap !== null && marketCap > 0 ? (fcf / marketCap) * 100 : null;
        data.quote_updated = quote.updated || new Date().toISOString();
      }
    } catch (_) {}
    if (successor) {
      data.ticker = requested;
      data.retrieval_ticker = canonical;
      data.ticker_successor_effective_date = successor.effective_date;
    }
    data._cached = true;
    return data;
    }
  }

  const headers = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9"
  };
  const modules = [
    'price','summaryDetail','defaultKeyStatistics','financialData','assetProfile',
    'calendarEvents','earningsTrend','recommendationTrend'
  ].join(',');
  let qs = null;
  for (const host of ['query1.finance.yahoo.com','query2.finance.yahoo.com']) {
    try {
      const data = await fetchJsonMaybe(`https://${host}/v10/finance/quoteSummary/${encodeURIComponent(canonical)}?modules=${modules}`, { headers });
      const candidate = data?.quoteSummary?.result?.[0] || null;
      const providerSymbol = String(candidate?.price?.symbol || '').trim().toUpperCase();
      if (candidate && providerSymbol === canonical) { qs = candidate; break; }
    } catch (_) {}
  }

  const quote = await fetchYahooQuote(canonical, ctx);
  const price = qs?.price || {};
  const sd = qs?.summaryDetail || {};
  const ks = qs?.defaultKeyStatistics || {};
  const fd = qs?.financialData || {};
  const ap = qs?.assetProfile || {};
  const ce = qs?.calendarEvents || {};
  const rt = qs?.recommendationTrend?.trend?.[0] || {};
  const et = Array.isArray(qs?.earningsTrend?.trend) ? qs.earningsTrend.trend : [];
  const nextYear = et.find(x => x.period === '+1y') || et.find(x => x.period === '+1q') || {};

  let ts = {};
  try { ts = await fetchYahooFundamentalTimeseries(canonical, headers); } catch (_) {}

  const revAnnual = latestTimeseriesValue(ts.annualTotalRevenue);
  const revPrev = previousTimeseriesValue(ts.annualTotalRevenue);
  const niAnnual = latestTimeseriesValue(ts.annualNetIncome);
  const niPrev = previousTimeseriesValue(ts.annualNetIncome);
  const epsAnnual = latestTimeseriesValue(ts.annualDilutedEPS);
  const epsPrev = previousTimeseriesValue(ts.annualDilutedEPS);
  const fcfAnnual = firstFinite(latestTimeseriesValue(ts.annualFreeCashFlow), latestTimeseriesValue(ts.quarterlyFreeCashFlow));
  const ocfAnnual = firstFinite(latestTimeseriesValue(ts.annualOperatingCashFlow), latestTimeseriesValue(ts.quarterlyOperatingCashFlow));
  const ebitdaAnnual = firstFinite(latestTimeseriesValue(ts.annualEBITDA), latestTimeseriesValue(ts.quarterlyEBITDA));
  const debtAnnual = firstFinite(latestTimeseriesValue(ts.annualTotalDebt), latestTimeseriesValue(ts.quarterlyTotalDebt));
  const equityAnnual = firstFinite(latestTimeseriesValue(ts.annualStockholdersEquity), latestTimeseriesValue(ts.quarterlyStockholdersEquity));
  const cashAnnual = firstFinite(latestTimeseriesValue(ts.annualCashCashEquivalentsAndShortTermInvestments), latestTimeseriesValue(ts.quarterlyCashCashEquivalentsAndShortTermInvestments));
  const grossAnnual = firstFinite(latestTimeseriesValue(ts.annualGrossProfit), latestTimeseriesValue(ts.quarterlyGrossProfit));
  const opIncomeAnnual = firstFinite(latestTimeseriesValue(ts.annualOperatingIncome), latestTimeseriesValue(ts.quarterlyOperatingIncome));

  let history = [];
  try {
    const cj = await fetchJsonMaybe(`https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(canonical)}?interval=1d&range=1y`, { headers });
    const r = cj?.chart?.result?.[0];
    if (String(r?.meta?.symbol || '').trim().toUpperCase() !== canonical) throw new Error('chart identity mismatch');
    const ts = r?.timestamp || [];
    const closes = r?.indicators?.quote?.[0]?.close || [];
    history = ts.map((t,i)=>{
      const close = numberOrNull(closes[i]);
      return close !== null && close > 0 ? {date:new Date(t*1000).toISOString().slice(0,10),close} : null;
    }).filter(Boolean);
  } catch (_) {}

  const marketCap = firstFinite(numberOrNull(price.marketCap), numberOrNull(sd.marketCap), numberOrNull(quote.market_cap));
  const fcf = numberOrNull(fd.freeCashflow);
  const target = numberOrNull(fd.targetMeanPrice);
  const current = numberOrNull(quote.price);
  const result = {
    ticker: successor ? requested : canonical,
    provider_symbol: String(quote?.provider_symbol || canonical).trim().toUpperCase(),
    retrieval_ticker: successor ? canonical : null,
    ticker_successor_effective_date: successor?.effective_date || null,
    name: raw(price.longName) || raw(price.shortName) || quote.name || canonical,
    current_price: current,
    currency: raw(price.currency) || quote.currency || 'USD',
    exchange: raw(price.exchangeName) || quote.exchange || '',
    quote_type: raw(price.quoteType) || quote.quote_type || '',
    sector: ap.sector || quote.sector || '',
    industry: ap.industry || quote.industry || '',
    country: ap.country || quote.country || '',
    business_summary: ap.longBusinessSummary || '',
    market_cap: marketCap,
    trailing_pe: firstFinite(numberOrNull(sd.trailingPE), numberOrNull(ks.trailingPE), numberOrNull(quote.trailing_pe)),
    forward_pe: firstFinite(numberOrNull(sd.forwardPE), numberOrNull(ks.forwardPE), numberOrNull(quote.forward_pe)),
    price_to_book: firstFinite(numberOrNull(ks.priceToBook), numberOrNull(quote.price_to_book)),
    enterprise_to_ebitda: numberOrNull(ks.enterpriseToEbitda),
    dividend_yield: pctRaw(sd.dividendYield),
    roe: pctRaw(fd.returnOnEquity),
    roa: pctRaw(fd.returnOnAssets),
    revenue_growth: firstFinite(pctRaw(fd.revenueGrowth), growthPct(revAnnual, revPrev)),
    earnings_growth: firstFinite(pctRaw(fd.earningsGrowth), growthPct(niAnnual, niPrev)),
    eps_growth: growthPct(epsAnnual, epsPrev),
    profit_margin: firstFinite(pctRaw(fd.profitMargins), Number.isFinite(niAnnual) && Number.isFinite(revAnnual) && revAnnual !== 0 ? niAnnual/revAnnual*100 : null),
    operating_margin: firstFinite(pctRaw(fd.operatingMargins), Number.isFinite(opIncomeAnnual) && Number.isFinite(revAnnual) && revAnnual !== 0 ? opIncomeAnnual/revAnnual*100 : null),
    gross_margin: firstFinite(pctRaw(fd.grossMargins), Number.isFinite(grossAnnual) && Number.isFinite(revAnnual) && revAnnual !== 0 ? grossAnnual/revAnnual*100 : null),
    operating_cash_flow: firstFinite(numberOrNull(fd.operatingCashflow), ocfAnnual),
    free_cash_flow: firstFinite(fcf, fcfAnnual),
    fcf_yield: firstFinite(fcf, fcfAnnual) !== null && marketCap !== null && marketCap > 0 ? (firstFinite(fcf, fcfAnnual) / marketCap) * 100 : null,
    ebitda: ebitdaAnnual,
    total_debt: debtAnnual,
    cash_and_short_term_investments: cashAnnual,
    net_cash: Number.isFinite(cashAnnual) && Number.isFinite(debtAnnual) ? cashAnnual - debtAnnual : null,
    stockholders_equity: equityAnnual,
    debt_to_equity: firstFinite(numberOrNull(fd.debtToEquity), Number.isFinite(debtAnnual) && Number.isFinite(equityAnnual) && equityAnnual !== 0 ? debtAnnual/equityAnnual*100 : null),
    current_ratio: numberOrNull(fd.currentRatio),
    quick_ratio: numberOrNull(fd.quickRatio),
    analyst_price_target_mean: target !== null && target > 0 ? target : null,
    analyst_price_target_upside_pct: target !== null && target > 0 && current !== null && current > 0 ? ((target/current)-1)*100 : null,
    analyst_strong_buy: Number(rt.strongBuy || 0),
    analyst_buy: Number(rt.buy || 0),
    analyst_hold: Number(rt.hold || 0),
    analyst_sell: Number(rt.sell || 0),
    analyst_strong_sell: Number(rt.strongSell || 0),
    analyst_eps_next_y_growth: pctRaw(nextYear?.growth),
    analyst_next_earnings_date: isoFromUnix(ce?.earnings?.earningsDate?.[0]),
    fifty_two_week_high: firstFinite(numberOrNull(sd.fiftyTwoWeekHigh), numberOrNull(quote.fifty_two_week_high)),
    fifty_two_week_low: firstFinite(numberOrNull(sd.fiftyTwoWeekLow), numberOrNull(quote.fifty_two_week_low)),
    beta: numberOrNull(ks.beta),
    revenue_latest: revAnnual,
    net_income_latest: niAnnual,
    eps_latest: epsAnnual,
    price_history_1y: history,
    updated: new Date().toISOString(),
    quote_updated: quote.updated || new Date().toISOString(),
    source: qs ? 'Yahoo Finance quoteSummary + fundamentals-timeseries + chart' : 'Yahoo Finance fundamentals-timeseries + quote/chart'
  };
  for (const k of Object.keys(result)) if (typeof result[k] === 'number' && !Number.isFinite(result[k])) result[k] = null;
  ctx.waitUntil(cache.put(cacheUrl, new Response(JSON.stringify(result), {
    headers: { "Content-Type": "application/json", "Cache-Control": `public, max-age=${MARKET_CACHE_TTL}` }
  })));
  return result;
}



function normalizeCongressTrade(x) {
  const ticker = String(x?.ticker || x?.symbol || '').toUpperCase();
  const rawType = String(x?.type || x?.transaction_type || x?.transaction || '').toLowerCase();
  const type = rawType.includes('sale') || rawType.includes('sell') ? 'sell' : rawType.includes('purchase') || rawType.includes('buy') ? 'buy' : rawType || 'trade';
  const amount = x?.amount_range || x?.amount || x?.range || '—';
  return {
    ticker,
    representative: x?.member || x?.representative || x?.politician || x?.name || 'Membro do Congresso',
    chamber: String(x?.chamber || '').toLowerCase(),
    state: x?.state || '',
    type,
    amount,
    amount_range: amount,
    transaction_date: x?.transaction_date || x?.date || x?.trade_date || '',
    disclosure_date: x?.disclosure_date || x?.filed_date || x?.filing_date || '',
  };
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const origin = request.headers.get("Origin") || "";
    const cors = corsHeaders(origin);

    if (request.method === "OPTIONS")
      return new Response(null, { status: 204, headers: cors });
    if (request.method !== "GET")
      return new Response(JSON.stringify({ error: "Método não suportado" }),
        { status: 405, headers: { ...cors, "Content-Type": "application/json" } });

    try {
      if (url.pathname === "/quote") {
        const ticker = url.searchParams.get("ticker");
        if (!ticker) return new Response(JSON.stringify({ error: "ticker obrigatório" }),
          { status: 400, headers: { ...cors, "Content-Type": "application/json" } });
        const data = await fetchYahooQuote(ticker.trim().toUpperCase(), ctx);
        return new Response(JSON.stringify(data),
          { headers: { ...cors, "Content-Type": "application/json" } });
      }

      if (url.pathname === "/market") {
        const ticker = url.searchParams.get("ticker");
        if (!ticker) return new Response(JSON.stringify({ error: "ticker obrigatório" }),
          { status: 400, headers: { ...cors, "Content-Type": "application/json" } });
        const data = await fetchYahooMarketDetail(ticker.trim().toUpperCase(), ctx);
        return new Response(JSON.stringify(data),
          { headers: { ...cors, "Content-Type": "application/json" } });
      }

      if (url.pathname === "/quotes") {
        const tickers = (url.searchParams.get("tickers") || "")
          .split(",").map(t => t.trim().toUpperCase()).filter(Boolean).slice(0, 20);
        if (!tickers.length) return new Response(JSON.stringify({ error: "tickers obrigatório" }),
          { status: 400, headers: { ...cors, "Content-Type": "application/json" } });
        const results = await Promise.allSettled(tickers.map(t => fetchYahooQuote(t, ctx)));
        const out = {};
        results.forEach((r, i) => {
          out[tickers[i]] = r.status === "fulfilled" ? r.value
            : { ticker: tickers[i], error: r.reason?.message || "Erro" };
        });
        return new Response(JSON.stringify(out),
          { headers: { ...cors, "Content-Type": "application/json" } });
      }

      if (url.pathname === "/crypto-intelligence") {
        const data = await fetchCryptoIntelligence(ctx);
        return new Response(JSON.stringify(data),
          { headers: { ...cors, "Content-Type": "application/json", "Cache-Control": "public, max-age=300" } });
      }

      if (url.pathname === "/health") {
        return new Response(JSON.stringify({
          service: "Vestra Market Proxy",
          version: "4.7",
          build_id: String(env?.BUILD_ID || "unknown"),
          capabilities: ["quote", "quotes", "market", "crypto-intelligence"],
          quote_cache_ttl_seconds: QUOTE_CACHE_TTL,
          market_cache_ttl_seconds: MARKET_CACHE_TTL,
          missing_numeric_policy: "null"
        }), { headers: { ...cors, "Content-Type": "application/json", "Cache-Control": "no-store" } });
      }

      if (url.pathname === "/" || url.pathname === "") {
        return new Response(JSON.stringify({
          service: "Vestra Market Proxy v4.7",
          build_id: String(env?.BUILD_ID || "unknown"),
          endpoints: ["/health", "/quote?ticker=VWCE.DE", "/quotes?tickers=VWCE.DE,IWDA.L", "/market?ticker=MSFT", "/crypto-intelligence"]
        }), { headers: { ...cors, "Content-Type": "application/json", "Cache-Control": "no-store" } });
      }

      return new Response(JSON.stringify({ error: "Endpoint não encontrado" }),
        { status: 404, headers: { ...cors, "Content-Type": "application/json" } });

    } catch(e) {
      return new Response(JSON.stringify({ error: e.message || "Erro interno" }),
        { status: 500, headers: { ...cors, "Content-Type": "application/json" } });
    }
  },
};
